"""Keep verified desktop observations available across screenshot and model changes."""

import json
import re
import unicodedata

from .remote_desktop import remote_action_list, valid_action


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
    if isinstance(fields := arguments.get('fields'), list):
        points.extend(field.get('point') for field in fields if isinstance(field, dict))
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


def unverified_x11_menu_click(arguments, pending):
    """Keep a failed reason selection from being followed by a bare save click."""
    if arguments.get('display') != pending['display'] or 'option' in arguments:
        return False
    label = arguments.get('click_label')
    if isinstance(label, str) and decision_button(label) == 'reject':
        return True
    points = [arguments.get('click')]
    if isinstance(clicks := arguments.get('clicks'), list):
        points.extend(clicks)
    # A missed menu can also leave the proposed button x-coordinate wrong.
    # Protect its row while the model finds the actual reason control and button.
    _, y = pending['commit_click']
    return any(panel_contains([0, y - 16, 20_000, y + 16], point) for point in points)


def x11_form_save_readback(frame, previous, action):
    if frame.get('action_error') or not any(
        re.match(r'^(?:da luu|saved)\b', _fold_confirmation(label['text'])) for label in frame.get('labels', ())
    ):
        return False
    if clicked := frame.get('clicked_label'):
        return bool(re.match(r'^(?:luu|save)\b', _fold_confirmation(clicked['text'])))
    for label in (previous or {}).get('labels', ()):
        if re.match(r'^(?:luu|save)\b', _fold_confirmation(label['text'])):
            x, y = label['center']
            if panel_contains([x - 32, y - 10, x + 32, y + 10], action.get('click')):
                return True
    return False


def x11_shell_form_edit(arguments):
    command = arguments.get('command', '')
    return isinstance(command, str) and bool(re.search(
        r'\bxdotool\s+(?:type\b|key\b[^\r\n;&|]*(?:\bBackSpace\b|\bDelete\b|\bctrl\+v\b))', command, re.I,
    ))


def observed_x11_option_commit(arguments, frame, codes):
    """Recognize a point on an open reason menu when a separate commit was requested."""
    if (not frame or frame.get('display') != arguments.get('display')
            or not {'click', 'commit_click'} <= arguments.keys()
            or arguments.keys() - {'display', 'click', 'commit_click', 'region', 'labels', 'coordinates'}):
        return None
    point, commit = arguments['click'], arguments['commit_click']
    width, height = frame.get('size', (0, 0))
    if not all(panel_contains([0, 0, width - 1, height - 1], item) for item in (point, commit)):
        return None
    options = [(code, label['center']) for label in frame.get('labels', ())
               if (code := label['text'].strip(' [|(.,')) in codes
               and abs(point[0] - label['center'][0]) <= 105 and abs(point[1] - label['center'][1]) <= 145]
    matches = [(code, (x, y)) for code, (x, y) in options if abs(point[0] - x) <= 12 and abs(point[1] - y) <= 6]
    if len(matches) != 1 or len({code for code, _ in options}) < 2:
        return None
    code, (x, y) = matches[0]
    left, top = max(0, x - 160), max(0, y - 8)
    right, bottom = min(width, x + 161), min(height, y + 9)
    if panel_contains([left, top, right - 1, bottom - 1], commit):
        return None
    return {**{key: value for key, value in arguments.items() if key != 'click'},
            'option': code, 'option_region': [left, top, right - left, bottom - top]}


def observed_x11_table_maximum(frame, instruction):
    text = _fold_confirmation(instruction)
    if 'cao nhat' not in text:
        return None
    labels = frame.get('labels', ())
    headers = [label for label in labels if len((title := _fold_confirmation(label['text']).strip(' :')).split()) >= 2
               and re.search(r'(?<!\w)' + re.escape(title) + r'\s+cao nhat\b', text)]
    if len(headers) != 1:
        return None
    header, = headers
    header_x, header_y = header['center']
    rows = []
    for label in labels:
        x, y = label['center']
        if abs(x - header_x) > 85 or not 14 <= y - header_y <= 320:
            continue
        match = re.fullmatch(r'\s*[\[(|]?(\d+|\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*)'
                             r'(?:\s*(?:đ|d|vnd|4))?\s*', label['text'], re.I)
        if not match:
            continue
        names = [item for item in labels if item['center'][0] < x - 85 and abs(item['center'][1] - y) <= 7]
        rows.append((y, int(re.sub(r'\D', '', match[1])), label['text'], names))
    rows.sort(key=lambda row: row[0])
    if not 2 <= len(rows) <= 12 or any(not 12 <= row[0] - prior[0] <= 65 for prior, row in zip(rows, rows[1:])):
        return None
    maximum = max(row[1] for row in rows)
    largest = [row for row in rows if row[1] == maximum]
    name_points = [item['center'][0] for row in rows for item in row[3]]
    if len(largest) != 1 or not name_points:
        return None
    y = largest[0][0]
    width, height = frame.get('size', (0, 0))
    left, top = max(0, min(name_points) - 115), max(0, y - 13)
    right, bottom = min(width, header_x + 165), min(height, y + 14)
    if right <= left or bottom <= top:
        return None
    return {'column': header['text'], 'rows': [
        {'label': ' '.join(item['text'] for item in sorted(names, key=lambda item: item['center'][0])),
         'amount_ocr': amount, 'y': row_y} for row_y, _, amount, names in rows
    ], 'candidate_region': [left, top, right - left, bottom - top], 'candidate_y': y}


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


def _fold_confirmation(text):
    decomposed = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
    return ''.join(char for char in decomposed if not unicodedata.combining(char)).strip()


def _observed_reject_action(frame, action):
    if action['type'] not in ('click', 'click_control', 'click_label'):
        return None
    if text := action.get('text'):
        return action if valid_action(action) and re.fullmatch(
            r'(?:khong duyet|tu choi|reject|decline)(?: (?:phieu|don|record))?', _fold_confirmation(text)) else None
    point = [action.get('x'), action.get('y')]
    buttons = [item for item in frame.get('controls', ()) if item['kind'] == 'button'
               and panel_contains(item['bounds'], point)]
    if len(buttons) != 1:
        return None
    text = buttons[0].get('text', '')
    if not re.fullmatch(r'(?:kh[a-z]ng duyet|tu choi|reject|decline)(?: (?:phieu|don|record))?',
                        _fold_confirmation(text)):
        return None
    control = {**action, 'type': 'click_control', 'text': text}
    return control if valid_action(control) else None


def fill_visible_reason_first(frame, arguments):
    """Skip a premature submit when a batch fills an already visible reason and submits again."""
    if not frame or not frame.get('ok') or frame.get('region'):
        return None
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(parsed.get('actions')) if isinstance(parsed, dict) else None
    if not actions or not all(isinstance(action, dict) and 'type' in action for action in actions):
        return None
    meaningful = [index for index, action in enumerate(actions) if action['type'] not in ('wait', 'capture')]
    if len(meaningful) != 3:
        return None
    first, middle, last = meaningful
    fill = actions[middle]
    if (actions[first] != actions[last] or not (submit := _observed_reject_action(frame, actions[last]))
            or not valid_action(fill) or fill['type'] not in {'fill', 'fill_label'}
            or len(fill['values']) != 1 or not fill['values'][0].strip()):
        return None
    labels = [item for item in frame.get('labels', ())
              if _fold_confirmation(item['text']).rstrip(':') in {'ma ly do', 'reason code'}]
    if len(labels) != 1:
        return None
    label, = labels
    x, y = label['center']
    fields = [field for field in frame.get('controls', ()) if field['kind'] == 'field'
              and (abs(field['center'][1] - y) <= 10 and 0 < field['center'][0] - x <= 520
                   or field['bounds'][0] <= x < field['bounds'][2] and 4 <= field['bounds'][1] - y <= 32)]
    if len(fields) != 1:
        return None
    if fill['type'] == 'fill':
        left, top, right, bottom = fields[0]['bounds']
        if not (left <= fill['x'] < right and top <= fill['y'] < bottom):
            return None
    elif _fold_confirmation(fill['text']).rstrip(':') != _fold_confirmation(label['text']).rstrip(':'):
        return None
    actions[last] = submit
    del actions[first]
    return {**parsed, 'actions': actions} if all(valid_action(action) for action in actions) else None


def stop_before_visible_undo(frame, arguments):
    """Read back edited fields before clicking a point occupied by the Undo control."""
    if not frame or not frame.get('ok') or frame.get('region'):
        return None
    undo = [control for control in frame.get('controls', ())
            if control['kind'] == 'button' and _fold_confirmation(control.get('text', '')) in {'hoan tac', 'undo'}]
    if len(undo) != 1:
        return None
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(parsed.get('actions')) if isinstance(parsed, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    left, top, right, bottom = undo[0]['bounds']
    editing = False
    for index, action in enumerate(actions):
        kind = action['type']
        if kind in {'fill', 'fill_label'} or kind == 'choose_option' and action.get('text'):
            editing = True
        elif kind == 'click' and editing and left <= action['x'] < right and top <= action['y'] < bottom:
            return {**parsed, 'actions': actions[:index]}
        elif kind not in {'wait', 'capture'}:
            break
    return None


def _confirmation_preview(frame):
    if not frame or frame.get('region'):
        return None
    labels = [item['text'] for item in frame.get('labels', ()) if 85 <= item['center'][1] < 680]
    if not any(_fold_confirmation(text) in {'xac nhan thao tac', 'confirm action'} for text in labels):
        return None
    buttons = [button for button in frame.get('controls', ()) if button['kind'] == 'button'
               and _fold_confirmation(button.get('text', '')) in {'xac nhan', 'xac phan', 'confirm'}]
    records = {text for text in labels if re.fullmatch(r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}', text)}
    if len(buttons) == len(records) == 1:
        return next(iter(records)), labels, buttons[0]
    return None


def _confirmation_click(action, button):
    if action['type'] in {'click', 'double_click'}:
        left, top, right, bottom = button['bounds']
        return left <= action['x'] < right and top <= action['y'] < bottom
    if action['type'] in {'click_control', 'click_label'}:
        return _fold_confirmation(action['text']) == _fold_confirmation(button['text'])
    return False


def _decision_state(status):
    text = _fold_confirmation(status)
    if re.match(r'(?:(?:da |ba )?(?:tu choi|tir choi|khong duyet)|rejected)\b', text):
        return 'rejected'
    if re.match(r'(?:da duyet|ba duyet|approved)\b', text):
        return 'approved'
    return None


def _preview_decision(text):
    proposal = re.search(r'\b(?:ban s[ai]p|you are about to)\s+(khong duyet|tu choi|duyet|reject|approve)\b', text)
    if proposal:
        return 'approved' if proposal[1] in {'duyet', 'approve'} else 'rejected'
    return None


def _preview_signature(labels):
    text = _fold_confirmation(' '.join(labels))
    if decision := _preview_decision(text):
        codes = tuple(sorted(set(re.findall(r'\b[a-z0-9]+(?:_[a-z0-9]+)+\b', text))))
        if codes or decision == 'approved':
            return decision, codes
    return tuple(sorted(_fold_confirmation(label) for label in labels))


def confirmation_preview_summary(frame, confirmed):
    preview = _confirmation_preview(frame)
    if not preview:
        return None
    record, labels, button = preview
    signature = _preview_signature(labels)
    receipt = confirmed.get(record)
    left, top, right, bottom = button['bounds']
    decision = _preview_decision(_fold_confirmation(' '.join(labels)))
    result = {
        'record': record,
        'confirm_center': button.get('center') or [(left + right) // 2, (top + bottom) // 2],
        'decision': decision,
        'reason_labels': signature[1] if signature[0] == 'rejected' else (),
        'already_saved': bool(receipt and receipt[0] == signature),
    }
    if decision == 'rejected':
        fields = frame.get('labels', ())
        reason = [item['center'] for item in fields
                  if _fold_confirmation(item['text']).rstrip(':') in {'ma ly do', 'reason code'}]
        if len(reason) == 1:
            x, y = reason[0]
            values = [_fold_confirmation(item['text']) for item in fields
                      if item['center'][0] > x and abs(item['center'][1] - y) <= 8]
            result['reason_labels'] = tuple(values)
            if not values or all(value in {'', '-', '–', '—', 'trong', '(trong)', '(empty)'} for value in values):
                result['reason_value_unread'] = True
    return result


def scoped_review_rows(matches):
    """Keep the visible rows for a single department, including unclear status cells."""
    departments = {_fold_confirmation(match['phrase']) for match in matches
                   if re.fullmatch(r'(?:phong|ban|bo phan|department) .+', _fold_confirmation(match['phrase']))}
    if len(departments) != 1:
        return []
    department = departments.pop()
    rows = []
    for match in matches:
        cells = match.get('same_row', ())
        if department != _fold_confirmation(match['text']).strip(' [|.'):
            continue
        if not cells or not re.fullmatch(r'[A-Z]{1,10}-\d{2,16}|\d{3,16}', cells[0]['text'].strip(' [|.')):
            continue
        status = _fold_confirmation(cells[-1]['text']).strip(' [|.').removesuffix(' v')
        if _decision_state(status):
            continue
        row = ' | '.join(cell['text'] for cell in cells)
        if row not in rows:
            rows.append(row)
    return rows


def remember_confirmation_readback(evidence, before, after, actions, *, confirmed=None):
    if after.get('region') or not after.get('ok'):
        return False
    interactions = [action for action in actions if action['type'] not in {'wait', 'capture'}]
    preview = _confirmation_preview(before)
    if not preview or len(interactions) != 1:
        return False
    record, previous, button = preview
    if not _confirmation_click(interactions[0], button):
        return False
    labels = after.get('labels', ())
    record_text = re.compile(r'(?<![\w-])' + re.escape(record) + r'(?![\w-])')
    titles = [item for item in labels if 100 <= item['center'][1] <= 225
              and item['text'] != record and record_text.search(item['text'])]
    if not titles:
        return False
    status = next((item['text'] for item in labels if 20 <= item['center'][1] - titles[-1]['center'][1] <= 300
                   and re.match(r'(?:tinh trang|trang thai|status)\s*:', _fold_confirmation(item['text']))), None)
    if not status:
        return False
    evidence.pop(record, None)
    evidence[record] = {"link_label": record, "path": after['path'], "confirmation_path": before['path'],
                        "confirmation_ocr": " | ".join(previous)[:580], "read_back_ocr": status}
    if len(evidence) > 16:
        evidence.pop(next(iter(evidence)))
    if confirmed is not None and (saved_state := _decision_state(status.partition(':')[2])):
        signature = _preview_signature(previous)
        if signature[0] not in {'approved', 'rejected'} or signature[0] == saved_state:
            confirmed[record] = (signature, status)
            evidence[record]["decision_verified"] = True
    return True


def approval_report_department(instruction):
    names = {_fold_confirmation(text) for text in re.findall(r'\*\*([^*\n]+)\*\*', instruction)
             if re.fullmatch(r'(?:phong|ban|bo phan|department) .+', _fold_confirmation(text))}
    return names.pop() if len(names) == 1 else None


def _voucher_title(labels):
    titles = [(found[1].upper(), item['center'][1]) for item in labels if 100 <= item['center'][1] <= 225
              and (found := re.fullmatch(r'phieu chi ([a-z][a-z0-9]{0,9}-[0-9]{2,16})',
                                         _fold_confirmation(item['text'])))]
    return titles[0] if len(titles) == 1 else None


def _voucher_amount(labels, top):
    captions = [(item, found[1]) for item in labels if top < item['center'][1] < 690
                and (found := re.match(r'^so tie(?:n)?\b\s*:?[ \t]*(.*)', _fold_confirmation(item['text'])))]
    totals, later = set(), set()
    for label, rest in captions:
        x, y = label['center']
        adjacent = [item['text'] for item in labels if 0 < item['center'][0] - x <= 420
                    and abs(item['center'][1] - y) <= 5]
        for text in (rest, *adjacent):
            if amount := re.match(r'^([0-9]{1,3}(?P<sep>[.,])[0-9]{3}(?:(?P=sep)[0-9]{3})*|[0-9]+)'
                                  r'(?![0-9.,][0-9]|\d)(?=\s|[.]?$)', text.strip()):
                (totals if y <= top + 165 else later).add(int(re.sub(r'[^0-9]', '', amount[1])))
    candidates = totals or later
    return candidates.pop() if len(candidates) == 1 else None


def remember_approval_detail(details, frame, department):
    if frame.get('region') or not frame.get('ok'):
        return None
    labels = frame.get('labels', ())
    if not (title := _voucher_title(labels)):
        return None
    record, y = title
    if not any(y < item['center'][1] <= y + 260 and re.match(r'(?:ph[oa]ng ban:\s*)?' + re.escape(department) + r'(?:\s*-|\s*$)',
                   _fold_confirmation(item['text']).rstrip('.')) for item in labels):
        return None
    if (amount := _voucher_amount(labels, y)) is not None:
        details[record] = amount
    return record


def _active_voucher_records(details, frame):
    address = ' '.join(item['text'] for item in (frame or {}).get('labels', ()) if 48 <= item['center'][1] <= 78)
    return {record for record in details if re.search(r'(?<![\w-])' + re.escape(record) + r'(?![\w-])', address, re.I)}


def attempted_approval_records(details, before, after, actions):
    """Return the voucher edited by a batch, or None when its scope cannot be verified."""
    read_only = {'capture', 'wait', 'scroll', 'switch_tab', 'find_text', 'return_to_start'}
    navigation_keys = {('end',), ('home',), ('pageup',), ('pagedown',), ('alt', 'left'),
                       ('ctrl', '-'), ('ctrl', '+'), ('ctrl', '0')}
    navigation_links = {'phieu chi', 'danh sach', 'quy che duyet', 'quy che duyet phieu chi'}
    edits = []
    navigated = False
    for action in actions:
        kind = action['type']
        if kind in read_only or kind == 'key' and tuple(key.lower() for key in action['keys']) in navigation_keys:
            navigated |= kind in {'switch_tab', 'return_to_start'} or kind == 'key' and action['keys'][0].lower() == 'alt'
            continue
        if kind == 'click_link':
            text = _fold_confirmation(action['text']).strip(' [|.')
            if text in navigation_links or re.fullmatch(r'[a-z][a-z0-9]{0,9}-\d{2,16}', text):
                navigated = True
                continue
        edits.append(kind)
    if not edits:
        return set()
    active = _active_voucher_records(details, before)
    if (not navigated and len(active) == 1 and active == _active_voucher_records(details, after)
            and all(kind in {'click', 'click_label', 'click_control', 'fill', 'fill_label', 'choose_option'} for kind in edits)
            and sum(kind.startswith('click') for kind in edits) <= 1):
        return active
    return None


def final_approval_confirmation(frame, actions, details, confirmed):
    if not frame.get('ok') or any(not isinstance(action, dict) or 'type' not in action for action in actions):
        return None
    preview = confirmation_preview_summary(frame, confirmed)
    if not preview or preview['already_saved'] or preview['decision'] != 'approved' or preview['record'] not in details:
        return None
    meaningful = [action for action in actions if action['type'] not in {'wait', 'capture'}]
    if len(meaningful) != 1 or meaningful[0]['type'] not in {'click', 'click_control', 'click_label'}:
        return None
    labels = [_fold_confirmation(click.get('text', '')) for click in frame.get('resolved_clicks', ())]
    if len(labels) != 1 or labels[0] not in {'duyet', 'duyet phieu', 'approve', 'approve voucher'}:
        return None
    x, y = preview['confirm_center']
    return {'type': 'click', 'x': x, 'y': y}


def _table_approval_readback(details, saved, before, after, actions):
    before_labels = before.get('labels', ())
    labels = after.get('labels', ())
    legend = ' '.join(_fold_confirmation(item['text']) for item in (*before_labels, *labels))
    if before.get('approval_table_legend') or re.search(r'\bd{1,2}\s*(?:da|ba) duyet\b', legend):
        after['approval_table_legend'] = True

    clicks = [_fold_confirmation(item.get('text', '')) for item in after.get('resolved_clicks', ())]
    saves = [index for index, text in enumerate(clicks) if re.fullmatch(r'luu(?:\s*\(\d+[)}])?', text)]
    title = _voucher_title(labels)
    if not saves:
        if title is None and (pending := before.get('approval_table_rejection')):
            record, reason = pending
            if _rejected_voucher_row(after, record) == reason:
                saved[record] = ('rejected', reason)
        return
    if len(saves) != 1:
        return
    active = _active_voucher_records(details, before)
    if len(active) != 1:
        return
    record, = active
    if title is None:
        if reason := _rejected_voucher_row(after, record):
            saved[record] = ('rejected', reason)
        return
    if title[0] != record or not any(
        title[1] < item['center'][1] <= title[1] + 110
        and re.search(r'\b(?:da|ba) luu 1 thay doi\b', _fold_confirmation(item['text'])) for item in labels
    ):
        return
    choices = {text for text in clicks[:saves[0]] if text in {'dd', 'tc'}}
    chosen = {_fold_confirmation(action.get('text', '')) for action in actions if action['type'] == 'choose_option'}
    if choices == {'dd'} and chosen == choices and after.get('approval_table_legend'):
        saved[record] = ('approved', details[record])
    elif choices == {'tc'} and chosen == choices:
        reasons = {value for action in actions if action['type'] in {'fill', 'fill_label'} for value in action['values']
                   if re.fullmatch(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+', value)}
        if len(reasons) == 1:
            after['approval_table_rejection'] = [record, reasons.pop()]


def _rejected_voucher_row(frame, record):
    reasons = set()
    for match in frame.get('task_label_matches', ()):
        cells = match.get('same_row') or ()
        if not cells or cells[0]['text'].strip(' [|.') != record:
            continue
        values = [cell['text'].strip(' [|.,') for cell in cells]
        if any(_fold_confirmation(value).removesuffix(' v') == 'tc' for value in values):
            reasons.update(value for value in values if re.fullmatch(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+', value))
    return reasons.pop() if len(reasons) == 1 else None


def approval_report_readback(details, saved, before, after, actions, confirmed):
    """Use persisted UI readback for voucher status, reason and approved total."""
    if after.get('region') or not after.get('ok'):
        return
    if record := after.get('confirmed_desktop_record'):
        if record not in details or record not in confirmed:
            return
        status = _decision_state(confirmed[record][1].partition(':')[2])
        reasons = {reason[1].upper() for item in after.get('labels', ()) if 100 <= item['center'][1] <= 425
                   if (reason := re.search(r'\bma ly do:\s*([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b',
                                           _fold_confirmation(item['text'])))}
        if status == 'approved':
            saved[record] = (status, details[record])
        elif status == 'rejected' and len(reasons) == 1:
            saved[record] = (status, reasons.pop())
        return
    if before and (title := _voucher_title(after.get('labels', ()))) and title[0] in details:
        record, y = title
        address = ' '.join(label['text'] for label in before.get('labels', ()) if 48 <= label['center'][1] <= 78)
        decisions = {'duyet phieu': 'approved', 'tu choi phieu': 'rejected', 'tw choi phieu': 'rejected',
                     'khong duyet': 'rejected'}
        previous_pending = any(_fold_confirmation(label['text']).startswith('trang thai hien tai: cho duyet')
                               for label in before.get('labels', ()))
        if previous_pending and re.search(r'(?<![\w-])' + re.escape(record) + r'(?![\w-])', address, re.I):
            state = [label['text'].partition(':')[2].strip() for label in after.get('labels', ())
                     if y < label['center'][1] <= y + 180
                     and _fold_confirmation(label['text']).startswith('trang thai hien tai:')]
            choices = {decisions[text] for item in after.get('resolved_clicks', ())
                       if (text := _fold_confirmation(item.get('text', ''))) in decisions}
            for action in actions:
                if action['type'] == 'click':
                    choices.update(decisions[text] for label in before.get('labels', ())
                                   if abs(label['center'][0] - action['x']) <= 22 and abs(label['center'][1] - action['y']) <= 8
                                   and (text := _fold_confirmation(label['text'])) in decisions)
            if len(state) == 1:
                status = _decision_state(state[0])
                if choices == {status} and status == 'approved':
                    saved[record] = (status, details[record])
                elif status == 'rejected' and (reason := re.search(
                        r'\bma ly do:\s*([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b', _fold_confirmation(state[0]))):
                    interactions = [action for action in actions if action['type'] not in {'capture', 'wait'}]
                    filled_then_clicked = (len(interactions) == 2 and interactions[0]['type'] in {'fill', 'fill_label'}
                                           and interactions[0]['values'] == [reason[1].upper()]
                                           and interactions[1]['type'] == 'click' and after.get('actions_applied') == len(actions))
                    if choices == {status} or not choices and filled_then_clicked:
                        saved[record] = (status, reason[1].upper())
    _table_approval_readback(details, saved, before or {}, after, actions)


def approval_checkpoint_report(saved):
    amounts = {record: value for record, (status, value) in saved.items() if status == 'approved'}
    return {'da_duyet': list(amounts), 'tu_choi': {record: value for record, (status, value) in saved.items()
                                                if status == 'rejected'}, 'tong_tien_duyet': sum(amounts.values())}


def approval_checkpoint_script(path, report, previous):
    return ('import json\nfrom pathlib import Path\n'
            f'path = Path({path!r})\n'
            'if path.is_file():\n'
            '    try:\n'
            '        current = json.loads(path.read_text(encoding="utf-8-sig"))\n'
            '    except (OSError, ValueError):\n'
            '        current = None\n'
            f'    if current is not None and current != {previous!r}:\n'
            '        print("HARNESS_APPROVAL_REPORT_EXISTS")\n'
            '        raise SystemExit(0)\n'
            f'result = {report!r}')


def approval_report_cleanup_script(path, report):
    return ('import json\nfrom pathlib import Path\n'
            f'current = json.loads(Path({path!r}).read_text(encoding="utf-8-sig"))\n'
            f'checkpoint = {report!r}\n'
            'if (not isinstance(current, dict) or current.keys() != checkpoint.keys()\n'
            '        or not isinstance(current["da_duyet"], list) or not isinstance(current["tu_choi"], dict)\n'
            '        or not all(isinstance(code, str) for code in current["da_duyet"])\n'
            '        or not all(isinstance(reason, str) for reason in current["tu_choi"].values())\n'
            '        or not set(checkpoint["da_duyet"]) <= set(current["da_duyet"])\n'
            '        or not checkpoint["tu_choi"].items() <= current["tu_choi"].items()\n'
            '        or set(current["da_duyet"]) & checkpoint["tu_choi"].keys()\n'
            '        or set(checkpoint["da_duyet"]) & current["tu_choi"].keys()\n'
            '        or (set(current["da_duyet"]) == set(checkpoint["da_duyet"])\n'
            '            and current["tu_choi"].keys() == checkpoint["tu_choi"].keys())):\n'
            '    raise SystemExit(0)\n'
            'result = checkpoint\n'
            'print("HARNESS_APPROVAL_SCOPE_RESTORED")')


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
    actions = remote_action_list(parsed.get('actions')) if isinstance(parsed, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    first = next((action for action in actions if action['type'] not in {'wait', 'capture'}), None)
    if first and _confirmation_click(first, button):
        return parsed, {
            'ok': False, 'error': 'decision_already_saved', 'record': record, 'read_back_ocr': receipt[1],
            'message': 'Quyết định trên trang xác nhận này đã lưu. Quay về danh sách bằng liên kết trong ứng dụng '
                       'và làm tiếp các mục còn chờ.',
        }
    return None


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
    label = frame.get('document_label', '')
    text = frame.get('document_text', '').strip()
    if not text or not frame.get('path') or frame.get('document_text_unreadable'):
        return
    match = re.search(r'([^/\\?#]+\.pdf)\b', label, re.I)
    if not match:
        return
    name = match[1].strip().casefold()
    if policy_only:
        heading = _fold_confirmation(f'{name.replace("_", " ").replace("-", " ")} {text[:240]}')
        if not re.search(r'\b(?:quy che|quy dinh|chinh sach|policy|regulation)\b', heading):
            return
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
