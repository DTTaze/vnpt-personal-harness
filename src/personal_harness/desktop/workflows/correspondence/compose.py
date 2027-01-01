"""Read and verify compose forms before submitting a reply."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    ADDRESS,
    PROFILE_LABELS,
    RECORD,
    fold,
)

if TYPE_CHECKING:
    from ...runtime_state import CorrespondenceEvidence


def compose_heading(frame):
    if not frame or frame.get("region") or not frame.get("size"):
        return None
    labels = frame.get("labels", ())
    sections = [
        item
        for item in labels
        if 110 < item["center"][1] < frame["size"][1] - 24
        and fold(item["text"]) in {"soan thu", "gui thu", "compose", "send mail"}
    ]
    if len(sections) == 1:
        return sections[0]
    if not sections and (anchor := frame.get("compose_form_anchor")):
        return {"center": anchor}
    return None


def compose_layout(frame, heading):
    _, y = heading["center"]
    controls = frame.get("compose_controls", frame.get("controls", ()))
    fields = [
        item
        for item in controls
        if item["kind"] == "field" and (bounds := item.get("bounds"))
        and len(bounds) == 4 and bounds[1] > y and bounds[2] - bounds[0] >= 100
    ]
    recipients = [
        item
        for item in frame.get("labels", ())
        if item["center"][1] > y and fold(item["text"]) in {"den", "nguoi nhan", "to", "recipient"}
    ]
    starts = [
        item
        for item in fields
        if any(
            0 < item["bounds"][0] - label["center"][0] <= 190
            and abs(item["center"][1] - label["center"][1]) <= 8
            for label in recipients
        )
    ]
    if len(starts) != 1 or len(fields) != 4:
        return None
    (recipient,) = starts
    x, y = recipient["center"]
    if all(abs(item["bounds"][3] - recipient["bounds"][3]) <= 12 for item in fields):
        fields.sort(key=lambda item: item["center"][0])
    elif all(abs(item["bounds"][0] - recipient["bounds"][0]) <= 12 for item in fields):
        fields.sort(key=lambda item: item["center"][1])
    else:
        return None
    return [item["center"] for item in fields] if fields[0]["center"] == [x, y] else None


def compose_body_point(frame, heading):
    top = heading["center"][1]
    bottom = frame.get("taskbar_top", frame["size"][1])
    labels = [
        item["center"]
        for item in frame.get("labels", ())
        if top < item["center"][1] < bottom and fold(item["text"]) in {"noi dung", "body", "message body"}
    ]
    if len(labels) == 1:
        ((x, y),) = labels
        fields = [
            item["center"]
            for item in frame.get("compose_controls", frame.get("controls", ()))
            if item["kind"] == "field"
            and 5 <= item["bounds"][0] - x <= 160
            and item["bounds"][2] - item["bounds"][0] >= 100
            and top < item["bounds"][1] <= y < item["bounds"][3] <= bottom
        ]
        if len(fields) == 1:
            return fields[0]
    if layout := compose_layout(frame, heading):
        return layout[3]
    return None


def compose_guide(frame):
    if not (heading := compose_heading(frame)):
        return None
    message = (
        "Nếu khối soạn thư bị cắt, cuộn xuống vừa đủ để thấy người nhận, tiêu đề, mã thư gốc và nội dung."
    )
    if layout := compose_layout(frame, heading):
        (x, entry_y), _, (parent_x, parent_y), (body_x, body_y) = layout
        message = (
            f"Ô người nhận ở x={x}, y={entry_y}. Khi thứ tự trên ảnh khớp, dùng một fill với bốn values theo thứ tự "
            "người nhận, tiêu đề, mã thư trả lời, nội dung UTF-8. Chụp và đối chiếu rồi mới bấm Gửi hoặc Lưu. "
            f"Ô mã thư ở x={parent_x}, y={parent_y} và ô nội dung ở x={body_x}, y={body_y}."
        )
    elif body := compose_body_point(frame, heading):
        message = (
            f"Ô Nội dung đã thấy ở x={body[0]}, y={body[1]}. Có thể dùng fill để thay riêng nội dung, "
            "rồi đọc lại đủ bốn trường trước khi gửi."
        )
    if button := compose_submit(frame):
        x, submit_y = button["center"]
        message += f" Nút gửi bản nháp ở x={x}, y={submit_y}, nhãn {button['text']}."
    return message


def compose_submit(frame):
    buttons = [
        item
        for item in frame.get("compose_controls", ())
        if item["kind"] == "button"
        and re.fullmatch(
            r"(?:gui|gui thu|luu|send|send mail|save)(?: \d{1,4})?",
            fold(item.get("text", "")),
        )
    ]
    return buttons[0] if len(buttons) == 1 else None


def compose_parent_visible(frame, record):
    if not (heading := compose_heading(frame)):
        return False
    labels = [item for item in frame.get("labels", ()) if item["center"][1] > heading["center"][1]]
    target = fold(record)
    original_label = r"\b(?:tra loi thu|ma thu tra loi|reply to message|original message)\b"
    if any(
        re.search(rf"{original_label}.{{0,24}}\b{re.escape(target)}\b", fold(item["text"])) for item in labels
    ):
        return True
    if not (layout := compose_layout(frame, heading)):
        return False
    x, y = layout[2]
    return any(
        abs(item["center"][0] - x) <= 32 and abs(item["center"][1] - y) <= 10 and fold(item["text"]) == target
        for item in labels
    )


def _compose_recipient_matches(frame: dict, heading: dict, recipient: str) -> bool:
    if not (layout := compose_layout(frame, heading)):
        return False
    controls = frame.get("compose_controls", frame.get("controls", ()))
    field = next((item for item in controls if item["kind"] == "field" and item["center"] == layout[0]
                  and item.get("bounds")), None)
    if field is None:
        return False
    left, top, right, bottom = field["bounds"]
    labels = [item["text"] for item in frame.get("labels", ())
              if left <= item["center"][0] < right and top <= item["center"][1] < bottom]
    addresses = {email.casefold() for text in [*labels, field.get("text") or ""] for email in ADDRESS.findall(text)}
    return addresses == {recipient.casefold()}


def correspondence_next_action(frame, plan, sent, drafted, send_attempts):
    heading = compose_heading(frame)
    if not heading:
        return None
    if drafted:
        if drafted not in plan or drafted in sent or drafted in send_attempts or not (button := compose_submit(frame)):
            return None
        recipient, _, record, _ = plan[drafted]
        if not compose_parent_visible(frame, record) or not _compose_recipient_matches(frame, heading, recipient):
            return None
        x, y = button["center"]
        return drafted, {"type": "click", "x": x, "y": y}
    pending = [record for record in plan if record not in sent and record not in send_attempts]
    if pending and (layout := compose_layout(frame, heading)):
        record = pending[0]
        x, y = layout[0]
        return record, {"type": "fill", "x": x, "y": y, "values": plan[record]}
    if pending and heading["center"][1] >= frame["size"][1] // 2:
        return None, {"type": "key", "keys": ["end"]}
    return None


def preview_correspondence_draft(arguments, frame):
    if not (heading := compose_heading(frame)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict) or options.keys() - {"actions", "delay_ms"}:
        return None
    actions = remote_action_list(options.get("actions"))
    if not actions or not all(valid_action(action) for action in actions):
        return None
    layout = compose_layout(frame, heading)
    for index, action in enumerate(actions):
        if (
            action["type"] in ("fill", "fill_label")
            and len(action["values"]) == 4
            and "\n" in action["values"][-1]
        ):
            values = action["values"]
            if ADDRESS.fullmatch(values[0]) and re.fullmatch(RECORD, values[2]) and layout:
                x, y = layout[0]
                action = {"type": "fill", "x": x, "y": y, "values": values}
            if any(item["type"] not in ("capture", "wait") for item in actions[index + 1 :]):
                return {**options, "actions": [*actions[:index], action]}
            if action != actions[index]:
                return {**options, "actions": [*actions[:index], action, *actions[index + 1 :]]}
            return None
        if action["type"] == "fill" and len(action["values"]) == 1:
            (value,) = action["values"]
            field = (
                compose_body_point(frame, heading)
                if "\n" in value
                else (layout[2] if layout and re.fullmatch(RECORD, value) else None)
            )
            if field and (
                [action["x"], action["y"]] != field
                or any(item["type"] not in ("capture", "wait") for item in actions[index + 1 :])
            ):
                x, y = field
                return {**options, "actions": [*actions[:index], {**action, "x": x, "y": y}]}
        if action["type"] not in ("capture", "wait"):
            return None
    return None


def check_compose_draft(arguments: str, frame: dict, correspondence: CorrespondenceEvidence) -> dict | None:
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict):
        return None
    actions = remote_action_list(options.get("actions")) or ()
    heading = compose_heading(frame)
    for action in actions:
        if not valid_action(action) or action["type"] not in ("fill", "fill_label"):
            continue
        values = action["values"]
        if (
            len(values) == 1
            and all(label + ":" in values[0] for label in PROFILE_LABELS)
            and (not heading or not compose_body_point(frame, heading))
        ):
            return {
                "ok": False,
                "error": "compose_body_field_unverified",
                "message": "Chưa xác nhận vị trí ô Nội dung trên ảnh hiện tại. "
                "Xem lại nháp đã nhập, hoặc nhập lại đủ bốn trường từ ô Người nhận rồi chụp ảnh.",
            }
        if not heading:
            continue
        if len(values) == 1 and values[0] in correspondence.superseded_mail:
            return superseded_reply_error(values[0])
        if len(values) != 4:
            continue
        recipient, subject, parent, body = values
        fields = [(label.strip(), value.strip()) for label, _, value in
                  (line.partition(":") for line in body.splitlines() if ":" in line)]
        labels = [label for label, _ in fields]
        if not (
            ADDRESS.fullmatch(recipient)
            and subject.strip()
            and re.fullmatch(RECORD, parent)
            and all(labels.count(label) == 1 for label in PROFILE_LABELS)
        ):
            return {
                "ok": False,
                "error": "invalid_reply_draft",
                "message": "Cần đủ người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung theo đề. Chưa nhập hoặc gửi.",
            }
        customer = dict(fields)[PROFILE_LABELS[1]]
        latest = correspondence.inbox.get(customer)
        if parent in correspondence.superseded_mail or (latest and latest["record"] != parent):
            return superseded_reply_error(parent)
        if parent in correspondence.sent:
            return {
                "ok": False,
                "error": "reply_already_observed",
                "parent": parent,
                "message": "Mã thư gốc này đã có trong hộp thư đã gửi. Tiếp tục thư hoặc phiếu còn thiếu.",
            }
        matches = [entry for entry in correspondence.inbox.values() if entry["record"] == parent]
        mail_frame = correspondence.frames.get(parent, {})
        if correspondence.inbox and not matches and not mail_frame.get("certificate_seen"):
            return {
                "ok": False,
                "error": "unobserved_reply_parent",
                "parent": parent,
                "message": "Mã trả lời phải là thư mới nhất đã đọc của đúng khách trong phạm vi.",
            }
        if matches:
            (entry,) = matches
            sender = entry.get("sender") or mail_frame.get("sender")
            if sender and sender.casefold() != recipient.casefold():
                return {
                    "ok": False,
                    "error": "reply_recipient_mismatch",
                    "parent": parent,
                    "observed_sender": sender,
                }
    return None


def superseded_reply_error(record: str | None = None) -> dict:
    return {
        "ok": False,
        "error": "superseded_reply_parent",
        "parent": record,
        "message": "Đã thấy thư mới hơn. Đọc lại thư gốc và kiểm mã trong ô trả lời trước khi gửi.",
    }


def compose_submit_action(arguments, frame):
    submission = _compose_submission(arguments, frame)
    if submission is None:
        return None
    options, actions, button = submission
    if len(actions) == 1 and (click := _compose_button_click(actions[0], button)):
        return {**options, "actions": [click]}
    return None


def includes_compose_submit(arguments: str, frame: dict) -> bool:
    submission = _compose_submission(arguments, frame)
    if submission is None:
        return False
    _, actions, button = submission
    return any(_compose_button_click(action, button) for action in actions)


def _compose_submission(arguments, frame):
    if not frame or frame.get("region") or not (submit := compose_submit(frame)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict) or options.keys() - {"actions", "delay_ms"}:
        return None
    actions = remote_action_list(options.get("actions"))
    if not actions or not all(valid_action(action) for action in actions):
        return None
    return options, actions, submit


def _compose_button_click(action, submit):
    if action["type"] == "click":
        x, y = action["x"], action["y"]
        if bounds := submit.get("bounds"):
            left, top, right, bottom = bounds
            if left <= x < right and top <= y < bottom:
                return action
        elif [x, y] == submit["center"]:
            return action
        return None
    wanted = fold(action.get("text", ""))
    label = fold(submit["text"])
    if action["type"] in ("click_control", "click_label") and wanted in {
        label,
        re.sub(r" \d{1,4}$", "", label),
    }:
        x, y = submit["center"]
        if "x" in action and (abs(x - action["x"]) > 45 or abs(y - action["y"]) > 12):
            return None
        if region := action.get("region"):
            left, top, width, height = region
            if not (left <= x < left + width and top <= y < top + height):
                return None
        return {"type": "click", "x": x, "y": y}
    return None
