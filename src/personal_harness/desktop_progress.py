"""Keep verified desktop observations available across screenshot and model changes."""

import json


_TEXT = {"type": "string", "minLength": 1, "maxLength": 360}
_ID = {"type": "string", "minLength": 1, "maxLength": 100}
_FIELDS = {
    "item": _ID,
    "observed": {**_TEXT, "maxLength": 900,
                 "description": "Dữ kiện đọc từ giao diện hoặc tài liệu, gồm mã và số liệu cần giữ."},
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
            "properties": {"items": {"type": "array", "minItems": 1, "maxItems": 5, "items": {
                "type": "object", "properties": _FIELDS, "required": ["item"], "additionalProperties": False,
            }}},
            "required": ["items"], "additionalProperties": False,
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
            item = {name: value for name, value in item.items()
                    if name == "item" or name not in _FIELDS or not isinstance(value, str) or value.strip()}
        if not isinstance(item, dict) or "item" not in item or not 2 <= len(item) <= len(_FIELDS):
            return {"ok": False, "error": "invalid_item", "index": index,
                    "message": "Mỗi mục cần mã item và ít nhất một trường observed, to_do hoặc read_back."}
        for name, value in item.items():
            if name not in _FIELDS or not isinstance(value, str) or not value.strip() or "\x00" in value:
                return {"ok": False, "error": "invalid_item", "index": index, "field": name,
                        "message": "Dùng các trường được khai báo, với giá trị là văn bản có nội dung."}
            maximum = _FIELDS[name]["maxLength"]
            if len(value) > maximum:
                return {"ok": False, "error": "item_too_long", "index": index, "field": name,
                        "max_length": maximum, "message": "Rút gọn câu chữ, giữ nguyên mã, số liệu và trạng thái đã đọc."}
        key = item["item"].strip()
        if key in prepared:
            return {"ok": False, "error": "duplicate_item"}
        saved = {**notes.get(key, {}), **{name: value.strip() for name, value in item.items() if name != "item"}}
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
    heading = "Bảng theo dõi do agent ghi từ các màn hình trước. Dùng mã và dữ kiện đã có, kiểm lại khi còn mơ hồ."
    if len(records) < len(notes):
        heading += " Hiển thị các mục cập nhật gần đây."
    return {"role": "user", "content": heading + "\n" + "\n".join(reversed(records))}


def remember_desktop_checkpoints(evidence, result):
    for frame in result.get("checkpoints", ()):
        label, path = frame.get("target_label"), frame.get("path")
        rows = [item for item in frame.get("labels", ()) if 85 <= item["center"][1] < frame.get("taskbar_top", 10_000)]
        if not label or not path or len(rows) < 3:
            continue
        ordered = sorted(rows, key=lambda item: (item["center"][1] // 5, item["center"][0]))
        text = " | ".join(item["text"] for item in ordered)
        if len(text) > 920:
            text = text[:285].rsplit(" | ", 1)[0] + " | … | " + text[-630:].split(" | ", 1)[-1]
        evidence.pop(label, None)
        evidence[label] = {"link_label": label, "path": path, "ocr": text}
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
