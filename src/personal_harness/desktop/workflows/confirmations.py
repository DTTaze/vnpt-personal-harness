"""Check visible decision previews and saved confirmations."""

import json
import re
import unicodedata

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)


def _fold_confirmation(text):
    decomposed = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip()


def stop_before_visible_undo(frame, arguments):
    """Read back edited fields before clicking a point occupied by the Undo control."""
    if not frame or not frame.get("ok") or frame.get("region"):
        return None
    undo = [
        control
        for control in frame.get("controls", ())
        if control["kind"] == "button" and _fold_confirmation(control.get("text", "")) in {"hoan tac", "undo"}
    ]
    if len(undo) != 1:
        return None
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(parsed.get("actions")) if isinstance(parsed, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    left, top, right, bottom = undo[0]["bounds"]
    editing = False
    for index, action in enumerate(actions):
        kind = action["type"]
        if kind in {"fill", "fill_label"} or kind == "choose_option" and action.get("text"):
            editing = True
        elif kind == "click" and editing and left <= action["x"] < right and top <= action["y"] < bottom:
            return {**parsed, "actions": actions[:index]}
        elif kind not in {"wait", "capture"}:
            break
    return None


def _confirmation_preview(frame):
    if not frame or frame.get("region"):
        return None
    labels = [item["text"] for item in frame.get("labels", ()) if 85 <= item["center"][1] < 680]
    if not any(_fold_confirmation(text) in {"xac nhan thao tac", "confirm action"} for text in labels):
        return None
    buttons = [
        button
        for button in frame.get("controls", ())
        if button["kind"] == "button"
        and _fold_confirmation(button.get("text", "")) in {"xac nhan", "xac phan", "confirm"}
    ]
    records = {text for text in labels if re.fullmatch(r"[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}", text)}
    if len(buttons) == len(records) == 1:
        return next(iter(records)), labels, buttons[0]
    return None


def _confirmation_click(action, button):
    if action["type"] in {"click", "double_click"}:
        left, top, right, bottom = button["bounds"]
        return left <= action["x"] < right and top <= action["y"] < bottom
    if action["type"] in {"click_control", "click_label"}:
        return _fold_confirmation(action["text"]) == _fold_confirmation(button["text"])
    return False


def _decision_state(status):
    text = _fold_confirmation(status)
    if re.match(r"(?:(?:da |ba )?(?:tu choi|tir choi|khong duyet)|rejected)\b", text):
        return "rejected"
    if re.match(r"(?:da duyet|ba duyet|approved)\b", text):
        return "approved"
    return None


def _preview_decision(text):
    proposal = re.search(
        r"\b(?:ban s[ai]p|you are about to)\s+(khong duyet|tu choi|duyet|reject|approve)\b", text
    )
    if proposal:
        return "approved" if proposal[1] in {"duyet", "approve"} else "rejected"
    return None


def _preview_signature(labels):
    text = _fold_confirmation(" ".join(labels))
    if decision := _preview_decision(text):
        codes = tuple(sorted(set(re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", text))))
        if codes or decision == "approved":
            return decision, codes
    return tuple(sorted(_fold_confirmation(label) for label in labels))


def confirmation_preview_summary(frame, confirmed):
    preview = _confirmation_preview(frame)
    if not preview:
        return None
    record, labels, button = preview
    signature = _preview_signature(labels)
    receipt = confirmed.get(record)
    left, top, right, bottom = button["bounds"]
    decision = _preview_decision(_fold_confirmation(" ".join(labels)))
    result = {
        "record": record,
        "confirm_center": button.get("center") or [(left + right) // 2, (top + bottom) // 2],
        "decision": decision,
        "reason_labels": signature[1] if signature[0] == "rejected" else (),
        "already_saved": bool(receipt and receipt[0] == signature),
    }
    if decision == "rejected":
        fields = frame.get("labels", ())
        reason = [
            item["center"]
            for item in fields
            if _fold_confirmation(item["text"]).rstrip(":") in {"ma ly do", "reason code"}
        ]
        if len(reason) == 1:
            x, y = reason[0]
            values = [
                _fold_confirmation(item["text"])
                for item in fields
                if item["center"][0] > x and abs(item["center"][1] - y) <= 8
            ]
            result["reason_labels"] = tuple(values)
            if not values or all(
                value in {"", "-", "–", "—", "trong", "(trong)", "(empty)"} for value in values
            ):
                result["reason_value_unread"] = True
    return result


def scoped_review_rows(matches):
    """Keep the visible rows for a single department, including unclear status cells."""
    departments = {
        _fold_confirmation(match["phrase"])
        for match in matches
        if re.fullmatch(r"(?:phong|ban|bo phan|department) .+", _fold_confirmation(match["phrase"]))
    }
    if len(departments) != 1:
        return []
    department = departments.pop()
    rows = []
    for match in matches:
        cells = match.get("same_row", ())
        if department != _fold_confirmation(match["text"]).strip(" [|."):
            continue
        if not cells or not re.fullmatch(r"[A-Z]{1,10}-\d{2,16}|\d{3,16}", cells[0]["text"].strip(" [|.")):
            continue
        status = _fold_confirmation(cells[-1]["text"]).strip(" [|.").removesuffix(" v")
        if _decision_state(status):
            continue
        row = " | ".join(cell["text"] for cell in cells)
        if row not in rows:
            rows.append(row)
    return rows


def remember_confirmation_readback(evidence, before, after, actions, *, confirmed=None):
    if after.get("region") or not after.get("ok"):
        return False
    interactions = [action for action in actions if action["type"] not in {"wait", "capture"}]
    preview = _confirmation_preview(before)
    if not preview or len(interactions) != 1:
        return False
    record, previous, button = preview
    if not _confirmation_click(interactions[0], button):
        return False
    labels = after.get("labels", ())
    record_text = re.compile(r"(?<![\w-])" + re.escape(record) + r"(?![\w-])")
    titles = [
        item
        for item in labels
        if 100 <= item["center"][1] <= 225 and item["text"] != record and record_text.search(item["text"])
    ]
    if not titles:
        return False
    status = next(
        (
            item["text"]
            for item in labels
            if 20 <= item["center"][1] - titles[-1]["center"][1] <= 300
            and re.match(r"(?:tinh trang|trang thai|status)\s*:", _fold_confirmation(item["text"]))
        ),
        None,
    )
    if not status:
        return False
    evidence.pop(record, None)
    evidence[record] = {
        "link_label": record,
        "path": after["path"],
        "confirmation_path": before["path"],
        "confirmation_ocr": " | ".join(previous)[:580],
        "read_back_ocr": status,
    }
    if len(evidence) > 16:
        evidence.pop(next(iter(evidence)))
    if confirmed is not None and (saved_state := _decision_state(status.partition(":")[2])):
        signature = _preview_signature(previous)
        if signature[0] not in {"approved", "rejected"} or signature[0] == saved_state:
            confirmed[record] = (signature, status)
            evidence[record]["decision_verified"] = True
    return True


def repeated_desktop_confirmation(confirmed, frame, arguments):
    preview = _confirmation_preview(frame) if confirmed else None
    if not preview:
        return None
    record, labels, button = preview
    receipt = confirmed.get(record)
    if not receipt or receipt[0] != _preview_signature(labels):
        return None
    try:
        parsed = json.loads(arguments)
    except (ValueError, TypeError):
        return None
    actions = remote_action_list(parsed.get("actions")) if isinstance(parsed, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    first = next((action for action in actions if action["type"] not in {"wait", "capture"}), None)
    if first and _confirmation_click(first, button):
        return parsed, {
            "ok": False,
            "error": "decision_already_saved",
            "record": record,
            "read_back_ocr": receipt[1],
            "message": "Quyết định trên trang xác nhận này đã lưu. Quay về danh sách bằng liên kết trong ứng dụng "
            "và làm tiếp các mục còn chờ.",
        }
    return None
