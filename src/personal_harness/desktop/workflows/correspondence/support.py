"""Close the scoped, observed support ticket in the desktop application."""

import json

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.workflows.correspondence.evidence import (
    correspondence_list,
    support_ticket_detail,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    TICKET_HEADINGS,
    fold,
)


def closed_ticket_edit(arguments, frame, closed):
    if not closed or not (record := support_ticket_detail(frame, closed)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(options.get("actions")) if isinstance(options, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    close_labels = {"dong yeu cau", "bong yeu cau", "close request"}
    close_buttons = [
        item["bounds"]
        for item in frame.get("controls", ())
        if item["kind"] == "button" and fold(item.get("text", "")) in close_labels
    ]
    for action in actions:
        kind = action["type"]
        if kind == "click":
            x, y = action["x"], action["y"]
            blocks = any(
                left <= x < right and top <= y < bottom for left, top, right, bottom in close_buttons
            )
        elif kind == "key":
            blocks = any(key.lower() in {"enter", "return", "space"} for key in action["keys"])
        else:
            blocks = fold(action.get("text", "")) in close_labels
        if blocks:
            return {
                "ok": False,
                "error": "ticket_already_closed",
                "ticket": record,
                "message": "Đã đọc lại trạng thái Đã đóng của phiếu này. Chuyển sang mục còn thiếu.",
            }
    return None


def close_status_key(status_codes: dict) -> str | None:
    open_code = status_codes.get("open")
    closed_code = status_codes.get("closed")
    if not isinstance(open_code, str) or not open_code or not isinstance(closed_code, str) or not closed_code:
        return None
    if closed_code[0].isalpha() and closed_code[0] != open_code[0]:
        return closed_code[0]
    return None


def support_close_action(frame, accepted, closed, status_codes):
    if not frame or frame.get("region") or not (pending := accepted - closed):
        return None
    labels = frame.get("labels", ())
    if record := support_ticket_detail(frame, pending):
        buttons = [item for item in labels if fold(item["text"]) in {"dong yeu cau", "close request"}]
        if not buttons and any(fold(item["text"]) in {"trang thai mo", "status open"} for item in labels):
            buttons = [
                item
                for item in frame.get("controls", ())
                if item["kind"] == "button"
                and fold(item.get("text", "")) == "dong yeu cau"
                and any(
                    fold(label["text"]) == "bong yeu cau"
                    and abs(item["center"][0] - label["center"][0]) <= 12
                    and abs(item["center"][1] - label["center"][1]) <= 4
                    for label in labels
                )
            ]
        if len(buttons) == 1:
            x, y = buttons[0]["center"]
            return record, [{"type": "click", "x": x, "y": y}]
    if not (heading := correspondence_list(frame)) or fold(heading["text"]) not in TICKET_HEADINGS:
        return None
    seen = [
        item
        for item in [*frame.get("link_labels", ()), *frame.get("controls", ())]
        if item.get("text", "").strip(" .|") in pending
    ]
    if not seen:
        record = min(pending)
        header_y = heading["center"][1]
        return record, [
            {
                "type": "click_link",
                "text": record,
                "region": [0, header_y + 35, 125, frame["size"][1] - header_y - 65],
            }
        ]
    ticket = min(seen, key=lambda item: (item["center"][1], item["center"][0]))
    record = ticket["text"].strip(" .|")
    x, y = ticket["center"]
    if key := close_status_key(status_codes):
        open_code = status_codes["open"]
        selects = [
            item
            for item in frame.get("controls", ())
            if item["kind"] == "field"
            and abs(item["center"][1] - y) <= 6
            and item["center"][0] > frame["size"][0] * 3 // 4
            and fold(item.get("text", "")).split()[:1] == [fold(open_code)]
        ]
        if len(selects) == 1:
            sx, sy = selects[0]["center"]
            return record, [
                {"type": "click", "x": sx, "y": sy},
                {"type": "key", "keys": [key.lower()]},
                {"type": "key", "keys": ["enter"]},
                {"type": "click_control", "text": "Lưu"},
            ]
    return record, [{"type": "click", "x": x, "y": y}]
