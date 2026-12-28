"""Keep verified desktop observations available across screenshot and model changes."""

import json
import re
import unicodedata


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


def decision_button(text):
    text = ''.join(char for char in unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
                   if not unicodedata.combining(char))
    text = ' '.join(re.findall(r'[a-z]+', text))
    if text in {'duyet', 'phe duyet', 'chap thuan', 'dong y', 'approve', 'accept'}:
        return 'approve'
    if text in {'tu choi', 'reject', 'decline'} or re.fullmatch(r'kh\w* chap thuan', text):
        return 'reject'
    return None


def decision_panel(frame, codes):
    labels = frame.get('labels', ())
    codes_on_screen = [
        label['center'] for label in labels
        if set(re.findall(r'[A-Z0-9_]+', label['text'].upper())) & codes
    ]
    pairs = [(label['center'], code) for label in labels if decision_button(label['text']) == 'approve'
             for code in codes_on_screen if abs(code[0] - label['center'][0]) < 100
             and 16 <= abs(code[1] - label['center'][1]) <= 125]
    if len(pairs) != 1:
        return None
    approve, reason = pairs[0]
    x0, x1 = sorted((approve[0], reason[0]))
    y0, y1 = sorted((approve[1], reason[1]))
    region = [max(0, x0 - 95), max(0, y0 - 24), x1 + 130, y1 + 62]
    buttons = {'approve': approve, 'reason_control': reason}
    rejects = [label['center'] for label in labels if decision_button(label['text']) == 'reject'
               and panel_contains(region, label['center'])]
    if len(rejects) == 1:
        buttons['reject'] = rejects[0]
    return {'bounds': region, 'observed_controls': buttons, 'reason_codes': sorted(codes)}


def panel_contains(bounds, point):
    return (isinstance(point, list) and len(point) == 2 and all(type(value) is int for value in point)
            and bounds[0] <= point[0] <= bounds[2] and bounds[1] <= point[1] <= bounds[3])


def uses_decision_panel(arguments, panel):
    text = arguments.get('click_label')
    if isinstance(text, str) and decision_button(text):
        return True
    points = [arguments.get('click'), arguments.get('commit_click')]
    for key in ('clicks', 'drag'):
        if isinstance(value := arguments.get(key), list):
            points.extend(value)
    keys = arguments.get('keys')
    option = arguments.get('option')
    return (any(panel_contains(panel['bounds'], point) for point in points)
            or isinstance(keys, list) and any(key in ('Return', 'space') for key in keys)
            or isinstance(option, str) and option in panel['reason_codes'])


def invalid_decision_control(arguments, panel):
    observed = panel['observed_controls']
    for key in ('approve', 'reason_control', 'reject'):
        if key not in arguments:
            continue
        point = arguments[key]
        if not panel_contains(panel['bounds'], point):
            return key
        if key in observed and abs(point[1] - observed[key][1]) > 14:
            return key
    return None


def rejected_document_marks(policy, codes):
    def tokens(text):
        plain = ''.join(char for char in unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
                        if not unicodedata.combining(char))
        return re.findall(r'[a-z0-9]+', plain)

    marks = []
    for phrase in re.findall(r'dấu\s*["“]([^"”]{5,100})["”][^.!?]{0,120}\btừ chối\b', policy, flags=re.I):
        words = tokens(phrase)
        if len(words) < 2:
            continue
        reasons = [code for code in codes if words[-len(tokens(code)):] == tokens(code)]
        mark = {'text': phrase, **({'reason': reasons[0]} if len(reasons) == 1 else {})}
        if mark not in marks:
            marks.append(mark)
    return marks[:4]


def required_document_field(policy, codes):
    condition = re.search(
        r'\b(?:số tiền|giá trị)\s+(trên|lớn hơn|từ)\s+([0-9][0-9.,]*)\s*(?:đồng|đ)?\s+'
        r'phải\s+(?:có|kèm)[^.!?]{0,100}?\bô\s*["“]([^"”]{5,100})["”]',
        policy, flags=re.I,
    )
    if not condition:
        return None
    comparison, amount, field = condition.groups()
    if not re.fullmatch(r'[0-9]+|[0-9]{1,3}(?:[.,][0-9]{3})+', amount):
        return None
    plain = ''.join(char for char in unicodedata.normalize('NFD', field.upper().replace('Đ', 'D'))
                    if not unicodedata.combining(char))
    field_key = '_'.join(re.findall(r'[A-Z0-9]+', plain))
    reasons = [code for code in codes if code.startswith('THIEU_')
               and (field_key == code[6:] or field_key.startswith(code[6:] + '_'))]
    if len(reasons) != 1:
        return None
    reason = reasons[0]
    priority_clause = re.search(r'thứ tự ưu tiên\s*([^.!?]{1,250})', policy, flags=re.I)
    priority = (list(dict.fromkeys(code for code in re.findall(r'[A-Z0-9_]+', priority_clause[1]) if code in codes))
                if priority_clause else [])
    return {'field': field, 'threshold': int(re.sub(r'[.,]', '', amount)), 'inclusive': comparison.casefold() == 'từ',
            'reason': reason, 'lower_priority': priority[priority.index(reason) + 1:] if reason in priority else []}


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


def visible_balance_rows(labels):
    """Associate adjacent entitlement columns with OCR numbers from the same visible row."""
    aliases = {
        'allocated': {'duoc huong', 'allocated', 'entitlement'},
        'used': {'da dung', 'used'},
        'remaining': {'con lai', 'remaining'},
    }

    def heading(text):
        text = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
        return re.sub(r'[^a-z ]+', '', text).strip()

    headers = {key: [item for item in labels if heading(item['text']) in variants]
               for key, variants in aliases.items()}
    numbers = [item for item in labels if re.fullmatch(r'[0-9]{1,4}', item['text'])]
    summaries = []
    for allocated in headers['allocated']:
        x, y = allocated['center']
        used = [item for item in headers['used'] if abs(item['center'][1] - y) <= 5 and item['center'][0] > x + 85]
        if len(used) != 1:
            continue
        used_x = used[0]['center'][0]
        remaining = [item for item in headers['remaining'] if abs(item['center'][1] - y) <= 5
                     and item['center'][0] > used_x + 85]
        if len(remaining) > 1:
            continue
        assigned = [item for item in numbers if abs(item['center'][0] - x) <= 65
                    and 12 <= item['center'][1] - y <= 48]
        for total in assigned:
            row_y = total['center'][1]
            spent = [item for item in numbers if abs(item['center'][0] - used_x) <= 65
                     and abs(item['center'][1] - row_y) <= 4]
            if len(spent) != 1:
                continue
            initial, used_value = int(total['text']), int(spent[0]['text'])
            balance = {'allocated': initial, 'used': used_value}
            if remaining:
                right = remaining[0]['center'][0]
                rest = [item for item in numbers if abs(item['center'][0] - right) <= 65
                        and abs(item['center'][1] - row_y) <= 4]
                if len(rest) == 1:
                    balance['remaining_visible'] = int(rest[0]['text'])
            balance['allocated_minus_used'] = initial - used_value
            summaries.append(balance)
    return summaries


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
        record = {"link_label": label, "path": path, "ocr": text}
        if balances := frame.get("balance_rows"):
            record["balance_rows"] = balances
        evidence[label] = record
        if len(evidence) > 16:
            evidence.pop(next(iter(evidence)))


def remember_confirmation_readback(evidence, before, after, actions):
    if not before or before.get('region') or after.get('region') or not after.get('ok') or len(actions) != 1:
        return False

    def fold(text):
        return ''.join(char for char in unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
                       if not unicodedata.combining(char))

    previous = [item['text'] for item in before.get('labels', ()) if 85 <= item['center'][1] < 680]
    if not any(fold(text) in {'xac nhan thao tac', 'confirm action'} for text in previous):
        return False
    action, = actions
    buttons = [button for button in before.get('controls', ()) if button['kind'] == 'button'
               and fold(button.get('text', '')) in {'xac nhan', 'confirm'}]
    if len(buttons) != 1:
        return False
    if action.get('type') == 'click':
        left, top, right, bottom = buttons[0]['bounds']
        if not (left <= action['x'] < right and top <= action['y'] < bottom):
            return False
    elif action.get('type') != 'click_control' or fold(action['text']) not in {'xac nhan', 'confirm'}:
        return False
    keys = {text for text in previous if re.fullmatch(r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}', text)}
    if len(keys) != 1:
        return False
    record, = keys
    labels = after.get('labels', ())
    record_text = re.compile(r'(?<![\w-])' + re.escape(record) + r'(?![\w-])')
    titles = [item for item in labels if 100 <= item['center'][1] <= 225
              and item['text'] != record and record_text.search(item['text'])]
    if not titles:
        return False
    status = next((item['text'] for item in labels if 20 <= item['center'][1] - titles[-1]['center'][1] <= 300
                   and re.match(r'(?:tinh trang|trang thai|status)\s*:', fold(item['text']))), None)
    if not status:
        return False
    evidence.pop(record, None)
    evidence[record] = {"link_label": record, "path": after['path'], "confirmation_path": before['path'],
                        "confirmation_ocr": " | ".join(previous)[:580], "read_back_ocr": status}
    if len(evidence) > 16:
        evidence.pop(next(iter(evidence)))
    return True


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


def remember_document_text(notes, frame):
    label = frame.get('document_label', '')
    text = frame.get('document_text', '').strip()
    if not text or not frame.get('path'):
        return
    match = re.search(r'([^/\\?#]+\.pdf)\b', label, re.I)
    if not match:
        return
    name = match[1].strip().casefold()
    excerpts = notes.setdefault(name, [])
    text = text[:2300]
    if any(text == entry['text'] for entry in excerpts):
        return
    record = {'title': name, 'path': frame['path'], 'text': text}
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
        encoded = json.dumps({**entry, 'text': entry['text'][:remaining - 150]}, ensure_ascii=False)
        retained.append(encoded)
        remaining -= len(encoded)
    merged = ' '.join(entry['text'] for entry in excerpts)
    normalized = re.sub(r'[ \t]*_[ \t]*', '_', merged)
    codes = set(re.findall(r'\b[A-Z]{2,}(?:_[A-Z]{2,})+\b', normalized))
    for match in re.finditer(r'(?i:\bmã(?: lý do)?[\s:]+)([A-Z]{2,}(?:[ \t]+[A-Z]{2,})+_[A-Z_]+)\b', normalized):
        fragment = match[1].split()[-1]
        codes.discard(fragment)
        codes.add('_'.join(match[1].split()))
    code_list = ', '.join(sorted(codes))
    codes_note = f" Mã in hoa đọc từ PDF: {code_list}. Kiểm từng ký tự và dấu gạch dưới trên ảnh." if codes else ''
    return {'role': 'user', 'content': 'Các đoạn OCR từ PDF đã mở trên desktop. Đối chiếu ảnh nếu ký tự chưa rõ.'
                                       + codes_note + '\n'
                                       + '\n'.join(retained)}
