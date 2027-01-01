"""Read desktop protocol results and translate step progress into action progress."""

import json
import re

from .navigation import visible_start_url
from .remote_batch import RemoteActionBatch

_BROWSER_CHROME = re.compile(r"\b[\w.-]+\.local\b|not\s*secure", re.IGNORECASE)
_HISTORY_DEFERRED = "Đã dừng trước thao tác lịch sử. Đọc ảnh xác nhận kết quả rồi dùng liên kết đang hiển thị."


def decode_remote_observation(stdout: str | None, batch: RemoteActionBatch) -> dict | None:
    try:
        observation = json.loads(stdout)
    except (TypeError, ValueError):
        return None
    if not isinstance(observation, dict) or type(observation.get("ok")) is not bool:
        return None
    applied = observation.get("actions_applied")
    if "actions_applied" in observation and (type(applied) is not int or not 0 <= applied <= len(batch.steps)):
        return None

    _normalize_frame(observation)
    if "checkpoints" in observation:
        observation["checkpoints"] = [
            _normalize_frame(frame) for frame in _frame_entries(observation["checkpoints"])
        ]
    if applied is not None:
        completed = batch.completed_actions(applied)
        if len(batch.steps) != len(batch.actions):
            observation["steps_applied"] = applied
            observation["actions_applied"] = completed
        if (
            observation.get("error") == "menu_option_unresolved"
            and applied < len(batch.steps)
            and batch.steps[applied]["type"] == "select_label"
            and not observation.get("region")
        ):
            _add_menu_position_hint(observation, batch.actions[completed])
    if batch.history_deferred:
        observation["history_navigation_deferred"] = _HISTORY_DEFERRED
    return observation


def _normalize_frame(frame: dict) -> dict:
    for field in ("labels", "link_labels"):
        if field in frame:
            frame[field] = [
                label for label in _frame_entries(frame[field])
                if isinstance(label.get("text"), str) and _coordinates(label.get("center"), 2)
            ]
    for field in ("controls", "compose_controls"):
        if field in frame:
            frame[field] = [control for control in _frame_entries(frame[field]) if _observed_control(control)]
    if "initial_browser_url" in frame and not visible_start_url(frame["initial_browser_url"]):
        del frame["initial_browser_url"]
    if "size" in frame and (not _coordinates(frame["size"], 2) or min(frame["size"]) <= 0):
        del frame["size"]
    if "image_base64" in frame and (
        not isinstance(frame["image_base64"], str) or frame.get("media_type") not in ("image/png", "image/jpeg")
    ):
        del frame["image_base64"]
    if "taskbar_top" in frame and not _browser_taskbar(frame):
        del frame["taskbar_top"]
    return frame


def _browser_taskbar(frame: dict) -> bool:
    top = frame["taskbar_top"]
    if type(top) is not int or top <= 0:
        return False
    size = frame.get("size")
    return (size is None or top < size[1]) and any(
        47 <= label["center"][1] <= 78 and _BROWSER_CHROME.search(label["text"])
        for label in frame.get("labels", ())
    )


def _frame_entries(value: object) -> list[dict]:
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _coordinates(value: object, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(type(item) is int for item in value)


def _observed_control(control: dict) -> bool:
    bounds = control.get("bounds")
    if not isinstance(control.get("kind"), str) or not _coordinates(control.get("center"), 2):
        return False
    if not _coordinates(bounds, 4):
        return False
    left, top, right, bottom = bounds
    return left < right and top < bottom


def _add_menu_position_hint(observation: dict, failed_action: dict) -> None:
    x, y = failed_action["x"], failed_action["y"]
    aligned = [
        field for field in observation.get("controls", ())
        if field["kind"] == "field" and field["bounds"][0] <= x < field["bounds"][2]
    ]
    if not aligned or any(field["bounds"][1] <= y < field["bounds"][3] for field in aligned):
        return
    nearest = sorted(aligned, key=lambda field: abs(field["center"][1] - y))[:3]
    centers = ", ".join(f"({field['center'][0]}, {field['center'][1]})" for field in nearest)
    observation["menu_position_hint"] = {"requested": [x, y], "visible_fields": nearest}
    observation["action_error"] = (
        f"Điểm ({x}, {y}) nằm ngoài các ô trong cùng cột trên ảnh mới. "
        f"Tâm ô đang thấy: {centers}. Đối chiếu đúng ô chọn trên ảnh và dùng tâm mới. "
        "Kiểm lại vị trí các ô điền và nút lưu trước khi chạy phần còn lại."
    )
