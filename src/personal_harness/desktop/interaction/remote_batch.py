"""Validate actions and track how they expand into desktop protocol steps."""

from dataclasses import dataclass

from personal_harness.tools.file_schemas import REGION
from personal_harness.tools.parameters import (
    has_positive_area,
    invalid_arguments,
    valid_field,
)

from .actions import physical_actions, remote_action_list, valid_action
from .guards import check_body_enums, stop_before_submit_history
from .navigation import visible_start_url
from .tool_schemas import MAX_ACTIONS, MAX_CHECKPOINTS, WAIT_MS

_MAX_PHYSICAL_STEPS = 16
_DEFAULT_DELAY_MS = 450
_ACTION_RECOVERY = {
    "visit_links": "Mở 1–3 liên kết đọc bằng values và text của danh sách. Với scroll_detail=true, "
    "mỗi lần gọi chỉ mở một liên kết để chụp đầu và cuối trang. Chưa mở liên kết nào.",
    "click_link": "Dùng text của liên kết, kèm đủ x và y hoặc center nếu cần. Chưa bấm liên kết.",
    "scroll": "Truyền dy là số nấc khác 0, cùng đủ x và y hoặc bỏ cả hai khi đã thấy màn hình. Chưa cuộn trang.",
    "wait": "Thao tác wait chỉ nhận ms là số nguyên không âm. Chưa chạy hành động nào.",
}
_INVALID_ACTION = "Thao tác sai trường. click cần cả x và y. key cần keys. Chưa chạy hành động nào."


@dataclass(frozen=True, slots=True)
class RemoteActionBatch:
    actions: list[dict]
    steps: list[dict]
    action_ends: list[int]
    history_deferred: bool

    def completed_actions(self, applied_steps: int) -> int:
        return sum(end <= applied_steps for end in self.action_ends)


def prepare_remote_batch(desktop: dict, arguments: dict) -> RemoteActionBatch | dict:
    actions = remote_action_list(arguments.get("actions", []))
    region = arguments.get("region")
    if (
        arguments.keys() - {"actions", "region", "delay_ms"}
        or actions is None
        or len(actions) > MAX_ACTIONS
        or "region" in arguments and (not valid_field(region, REGION) or not has_positive_area(region))
        or not valid_field(arguments.get("delay_ms", _DEFAULT_DELAY_MS), WAIT_MS)
    ):
        return invalid_arguments("Dùng đúng trường cho từng loại thao tác.")

    actions = _position_scrolls(actions, desktop)
    start_url = visible_start_url(desktop.get("start_url"))
    if error := _action_rejection(actions, desktop, start_url):
        return error
    if error := check_body_enums(actions, desktop.get("body_enums")):
        return error

    submitted = stop_before_submit_history(actions)
    steps = []
    action_ends = []
    for action in submitted:
        steps.extend(physical_actions(action, start_url=start_url))
        action_ends.append(len(steps))
    if error := _step_rejection(steps, region):
        return error
    return RemoteActionBatch(
        actions=submitted, steps=steps, action_ends=action_ends, history_deferred=len(submitted) < len(actions)
    )


def _position_scrolls(actions: list, desktop: dict) -> list:
    if not (viewport := desktop.get("viewport")):
        return actions
    width, height = viewport
    taskbar_top = desktop.get("taskbar_top")
    content_bottom = min(height, taskbar_top) if taskbar_top is not None else height
    return [
        {**action, "x": width // 2, "y": content_bottom // 2}
        if isinstance(action, dict) and action.get("type") == "scroll" and action.keys() == {"type", "dy"}
        else action
        for action in actions
    ]


def _action_rejection(actions: list, desktop: dict, start_url: str | None) -> dict | None:
    viewport = desktop.get("viewport")
    taskbar_top = desktop.get("taskbar_top")
    for index, action in enumerate(actions, 1):
        if not valid_action(action):
            kind = action.get("type") if isinstance(action, dict) else None
            message = _ACTION_RECOVERY.get(kind, _INVALID_ACTION) if isinstance(kind, str) else _INVALID_ACTION
            return {**invalid_arguments(message), "invalid_action": index}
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
    return None


def _step_rejection(steps: list[dict], final_region: list[int] | None) -> dict | None:
    checkpoints = sum(step["type"] == "capture" for step in steps)
    if steps and steps[-1]["type"] == "capture" and steps[-1].get("region") == final_region:
        checkpoints -= 1
    if checkpoints > MAX_CHECKPOINTS:
        return invalid_arguments("Mỗi lô nhận tối đa ba thao tác capture trước ảnh cuối.")
    if len(steps) > _MAX_PHYSICAL_STEPS:
        return invalid_arguments("Lô vượt 16 bước sau khi mở rộng fill hoặc find_text. Tách lô ở điểm cần đọc lại.")
    return None
