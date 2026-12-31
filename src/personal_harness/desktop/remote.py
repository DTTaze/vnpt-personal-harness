"""Bind a remote desktop tool to the endpoints declared in the instruction."""

import base64
import json
import re
import shlex
import unicodedata
import zlib
from urllib.parse import parse_qsl, urlsplit

from ..tools.container_reader import READER_PROGRAM, exec_in_container
from ..tools.files import REGION, valid_field
from .screen_program import (
    actions,
    browser_labels,
    capture,
    controls,
)

ORIGIN = r"https?://[\w.-]+\.local(?::[0-9]{1,5})?"
SCREEN_ENDPOINT = re.compile(rf"({ORIGIN})/v1/(screenshot|action)(?=[\s`'\")<>.,]|$)")
DESKTOP_ORIGIN = re.compile(rf"(?:desktop ảo|virtual desktop)\s*\(\s*`?({ORIGIN})`?(?=\s*[,;)])", re.I)
TOKEN_PATH = re.compile(r"`(/app/(?:[\w.-]+/)*[\w.-]*token)`", re.I)
QUOTED_TEXT = re.compile(r'["“]([^"”\r\n]{5,72})["”]')
BOLD_TEXT = re.compile(r'\*\*([^*\r\n]{5,72})\*\*')
BODY_FORMAT = re.compile(r'^\s*[-*]\s+`([^:`\r\n]{2,75}):\s*([^`\r\n]+)`\s*$', re.M)
ENUM_CODE = re.compile(r'[A-Z][A-Z0-9_]{2,39}')
SUBMIT_CONTROL = re.compile(
    r'(?:lưu|xác nhận|gửi|duyệt|không duyệt|từ chối|save|confirm|submit|approve|reject|accept|decline)'
    r'(?:\s*\(\d{1,4}\))?', re.I,
)
MAX_ACTIONS = 12
MAX_CHECKPOINTS = 3
MAX_SCROLL_STEPS = 10
POSITIONED_LABEL_ACTIONS = {'click_label', 'click_link', 'click_control', 'open_detail'}
PIXEL = {"type": "integer", "minimum": 0, "maximum": 20_000}
KEYS = {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 24},
        "minItems": 1, "maxItems": 4}
WAIT_MS = {"type": "integer", "minimum": 0, "maximum": 2_000}
TAB_INDEX = {"type": "integer", "minimum": 1, "maximum": 8}
ACTION_FIELDS = {
    "click": ("x", "y"), "double_click": ("x", "y"), "key": ("keys",),
    "type": ("text",), "scroll": ("x", "y", "dy"), "wait": (), "back": (), "click_label": ("text",),
    "capture": (), "switch_tab": ("index",), "find_text": ("text",), "fill": ("x", "y", "values"),
    "click_link": ("text",), "click_control": ("text",), "fill_label": ("text", "values"), "restore_browser": (),
    "return_to_start": (), "choose_option": ("x", "y"),
    "open_detail": ("text",),
    "visit_links": ("values", "text"),
}
ACTION_PROPERTIES = {
    "type": {"type": "string", "enum": list(ACTION_FIELDS)},
    "x": PIXEL, "y": PIXEL, "keys": KEYS,
    "center": {"type": "array", "items": PIXEL, "minItems": 2, "maxItems": 2},
    "dy": {"type": "integer", "minimum": -MAX_SCROLL_STEPS, "maximum": MAX_SCROLL_STEPS},
    "text": {"type": "string", "minLength": 1, "maxLength": 600},
    "ms": WAIT_MS,
    "region": REGION,
    "return_region": REGION,
    "index": TAB_INDEX,
    "scroll_detail": {"type": "boolean"},
    "verify_records": {"type": "boolean"},
    "capture": {"type": "boolean"},
    "values": {"type": "array", "minItems": 1, "maxItems": 4,
               "items": {"type": "string", "maxLength": 600}},
}
REMOTE_SCREEN_TOOL = {
    "type": "function",
    "function": {
        "name": "view_remote_screen",
        "description": f"Thực hiện tối đa {MAX_ACTIONS} thao tác desktop theo thứ tự và chụp lại. Kết quả có "
                       "đường dẫn ảnh gốc trong /tmp để xem lại bằng view_image hoặc ocr_image.",
        "parameters": {
            "type": "object",
            "properties": {
                "actions": {"type": "array", "minItems": 1, "maxItems": MAX_ACTIONS, "items": {
                    "type": "object", "properties": ACTION_PROPERTIES, "required": ["type"],
                    "additionalProperties": False,
                    "description": "click/double_click cần cả x và y hoặc center theo pixel gốc. key cần keys, ví dụ "
                                   "[\"alt\",\"left\"], [\"ctrl\",\"-\"], [\"enter\"]. type cần text UTF-8. "
                                   "scroll dùng dy là số nấc, từ -10 đến 10 và khác 0. dy dương cuộn xuống, "
                                   "dy âm cuộn lên. Dùng x, y hoặc center đã thấy, hoặc bỏ tọa độ để cuộn giữa màn hình. "
                                   "wait nhận ms từ 0 đến 2000, mặc định 450. back quay lại cùng tab. "
                                   "restore_browser đưa trình duyệt về trước khi cửa sổ bị thu nhỏ. "
                                   "return_to_start mở lại địa chỉ làm việc đã đọc từ thanh trình duyệt, nhận ms tùy chọn. "
                                   "switch_tab nhận index của tab đã thấy, tính từ 1. click_label nhận text đang thấy "
                                   "và region tùy chọn để chọn đúng vùng. click_link chỉ chọn liên kết gạch chân. "
                                   "click_control bấm một nút có nhãn text đã thấy. click_label, click_link và click_control "
                                   "nhận x và y hoặc center để phân biệt các vị trí có cùng nhãn. fill_label điền ô bên phải nhãn "
                                   "text trên cùng hàng, rồi theo Tab cho các values còn lại. Cả hai nhận region tùy chọn. "
                                   "find_text tìm chữ trên trang bằng Chromium. "
                                   "fill dùng x, y của ô đầu đã thấy và values theo thứ tự Tab, thay nội dung mà chưa gửi. "
                                   "Giá trị rỗng sẽ xóa nội dung của ô tương ứng. "
                                   "choose_option mở ô chọn đang đóng tại x, y. Có text thì tìm nhãn trên menu, "
                                   "bỏ text thì chụp cận menu để đọc. Có thể thêm region của menu. "
                                   "Sau khi sửa các ô, kiểm lại ảnh và dùng click_control với nhãn nút Lưu vừa hiện. "
                                   "open_detail bấm liên kết có mã text ở tâm x,y đã thấy hoặc tìm liên kết theo mã, "
                                   "xác nhận mã ở tiêu đề chi tiết, "
                                   "chụp đầu trang, cuộn End và để nguyên trang ở cuối. region tùy chọn chỉ vùng tiêu đề. "
                                   "visit_links đọc theo lô tối đa ba liên kết chi tiết trên cùng danh sách đã thấy. "
                                   "values là nhãn các liên kết, text là nhãn cần thấy lại ở danh sách sau mỗi lần quay về, "
                                   "index là tab gốc nếu đã biết chi tiết sẽ mở tab mới. Dùng region để giới hạn nơi tìm liên kết. "
                                   "scroll_detail=true với đúng một liên kết để chụp cả đầu và cuối trang trước khi quay lại. "
                                   "Mỗi lô tối đa 16 thao tác thực sau khi mở rộng fill và find_text. "
                                   "capture để chụp trước thao tác tiếp theo, có thể đặt capture=true ngay trên thao tác. "
                                   "tối đa ba lần giữa lô. Công cụ luôn chụp sau lô.",
                }},
                "region": REGION,
                "delay_ms": {**WAIT_MS, "description": "Chờ sau thao tác cuối trước khi chụp, mặc định 450 ms."},
            },
            "additionalProperties": False,
        },
    },
}
INSPECT_LINKS_TOOL = {
    'type': 'function',
    'function': {
        'name': 'inspect_visible_links',
        'description': 'Đọc 1–3 trang chi tiết từ các liên kết đang thấy trên cùng danh sách. Chụp từng trang rồi '
                       'trở về danh sách, xác nhận nhãn trang trước khi tiếp tục. Chỉ dùng cho liên kết đọc chi tiết.',
        'parameters': {
            'type': 'object',
            'properties': {
                'labels': {**ACTION_PROPERTIES['values'], 'maxItems': MAX_CHECKPOINTS,
                           'description': 'Mã hoặc nhãn nhìn thấy trên từng liên kết chi tiết.'},
                'list_label': {**ACTION_PROPERTIES['text'], 'description': 'Nhãn chứng tỏ đã về đúng danh sách.'},
                'region': REGION,
                'tab_index': {**TAB_INDEX, 'description': 'Tab gốc đã thấy nếu biết chi tiết mở trong tab mới.'},
                'scroll_detail': {**ACTION_PROPERTIES['scroll_detail'], 'description': 'Với một liên kết, chụp cả đầu và cuối trang.'},
            },
            'required': ['labels', 'list_label'],
            'additionalProperties': False,
        },
    },
}


def declared_desktop(instruction):
    pairs = SCREEN_ENDPOINT.findall(instruction)
    screenshots = {origin for origin, kind in pairs if kind == 'screenshot'}
    actions = {origin for origin, kind in pairs if kind == 'action'}
    tokens = set(TOKEN_PATH.findall(instruction))
    if pairs:
        if screenshots != actions or 'bearer' not in instruction.casefold():
            return None
        origins = screenshots
    else:
        origins = set(DESKTOP_ORIGIN.findall(instruction))
    if len(origins) != 1 or len(tokens) != 1:
        return None
    path = next(iter(tokens))
    if {'.', '..'}.intersection(path.split('/')):
        return None
    return {"origin": next(iter(origins)), "token_path": path}


def normalize_action(action):
    if not isinstance(action, dict):
        return action
    if action.keys() == {'keys'}:
        action = {**action, 'type': 'key'}
    point = action.get('x')
    if action.get('type') in ('click', 'double_click') and 'y' not in action and isinstance(point, list) and len(point) == 2:
        action = {**action, 'x': point[0], 'y': point[1]}
    if (action.get('type') in POSITIONED_LABEL_ACTIONS | {'click', 'double_click', 'scroll', 'choose_option', 'fill'}
            and not {'x', 'y'} & action.keys()):
        center = action.get('center')
        if isinstance(center, list) and len(center) == 2:
            action = {**action, 'x': center[0], 'y': center[1]}
            action.pop('center')
    if action.get('type') == 'key' and isinstance(action.get('keys'), str):
        try:
            keys = json.loads(action['keys'])
        except ValueError:
            keys = None
        if isinstance(keys, list):
            action = {**action, 'keys': keys}
    if action.get('type') == 'choose_option' and 'text' not in action:
        values = action.get('values')
        if isinstance(values, list) and len(values) == 1:
            action = {**action, 'text': values[0]}
            action.pop('values')
    if action.get('type') == 'fill' and 'values' not in action and isinstance(action.get('text'), str):
        action = {**action, 'values': [action['text']]}
        action.pop('text')
    if (action.get('type') == 'visit_links' and 'labels' in action
            and action.get('values', action['labels']) == action['labels']):
        action = {**action, 'values': action['labels']}
        action.pop('labels')
    if (action.get('type') == 'fill_label' and 'values' not in action
            and isinstance(action.get('label'), str) and len(action.keys() & {'text', 'value'}) == 1):
        value = action.get('value', action.get('text'))
        if isinstance(value, str):
            action = {**action, 'text': action['label'], 'values': [value]}
            action.pop('label')
            action.pop('value', None)
    if action.get('type') in ('click_label', 'click_link', 'click_control', 'fill_label') and 'text' not in action:
        if isinstance(action.get('label'), str):
            action = {**action, 'text': action['label']}
            action.pop('label')
        elif action.keys() == {'type', 'x', 'y'} and action['type'] == 'click_link':
            action = {**action, 'type': 'click'}
    normalized = {key: int(value) if key in ('x', 'y', 'dy', 'ms', 'index') and isinstance(value, str)
                  and re.fullmatch(r'-?[0-9]{1,6}', value) else value for key, value in action.items()}
    if normalized.get('type') == 'scroll' and type(normalized.get('dy')) is int:
        normalized['dy'] = max(-MAX_SCROLL_STEPS, min(MAX_SCROLL_STEPS, normalized['dy']))
    if normalized.get('type') == 'wait' and type(normalized.get('ms')) is int:
        normalized['ms'] = min(WAIT_MS['maximum'], normalized['ms'])
    return normalized


def remote_action_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list):
        return None
    actions = []
    for index, action in enumerate(value):
        inline_capture = isinstance(action, dict) and type(action.get('capture')) is bool
        if not inline_capture:
            actions.append(normalize_action(action))
            continue
        capture = action['capture']
        actions.append(normalize_action({key: item for key, item in action.items() if key != 'capture'}))
        if capture and index + 1 < len(value) and value[index + 1] != {'type': 'capture'}:
            actions.append({'type': 'capture'})
    return actions


def desktop_action_arguments(name, arguments):
    if name == 'key_press':
        name = 'key'
    if name not in ACTION_FIELDS and name != 'inspect_visible_links':
        return None
    try:
        value = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or 'type' in value:
        return None
    if name == 'inspect_visible_links':
        fields = {'labels': 'values', 'list_label': 'text', 'region': 'region', 'tab_index': 'index',
                  'scroll_detail': 'scroll_detail'}
        if value.keys() - fields.keys():
            return None
        value = {fields[key]: item for key, item in value.items()}
        name = 'visit_links'
    actions = remote_action_list([{'type': name, **value}])
    return {'actions': actions} if all(valid_action(action) for action in actions) else None


def visible_start_url(value):
    hash_route = r'(?:#/[A-Za-z0-9_/-]{1,160})?'
    if not isinstance(value, str) or not re.fullmatch(rf'{ORIGIN}(?:/[A-Za-z0-9/?=&_.%+-]{{0,300}})?{hash_route}', value):
        return None
    try:
        location = urlsplit(value)
        port = location.port
    except ValueError:
        return None
    if port == 0 or location.path.lower().endswith(('.pdf', '.png', '.jpg', '.jpeg', '.webp')):
        return None
    for key, item in parse_qsl(location.query, keep_blank_values=True):
        if not re.fullmatch(r'[a-zA-Z_-]{1,12}', key) or re.search(r'token|secret|session|auth|key|pass', key, re.I):
            return None
        if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,24}', item):
            return None
    return value


def valid_action(action):
    if not isinstance(action, dict) or not isinstance(action.get('type'), str):
        return False
    kind = action['type']
    fields = ACTION_FIELDS.get(kind)
    if fields is None:
        return False
    required = {'type', *fields}
    allowed = required | {'wait': {'ms'}, 'return_to_start': {'ms'}, 'capture': {'region'},
                          'fill_label': {'region'}, 'choose_option': {'region', 'text'},
                          'visit_links': {'region', 'index', 'scroll_detail', 'verify_records', 'return_region'}}.get(kind, set())
    if kind in POSITIONED_LABEL_ACTIONS:
        allowed |= {'region', 'x', 'y'}
    return (required <= action.keys() <= allowed
            and all(valid_field(action[field], ACTION_PROPERTIES[field]) for field in action.keys() - {'type'})
            and action.get('dy', 1) != 0 and ('region' not in action or min(action['region'][2:]) > 0)
            and (kind not in POSITIONED_LABEL_ACTIONS or ('x' in action) == ('y' in action))
            and (kind != 'visit_links' or all(value.strip() for value in action['values'])
                 and len(action['values']) <= (1 if action.get('scroll_detail') else MAX_CHECKPOINTS)))


def physical_actions(action, *, start_url=None):
    kind = action['type']
    if kind == 'return_to_start' and start_url:
        actions = [{'type': 'focus_address'}, {'type': 'key', 'keys': ['ctrl', 'l']},
                   {'type': 'type', 'text': start_url}, {'type': 'key', 'keys': ['enter']}]
        if action.get('ms'):
            actions.append({'type': 'wait', 'ms': action['ms']})
        return actions
    if kind == 'find_text':
        return [{'type': 'key', 'keys': ['ctrl', 'f']}, {'type': 'key', 'keys': ['ctrl', 'a']},
                {'type': 'type', 'text': action['text']}, {'type': 'wait', 'ms': 250},
                {'type': 'key', 'keys': ['escape']}]
    if kind == 'choose_option':
        x, y = action['x'], action['y']
        left, top = max(0, x - 260), max(0, y - 100)
        region = action.get('region', [left, top, x - left + 260, y - top + 105])
        target = ({'type': 'select_label', 'text': action['text'], 'region': region} if 'text' in action
                  else {'type': 'capture', 'region': region})
        return [{'type': 'focus_select', 'x': x, 'y': y}, {'type': 'wait', 'ms': 250},
                target]
    if kind == 'open_detail':
        opening = ({'type': 'click', 'x': action['x'], 'y': action['y']} if 'x' in action
                   else {'type': 'click_link', 'text': action['text']})
        return [opening,
                {'type': 'require_record', 'text': action['text'], 'region': action.get('region', [0, 87, 1280, 130])},
                {'type': 'capture', 'label': action['text']}, {'type': 'key', 'keys': ['end']}]
    if kind in ('fill', 'fill_label'):
        if kind == 'fill_label':
            focus = {**action, 'type': 'focus_label'}
            focus.pop('values')
        else:
            focus = {'type': 'focus_field', 'x': action['x'], 'y': action['y']}
        actions = [focus]
        for index, value in enumerate(action['values']):
            if index:
                actions.append({'type': 'key', 'keys': ['tab']})
            actions.append({'type': 'key', 'keys': ['ctrl', 'a']})
            actions.append({'type': 'type', 'text': value} if value else {'type': 'key', 'keys': ['backspace']})
        return actions
    if kind == 'visit_links':
        scope = {'region': action['region']} if 'region' in action else {}
        go_back = {'type': 'switch_tab', 'index': action['index']} if 'index' in action else {'type': 'back'}
        actions = []
        for value in action['values']:
            actions.append({'type': 'click_link' if action.get('verify_records') else 'click_label',
                            'text': value, 'list_link': True, **scope})
            if action.get('verify_records'):
                actions.append({'type': 'require_record', 'text': value, 'region': [0, 120, 600, 115]})
            actions.append({'type': 'capture', 'label': value})
            if action.get('scroll_detail'):
                actions.extend(({'type': 'key', 'keys': ['end']}, {'type': 'capture', 'label': value + ' (cuối trang)'}))
            returned = {'type': 'require_label', 'text': action['text']}
            if action.get('return_region'):
                returned['region'] = action['return_region']
            actions.extend((go_back, returned))
        return actions
    return [action]


def same_screen(previous, current):
    if not previous or not current.get('frame_sha256'):
        return False
    if previous.get('frame_sha256') == current['frame_sha256']:
        return True
    # Window chrome can repaint while the page itself still shows the same text and controls.
    labels = current.get('labels', [])
    return len(labels) >= 8 and previous.get('region') == current.get('region') and previous.get('labels') == labels


def same_page_controls(previous, current):
    if not previous or previous.get('region') is not None or current.get('region') is not None:
        return False
    before = {(link['text'].casefold(), *link['center']) for link in previous.get('link_labels', ())}
    after = {(link['text'].casefold(), *link['center']) for link in current.get('link_labels', ())}
    # A cursor or hover tooltip can affect OCR in one place on an otherwise unchanged list.
    common = len(before & after)
    return common >= 3 and common * 4 >= max(len(before), len(after)) * 3


def matching_task_labels(instruction, labels, link_labels=()):
    def fold(text):
        return ''.join(char for char in unicodedata.normalize('NFD', text.casefold())
                       if not unicodedata.combining(char)).replace('đ', 'd')

    phrases = sorted(set(QUOTED_TEXT.findall(instruction)) | set(BOLD_TEXT.findall(instruction)))
    queries = [(phrase, fold(phrase)) for phrase in phrases]
    links = {(link['text'], tuple(link['center'])) for link in link_labels}
    matches = []
    seen = set()
    for label in [*link_labels, *labels]:
        key = (label['text'], tuple(label['center']))
        if key in seen:
            continue
        seen.add(key)
        normalized = fold(label['text'])
        phrase = next((phrase for phrase, query in queries if query in normalized), None)
        if phrase:
            y = label['center'][1]
            wrapped = [link for link in link_labels if 'row_y' in link and abs(link['row_y'] - y) <= 7]
            cells = sorted([*wrapped, *(cell for cell in labels if abs(cell['center'][1] - y) <= 7)],
                           key=lambda cell: cell['center'][0])
            match = {'phrase': phrase, **label}
            if key in links:
                match['link'] = True
            if len(cells) >= 4 and cells[-1]['center'][0] - cells[0]['center'][0] >= 200:
                match['same_row'] = cells
            matches.append(match)
    return matches[:6]


def pending_queue_action(instruction, screen):
    """Find a visible queue shortcut for an explicitly quoted pending status."""
    def normalize(text):
        text = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
        return ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in text if not unicodedata.combining(c))))

    states = {folded: text for text in QUOTED_TEXT.findall(instruction)
              if re.match(r'(?:cho|pending|awaiting) ', folded := normalize(text))}
    if len(states) != 1:
        return None
    state, = states
    labels, links = screen.get('labels', ()), screen.get('link_labels', ())
    if any(state in normalize(item['text']) and normalize(item['text']).startswith(('tinh trang ', 'trang thai ', 'status '))
           for item in labels):
        return None
    for match in matching_task_labels(instruction, labels, links):
        if normalize(match['phrase']) == state and match.get('same_row'):
            return None
    records = [item for item in links if re.fullmatch(r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}', item['text'])]
    if not records:
        return None
    limit = min(item['center'][1] for item in records) - 35
    names = [states[state], *(f'{prefix} {states[state]}' for prefix in ('Đơn', 'Hồ sơ', 'Danh sách', 'Orders', 'Records'))]
    normalized_names = {normalize(name): name for name in names}
    shortcuts = [item for item in links if 92 <= item['center'][1] < limit]
    candidates = [item for item in shortcuts if normalize(item['text']) in normalized_names]
    if not candidates:
        for label in labels:
            x, y = label['center']
            if not 92 <= y < limit or normalize(label['text']) not in normalized_names:
                continue
            neighbors = [item for item in labels if abs(item['center'][1] - y) <= 6]
            if any(normalize(item['text']) in {'trang thai', 'tinh trang', 'status'} for item in neighbors):
                continue
            for control in screen.get('controls', ()):
                left, top, right, bottom = control['bounds']
                if left < x < right and top < y < bottom:
                    candidates.append(label)
                    break
    points = {tuple(item['center']) for item in candidates}
    if len(points) == 1:
        x, y = points.pop()
        return {'type': 'click', 'x': x, 'y': y}
    if points or not screen.get('size'):
        return None

    # Two underlined fragments on one row can identify the same queue link.
    fragments = [(text, *item['center']) for item in shortcuts if len((text := normalize(item['text'])).split()) >= 2]
    split_matches = set()
    for head, x, y in fragments:
        for tail, next_x, next_y in fragments:
            if not 15 <= next_x - x <= 180 or abs(next_y - y) > 5:
                continue
            for normalized, name in normalized_names.items():
                missing_chars = len(normalized) - len(head) - len(tail)
                if 0 <= missing_chars <= 4 and normalized.startswith(head) and normalized.endswith(tail):
                    split_matches.add((name, x, y, next_x, next_y))
    if len(split_matches) != 1:
        return None
    _, x, y, _, _ = split_matches.pop()
    return {'type': 'click', 'x': x, 'y': y}


def wrapped_record_open(arguments, screen, instruction):
    if not screen or screen.get('region') is not None:
        return None
    try:
        requested = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(requested, dict) or requested.keys() - {'actions', 'delay_ms'}:
        return None
    actions = remote_action_list(requested.get('actions'))
    if not actions or len(actions) != 1:
        return None
    action, = actions
    if not valid_action(action) or action['type'] not in ('click', 'click_link') or 'region' in action:
        return None
    links = screen.get('link_labels', ())
    if action['type'] == 'click_link':
        matches = [link for link in links if link['text'].casefold() == action['text'].casefold()]
    else:
        x, y = action['x'], action['y']
        matches = [link for link in links if 'row_y' in link and abs(link['center'][0] - x) <= 10
                   and min(abs(link['center'][1] - y), abs(2 * link['row_y'] - link['center'][1] - y)) <= 4]
    if len(matches) != 1 or 'row_y' not in matches[0]:
        return None
    link, = matches
    if action['type'] == 'click_link' and 'x' in action:
        x, y = action['x'], action['y']
        link_x, link_y = link['center']
        if abs(link_x - x) > 10 or min(abs(link_y - y), abs(2 * link['row_y'] - link_y - y)) > 4:
            return None
    scope = matching_task_labels(instruction, screen.get('labels', ()), links)
    if any(link in row.get('same_row', ()) for row in scope):
        return {**requested, 'actions': [{'type': 'open_detail', 'text': link['text']}]}
    return None


def declared_body_enums(instruction):
    enums = {}
    for label, content in BODY_FORMAT.findall(instruction):
        codes = [word.strip() for word in content.strip().removeprefix('<').removesuffix('>').split('|')]
        if len(codes) >= 2 and all(ENUM_CODE.fullmatch(word) for word in codes):
            enums[label.strip()] = codes
    return enums


def check_body_enums(actions, enums):
    if not enums:
        return None
    for action in actions:
        kind = action['type']
        inputs = action.get('values', ()) if kind in ('fill', 'fill_label') else [action['text']] if kind == 'type' else ()
        for content in inputs:
            lines = [line.partition(':') for line in unicodedata.normalize('NFC', content).splitlines()]
            if sum(bool(separator and label.strip()) for label, separator, _ in lines) < 2:
                continue  # A single text field or partial input is not a labelled body.
            for label, separator, value in lines:
                if separator and (allowed := enums.get(label.strip())) and value.strip() not in allowed:
                    return {"ok": False, "error": "body_enum_mismatch", "label": label.strip(), "expected": allowed,
                            "message": "Dùng nguyên văn một mã trong đề cho dòng này. Lô chưa nhập hoặc gửi nội dung."}
    return None


def stop_before_submit_history(actions):
    last_submit = None
    for index, action in enumerate(actions):
        kind = action['type']
        if kind == 'click_control' and SUBMIT_CONTROL.fullmatch(action['text'].strip()):
            last_submit = index
        if last_submit is not None and (kind == 'back' or kind == 'key' and {
            key.casefold() for key in action['keys']
        } in ({'alt', 'left'}, {'alt', 'right'})):
            return actions[:last_submit + 1]
    return actions


def return_to_queue_after_save(arguments, *, observed_links=None):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict) or arguments.keys() - {'actions', 'delay_ms'}:
        return None
    actions = remote_action_list(arguments.get('actions'))
    if not actions or not all(valid_action(action) for action in actions):
        return None
    interactions = [action for action in actions if action['type'] not in {'wait', 'capture'}]
    first = interactions[0] if interactions else None
    if first and (first['type'] == 'back'
                  or first['type'] == 'key' and {key.lower() for key in first['keys']} == {'alt', 'left'}
                  or first['type'] == 'click' and 8 <= first['x'] <= 40 and 47 <= first['y'] <= 79):
        return {**arguments, 'actions': [{'type': 'return_to_start'}]}
    if observed_links is not None and len(interactions) == 1 and first['type'] == 'click_link' and 'x' not in first:
        label = first['text'].strip().casefold()
        if not any(label in link['text'].casefold() for link in observed_links):
            return {**arguments, 'actions': [{'type': 'return_to_start'}]}
    return None


def stop_before_preview_history(arguments, screen):
    if not screen or screen.get('region'):
        return None
    try:
        values = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(values, dict) or values.keys() - {'actions', 'region', 'delay_ms'}:
        return None
    actions = remote_action_list(values.get('actions'))
    if not actions or len(actions) < 2 or not all(valid_action(action) for action in actions):
        return None
    def fold(text):
        text = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
        return ''.join(char for char in text if not unicodedata.combining(char)).strip()

    labels = screen.get('labels', ())
    confirmation = any(90 <= item['center'][1] <= 225 and fold(item['text']) in {'xac nhan thao tac', 'confirm action'}
                       for item in labels)
    for index, action in enumerate(actions):
        if action['type'] in ('fill', 'fill_label', 'wait', 'capture'):
            continue
        if action['type'] != 'click':
            break
        buttons = []
        for item in screen.get('controls', ()):
            left, top, right, bottom = item['bounds']
            text = item.get('text', '').strip()
            if (item['kind'] == 'button' and SUBMIT_CONTROL.fullmatch(text)
                and (confirmation or fold(text) not in {'xac nhan', 'confirm'})
                and left <= action['x'] < right and top <= action['y'] < bottom):
                buttons.append(item)
        if len(buttons) != 1:
            break
        if any(item['type'] == 'back' or item['type'] == 'click' and 8 <= item['x'] <= 77 and 47 <= item['y'] <= 79
               or item['type'] == 'key' and {key.casefold() for key in item['keys']} in ({'alt', 'left'}, {'alt', 'right'})
               for item in actions[index + 1:]):
            return {**values, 'actions': actions[:index + 1]}
        break
    return None


REMOTE_PROGRAM = (
    capture.SOURCE
    + browser_labels.SOURCE
    + controls.SOURCE
    + actions.SOURCE
)


def remote_python_command(program, arguments):
    # Keep the decoder and the actual Python arguments below Docker's per-argument limit.
    payload = base64.b64encode(zlib.compress(program.encode('utf-8'))).decode('ascii')
    decoder = (
        "import base64,sys,zlib;"
        "source=zlib.decompress(base64.b64decode(sys.argv.pop(1)));"
        "exec(compile(source,'<remote_desktop>','exec'))"
    )
    return shlex.join(['python3', '-X', 'utf8', '-c', decoder, payload, json.dumps(arguments)])


async def run_remote_screen(environment, desktop, arguments):
    actions = remote_action_list(arguments.get('actions', []))
    region = arguments.get('region')
    delay = arguments.get('delay_ms', 450)
    if (arguments.keys() - {'actions', 'region', 'delay_ms'} or actions is None or len(actions) > MAX_ACTIONS
            or 'region' in arguments and (not valid_field(region, REGION) or min(region[2:]) == 0)
            or not valid_field(delay, WAIT_MS)):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Dùng đúng trường cho từng loại thao tác.'}
    viewport = desktop.get('viewport')
    taskbar_top = desktop.get('taskbar_top')
    if viewport:
        width, height = viewport
        content_bottom = min(height, taskbar_top) if taskbar_top is not None else height
        actions = [{**action, 'x': width // 2, 'y': content_bottom // 2}
                   if isinstance(action, dict) and action.get('type') == 'scroll' and action.keys() == {'type', 'dy'}
                   else action for action in actions]
    start_url = visible_start_url(desktop.get('start_url'))
    for index, action in enumerate(actions, 1):
        if not valid_action(action):
            message = 'Thao tác sai trường. click cần cả x và y. key cần keys. Chưa chạy hành động nào.'
            if isinstance(action, dict) and action.get('type') == 'visit_links':
                message = ('Mở 1–3 liên kết đọc bằng values và text của danh sách. Với scroll_detail=true, '
                           'mỗi lần gọi chỉ mở một liên kết để chụp đầu và cuối trang. Chưa mở liên kết nào.')
            elif isinstance(action, dict) and action.get('type') == 'click_link':
                message = 'Dùng text của liên kết, kèm đủ x và y hoặc center nếu cần. Chưa bấm liên kết.'
            elif isinstance(action, dict) and action.get('type') == 'scroll':
                message = ('Truyền dy là số nấc khác 0, cùng đủ x và y hoặc bỏ cả hai khi đã thấy màn hình. '
                           'Chưa cuộn trang.')
            elif isinstance(action, dict) and action.get('type') == 'wait':
                message = 'Thao tác wait chỉ nhận ms là số nguyên không âm. Chưa chạy hành động nào.'
            return {'ok': False, 'error': 'invalid_arguments', 'invalid_action': index, 'message': message}
        if viewport and 'x' in action and not (action['x'] < viewport[0] and action['y'] < viewport[1]):
            return {'ok': False, 'error': 'outside_viewport', 'invalid_action': index, 'size': viewport,
                    'message': 'Tọa độ ở ngoài màn hình. Cuộn tới điều khiển rồi chụp lại để lấy vị trí mới.'}
        if taskbar_top is not None and 'y' in action and action['y'] >= taskbar_top:
            return {'ok': False, 'error': 'desktop_taskbar', 'invalid_action': index, 'taskbar_top': taskbar_top,
                    'message': 'Tọa độ nằm trên thanh tác vụ. Cuộn ở vùng nội dung rồi chụp để lấy vị trí điều khiển.'}
        if action['type'] == 'return_to_start' and not start_url:
            return {'ok': False, 'error': 'start_page_unknown',
                    'message': 'Chưa xác nhận được địa chỉ ban đầu. Dùng tab đã thấy hoặc quay lại bằng back.'}
    if error := check_body_enums(actions, desktop.get('body_enums')):
        return error
    submitted = stop_before_submit_history(actions)
    history_deferred = len(submitted) < len(actions)
    actions = submitted
    steps = []
    action_ends = []
    for action in actions:
        steps.extend(physical_actions(action, start_url=start_url))
        action_ends.append(len(steps))
    checkpoints = sum(step['type'] == 'capture' for step in steps)
    if steps and steps[-1]['type'] == 'capture' and steps[-1].get('region') == region:
        checkpoints -= 1
    if checkpoints > MAX_CHECKPOINTS:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Mỗi lô nhận tối đa ba thao tác capture trước ảnh cuối.'}
    if len(steps) > 16:
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Lô vượt 16 bước sau khi mở rộng fill hoặc find_text. Tách lô ở điểm cần đọc lại.'}

    # Keep the reader functions in the task container, where the screenshot and token already live.
    program = READER_PROGRAM.rsplit("if __name__ == '__main__':", 1)[0] + REMOTE_PROGRAM
    connection = {key: value for key, value in desktop.items()
                  if key not in ('viewport', 'body_enums', 'start_url', 'taskbar_top')}
    command = remote_python_command(program, {**connection, **arguments, 'actions': steps})
    try:
        timeout = 55
        if desktop.get('prepare_ocr'):
            timeout = 185 if desktop.get('compose_fields') else 110
        result = await exec_in_container(environment, command, timeout)
        if result.return_code == 0:
            observation = json.loads(result.stdout)
            if isinstance(observation, dict):
                if 'initial_browser_url' in observation and not visible_start_url(observation['initial_browser_url']):
                    observation.pop('initial_browser_url')
                if 'taskbar_top' in observation and not any(
                    47 <= label['center'][1] <= 78 and re.search(r'\b[\w.-]+\.local\b|not\s*secure', label['text'], re.I)
                    for label in observation.get('labels', ())
                ):
                    observation.pop('taskbar_top')
                applied = observation.get('actions_applied')
                if type(applied) is int and len(steps) != len(actions):
                    observation['steps_applied'] = applied
                    observation['actions_applied'] = sum(end <= applied for end in action_ends)
                if (observation.get('error') == 'menu_option_unresolved' and type(applied) is int
                        and 0 <= applied < len(steps) and not observation.get('region')):
                    failed_action = actions[observation['actions_applied']]
                    x, y = failed_action['x'], failed_action['y']
                    fields = [field for field in observation.get('controls', ()) if field['kind'] == 'field']
                    aligned = [field for field in fields if field['bounds'][0] <= x < field['bounds'][2]]
                    if aligned and not any(field['bounds'][1] <= y < field['bounds'][3] for field in aligned):
                        nearest = sorted(aligned, key=lambda field: abs(field['center'][1] - y))[:3]
                        centers = ', '.join(f'({field["center"][0]}, {field["center"][1]})' for field in nearest)
                        observation['menu_position_hint'] = {'requested': [x, y], 'visible_fields': nearest}
                        observation['action_error'] = (
                            f'Điểm ({x}, {y}) nằm ngoài các ô trong cùng cột trên ảnh mới. '
                            f'Tâm ô đang thấy: {centers}. Đối chiếu đúng ô chọn trên ảnh và dùng tâm mới. '
                            'Kiểm lại vị trí các ô điền và nút lưu trước khi chạy phần còn lại.'
                        )
                if history_deferred:
                    observation['history_navigation_deferred'] = (
                        'Đã dừng trước thao tác lịch sử. Đọc ảnh xác nhận kết quả rồi dùng liên kết đang hiển thị.'
                    )
                return observation
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'desktop_failed', 'message': 'Chụp lại màn hình trước khi gửi lại thao tác.'}
