"""Keep verified desktop observations available across screenshot and model changes."""

import json
import re
import unicodedata

from personal_harness.desktop.workflows.confirmations import _fold_confirmation

_TEXT = {"type": "string", "minLength": 1, "maxLength": 360}


_ID = {"type": "string", "minLength": 1, "maxLength": 100}


_FIELDS = {
    "item": _ID,
    "observed": {
        **_TEXT,
        "maxLength": 900,
        "description": "Dữ kiện đọc từ giao diện hoặc tài liệu, gồm mã và số liệu cần giữ.",
    },
    "to_do": {**_TEXT, "description": "Thao tác hoặc dữ kiện còn thiếu của đúng mục này."},
    "read_back": {**_TEXT, "description": "Trạng thái đã đọc lại sau khi lưu hoặc gửi, nếu đã quan sát."},
}


DESKTOP_PROGRESS_TOOL = {
    "type": "function",
    "function": {
        "name": "record_desktop_progress",
        "description": "Cập nhật bảng theo dõi qua các lượt. Giữ dữ kiện theo mã nguồn và việc còn thiếu. "
        "Gộp lời gọi này với thao tác desktop tiếp theo khi có thể.",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 5,
                    "items": {
                        "type": "object",
                        "properties": _FIELDS,
                        "required": ["item"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    },
}


def update_desktop_progress(notes, arguments):
    items = arguments.get("items")
    if arguments.keys() != {"items"} or not isinstance(items, list) or not 1 <= len(items) <= 5:
        return {"ok": False, "error": "invalid_items"}

    prepared = {}
    for index, item in enumerate(items, 1):
        if isinstance(item, dict):
            item = {
                name: value
                for name, value in item.items()
                if name == "item" or name not in _FIELDS or not isinstance(value, str) or value.strip()
            }
        if not isinstance(item, dict) or "item" not in item or not 2 <= len(item) <= len(_FIELDS):
            return {
                "ok": False,
                "error": "invalid_item",
                "index": index,
                "message": "Mỗi mục cần mã item và ít nhất một trường observed, to_do hoặc read_back.",
            }
        for name, value in item.items():
            if name not in _FIELDS or not isinstance(value, str) or not value.strip() or "\x00" in value:
                return {
                    "ok": False,
                    "error": "invalid_item",
                    "index": index,
                    "field": name,
                    "message": "Dùng các trường được khai báo, với giá trị là văn bản có nội dung.",
                }
            maximum = _FIELDS[name]["maxLength"]
            if len(value) > maximum:
                return {
                    "ok": False,
                    "error": "item_too_long",
                    "index": index,
                    "field": name,
                    "max_length": maximum,
                    "message": "Rút gọn câu chữ, giữ nguyên mã, số liệu và trạng thái đã đọc.",
                }
        key = item["item"].strip()
        if key in prepared:
            return {"ok": False, "error": "duplicate_item"}
        saved = {
            **notes.get(key, {}),
            **{name: value.strip() for name, value in item.items() if name != "item"},
        }
        if "read_back" in item and "to_do" not in item:
            saved.pop("to_do", None)
        prepared[key] = saved

    if len(notes.keys() | prepared.keys()) > 80:
        return {"ok": False, "error": "too_many_items"}
    for key, saved in prepared.items():
        notes.pop(key, None)
        notes[key] = saved
    return {"ok": True, "updated": list(prepared), "items_total": len(notes)}


def desktop_progress_message(notes, limit=3000):
    if not notes:
        return None
    records = []
    used = 0
    for key, note in reversed(notes.items()):
        value = json.dumps({"item": key, **note}, ensure_ascii=False)
        if used + len(value) + 1 > limit:
            break
        records.append(value)
        used += len(value) + 1
    heading = (
        "Bảng theo dõi do agent ghi từ các màn hình trước. Dùng mã và dữ kiện đã có, kiểm lại khi còn mơ hồ."
    )
    if len(records) < len(notes):
        heading += " Hiển thị các mục cập nhật gần đây."
    return {"role": "user", "content": heading + "\n" + "\n".join(reversed(records))}


def visible_balance_rows(labels):
    """Associate adjacent entitlement columns with OCR numbers from the same visible row."""
    aliases = {
        "allocated": {"duoc huong", "allocated", "entitlement"},
        "used": {"da dung", "used"},
        "remaining": {"con lai", "remaining"},
    }

    def heading(text):
        text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
        return re.sub(r"[^a-z ]+", "", text).strip()

    headers = {
        key: [item for item in labels if heading(item["text"]) in variants]
        for key, variants in aliases.items()
    }
    numbers = [item for item in labels if re.fullmatch(r"[0-9]{1,4}", item["text"])]
    summaries = []
    for allocated in headers["allocated"]:
        x, y = allocated["center"]
        used = [
            item for item in headers["used"] if abs(item["center"][1] - y) <= 5 and item["center"][0] > x + 85
        ]
        if len(used) != 1:
            continue
        used_x = used[0]["center"][0]
        remaining = [
            item
            for item in headers["remaining"]
            if abs(item["center"][1] - y) <= 5 and item["center"][0] > used_x + 85
        ]
        if len(remaining) > 1:
            continue
        assigned = [
            item for item in numbers if abs(item["center"][0] - x) <= 65 and 12 <= item["center"][1] - y <= 48
        ]
        for total in assigned:
            row_y = total["center"][1]
            spent = [
                item
                for item in numbers
                if abs(item["center"][0] - used_x) <= 65 and abs(item["center"][1] - row_y) <= 4
            ]
            if len(spent) != 1:
                continue
            initial, used_value = int(total["text"]), int(spent[0]["text"])
            balance = {"allocated": initial, "used": used_value}
            if remaining:
                right = remaining[0]["center"][0]
                rest = [
                    item
                    for item in numbers
                    if abs(item["center"][0] - right) <= 65 and abs(item["center"][1] - row_y) <= 4
                ]
                if len(rest) == 1:
                    balance["remaining_visible"] = int(rest[0]["text"])
            balance["allocated_minus_used"] = initial - used_value
            summaries.append(balance)
    return summaries


def remember_desktop_checkpoints(evidence, result):
    for frame in result.get("checkpoints", ()):
        label, path = frame.get("target_label"), frame.get("path")
        rows = [
            item
            for item in frame.get("labels", ())
            if 85 <= item["center"][1] < frame.get("taskbar_top", 10_000)
        ]
        if not label or not path or len(rows) < 3:
            continue
        ordered = sorted(rows, key=lambda item: (item["center"][1] // 5, item["center"][0]))
        text = " | ".join(item["text"] for item in ordered)
        if len(text) > 920:
            text = text[:285].rsplit(" | ", 1)[0] + " | … | " + text[-630:].split(" | ", 1)[-1]
        evidence.pop(label, None)
        record = {"link_label": label, "path": path, "ocr": text}
        if balances := frame.get("balance_rows"):
            record["balance_rows"] = balances
        evidence[label] = record
        if len(evidence) > 16:
            evidence.pop(next(iter(evidence)))


def desktop_checkpoint_message(evidence, limit=4100):
    if not evidence:
        return None
    records = []
    remaining = limit
    for record in reversed(evidence.values()):
        encoded = json.dumps(record, ensure_ascii=False)
        if len(encoded) + 1 > remaining:
            break
        records.append(encoded)
        remaining -= len(encoded) + 1
    if not records:
        return None
    return {
        "role": "user",
        "content": "Ảnh đã lấy sau khi mở các liên kết bên dưới. Đối chiếu mã trong OCR với nhãn liên kết. "
        "Nếu cần đọc dấu, số hoặc ký tự còn mơ hồ, dùng view_image với path ngay tại màn hình hiện tại.\n"
        + "\n".join(reversed(records)),
    }


def remember_document_text(notes, frame, *, policy_only=False):
    label = frame.get("document_label", "")
    text = frame.get("document_text", "").strip()
    if not text or not frame.get("path") or frame.get("document_text_unreadable"):
        return
    match = re.search(r"([^/\\?#]+\.pdf)\b", label, re.IGNORECASE)
    if not match:
        return
    name = match[1].strip().casefold()
    if policy_only:
        heading = _fold_confirmation(f"{name.replace('_', ' ').replace('-', ' ')} {text[:240]}")
        if not re.search(r"\b(?:quy che|quy dinh|chinh sach|policy|regulation)\b", heading):
            return
    excerpts = notes.setdefault(name, [])
    text = text[:2300]
    if any(text == entry["text"] for entry in excerpts):
        return
    record = {"title": name, "path": frame["path"], "text": text}
    if len(excerpts) == 3:
        excerpts.pop(1)
    excerpts.append(record)
    if len(notes) > 2:
        notes.pop(next(iter(notes)))


def document_text_message(notes):
    if not notes:
        return None
    excerpts = [entry for parts in notes.values() for entry in parts]
    retained = []
    remaining = 3900
    for entry in [excerpts[0], *reversed(excerpts[1:])]:
        if remaining < 250:
            break
        encoded = json.dumps({**entry, "text": entry["text"][: remaining - 150]}, ensure_ascii=False)
        retained.append(encoded)
        remaining -= len(encoded)
    merged = " ".join(entry["text"] for entry in excerpts)
    normalized = re.sub(r"[ \t]*_[ \t]*", "_", merged)
    codes = set(re.findall(r"\b[A-Z]{2,}(?:_[A-Z]{2,})+\b", normalized))
    for match in re.finditer(
        r"(?i:\bmã(?: lý do)?[\s:]+)([A-Z]{2,}(?:[ \t]+[A-Z]{2,})+_[A-Z_]+)\b", normalized
    ):
        fragment = match[1].split()[-1]
        codes.discard(fragment)
        codes.add("_".join(match[1].split()))
    code_list = ", ".join(sorted(codes))
    codes_note = (
        f" Mã in hoa đọc từ PDF: {code_list}. Kiểm từng ký tự và dấu gạch dưới trên ảnh." if codes else ""
    )
    return {
        "role": "user",
        "content": "Các đoạn OCR từ PDF đã mở trên desktop. Đối chiếu ảnh nếu ký tự chưa rõ."
        + codes_note
        + "\n"
        + "\n".join(retained),
    }
