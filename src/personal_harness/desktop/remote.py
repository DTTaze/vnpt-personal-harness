"""Bind a remote desktop tool to the endpoints declared in the instruction."""

import base64
import json
import re
import shlex
import zlib

from personal_harness.desktop.interaction.actions import (
    physical_actions,
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.interaction.guards import (
    check_body_enums,
    stop_before_submit_history,
)
from personal_harness.desktop.interaction.tool_schemas import (
    MAX_ACTIONS,
    MAX_CHECKPOINTS,
    WAIT_MS,
)
from personal_harness.desktop.screen_program.runner import REMOTE_PROGRAM
from personal_harness.tools.container import exec_in_container
from personal_harness.tools.file_schemas import REGION
from personal_harness.tools.parameters import has_positive_area, valid_field
from personal_harness.tools.reader_program.runner import READER_PROGRAM

from .interaction.navigation import ORIGIN, visible_start_url

SCREEN_ENDPOINT = re.compile(rf"({ORIGIN})/v1/(screenshot|action)(?=[\s`'\")<>.,]|$)")


DESKTOP_ORIGIN = re.compile(
    rf"(?:desktop ảo|virtual desktop)\s*\(\s*`?({ORIGIN})`?(?=\s*[,;)])", re.IGNORECASE
)


TOKEN_PATH = re.compile(r"`(/app/(?:[\w.-]+/)*[\w.-]*token)`", re.IGNORECASE)


def declared_desktop(instruction):
    pairs = SCREEN_ENDPOINT.findall(instruction)
    screenshots = {origin for origin, kind in pairs if kind == "screenshot"}
    actions = {origin for origin, kind in pairs if kind == "action"}
    tokens = set(TOKEN_PATH.findall(instruction))
    if pairs:
        if screenshots != actions or "bearer" not in instruction.casefold():
            return None
        origins = screenshots
    else:
        origins = set(DESKTOP_ORIGIN.findall(instruction))
    if len(origins) != 1 or len(tokens) != 1:
        return None
    path = next(iter(tokens))
    if {".", ".."}.intersection(path.split("/")):
        return None
    return {"origin": next(iter(origins)), "token_path": path}


def remote_python_command(program, arguments):
    # Keep the decoder and the actual Python arguments below Docker's per-argument limit.
    payload = base64.b64encode(zlib.compress(program.encode("utf-8"))).decode("ascii")
    decoder = (
        "import base64,sys,zlib;"
        "source=zlib.decompress(base64.b64decode(sys.argv.pop(1)));"
        "exec(compile(source,'<remote_desktop>','exec'))"
    )
    return shlex.join(["python3", "-X", "utf8", "-c", decoder, payload, json.dumps(arguments)])


async def run_remote_screen(environment, desktop, arguments):
    actions = remote_action_list(arguments.get("actions", []))
    region = arguments.get("region")
    delay = arguments.get("delay_ms", 450)
    if (
        arguments.keys() - {"actions", "region", "delay_ms"}
        or actions is None
        or len(actions) > MAX_ACTIONS
        or "region" in arguments
        and (not valid_field(region, REGION) or not has_positive_area(region))
        or not valid_field(delay, WAIT_MS)
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Dùng đúng trường cho từng loại thao tác.",
        }
    viewport = desktop.get("viewport")
    taskbar_top = desktop.get("taskbar_top")
    if viewport:
        width, height = viewport
        content_bottom = min(height, taskbar_top) if taskbar_top is not None else height
        actions = [
            {**action, "x": width // 2, "y": content_bottom // 2}
            if isinstance(action, dict) and action.get("type") == "scroll" and action.keys() == {"type", "dy"}
            else action
            for action in actions
        ]
    start_url = visible_start_url(desktop.get("start_url"))
    for index, action in enumerate(actions, 1):
        if not valid_action(action):
            message = "Thao tác sai trường. click cần cả x và y. key cần keys. Chưa chạy hành động nào."
            if isinstance(action, dict) and action.get("type") == "visit_links":
                message = (
                    "Mở 1–3 liên kết đọc bằng values và text của danh sách. Với scroll_detail=true, "
                    "mỗi lần gọi chỉ mở một liên kết để chụp đầu và cuối trang. Chưa mở liên kết nào."
                )
            elif isinstance(action, dict) and action.get("type") == "click_link":
                message = "Dùng text của liên kết, kèm đủ x và y hoặc center nếu cần. Chưa bấm liên kết."
            elif isinstance(action, dict) and action.get("type") == "scroll":
                message = (
                    "Truyền dy là số nấc khác 0, cùng đủ x và y hoặc bỏ cả hai khi đã thấy màn hình. "
                    "Chưa cuộn trang."
                )
            elif isinstance(action, dict) and action.get("type") == "wait":
                message = "Thao tác wait chỉ nhận ms là số nguyên không âm. Chưa chạy hành động nào."
            return {"ok": False, "error": "invalid_arguments", "invalid_action": index, "message": message}
        if viewport and "x" in action and not (action["x"] < viewport[0] and action["y"] < viewport[1]):
            return {
                "ok": False,
                "error": "outside_viewport",
                "invalid_action": index,
                "size": viewport,
                "message": "Tọa độ ở ngoài màn hình. Cuộn tới điều khiển rồi chụp lại để lấy vị trí mới.",
            }
        if taskbar_top is not None and "y" in action and action["y"] >= taskbar_top:
            return {
                "ok": False,
                "error": "desktop_taskbar",
                "invalid_action": index,
                "taskbar_top": taskbar_top,
                "message": "Tọa độ nằm trên thanh tác vụ. Cuộn ở vùng nội dung rồi chụp để lấy vị trí điều khiển.",
            }
        if action["type"] == "return_to_start" and not start_url:
            return {
                "ok": False,
                "error": "start_page_unknown",
                "message": "Chưa xác nhận được địa chỉ ban đầu. Dùng tab đã thấy hoặc quay lại bằng back.",
            }
    if error := check_body_enums(actions, desktop.get("body_enums")):
        return error
    submitted = stop_before_submit_history(actions)
    history_deferred = len(submitted) < len(actions)
    actions = submitted
    steps = []
    action_ends = []
    for action in actions:
        steps.extend(physical_actions(action, start_url=start_url))
        action_ends.append(len(steps))
    checkpoints = sum(step["type"] == "capture" for step in steps)
    if steps and steps[-1]["type"] == "capture" and steps[-1].get("region") == region:
        checkpoints -= 1
    if checkpoints > MAX_CHECKPOINTS:
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Mỗi lô nhận tối đa ba thao tác capture trước ảnh cuối.",
        }
    if len(steps) > 16:
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Lô vượt 16 bước sau khi mở rộng fill hoặc find_text. Tách lô ở điểm cần đọc lại.",
        }

    # Keep the reader functions in the task container, where the screenshot and token already live.
    program = READER_PROGRAM.rsplit("if __name__ == '__main__':", 1)[0] + REMOTE_PROGRAM
    connection = {
        key: value
        for key, value in desktop.items()
        if key not in ("viewport", "body_enums", "start_url", "taskbar_top")
    }
    command = remote_python_command(program, {**connection, **arguments, "actions": steps})
    try:
        timeout = 55
        if desktop.get("prepare_ocr"):
            timeout = 185 if desktop.get("compose_fields") else 110
        result = await exec_in_container(environment, command, timeout)
        if result.return_code == 0:
            observation = json.loads(result.stdout)
            if isinstance(observation, dict):
                if "initial_browser_url" in observation and not visible_start_url(
                    observation["initial_browser_url"]
                ):
                    observation.pop("initial_browser_url")
                if "taskbar_top" in observation and not any(
                    47 <= label["center"][1] <= 78
                    and re.search(r"\b[\w.-]+\.local\b|not\s*secure", label["text"], re.IGNORECASE)
                    for label in observation.get("labels", ())
                ):
                    observation.pop("taskbar_top")
                applied = observation.get("actions_applied")
                if type(applied) is int and len(steps) != len(actions):
                    observation["steps_applied"] = applied
                    observation["actions_applied"] = sum(end <= applied for end in action_ends)
                if (
                    observation.get("error") == "menu_option_unresolved"
                    and type(applied) is int
                    and 0 <= applied < len(steps)
                    and not observation.get("region")
                ):
                    failed_action = actions[observation["actions_applied"]]
                    x, y = failed_action["x"], failed_action["y"]
                    fields = [field for field in observation.get("controls", ()) if field["kind"] == "field"]
                    aligned = [field for field in fields if field["bounds"][0] <= x < field["bounds"][2]]
                    if aligned and not any(field["bounds"][1] <= y < field["bounds"][3] for field in aligned):
                        nearest = sorted(aligned, key=lambda field: abs(field["center"][1] - y))[:3]
                        centers = ", ".join(
                            f"({field['center'][0]}, {field['center'][1]})" for field in nearest
                        )
                        observation["menu_position_hint"] = {"requested": [x, y], "visible_fields": nearest}
                        observation["action_error"] = (
                            f"Điểm ({x}, {y}) nằm ngoài các ô trong cùng cột trên ảnh mới. "
                            f"Tâm ô đang thấy: {centers}. Đối chiếu đúng ô chọn trên ảnh và dùng tâm mới. "
                            "Kiểm lại vị trí các ô điền và nút lưu trước khi chạy phần còn lại."
                        )
                if history_deferred:
                    observation["history_navigation_deferred"] = (
                        "Đã dừng trước thao tác lịch sử. Đọc ảnh xác nhận kết quả rồi dùng liên kết đang hiển thị."
                    )
                return observation
    except (TimeoutError, ValueError):
        pass
    return {
        "ok": False,
        "error": "desktop_failed",
        "message": "Chụp lại màn hình trước khi gửi lại thao tác.",
    }
