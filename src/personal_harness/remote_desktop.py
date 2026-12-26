"""Bind a remote desktop tool to the endpoints declared in the instruction."""

import json
import re
import shlex
import unicodedata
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
MAX_ACTIONS = 12
MAX_CHECKPOINTS = 3
PIXEL = {"type": "integer", "minimum": 0, "maximum": 20_000}
KEYS = {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 24},
        "minItems": 1, "maxItems": 4}
WAIT_MS = {"type": "integer", "minimum": 0, "maximum": 2_000}
TAB_INDEX = {"type": "integer", "minimum": 1, "maximum": 8}
ACTION_FIELDS = {
    "click": ("x", "y"), "double_click": ("x", "y"), "key": ("keys",),
    "type": ("text",), "scroll": ("x", "y", "dy"), "wait": (), "back": (), "click_label": ("text",),
    "capture": (), "switch_tab": ("index",), "find_text": ("text",), "fill": ("x", "y", "values"),
    "click_link": ("text",), "restore_browser": (),
    "return_to_start": (), "choose_option": ("x", "y", "text"),
    "visit_links": ("values", "text"),
}
ACTION_PROPERTIES = {
    "type": {"type": "string", "enum": list(ACTION_FIELDS)},
    "x": PIXEL, "y": PIXEL, "keys": KEYS,
    "dy": {"type": "integer", "minimum": -10, "maximum": 10},
    "text": {"type": "string", "minLength": 1, "maxLength": 600},
    "ms": WAIT_MS,
    "region": REGION,
    "index": TAB_INDEX,
    "values": {"type": "array", "minItems": 1, "maxItems": 4,
               "items": {"type": "string", "minLength": 1, "maxLength": 600}},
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
                    "description": "click/double_click cần cả x và y theo pixel gốc. key cần keys, ví dụ "
                                   "[\"alt\",\"left\"], [\"ctrl\",\"-\"], [\"enter\"]. type cần text UTF-8. "
                                   "scroll cần x, y, dy khác 0. wait nhận ms, mặc định 450. back quay lại cùng tab. "
                                   "restore_browser đưa trình duyệt về trước khi cửa sổ bị thu nhỏ. "
                                   "return_to_start mở lại địa chỉ ban đầu đã đọc từ thanh trình duyệt nếu trang làm việc bị đóng. "
                                   "switch_tab nhận index của tab đã thấy, tính từ 1. click_label nhận text đang thấy "
                                   "và region tùy chọn để chọn đúng vùng. click_link chỉ chọn liên kết gạch chân. "
                                   "find_text tìm chữ trên trang bằng Chromium. "
                                   "fill dùng x, y của ô đầu đã thấy và values theo thứ tự Tab, thay nội dung mà chưa gửi. "
                                   "choose_option mở ô chọn đang đóng tại x, y rồi tìm nhãn text gần ô. Có thể thêm region của menu. "
                                   "visit_links đọc theo lô tối đa ba liên kết chi tiết trên cùng danh sách đã thấy. "
                                   "values là nhãn các liên kết, text là nhãn cần thấy lại ở danh sách sau mỗi lần quay về, "
                                   "index là tab gốc nếu đã biết chi tiết sẽ mở tab mới. Dùng region để giới hạn nơi tìm liên kết. "
                                   "Mỗi lô tối đa 16 thao tác thực sau khi mở rộng fill và find_text. "
                                   "capture để chụp trước thao tác tiếp theo, "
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
    point = action.get('x')
    if action.get('type') in ('click', 'double_click') and 'y' not in action and isinstance(point, list) and len(point) == 2:
        action = {**action, 'x': point[0], 'y': point[1]}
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
    return {key: int(value) if key in ('x', 'y', 'dy', 'ms', 'index') and isinstance(value, str)
            and re.fullmatch(r'-?[0-9]{1,6}', value) else value for key, value in action.items()}


def remote_action_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return [normalize_action(action) for action in value] if isinstance(value, list) else None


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
        fields = {'labels': 'values', 'list_label': 'text', 'region': 'region', 'tab_index': 'index'}
        if value.keys() - fields.keys():
            return None
        value = {fields[key]: item for key, item in value.items()}
        name = 'visit_links'
    action = normalize_action({'type': name, **value})
    return {'actions': [action]} if valid_action(action) else None


def visible_start_url(value):
    if not isinstance(value, str) or not re.fullmatch(rf'{ORIGIN}(?:/[A-Za-z0-9/?=&_.%+-]{{0,300}})?', value):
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
    allowed = required | {'wait': {'ms'}, 'capture': {'region'}, 'click_label': {'region'}, 'click_link': {'region'}, 'choose_option': {'region'},
                          'visit_links': {'region', 'index'}}.get(kind, set())
    return (required <= action.keys() <= allowed
            and all(valid_field(action[field], ACTION_PROPERTIES[field]) for field in action.keys() - {'type'})
            and action.get('dy', 1) != 0 and ('region' not in action or min(action['region'][2:]) > 0)
            and (kind != 'visit_links' or len(action['values']) <= MAX_CHECKPOINTS))


def physical_actions(action, *, start_url=None):
    kind = action['type']
    if kind == 'return_to_start' and start_url:
        return [{'type': 'focus_address'}, {'type': 'key', 'keys': ['ctrl', 'l']}, {'type': 'type', 'text': start_url},
                {'type': 'key', 'keys': ['enter']}]
    if kind == 'find_text':
        return [{'type': 'key', 'keys': ['ctrl', 'f']}, {'type': 'key', 'keys': ['ctrl', 'a']},
                {'type': 'type', 'text': action['text']}, {'type': 'wait', 'ms': 250},
                {'type': 'key', 'keys': ['escape']}]
    if kind == 'choose_option':
        x, y = action['x'], action['y']
        left, top = max(0, x - 260), max(0, y - 100)
        region = action.get('region', [left, top, x - left + 260, y - top + 105])
        return [{'type': 'focus_select', 'x': x, 'y': y}, {'type': 'wait', 'ms': 250},
                {'type': 'click_label', 'text': action['text'], 'region': region}]
    if kind == 'fill':
        actions = [{'type': 'focus_field', 'x': action['x'], 'y': action['y']}]
        for index, value in enumerate(action['values']):
            if index:
                actions.append({'type': 'key', 'keys': ['tab']})
            actions.extend(({'type': 'key', 'keys': ['ctrl', 'a']}, {'type': 'type', 'text': value}))
        return actions
    if kind == 'visit_links':
        scope = {'region': action['region']} if 'region' in action else {}
        go_back = {'type': 'switch_tab', 'index': action['index']} if 'index' in action else {'type': 'back'}
        actions = []
        for value in action['values']:
            actions.extend(({'type': 'click_label', 'text': value, 'list_link': True, **scope},
                            {'type': 'capture', 'label': value}, go_back,
                            {'type': 'require_label', 'text': action['text']}))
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
            cells = sorted((cell for cell in labels if abs(cell['center'][1] - y) <= 7),
                           key=lambda cell: cell['center'][0])
            match = {'phrase': phrase, **label}
            if key in links:
                match['link'] = True
            if len(cells) >= 4 and cells[-1]['center'][0] - cells[0]['center'][0] >= 200:
                match['same_row'] = cells
            matches.append(match)
    return matches[:6]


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
        inputs = action.get('values', ()) if kind == 'fill' else [action['text']] if kind == 'type' else ()
        for content in inputs:
            lines = [line.partition(':') for line in unicodedata.normalize('NFC', content).splitlines()]
            if sum(bool(separator and label.strip()) for label, separator, _ in lines) < 2:
                continue  # A single text field or partial input is not a labelled body.
            for label, separator, value in lines:
                if separator and (allowed := enums.get(label.strip())) and value.strip() not in allowed:
                    return {"ok": False, "error": "body_enum_mismatch", "label": label.strip(), "expected": allowed,
                            "message": "Dùng nguyên văn một mã trong đề cho dòng này. Lô chưa nhập hoặc gửi nội dung."}
    return None


REMOTE_PROGRAM = r'''
from hashlib import sha256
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


def capture_frame(opener, origin, headers, language, region, timeout=8):
    png = fetch_screen(opener, origin, headers, timeout)
    path = Path(tempfile.mkdtemp(prefix='vnpt-remote-screen-', dir='/tmp')) / 'screen.png'
    path.write_bytes(png)
    try:
        view = screen_image(path, region=region, coordinates=False, labels=True,
                            label_language=language, crop_labels=True, max_labels=72, mark_links=True)
        if region is None:
            filename = next((label['text'] for label in view.get('labels', ()) if label['center'][1] < 85
                             and re.search(r'\.pdf\b', label['text'], re.I)), None)
            if filename:
                view['document_label'] = filename
                width, height = view['size']
                top = round(height * 0.18)
                try:
                    body = image_text(path, language, 6, (0, top, width, height - top), timeout=8).strip()
                    if body:
                        view['document_text'] = body[:3200]
                except (ReadError, OSError, subprocess.TimeoutExpired):
                    pass
        return {'path': str(path), 'frame_sha256': sha256(png).hexdigest(), **view}
    finally:
        path.with_name('coordinate-guide.png').unlink(missing_ok=True)


def browser_location(frame, *, verify=True, deadline=None):
    width, height = frame['size']
    if height < 170 or width < 360 or not shutil.which('tesseract'):
        return None
    address = re.compile(r'(?<![\w.:-])(?:(https?)://)?([a-z0-9.-]+\.local(?::\d{1,5})?(?:/[A-Za-z0-9/?=&_.%+-]*)?)(?![\w.-])', re.I)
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
    with tempfile.TemporaryDirectory(prefix='vnpt-browser-check-', dir='/tmp') as directory:
        path = Path(directory) / 'screen.png'
        path.write_bytes(png)
        frame = {'size': unpack('!II', png[16:24]), 'path': path}
        return bool(browser_location(frame, verify=False, deadline=deadline))


def find_screen_labels(png, text, language, search_region, deadline, *, link_only=False):
    left = max(0.5, deadline - time.monotonic())
    command = ['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '11', 'tsv']
    tsv = execute(command, timeout=min(4, left), stdin=png)
    if link_only:
        matches = screen_label_positions(tsv, text, search_region=search_region, include_bounds=True)
        data = screen_pixels(png)
        if not data:
            return []
        rgb, width, height = data
        return underlined_links(rgb, width, height, (label for label in matches if label['center'][1] >= 85))
    matches = screen_label_positions(tsv, text, allow_ocr_typo=True, search_region=search_region)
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

    with tempfile.TemporaryDirectory(prefix='vnpt-label-search-', dir='/tmp') as directory:
        crop = Path(directory) / 'labels.png'
        execute([converter, 'png:-', '-crop', f'{clip_width}x{clip_height}+{x}+{y}', '+repage',
                 '-resize', '200%', str(crop)], timeout=2, stdin=png)
        command[1] = str(crop)
        left = max(0.5, deadline - time.monotonic())
        tsv = execute(command, timeout=min(4, left))
    matches = screen_label_positions(tsv, text, allow_ocr_typo=True)
    for match in matches:
        cx, cy = match['center']
        match['center'] = [x + cx // 2, y + cy // 2]
    return matches


def screen_pixels(png):
    if len(png) < 24:
        return None
    width, height = unpack('!II', png[16:24])
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or not 0 < width * height <= 3_000_000:
        return None
    rgb = subprocess.run([converter, 'png:-', '-background', 'white', '-alpha', 'remove',
                          '-colorspace', 'sRGB', '-depth', '8', 'rgb:-'], input=png, capture_output=True,
                         timeout=3, check=False)
    if rgb.returncode == 0 and len(rgb.stdout) == width * height * 3:
        return rgb.stdout, width, height
    return None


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


def remote_desktop(origin, token_path, actions=(), region=None, delay_ms=450, prepare_ocr=False):
    token_file = safe_path(token_path)
    if not token_file.is_relative_to('/app') or token_file.stat().st_size > 4096:
        raise ReadError('invalid_token', 'Tệp token desktop không hợp lệ.')
    token = token_file.read_text(encoding='utf-8').strip()
    if not token or '\n' in token or '\r' in token:
        raise ReadError('invalid_token', 'Tệp token desktop không có token một dòng.')
    label_error = None
    if prepare_ocr:
        ocr_started = time.monotonic()
        try:
            ensure_ocr('eng', update_timeout=20, install_timeout=24)
            if time.monotonic() - ocr_started < 23:
                ensure_ocr('vie+eng', update_timeout=7, install_timeout=14)
        except (ReadError, OSError, subprocess.TimeoutExpired) as error:
            label_error = 'Chuẩn bị OCR gặp lỗi. Dùng ảnh và OCR sẵn có: ' + str(error)[-200:]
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
    checkpoints = []
    resolved_clicks = []
    ambiguous_labels = []
    list_link = None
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
                frame = capture_frame(opener, origin, headers, language, action.get('region'), min(5, left))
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
            try:
                png = fetch_screen(opener, origin, headers, min(4, left))
                snapped = move_focus_into_field(png, point, native_select=native_select)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                snapped = None
            if snapped:
                resolved_clicks.append({'action': applied + 1, 'text': 'Ô chọn' if native_select else 'Ô nhập', 'center': snapped})
            x, y = snapped or point
            action = {'type': 'click', 'x': x, 'y': y}
        elif action['type'] in ('click_label', 'click_link', 'require_label'):
            must_see = action['type'] == 'require_label'
            try:
                if must_see:
                    sleep(0.20)
                png = fetch_screen(opener, origin, headers, min(5, left))
                args = (png, action['text'], language, action.get('region'), min(next_action_by, time.monotonic() + 7))
                matches = find_screen_labels(*args, link_only=action['type'] == 'click_link')
                if must_see and not matches and list_link and next_action_by - time.monotonic() >= 2:
                    label, (x, y) = list_link
                    parent_region = [max(0, x - 40), max(0, y - 8), 80, 16]
                    matches = find_screen_labels(png, label, language, parent_region,
                                                 min(next_action_by, time.monotonic() + 4))
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                action_error = 'Không đọc được nhãn tại màn hình hiện tại. Dùng tọa độ đã quan sát.'
                break
            if must_see:
                if not matches:
                    action_error = 'Chưa thấy nhãn của danh sách sau khi quay về. Kiểm tra ảnh trước khi tiếp tục.'
                    break
                applied += 1
                continue
            if len(matches) != 1:
                ambiguous_labels = matches[:8]
                action_error = f'Có {len(matches)} vị trí khớp nhãn. Dùng region hoặc tâm của đúng nhãn trong ảnh.'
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
    if label_error:
        result['label_error'] = label_error
    if resolved_clicks:
        result['resolved_clicks'] = resolved_clicks
    if ambiguous_labels:
        result['matching_labels'] = ambiguous_labels
    if checkpoints:
        result['checkpoints'] = checkpoints
    try:
        result.update(capture_frame(opener, origin, headers, language, region))
        if prepare_ocr and region is None and (location := browser_location(result)):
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
    start_url = visible_start_url(desktop.get('start_url'))
    for index, action in enumerate(actions, 1):
        if not valid_action(action):
            return {'ok': False, 'error': 'invalid_arguments', 'invalid_action': index,
                    'message': 'Thao tác sai trường. click cần cả x và y. key cần keys. Chưa chạy hành động nào.'}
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
    command = shlex.join(['python3', '-X', 'utf8', '-c', program,
                          json.dumps({**connection, **arguments, 'actions': steps})])
    try:
        result = await exec_in_container(environment, command, 70 if desktop.get('prepare_ocr') else 55)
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
                return observation
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'desktop_failed', 'message': 'Chụp lại màn hình trước khi gửi lại thao tác.'}
