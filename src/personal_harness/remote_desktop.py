"""Bind a remote desktop tool to the endpoints declared in the instruction."""

import base64
import json
import re
import shlex
import unicodedata
import zlib
from urllib.parse import parse_qsl, urlsplit

from .container_reader import READER_PROGRAM, exec_in_container
from .file_tools import REGION, valid_field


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
                                   "chụp đầu trang, cuộn End và để nguyên trang ở cuối. Dùng scroll_detail=false để giữ đầu trang. "
                                   "Bỏ region nếu chưa biết vùng tiêu đề "
                                   "trên trang đích. Nếu region bao tâm liên kết, công cụ kiểm mã ở vùng đầu trang mặc định. "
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
                          'fill_label': {'region'}, 'choose_option': {'region', 'text'}, 'open_detail': {'scroll_detail'},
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
        heading_region = action.get('region')
        if heading_region and 'x' in action:
            left, top, width, height = heading_region
            if left <= action['x'] < left + width and top <= action['y'] < top + height:
                heading_region = None  # The box surrounds the link on the previous page.
        actions = [opening,
                   {'type': 'require_record', 'text': action['text'], 'region': heading_region or [0, 87, 1280, 130]},
                   {'type': 'capture', 'label': action['text']}]
        if action.get('scroll_detail', True):
            actions.append({'type': 'key', 'keys': ['end']})
        return actions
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


def fold_desktop_text(text):
    return ''.join(char for char in unicodedata.normalize('NFD', text.casefold())
                   if not unicodedata.combining(char)).replace('đ', 'd')


def matching_task_labels(instruction, labels, link_labels=()):
    phrases = sorted(set(QUOTED_TEXT.findall(instruction)) | set(BOLD_TEXT.findall(instruction)))
    queries = [(phrase, fold_desktop_text(phrase)) for phrase in phrases]
    links = {(link['text'], tuple(link['center'])) for link in link_labels}
    matches = []
    seen = set()
    for label in [*link_labels, *labels]:
        key = (label['text'], tuple(label['center']))
        if key in seen:
            continue
        seen.add(key)
        normalized = fold_desktop_text(label['text'])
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


def normalize_body_codes(content, enums):
    lines = [line.partition(':') for line in content.splitlines(keepends=True)]
    if sum(bool(separator and label.strip()) for label, separator, _ in lines) < 2:
        return content, None  # A single text field or partial input is not a labelled body.
    for index, (label, separator, value) in enumerate(lines):
        label_key = unicodedata.normalize('NFC', label.strip())
        allowed = enums.get(label_key)
        proposed = value.strip()
        if not separator or not allowed or proposed in allowed:
            continue
        folded = fold_desktop_text(proposed)
        matches = {code for code in allowed if code.casefold() == folded}
        if len(matches) != 1:
            return content, {"ok": False, "error": "body_enum_mismatch", "label": label_key, "expected": allowed,
                             "message": "Dùng nguyên văn một mã trong đề cho dòng này. Lô chưa nhập hoặc gửi nội dung."}
        code, = matches
        lines[index] = (label, separator, value.replace(proposed, code, 1))
    return ''.join(label + separator + value for label, separator, value in lines), None


def normalize_body_actions(actions, enums):
    if not enums:
        return actions, None
    normalized = []
    for action in actions:
        kind = action['type']
        if kind not in ('fill', 'fill_label', 'type'):
            normalized.append(action)
            continue
        values = []
        for content in [action['text']] if kind == 'type' else action['values']:
            value, error = normalize_body_codes(content, enums)
            if error:
                return actions, error
            values.append(value)
        replacement = {'text': values[0]} if kind == 'type' else {'values': values}
        normalized.append({**action, **replacement})
    return normalized, None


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
    if observed_links is not None and len(interactions) == 1:
        raw = arguments['actions']
        if isinstance(raw, str):
            raw = json.loads(raw)  # remote_action_list already verified the JSON array.
        requested = [action for action in raw if action.get('type') == 'click_link']
        if len(requested) != 1:
            return None
        if first['type'] == 'click_link' and 'x' not in first:
            label = first['text'].strip().casefold()
            if not any(label in link['text'].casefold() for link in observed_links):
                return {**arguments, 'actions': [{'type': 'return_to_start'}]}
        elif not observed_links and first['type'] == 'click' and 'text' not in requested[0]:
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


REMOTE_PROGRAM = r'''
from hashlib import sha256
from itertools import groupby
from struct import unpack
from time import sleep
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_screen(opener, origin, headers, timeout):
    with opener.open(Request(origin + '/v1/screenshot', headers=headers), timeout=timeout) as response:
        png = response.read(4 * 1024 * 1024 + 1)
    if len(png) > 4 * 1024 * 1024 or not png.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Invalid screenshot')
    return png


def compose_form_anchor(labels):
    recipient_names = {'nguoi nhan', 'den', 'to', 'recipient'}
    subject_names = {'tieu de', 'subject'}
    reference_names = {'tra loi thu so', 'ma thu tra loi', 'reply to message', 'original message'}
    body_names = {'noi dung', 'body', 'message body'}
    by_label = [(' '.join(screen_tokens(item['text'])), item['center']) for item in labels]
    recipients = [point for label, point in by_label if label in recipient_names]
    if len(recipients) != 1:
        return None
    (x, recipient_y), = recipients
    positions = [[(left, y) for label, (left, y) in by_label if label in names
                  and abs(left - x) <= 90 and recipient_y < y < recipient_y + 240]
                 for names in (subject_names, reference_names, body_names)]
    if any(len(matches) != 1 for matches in positions):
        return None
    (_, subject_y), (_, reference_y), (_, body_y) = (matches[0] for matches in positions)
    if not subject_y < reference_y < body_y:
        return None
    toolbars = [y for label, (_, y) in by_label if recipient_y - 80 < y < recipient_y - 20
                and ('luu ctrl s' in label or 'save ctrl s' in label)]
    if len(toolbars) == 1:
        return [x, toolbars[0] - 24]
    return None


def has_document_prose(text):
    return any(len(re.findall(r'[^\W\d_]{2,}', line)) >= 6 for line in text.splitlines())


def capture_frame(opener, origin, headers, language, region, timeout=8, *, max_labels=72, compose_fields=False):
    png = fetch_screen(opener, origin, headers, timeout)
    path = Path(tempfile.mkdtemp(prefix='vnpt-remote-screen-', dir='/tmp' if os.path.isdir('/tmp') else None)) / 'screen.png'
    path.write_bytes(png)
    try:
        view = screen_image(path, region=region, coordinates=False, labels=True,
                            label_language=language, crop_labels=True, max_labels=max_labels, mark_links=True)
        if region is None:
            if controls := visible_controls(png, language):
                view['controls'] = controls
            if compose_fields:
                labels = view.get('labels', ())
                sections = [item['center'][1] for item in labels if item['center'][1] > 110
                            and screen_tokens(item['text']) in (['soan', 'thu'], ['gui', 'thu'], ['compose'])]
                if not sections and (anchor := compose_form_anchor(labels)):
                    view['compose_form_anchor'] = anchor
                    sections = [anchor[1]]
                if len(sections) == 1:
                    view['compose_controls'] = visible_controls(png, language, start_y=sections[0] + 8,
                                                                field_height=155, small_buttons=True)
                elif preview := correspondence_certificate_preview(path, view):
                    view['certificate_preview'] = preview
            filename = next((label['text'] for label in view.get('labels', ()) if label['center'][1] < 85
                             and re.search(r'\.pdf\b', label['text'], re.I)), None)
            if filename:
                view['document_label'] = filename
                width, height = view['size']
                top = round(height * 0.18)
                bottom = view.get('taskbar_top', height)
                if not top < bottom <= height:
                    bottom = height
                body = ''
                try:
                    body = image_text(path, language, 6, (0, top, width, bottom - top), timeout=8).strip()
                except (ReadError, OSError, subprocess.TimeoutExpired):
                    pass
                if not has_document_prose(body):
                    positions = sorted(view.get('labels', ()), key=lambda label: (label['center'][1], label['center'][0]))
                    lines = [label['text'] for label in positions
                             if top <= label['center'][1] < bottom and has_document_prose(label['text'])]
                    if lines:
                        body = '\n'.join(lines)
                    else:
                        view['document_text_unreadable'] = True
                if body:
                    view['document_text'] = body[:3200]
        return {'path': str(path), 'frame_sha256': sha256(png).hexdigest(), **view}
    finally:
        path.with_name('coordinate-guide.png').unlink(missing_ok=True)


def certificate_address_label(text):
    words = screen_tokens(text)[:5]
    expected = ('dia', 'chi', 'tru', 'so', 'chinh')
    return (len(words) == len(expected) and words[1:4] == list(expected[1:4])
            and all(word == label or single_character_error(word, label) for word, label in zip(words, expected)))


def correspondence_certificate_preview(path, frame):
    titles = [item for item in frame.get('labels', ()) if screen_tokens(item['text'])[:8] ==
              ['giay', 'chung', 'nhan', 'dang', 'ky', 'doanh', 'nghiep']]
    if len(titles) != 1:
        return None
    x, y = titles[0]['center']
    width, height = frame['size']
    top = max(87, y - 25)
    target = [0, top, min(width, 2 * x + 55), min(260, height - 30 - top)]
    if target[2] < 240 or target[3] < 115:
        return None
    try:
        preview = {**view_image(path, region=target), 'path': str(path), 'target_label': 'Giấy chứng nhận'}
    except (ReadError, OSError, subprocess.TimeoutExpired):
        return None
    address_rows = [item['center'][1] for item in frame.get('labels', ()) if y + 24 < item['center'][1] < y + 140
                    and certificate_address_label(item['text'])]
    if len(address_rows) == 1:
        address_y, = address_rows
        region = (0, address_y - 10, target[2], 21)
        try:
            label, separator, value = image_text(path, 'vie', 7, region, timeout=5).strip().partition(':')
            if separator and certificate_address_label(label) and value.strip():
                preview['address_excerpt'] = f'Địa chỉ trụ sở chính: {value.strip()[:260]}'
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
    return preview


def browser_location(frame, *, verify=True, deadline=None):
    width, height = frame['size']
    if height < 170 or width < 360 or not shutil.which('tesseract'):
        return None
    address = re.compile(r'(?<![\w.:-])(?:(https?)://)?([a-z0-9.-]+\.local(?::\d{1,5})?'
                         r'(?:/[A-Za-z0-9/?=&_.%+\-]*)?(?:#/[A-Za-z0-9_/\-]+)?)(?![\w.#-])', re.I)
    guesses = []
    reads = ((7, 230), (6, 230), (11, 116))
    for psm, x in reads if verify else (reads[0], reads[2]):
        left = 3 if deadline is None else min(3, deadline - time.monotonic())
        if left < 0.5:
            break
        region = (x, 49, min(width - x - 15, 460), 28)
        try:
            line = image_text(Path(frame['path']), 'eng', psm, region, timeout=left)
        except (ReadError, OSError, subprocess.TimeoutExpired):
            return None
        matches = list(address.finditer(line))
        if len(matches) != 1:
            continue
        match = matches[0]
        scheme = match[1] or 'http'
        location = scheme + '://' + match[2]
        if not verify or location in guesses:
            return location
        guesses.append(location)
    return None


def visible_task_browser(png, deadline):
    if len(png) < 24:
        return False
    with tempfile.TemporaryDirectory(prefix='vnpt-browser-check-', dir='/tmp' if os.path.isdir('/tmp') else None) as directory:
        path = Path(directory) / 'screen.png'
        path.write_bytes(png)
        frame = {'size': unpack('!II', png[16:24]), 'path': path}
        return bool(browser_location(frame, verify=False, deadline=deadline))


def split_pdf_link(text, links):
    """Match a detached extension when neighboring underlined text corroborates the filename."""
    if not text.casefold().endswith('.pdf'):
        return []
    stem = {word for word in screen_tokens(text[:-4]) if len(word) >= 3 and not word.isdigit()}
    if len(stem) < 2:
        return []
    recovered = []
    for suffix in links:
        if screen_tokens(suffix['text']) != ['pdf']:
            continue
        x, y = suffix['center']
        neighbors = [item for item in links if 8 <= x - item['center'][0] <= 175 and abs(y - item['center'][1]) <= 4]
        if not neighbors:
            continue
        closest = max(neighbors, key=lambda item: item['center'][0])
        overlap = set(screen_tokens(closest['text'])) & stem
        if len(overlap) >= 2 and len(overlap) * 2 >= len(stem):
            recovered.append({**suffix, 'pdf_span': [closest['center'][0], x]})
    return recovered


def near_screen_label(match, x, y):
    center_x, center_y = match['center']
    left, right = match.get('pdf_span', (center_x, center_x))
    return left - 45 <= x <= right + 45 and abs(center_y - y) <= 12


def find_screen_labels(png, text, language, search_region, deadline, *, link_only=False):
    left = max(0.5, deadline - time.monotonic())
    command = ['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '11', 'tsv']
    tsv = execute(command, timeout=min(4, left), stdin=png)
    options = {'allow_ocr_typo': not link_only, 'include_bounds': link_only}
    pixels = screen_pixels(png) if link_only else None
    if link_only and not pixels:
        return []

    def visible_matches(labels):
        if not link_only:
            return labels
        return underlined_links(*pixels, (label for label in labels if label['center'][1] >= 85))

    matches = visible_matches(screen_label_positions(tsv, text, search_region=search_region, **options))
    if link_only and not matches and text.casefold().endswith('.pdf'):
        parts = screen_label_positions(tsv, max_labels=None, include_bounds=True, search_region=search_region)
        matches = split_pdf_link(text, visible_matches(parts))
    if link_only and not matches and re.fullmatch(r'[A-Za-z]{1,8}-[0-9]{2,16}', text):
        parts = screen_label_positions(tsv, max_labels=None, include_bounds=True)
        wrapped = wrapped_link_codes(visible_matches(parts))
        matches = [item for item in wrapped if item['text'].casefold() == text.casefold()]
        if search_region:
            x, y, width, height = search_region
            matches = [item for item in matches if x <= item['center'][0] < x + width
                       and y <= item['center'][1] < y + height]
    left = deadline - time.monotonic()
    if matches or left < 3 or len(png) < 24:
        return matches

    width, height = unpack('!II', png[16:24])
    x, y, clip_width, clip_height = search_region or (0, 0, width, height)
    clip_width, clip_height = min(clip_width, width - x), min(clip_height, height - y)
    if min(clip_width, clip_height) <= 0 or max(clip_width, clip_height) > 2048:
        return []
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter:
        return []

    with tempfile.TemporaryDirectory(prefix='vnpt-label-search-', dir='/tmp' if os.path.isdir('/tmp') else None) as directory:
        crop = Path(directory) / 'labels.png'
        execute([converter, 'png:-', '-crop', f'{clip_width}x{clip_height}+{x}+{y}', '+repage',
                 '-resize', '200%', str(crop)], timeout=2, stdin=png)
        command[1] = str(crop)
        left = max(0.5, deadline - time.monotonic())
        tsv = execute(command, timeout=min(4, left))
    matches = screen_label_positions(tsv, text, **options)
    for match in matches:
        cx, cy = match['center']
        match['center'] = [x + cx // 2, y + cy // 2]
        if link_only:
            x0, y0, x1, y1 = match['bounds']
            match['bounds'] = [x + x0 // 2, y + y0 // 2, x + (x1 + 1) // 2, y + (y1 + 1) // 2]
    return visible_matches(matches)


def color_runs(rgb, width, y):
    line = rgb[3 * y * width:3 * (y + 1) * width]
    right = 0
    for color, pixels in groupby(zip(line[::3], line[1::3], line[2::3])):
        left, right = right, right + sum(1 for _ in pixels)
        yield left, right, color


def pixel_color(rgb, width, x, y):
    offset = 3 * (y * width + x)
    return tuple(rgb[offset:offset + 3])


def filled_control_boxes(rgb, width, height, *, start_y=86):
    """Locate small solid-color rectangles that may contain light button text."""
    candidates = []
    for y in range(start_y, height - 26, 4):
        for left, right, color in color_runs(rgb, width, y):
            if not (37 <= right - left <= 275 and min(color) <= 175 and max(color) - min(color) >= 48):
                continue
            inner_left, inner_right = left + 5, right - 6
            top = bottom = y
            def solid_edges(row):
                return all(pixel_color(rgb, width, x, row) == color for x in (inner_left, inner_right))

            while top > 85 and y - top < 52 and solid_edges(top - 1):
                top -= 1
            while bottom < height - 27 and bottom - y < 52 and solid_edges(bottom + 1):
                bottom += 1
            if top > 87 and 16 <= bottom - top + 1 <= 48:
                outside = [probe for probe in (left - 4, right + 3) if 0 <= probe < width]
                if sum(any(pixel_color(rgb, width, probe, row) == color for probe in outside)
                       for row in (top + 4, (top + bottom) // 2, bottom - 4)) < 2:
                    candidates.append((left, top, right, bottom + 1, color))

    boxes = []
    for box in sorted(candidates, key=lambda item: item[2] - item[0], reverse=True):
        left, top, right, bottom, _ = box
        x, y = (left + right) // 2, (top + bottom) // 2
        if not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1, _ in boxes):
            boxes.append(box)
    return sorted(boxes, key=lambda item: (item[1], item[0]))[:8]


def outlined_control_boxes(rgb, width, height, *, start_y=87, max_height=48, min_width=35,
                           end_y=None, max_edge=218):
    """Locate light controls bounded by a short rectangular border."""
    def color_at(x, y):
        return pixel_color(rgb, width, x, y)

    boxes = []
    for top in range(start_y, min(end_y if end_y is not None else height, height - 42)):
        for left, right, edge in color_runs(rgb, width, top):
            if not (min_width <= right - left <= 620 and 95 <= min(edge) <= max_edge and max(edge) - min(edge) <= 65):
                continue
            x = (left + right) // 2
            background = color_at(left + 6, top + 4)
            if min(background) < 226 or color_at(x, top - 2) == edge:
                continue
            bottom = next((row for row in range(top + 14, min(height - 26, top + max_height + 1))
                           if all(color_at(probe, row) == edge for probe in (left + 6, x, right - 7))), None)
            if bottom is None or color_at(x, bottom + 2) == edge:
                continue
            middle = (top + bottom) // 2
            inset = min(8, (bottom - top) // 3)
            probes = (top + inset, middle, bottom - inset)
            start = next((start for start in range(max(0, left - 8), left + 1)
                          if all(color_at(start, row) == edge for row in probes)), None)
            end = next((end for end in range(min(width - 1, right + 7), right - 2, -1)
                        if all(color_at(end, row) == edge for row in probes)), None)
            if start is None or end is None:
                continue
            # Adjacent parallel strokes usually belong to a table cell border.
            if ((start > 1 and color_at(start - 2, middle) == edge)
                    or (end + 2 < width and color_at(end + 2, middle) == edge)):
                continue
            boxes.append((start, top, end + 1, bottom + 1, background))
            if len(boxes) == 24:
                return boxes
    return boxes


def control_bitmap(rgb, width, box):
    left, top, right, bottom, color = box
    padding = 10
    image_width = (right - left - 8) * 2 + padding * 2
    white = b'\xff' * image_width
    rows = [white] * padding
    for y in range(top + 3, bottom - 3):
        line = bytearray(b'\xff' * padding)
        for x in range(left + 4, right - 4):
            offset = 3 * (y * width + x)
            contrast = max(abs(value - background) for value, background in zip(rgb[offset:offset + 3], color))
            line.extend([255 - min(255, contrast * 2)] * 2)
        line.extend(b'\xff' * padding)
        rows.extend((bytes(line), bytes(line)))
    rows.extend([white] * padding)
    return f'P5\n{image_width} {len(rows)}\n255\n'.encode('ascii') + b''.join(rows)


def visible_controls(png, language, *, start_y=None, field_height=48, small_buttons=False):
    try:
        pixels = screen_pixels(png)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    if not pixels:
        return []
    rgb, width, height = pixels
    command = ['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '7']
    deadline = time.monotonic() + 3
    can_read = bool(shutil.which('tesseract'))
    controls = []
    filled = filled_control_boxes(rgb, width, height, start_y=86 if start_y is None else start_y)
    outlined = outlined_control_boxes(rgb, width, height, start_y=87 if start_y is None else start_y,
                                       max_height=field_height, min_width=26 if small_buttons else 35)
    for box in [*filled, *outlined]:
        left, top, right, bottom, background = box
        control = {'center': [(left + right) // 2, (top + bottom) // 2],
                   'bounds': [left, top, right, bottom],
                   'kind': 'button' if max(background) - min(background) >= 48 or min(background) < 252 else 'field'}
        if can_read and (not small_buttons or control['kind'] == 'button') and (remaining := deadline - time.monotonic()) > 0.3:
            try:
                text = execute(command, timeout=min(1.2, remaining), stdin=control_bitmap(rgb, width, box))
                if text.strip():
                    control['text'] = ' '.join(text.split())[:100]
            except (ReadError, OSError, subprocess.TimeoutExpired):
                pass
        controls.append(control)
    return controls


def control_matches(png, action, language, deadline):
    controls = visible_controls(png, language)
    region = action.get('region')
    text = action['text']
    if action['type'] == 'click_control':
        if region:
            x, y, width, height = region
            controls = [item for item in controls if x <= item['center'][0] < x + width and y <= item['center'][1] < y + height]
        wanted = ' '.join(screen_tokens(text))
        candidates = [(' '.join(screen_tokens(item.get('text', ''))), item)
                      for item in controls if item['kind'] == 'button' and item.get('text')]
        if action.get('allow_updated_save_count') and (requested := re.fullmatch(
            r'(lưu|save)\s*\(\d{1,4}\)', text.strip(), re.I,
        )):
            save_label = ' '.join(screen_tokens(requested[1]))
            return [item for label, item in candidates
                    if re.fullmatch(re.escape(save_label) + r' \d{1,4}', label)]
        exact = [item for label, item in candidates if label == wanted]
        if exact:
            return exact
        counted = [item for _, item in candidates
                   if (match := re.fullmatch(r'(.+?)\s*[(\[{]\s*\d{1,4}\s*[)\]}]', item['text']))
                   and ' '.join(screen_tokens(match[1])) == wanted]
        if counted or len(wanted) < 9 or any(char.isdigit() for char in wanted):
            return counted
        return [item for label, item in candidates if single_character_error(label, wanted)]

    labels = find_screen_labels(png, text, language, region, deadline)
    matches = []
    for label in labels:
        x, y = label['center']
        fields = [item for item in controls if item['kind'] == 'field'
                  and 5 <= item['bounds'][0] - x <= 360 and item['bounds'][1] <= y < item['bounds'][3]]
        if fields:
            matches.append({**min(fields, key=lambda item: item['bounds'][0]), 'text': label['text']})
            continue
        stacked = [item for item in controls if item['kind'] == 'field'
                   and 0 <= x - item['bounds'][0] <= 90 and 3 <= item['bounds'][1] - y <= 25]
        if len(stacked) == 1:
            matches.append({**stacked[0], 'text': label['text']})
    if not matches and len(labels) == 1 and screen_tokens(labels[0]['text']) == screen_tokens(text):
        label, = labels
        x, y = label['center']
        if data := screen_pixels(png):
            boxes = outlined_control_boxes(*data, start_y=max(87, y - 30), end_y=y,
                                          min_width=60, max_edge=235)
            matches = [{'text': label['text'], 'kind': 'field', 'bounds': [left, top, right, bottom],
                        'center': [(left + right) // 2, (top + bottom) // 2]}
                       for left, top, right, bottom, _ in boxes
                       if top <= y < bottom and 5 <= left - x <= 360]
    return matches


def popup_labels(matches, previous):
    """Exclude the same labels already visible before the selection menu opened."""
    return [match for match in matches if not any(
        abs(match['center'][0] - label['center'][0]) <= 12
        and abs(match['center'][1] - label['center'][1]) <= 6 for label in previous
    )]


def move_focus_into_field(png, point, *, native_select=False):
    if data := screen_pixels(png):
        return nearby_text_field(*data, *point, native_select=native_select)
    return None


def send_screen_action(opener, origin, headers, action, timeout):
    request = Request(origin + '/v1/action', data=json.dumps(action).encode('utf-8'),
                      headers={**headers, 'Content-Type': 'application/json'})
    with opener.open(request, timeout=timeout) as response:
        received = json.loads(response.read(8192))
    return isinstance(received, dict) and received.get('ok') is True


def prepare_remote_ocr(compose_fields):
    started = time.monotonic()
    try:
        ensure_ocr('vie+eng', update_timeout=48 if compose_fields else 20,
                   install_timeout=55 if compose_fields else 58, skip_metadata=True)
    except (ReadError, OSError, subprocess.TimeoutExpired) as error:
        message = 'Chuẩn bị OCR gặp lỗi. Dùng ảnh và OCR sẵn có: ' + str(error)[-200:]
        quick_failure = time.monotonic() - started <= 35 and not shutil.which('tesseract')
        if not isinstance(error, subprocess.TimeoutExpired) or not (quick_failure or compose_fields):
            return message
        try:
            ensure_ocr('vie+eng', update_timeout=25, install_timeout=30, skip_metadata=True)
        except (ReadError, OSError, subprocess.TimeoutExpired) as retry_error:
            return message + ' Thử lại một lần: ' + str(retry_error)[-150:]
        return 'OCR đã sẵn sàng sau một lần thử lại cập nhật gói.'
    return None


def remote_desktop(origin, token_path, actions=(), region=None, delay_ms=450, prepare_ocr=False, reference_tables=False,
                   locate_page=False, compose_fields=False):
    token_file = safe_path(token_path)
    if not token_file.is_relative_to('/app') or token_file.stat().st_size > 4096:
        raise ReadError('invalid_token', 'Tệp token desktop không hợp lệ.')
    token = token_file.read_text(encoding='utf-8').strip()
    if not token or '\n' in token or '\r' in token:
        raise ReadError('invalid_token', 'Tệp token desktop không có token một dòng.')
    label_error = prepare_remote_ocr(compose_fields) if prepare_ocr else None
    language = 'eng'
    if shutil.which('tesseract'):
        try:
            if 'vie' in execute(['tesseract', '--list-langs'], timeout=2).splitlines():
                language = 'vie+eng'
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
    opener = build_opener(ProxyHandler({}), NoRedirect())
    headers = {'Authorization': 'Bearer ' + token}
    applied = 0
    action_error = None
    failed_menu_selection = False
    checkpoints = []
    resolved_clicks = []
    ambiguous_labels = []
    list_link = None
    before_select = None
    next_action_by = time.monotonic() + 32
    aliases = {'minus': '-', 'plus': '+', 'return': 'enter', 'esc': 'escape', 'control': 'ctrl'}
    for action in actions:
        left = next_action_by - time.monotonic()
        if left < 1:
            action_error = 'Hết thời gian lô thao tác. Kiểm tra màn hình trước khi tiếp tục.'
            break
        if action['type'] == 'wait':
            sleep(min(left, action.get('ms', 450) / 1000))
            applied += 1
            continue
        if action['type'] == 'capture':
            if applied == len(actions) - 1 and action.get('region') == region:
                applied += 1  # The final screenshot also serves as this capture.
                continue
            try:
                sleep(0.25)
                capture_options = {'max_labels': 128} if reference_tables and action.get('label') else {}
                if compose_fields and action.get('label'):
                    capture_options['compose_fields'] = True
                frame = capture_frame(opener, origin, headers, language, action.get('region'), min(5, left), **capture_options)
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                action_error = 'Không chụp được ảnh giữa lô. Kiểm tra màn hình trước khi tiếp tục.'
                break
            checkpoint = {'after_action': applied, **frame}
            if action.get('label'):
                checkpoint['target_label'] = action['label']
            checkpoints.append(checkpoint)
            applied += 1
            continue
        if action['type'] in ('restore_browser', 'focus_address'):
            try:
                png = fetch_screen(opener, origin, headers, min(4, left))
                seen = visible_task_browser(png, next_action_by)
                if not seen and next_action_by - time.monotonic() > 3:
                    switch = {'type': 'key', 'keys': ['alt', 'tab']}
                    if send_screen_action(opener, origin, headers, switch, 3):
                        sleep(0.30)
                        png = fetch_screen(opener, origin, headers, 3)
                        seen = visible_task_browser(png, next_action_by)
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                seen = False
            if not seen:
                action_error = 'Chưa thấy thanh địa chỉ ứng dụng trong cửa sổ hiện tại. Kiểm tra ảnh và thanh tác vụ.'
                break
            if action['type'] == 'restore_browser':
                applied += 1
                continue
            width = unpack('!I', png[16:20])[0]
            action = {'type': 'click', 'x': min(500, width // 2), 'y': 63}
        if action['type'] == 'back':
            action = {'type': 'key', 'keys': ['alt', 'left']}
        elif action['type'] == 'switch_tab':
            action = {'type': 'key', 'keys': ['ctrl', str(action['index'])]}
        elif action['type'] in ('focus_field', 'focus_select'):
            point = [action['x'], action['y']]
            native_select = action['type'] == 'focus_select'
            if native_select:
                before_select = None
            try:
                png = fetch_screen(opener, origin, headers, min(4, left))
                snapped = move_focus_into_field(png, point, native_select=native_select)
                if native_select:
                    before_select = png
            except (OSError, ValueError, subprocess.TimeoutExpired):
                snapped = None
            if snapped:
                resolved_clicks.append({'action': applied + 1, 'text': 'Ô chọn' if native_select else 'Ô nhập', 'center': snapped})
            x, y = snapped or point
            action = {'type': 'click', 'x': x, 'y': y}
        elif action['type'] in ('click_label', 'click_link', 'require_label', 'require_record', 'click_control',
                                'focus_label', 'select_label'):
            must_see = action['type'] in ('require_label', 'require_record')
            displaced_labels = []
            try:
                if must_see:
                    sleep(0.20)
                png = fetch_screen(opener, origin, headers, min(5, left))
                args = (png, action['text'], language, action.get('region'), min(next_action_by, time.monotonic() + 7))
                if action['type'] in ('click_control', 'focus_label'):
                    matches = control_matches(png, action, language, args[-1])
                else:
                    matches = find_screen_labels(*args, link_only=action['type'] == 'click_link')
                if (not matches and action['type'] == 'click_label' and action.get('list_link')
                        and re.fullmatch(r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}', action['text'])
                        and next_action_by - time.monotonic() >= 2):
                    matches = find_screen_labels(*args[:-1], min(next_action_by, time.monotonic() + 5), link_only=True)
                if action['type'] in ('click_link', 'click_label', 'click_control') and 'x' in action:
                    detected = matches
                    matches = [match for match in matches if near_screen_label(match, action['x'], action['y'])]
                    if not matches:
                        displaced_labels = detected[:8]
                if action['type'] == 'select_label':
                    if before_select is None:
                        matches = []
                    else:
                        before_deadline = min(next_action_by, time.monotonic() + 5)
                        old_labels = find_screen_labels(before_select, *args[1:4], before_deadline)
                        matches = popup_labels(matches, old_labels)
                if (action['type'] == 'require_label' and not action.get('region') and not matches and list_link
                    and next_action_by - time.monotonic() >= 2):
                    label, (x, y) = list_link
                    parent_region = [max(0, x - 40), max(0, y - 8), 80, 16]
                    matches = find_screen_labels(png, label, language, parent_region,
                                                 min(next_action_by, time.monotonic() + 4))
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                action_error = 'Không đọc được nhãn tại màn hình hiện tại. Dùng tọa độ đã quan sát.'
                break
            if must_see:
                if not matches:
                    action_error = 'Chưa thấy nhãn cần xác nhận ở trang mới. Kiểm tra ảnh trước khi tiếp tục.'
                    break
                applied += 1
                continue
            if len(matches) != 1:
                ambiguous_labels = matches[:8]
                action_error = f'Có {len(matches)} vị trí khớp nhãn. Dùng region hoặc tâm của đúng nhãn trong ảnh.'
                if displaced_labels:
                    ambiguous_labels = displaced_labels
                    points = ', '.join(str(label['center']) for label in displaced_labels)
                    target = 'liên kết' if action['type'] == 'click_link' else 'điều khiển'
                    action_error = (f'Tọa độ {target} đã đổi. Nhãn khớp đang ở {points}. '
                                    'Kiểm tra hàng và dùng tâm mới từ ảnh hiện tại.')
                if action['type'] == 'select_label':
                    failed_menu_selection = True
                    action_error = (f'Có {len(matches)} nhãn khớp trong menu. Đọc ảnh cận menu và bấm đúng lựa chọn '
                                    'đang mở. Nếu menu đã đóng, mở lại bằng tọa độ của ô chọn.')
                    remaining = next_action_by - time.monotonic()
                    if remaining > 1 and len(checkpoints) < 3:
                        try:
                            frame = capture_frame(opener, origin, headers, language, action['region'], min(4, remaining))
                            checkpoints.append({'after_action': applied, **frame})
                        except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                            pass
                break
            x, y = matches[0]['center']
            if action.get('list_link'):
                list_link = (action['text'], (x, y))
            resolved_clicks.append({'action': applied + 1, **matches[0]})
            action = {'type': 'click', 'x': x, 'y': y}
        if action['type'] == 'key':
            action = {**action, 'keys': [aliases.get(key.lower(), key.lower()) for key in action['keys']]}
        try:
            if not send_screen_action(opener, origin, headers, action, min(5, left)):
                action_error = 'Dịch vụ chưa xác nhận thao tác.'
                break
        except HTTPError as error:
            action_error = f'Dịch vụ trả HTTP {error.code} cho thao tác {applied + 1}.'
            error.close()
            break
        except (OSError, ValueError):
            action_error = f'Chưa biết kết quả thao tác {applied + 1}. Kiểm tra ảnh trước khi gửi lại.'
            break
        applied += 1
    if actions:
        sleep(delay_ms / 1000)

    result = {'ok': not action_error, 'actions_applied': applied}
    if action_error:
        result['action_error'] = action_error
    if failed_menu_selection:
        result['error'] = 'menu_option_unresolved'
    if label_error:
        result['label_error'] = label_error
    if resolved_clicks:
        result['resolved_clicks'] = resolved_clicks
    if ambiguous_labels:
        result['matching_labels'] = ambiguous_labels
    if checkpoints:
        result['checkpoints'] = checkpoints
    try:
        capture_options = {'compose_fields': True} if compose_fields else {}
        result.update(capture_frame(opener, origin, headers, language, region, **capture_options))
        if (prepare_ocr or locate_page) and region is None and (location := browser_location(result)):
            result['initial_browser_url'] = location
    except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
        result.update(ok=False, error='screenshot_failed', message='Không đọc được ảnh desktop. Kiểm lại trạng thái.')
    return result


try:
    result = remote_desktop(**json.loads(sys.argv[1]))
except (OSError, ValueError, ReadError):
    result = {'ok': False, 'error': 'desktop_unavailable', 'message': 'Không đọc được cấu hình dịch vụ desktop.'}
print(json.dumps(result, ensure_ascii=False))
'''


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
            elif isinstance(action, dict) and action.get('type') == 'choose_option':
                message = ('choose_option cần x và y hoặc center của ô chọn đang đóng. text là nhãn mục trên menu. '
                           'Nếu menu đang mở, dùng click tại mục đang thấy rồi chụp lại để kiểm. '
                           'Chưa chạy hành động nào trong lô.')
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
    normalized, error = normalize_body_actions(actions, desktop.get('body_enums'))
    if error:
        return error
    submitted = stop_before_submit_history(normalized)
    history_deferred = len(submitted) < len(normalized)
    body_normalized = submitted != actions[:len(submitted)]
    actions = submitted
    steps = []
    action_ends = []
    form_edited = False
    for action in actions:
        kind = action['type']
        physical = physical_actions(action, start_url=start_url)
        if kind == 'click_control' and form_edited:
            physical[0] = {**physical[0], 'allow_updated_save_count': True}
        if kind in {'fill', 'fill_label'} or kind == 'choose_option' and action.get('text'):
            form_edited = True
        elif kind in {'click', 'click_label', 'click_link', 'click_control', 'open_detail', 'visit_links',
                      'back', 'return_to_start', 'switch_tab', 'restore_browser'}:
            form_edited = False
        steps.extend(physical)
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
                if body_normalized:
                    observation['body_enum_normalized'] = True
                return observation
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'desktop_failed', 'message': 'Chụp lại màn hình trước khi gửi lại thao tác.'}
