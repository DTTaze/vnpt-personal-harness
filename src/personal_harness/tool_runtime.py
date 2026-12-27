"""Run and validate agent operations inside the Harbor task container."""

import json
import re
import shlex
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

from .container_reader import EXCEL_DEPENDENCIES, exec_in_container
from .file_tools import FILE_TOOL_PARAMETERS, FILE_TOOLS, run_file_tool
from .remote_desktop import run_remote_screen
from .web_reader import WEB_READER_PROGRAM


SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": (
            "Chạy Bash hoặc script nhiều dòng (ví dụ Python qua heredoc) trong container. "
            "Với HTML, JSON hoặc bảng lớn, lưu dữ liệu thô ở /tmp hoặc parse ngay trong script. "
            "Chỉ in tên cột, số bản ghi, vài mẫu ngắn hoặc kết quả đối soát. "
            "Có thể lọc, tổng hợp, ghi tệp đích và mở lại kiểm tra trong một lần gọi."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 120},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}
WEB_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web",
        "description": (
            "GET tối đa 32 URL của nhiệm vụ; trả văn bản, link, form (URL, phương thức, tên trường) và mẫu bảng. "
            "Với hơn 8 trang cùng origin, dùng batch_index.path để lấy toàn bộ ánh xạ URL và tệp dữ liệu. "
            "Nếu URL trả JSON, đọc mẫu và dùng json_path để xử lý toàn bộ dữ liệu trong container. "
            "Truyền cookie_file của đề. Dùng download=true để lưu tối đa 8 URL tệp rồi đọc từng file_path. "
            "Dùng download_attachments=true để mở tối đa 32 trang có tệp đính kèm cùng origin. "
            "Nếu API JSON chỉ trả tên tệp, thêm attachment_template là URL tải đã thấy trong mã giao diện, "
            "dùng {filename} cho phần tên tệp. "
            "Các tệp tải vào cùng helper_dir và giữ ánh xạ với từng trang. "
            "Toàn bộ trang đã parse lưu tại data_path; mỗi bảng có headers, rows và row_links thẳng hàng. "
            "Nếu trang chia bảng theo tiêu đề, heading giữ tiêu đề đứng trước bảng để lọc đúng phạm vi. "
            "HTML gốc để đọc action và giá trị form nằm tại html_path trong container. "
            "Cột bảng có ô nhập liệu trả giá trị đang hiển thị. Nếu ứng dụng tải dữ liệu qua JavaScript, "
            "scripts liệt kê tài nguyên cùng origin được trang sử dụng. inspect_scripts=true đọc tối đa hai script "
            "trong trang động, trả dòng chứa đường dẫn yêu cầu và actions với nhãn hộp thoại, route, trường nhập."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 32},
                "cookie_file": {"type": "string", "description": "Đường dẫn tệp chứa Cookie nếu đề cung cấp."},
                "download": {"type": "boolean", "description": "Lưu tệp đính kèm vào /tmp và trả file_path."},
                "download_attachments": {"type": "boolean", "description": "Tải liên kết tệp từ HTML hoặc JSON đã đọc."},
                "attachment_template": {"type": "string", "maxLength": 2000,
                                        "description": "Mẫu URL tải cùng origin, chứa đúng một {filename}."},
                "inspect_scripts": {"type": "boolean", "description": "Tóm tắt các đường dẫn trong JavaScript cùng origin của trang động."},
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
}
WEB_ROWS_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web_rows",
        "description": (
            "Mở liên kết chi tiết của tối đa 32 hàng trong bảng do read_web đã lưu. Chỉ số bắt đầu từ 0. "
            "Dùng data_path và table_index từ trang danh sách. Bỏ row_indices khi toàn bảng thuộc phạm vi. "
            "Dùng cell_prefix thay row_indices để lọc theo tiền tố cột đã thấy, ví dụ ngày nhận có kèm giờ. "
            "Nếu cần, chọn link_index từ row_links. Tải tệp đính kèm vào cùng helper_dir khi download_attachments=true."
            " Với batch_index.path của hộp thư đã nạp, đặt table_index=0 và chọn các vị trí trong lô bằng row_indices. "
            "Công cụ đọc lại dữ liệu đã lưu trong trường hợp này."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "data_path": {"type": "string", "maxLength": 1024},
                "table_index": {"type": "integer", "minimum": 0},
                "row_indices": {"type": "array", "items": {"type": "integer", "minimum": 0},
                                "minItems": 1, "maxItems": 32},
                "cell_prefix": {"type": "object", "properties": {
                    "column": {"type": "integer", "minimum": 0},
                    "value": {"type": "string", "minLength": 1, "maxLength": 100},
                }, "required": ["column", "value"], "additionalProperties": False},
                "link_index": {"type": "integer", "minimum": 0},
                "download_attachments": {"type": "boolean"},
            },
            "required": ["data_path", "table_index"],
            "additionalProperties": False,
        },
    },
}
WEB_FORM_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_form",
        "description": (
            "Gửi một form POST đã thấy qua read_web hoặc phản hồi POST, giữ cookie phiên và các trường ẩn của form. "
            "Chọn form_url theo action và giá trị trường chọn theo options của chính bản ghi. "
            "Kiểm tra báo cáo và phạm vi thao tác trước khi gửi. "
            "Nếu phản hồi có confirmation, kiểm tra preview rồi dùng page_url, form_url, captured_page và fields "
            "của confirmation để gửi tiếp, với operation_key riêng. Giữ fields={} khi form chỉ có trường ẩn. "
            "Sau khi gửi, dùng read_web để xác minh trạng thái đã lưu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "page_url": {"type": "string", "maxLength": 2000},
                "form_url": {"type": "string", "maxLength": 2000},
                "fields": {"type": "object", "additionalProperties": {"type": "string"}},
                "captured_page": {"type": "string", "maxLength": 1024,
                                  "description": "Đường dẫn phản hồi xác nhận nếu có. Bỏ trường này ở bước đầu."},
                "operation_key": {"type": "string", "maxLength": 160,
                                  "description": "Mã nghiệp vụ ổn định gồm bản ghi và bước. Bước xác nhận dùng mã riêng."},
            },
            "required": ["page_url", "form_url", "fields", "operation_key"],
            "additionalProperties": False,
        },
    },
}
WEB_JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_json",
        "description": (
            "Gửi đúng một POST JSON đến URL cùng origin của dịch vụ đã đọc. Dùng URL và lược đồ body "
            "đã xác nhận từ lời gọi trong mã JavaScript của giao diện. Trả JSON phản hồi để lấy mã bản ghi "
            "và làm bước liên quan. Dùng GET đọc lại trạng thái, và chỉ gửi lần nữa khi đã kiểm kết quả lần trước."
        ),
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "maxLength": 2000}, "body": {"type": "object"},
                           "operation_key": {"type": "string", "maxLength": 160,
                                             "description": "Mã nghiệp vụ ổn định của thao tác, giữ nguyên khi chạy lại."}},
            "required": ["url", "body", "operation_key"],
            "additionalProperties": False,
        },
    },
}
WEB_PLAN_TOOL = {
    'type': 'function',
    'function': {
        'name': 'record_web_plan',
        'description': (
            'Lưu kế hoạch đã tính trước khi ghi vào ứng dụng. Mỗi mục cần khóa bản ghi hoặc dòng nguồn, thao tác, '
            'giá trị sẽ gửi và căn cứ đối chiếu. Có thể dùng một mục cho nhiều dòng của cùng chứng từ. '
            'checks lưu các ràng buộc đã kiểm, kể cả các mục bị loại. Dùng pending để ghi căn cứ còn thiếu. '
            'Công cụ chỉ cho phép dùng kế hoạch để ghi khi pending trống.'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'changes': {'type': 'array', 'minItems': 1, 'maxItems': 64, 'items': {
                    'type': 'object',
                    'properties': {
                        'source_key': {'type': 'string', 'maxLength': 160},
                        'action': {'type': 'string', 'maxLength': 160},
                        'values': {'type': 'object'},
                        'basis': {'type': 'string', 'maxLength': 1200},
                    },
                    'required': ['source_key', 'action', 'values', 'basis'],
                    'additionalProperties': False,
                }},
                'checks': {'type': 'array', 'minItems': 1, 'maxItems': 16,
                           'items': {'type': 'string', 'maxLength': 600}},
                'pending': {'type': 'array', 'maxItems': 16, 'items': {'type': 'string', 'maxLength': 600}},
            },
            'required': ['changes', 'checks'],
            'additionalProperties': False,
        },
    },
}
JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "build_json",
        "description": (
            "Nộp tệp JSON theo đề. Truyền Python thuần, không thêm lệnh Bash, dấu hàng rào mã hay dòng EOF. "
            "Gán đối tượng JSON hoàn chỉnh vào biến result để công cụ ghi và kiểm tra tệp đích. "
            "Dùng run_shell nếu chỉ đang thăm dò hoặc chưa có giá trị để gán cho result. "
            "Sau read_web, có thể gọi load_page(url) để dùng bảng đã tải hoặc lấy trang chi tiết với cookie "
            "cùng origin. Kết quả có definitions cho các cặp nhãn–giá trị và tables có headers, rows, row_links. Với API JSON dùng "
            "load_json(url) cho dữ liệu đã tải và fetch_json(url) cho trạng thái hiện tại. "
            "load_web_records(batch_index.path hoặc data_path) trả dict theo URL với nhãn HTML và toàn bộ tables. "
            "Dùng một script cho toàn bộ kết quả, gồm lọc, nối và kiểm tra số liệu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "maxLength": 30000},
                "path": {"type": "string", "description": "Tệp JSON đích được ghi rõ trong đề."},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 90},
            },
            "required": ["script", "path"],
            "additionalProperties": False,
        },
    },
}
WEB_STATE_TOOL = {
    'type': 'function',
    'function': {
        'name': 'update_web_state',
        'description': (
            'Dùng báo cáo JSON đã lưu để hoàn tất các thay đổi đã kiểm. Truyền Python thuần với report là báo cáo '
            'đã đọc. Dùng load_web_records, load_page hoặc load_json cho dữ liệu nguồn, submit_form hoặc '
            'fetch_json(method="POST", body=...) cho thao tác đã quan sát. Dùng GET kiểm giá trị đã lưu theo từng '
            'bản ghi và in số lượng đã lưu. Nếu cần xác minh dữ liệu trước khi thao tác, dùng GET và in mục còn thiếu.'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'script': {'type': 'string', 'maxLength': 30000},
                'timeout_sec': {'type': 'integer', 'minimum': 1, 'maximum': 90},
            },
            'required': ['script'],
            'additionalProperties': False,
        },
    },
}
IMAGE_TEXT_TOOL = {
    "type": "function",
    "function": {
        "name": "record_image_text",
        "description": (
            "Lưu dữ liệu vừa đọc từ ảnh thành tệp JSON tạm trong container. Ghi riêng mỗi ảnh, các cột và các dòng "
            "theo thứ tự, kể cả ô rỗng và ghi chú cần kiểm tra. Đánh dấu chỗ chưa đọc rõ."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sources": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1, "maxLength": 1024},
                    "text": {"type": "string", "minLength": 1, "maxLength": 6000},
                },
                "required": ["path", "text"], "additionalProperties": False,
            }}},
            "required": ["sources"], "additionalProperties": False,
        },
    },
}
TOOLS = [SHELL_TOOL, WEB_TOOL, *FILE_TOOLS]

WEB_ENTRYPOINT = """
import json
import runpy
import sys
import tempfile
from pathlib import Path

directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
helper = directory / 'task_web.py'
helper.write_text(sys.argv[1], encoding='utf-8')
arguments = json.loads(sys.argv[2])
try:
    reader = runpy.run_path(str(helper))
    table = arguments.get('table')
    urls = reader['table_links'](**table) if table else arguments['urls']
    result = reader['read_pages'](
        urls, arguments.get('cookie_file'), directory, arguments.get('download', False),
        arguments.get('inspect_scripts', False), arguments.get('download_attachments', False),
        compact_batch=len(urls) > 8 and not arguments.get('download', False),
        attachment_template=arguments.get('attachment_template'),
    )
except (OSError, ValueError, KeyError) as error:
    result = {'ok': False, 'error': 'invalid_arguments', 'message': str(error)}
print(json.dumps(result, ensure_ascii=False))
"""

WEB_WRITE_ENTRYPOINT = """
import json
import runpy
import sys
from urllib.error import HTTPError

reader = runpy.run_path(sys.argv[1])
arguments = json.loads(sys.argv[2])
try:
    if 'body' in arguments:
        response = reader['fetch_json'](**arguments, method='POST')
        rejected = isinstance(response, dict) and response.get('ok') is False
        result = {'ok': not rejected, 'url': arguments['url'], 'response': response}
    else:
        page = reader['submit_form'](**arguments, capture_forms=True)
        result = {'ok': True, 'url': page['url'], 'text': page['text'][:1800], 'forms': page['forms'][:6],
                  'links': page['links'][:12]}
        if page.get('captured_page'):
            result['captured_page'] = page['captured_page']
        if page.get('confirmation'):
            result['confirmation'] = page['confirmation']
except HTTPError as error:
    detail = reader['write_error_message'](error)
    result = {'ok': False, 'error': 'HTTPError', 'message': (str(error) + ' ' + detail)[:600]}
except (OSError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
"""

JSON_OUTPUT_CHECK = """
from datetime import date

def valid_iso_date(value, nullable):
    if value is None:
        return nullable
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False

def output_shape(content, required):
    if isinstance(required, dict) and 'key_prefix' in required:
        container = required.get('container_key')
        if container is not None:
            if not isinstance(content, dict) or container not in content:
                return {'status': 'missing_keys', 'missing_keys': [container]}
            if content.keys() != {container}:
                return {'status': 'unexpected_keys', 'unexpected_keys': sorted(set(content) - {container}, key=str)}
            content = content[container]
        prefix, fields = required['key_prefix'], set(required['entry_fields'])
        if not isinstance(content, dict):
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields)}
        enums = required.get('entry_enums', {})
        dates = required.get('entry_dates', {})
        invalid = [str(key) for key, value in content.items()
                   if not isinstance(key, str) or not key.startswith(prefix) or len(key) == len(prefix)
                   or key == prefix + '...' or not isinstance(value, dict) or value.keys() != fields
                   or any(not any(type(value[field]) is type(option) and value[field] == option for option in options)
                          for field, options in enums.items())
                   or any(not valid_iso_date(value[field], nullable) for field, nullable in dates.items())]
        if invalid:
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields),
                    'invalid_keys': invalid[:12]}
        return {'status': 'ok', 'entry_count': len(content)} if container else {'status': 'ok'}
    keys = required['root_keys'] if isinstance(required, dict) else required
    missing = [key for key in keys if not isinstance(content, dict) or key not in content]
    if missing:
        return {'status': 'missing_keys', 'missing_keys': missing}
    if keys and (unexpected := sorted(set(content) - set(keys), key=str)):
        return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
    if isinstance(required, dict):
        codes = set(required.get('catalog_codes', ()))
        def valid_code(code):
            if not isinstance(code, str) or not code.strip():
                return False
            if codes:
                return code in codes
            return (code.strip().casefold() not in {'không', 'none'}
                    and not code.casefold().endswith(('.pdf', '.docx', '.xlsx', '.csv', '.png', '.jpg', '.jpeg', '.zip')))

        invalid = [key for key in required['catalog_fields'] if not isinstance(content.get(key), list)
                   or any(not valid_code(code) for code in content[key])]
        if invalid:
            return {'status': 'invalid_catalog_codes', 'fields': invalid, 'catalog_codes': sorted(codes)}
    return {'status': 'ok'}
"""


WEB_SCRIPT_SETUP = """
import json
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
if not path.resolve().is_relative_to(Path('/app/output').resolve()):
    raise ValueError('Đường dẫn phải nằm trong /app/output.')
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp',
                                 prefix='harness-python-', suffix='.py', delete=False) as stream:
    stream.write(sys.argv[3])
    script_path = stream.name
print(f'HARNESS_PYTHON_SCRIPT={script_path}', flush=True)
namespace = {'__name__': '__main__'}
if len(sys.argv) > 6 and sys.argv[6]:
    namespace['plan'] = json.loads(Path(sys.argv[6]).read_text(encoding='utf-8'))
if sys.argv[2]:
    sys.path.insert(0, sys.argv[2])
    from task_web import fetch_json as _fetch_json, fetch_json_pages as _fetch_json_pages, fetch_page as _fetch_page, origin
    from task_web import calendar_expiry, load_web_batch, load_web_records, submit_form as _submit_form
    sources = json.loads(sys.argv[4])
    cookies = {origin(url): source['cookie_file'] for url, source in sources.items() if source['cookie_file']}

    def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
        return _fetch_page(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, data=data, allow_repeat=allow_repeat)

    def load_page(url):
        saved = sources.get(url, {}).get('data_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_page(url)

    def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
        options = {'operation_key': operation_key} if operation_key is not None else {}
        return _fetch_json(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, body=body, allow_repeat=allow_repeat, **options)

    def load_json(url):
        saved = sources.get(url, {}).get('json_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_json(url)

    def fetch_json_pages(url, cookie_file=None, **kwargs):
        return _fetch_json_pages(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)), **kwargs)

    def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False,
                    capture_forms=False, captured_page=None, operation_key=None):
        options = {}
        if capture_forms:
            options['capture_forms'] = True
        if captured_page:
            options['captured_page'] = captured_page
        if operation_key is not None:
            options['operation_key'] = operation_key
        return _submit_form(page_url, fields, form_url=form_url,
                            cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(page_url)),
                            allow_repeat=allow_repeat, **options)

    namespace['fetch_page'] = fetch_page
    namespace['load_page'] = load_page
    namespace['load_web_batch'] = load_web_batch
    namespace['load_web_records'] = load_web_records
    namespace['calendar_expiry'] = calendar_expiry
    namespace['fetch_json'] = fetch_json
    namespace['fetch_json_pages'] = fetch_json_pages
    namespace['load_json'] = load_json
    namespace['submit_form'] = submit_form
"""


BUILD_JSON = JSON_OUTPUT_CHECK + WEB_SCRIPT_SETUP + """
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
if 'result' not in namespace:
    raise ValueError('Script phải gán toàn bộ kết quả vào biến result.')
result = namespace['result']
shape = output_shape(result, json.loads(sys.argv[5]))
if shape['status'] != 'ok':
    raise ValueError(f'Kết quả sai cấu trúc JSON của đề: {shape}')
content = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
path.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=path.parent) as directory:
    temporary = Path(directory) / path.name
    temporary.write_text(content + '\\n', encoding='utf-8')
    temporary.replace(path)
print(f'Đã ghi {path}: {content[:2000]}')
"""

UPDATE_WEB_STATE = JSON_OUTPUT_CHECK + WEB_SCRIPT_SETUP + """
report = json.loads(path.read_text(encoding='utf-8'))
shape = output_shape(report, json.loads(sys.argv[5]))
if shape['status'] != 'ok':
    raise ValueError(f'Báo cáo sai cấu trúc JSON của đề: {shape}')
namespace['report'] = report
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
"""

SAVE_IMAGE_TEXT = """
import json
import sys
import tempfile

prefix = sys.argv[2] if len(sys.argv) > 2 else 'image-text-'
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix=prefix,
                                 suffix='.json', delete=False) as stream:
    stream.write(sys.argv[1])
print(json.dumps({'ok': True, 'path': stream.name}))
"""


# Only concrete file paths in the task's output directory are checked automatically.
OUTPUT_PATH = re.compile(r"`(/app/output/[^`\r\n]+)`|(/app/output/[^\s`'\"<>|,;()]+)")
PACKAGE_PATH = re.compile(r"`(/app/output/[^`<>\r\n]+/)<[^`<>\r\n]+>`")
PACKAGE_HEADER = re.compile(r'\btên\s+(?:tệp|file)\s+(?:nộp\s+)?bắt buộc\b|\brequired\s+(?:file\s+name|filename)\b', re.I)
PACKAGE_ROW = re.compile(r'^[ \t]*([A-Z0-9][A-Z0-9_.-]{1,30})[ \t]{2,}.*?[ \t]{2,}([^\s/\\]+\.[a-zA-Z0-9]{2,5})[ \t]*$')
KEY_LIST = re.compile(r"(?:\bkhóa|\bkeys?)\s*\(\s*(`[^`\r\n]+`(?:\s*,\s*`[^`\r\n]+`)+)\s*\)", re.IGNORECASE)
JSON_FENCE = re.compile(r"^[ \t]*```json[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.IGNORECASE | re.MULTILINE | re.DOTALL)
JSON_TEMPLATE_VALUE = r'"(?:\\.|[^"\\])*"|<[^<>\r\n]+>|\b(?:null|true|false)\b'
JSON_TEMPLATE_TOKEN = re.compile(
    rf'(?P<value>{JSON_TEMPLATE_VALUE})(?P<choices>(?:[ \t]*\|[ \t]*(?:{JSON_TEMPLATE_VALUE}))+)?'
    r'|(?P<ellipsis>,\s*\.\.\.(?=\s*[}\]]))'
)
CHECK_OUTPUTS = JSON_OUTPUT_CHECK + """
import hashlib
import json
import sys
from pathlib import Path

results = []
requirements = json.loads(sys.argv[1])
for name in sys.argv[2:]:
    path = Path(name)
    record = {'path': name, 'status': 'ok'}
    shape = requirements.get(name, [])
    try:
        if isinstance(shape, dict) and ('allowed_filenames' in shape or shape.get('unique_contents')):
            if path.exists() and not path.is_dir():
                record['status'] = 'invalid_directory'
            elif path.is_dir():
                allowed = shape.get('allowed_filenames')
                children = sorted(path.iterdir())
                unexpected = [child.name for child in children if not child.is_file() or child.is_symlink()
                              or allowed is not None and child.name not in allowed]
                if unexpected:
                    record.update(status='unexpected_filenames', unexpected_filenames=unexpected[:20],
                                  allowed_filenames=sorted(allowed or ()))
                if shape.get('unique_contents'):
                    by_hash = {}
                    for child in children:
                        if child.is_file() and not child.is_symlink():
                            with child.open('rb') as stream:
                                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                            by_hash.setdefault(digest, []).append(child.name)
                    duplicates = [names for names in by_hash.values() if len(names) > 1]
                    if duplicates:
                        if record['status'] == 'ok':
                            record['status'] = 'duplicate_contents'
                        record['duplicate_contents'] = duplicates[:20]
        elif not path.is_file():
            record['status'] = 'missing_file'
        elif path.suffix.lower() == '.json':
            with path.open(encoding='utf-8-sig') as stream:
                record.update(output_shape(json.load(stream), shape))
        else:
            with path.open('rb') as stream:
                if not stream.read(1):
                    record['status'] = 'empty_file'
    except ValueError:
        record['status'] = 'invalid_json'
    except OSError:
        record['status'] = 'unreadable_file'
    results.append(record)
print(json.dumps(results, ensure_ascii=False))
"""


def excerpt(value, limit):
    if len(value) <= limit:
        return value
    tail = limit // 4
    head = limit - tail
    return f"{value[:head]}\n[… đã lược {len(value) - limit} ký tự …]\n{value[-tail:]}"


def web_write_receipts(value):
    prefix = 'HARNESS_WEB_WRITE='
    receipts, remaining = [], []
    for line in value.splitlines(keepends=True):
        if line.startswith(prefix):
            receipts.append(line.removeprefix(prefix).strip()[:300])
        else:
            remaining.append(line)
    return ''.join(remaining), receipts


async def run_shell(environment, arguments, *, save_script=False, python_source=False):
    command = arguments.get("command")
    timeout_sec = arguments.get("timeout_sec", 60)
    if (not isinstance(command, str) or not command.strip() or "\x00" in command
            or set(arguments) - {"command", "timeout_sec"}):
        return {"ok": False, "error": "invalid_arguments", "message": "command phải là script Bash hợp lệ."}
    if type(timeout_sec) is not int or not 1 <= timeout_sec <= 120:
        return {"ok": False, "error": "invalid_arguments", "message": "timeout_sec phải từ 1 đến 120."}
    if save_script:
        command = (
            'script=$(mktemp /tmp/harness-write-XXXXXXXX.sh) || exit 1\n'
            f"printf '%s\\n' {shlex.quote(command)} > \"$script\" || exit 1\n"
            'printf "HARNESS_SCRIPT=%s\\n" "$script"\n'
            'bash "$script"'
        )
    # Reuse the copy installed by read_table in the same container.
    command = (
        f'if [ -d {shlex.quote(EXCEL_DEPENDENCIES)} ]; then\n'
        f'  export PYTHONPATH="{EXCEL_DEPENDENCIES}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'fi\n{command}'
    )
    try:
        result = await exec_in_container(environment, command, timeout_sec)
    except TimeoutError:
        return {
            "ok": False,
            "exit_code": None,
            "error": "timeout",
            "message": "Lệnh hết thời gian chờ. Nếu lệnh có thể đã ghi dữ liệu, kiểm tra trạng thái trước khi thử lại.",
        }

    output = {"ok": result.return_code == 0, "exit_code": result.return_code}
    truncated = []
    receipts = []
    for field, limit in (("stdout", 4000), ("stderr", 1600)):
        value, field_receipts = web_write_receipts(getattr(result, field) or '')
        receipts.extend(field_receipts)
        if save_script and field == "stdout":
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(r"HARNESS_SCRIPT=/tmp/harness-write-[a-zA-Z0-9]+\.sh", marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        if python_source and field == "stdout":
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(r"HARNESS_PYTHON_SCRIPT=/tmp/harness-python-[\w-]+\.py", marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        output[field] = excerpt(value, limit)
        output[f"{field}_chars"] = len(value)
        if len(value) > limit:
            truncated.append(field)
    if receipts:
        output['http_write_responses'] = {'total': len(receipts), 'sample': receipts[:8]}
    if truncated:
        output["truncated"] = truncated
        output["hint"] = "Parse trong container và chỉ in các trường cần dùng. Với HTML một dòng, head theo dòng vẫn trả cả bảng."
    return output


async def read_web(environment, arguments):
    urls = arguments.get("urls")
    template = arguments.get('attachment_template')
    cookie_file = arguments.get("cookie_file", "")
    attachment_batch = arguments.get("download_attachments", False)
    url_limit = 8 if arguments.get('download', False) is True else 32
    if (
        set(arguments) - {"urls", "cookie_file", "download", "inspect_scripts", "download_attachments", "attachment_template"}
        or not isinstance(urls, list) or not 1 <= len(urls) <= url_limit
        or type(arguments.get("download", False)) is not bool
        or type(arguments.get("download_attachments", False)) is not bool
        or arguments.get("download", False) and arguments.get("download_attachments", False)
        or template is not None and (not attachment_batch or not isinstance(template, str) or not 1 <= len(template) <= 2000
                                     or template.count('{filename}') != 1 or '\x00' in template)
        or type(arguments.get("inspect_scripts", False)) is not bool
        or any(not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls)
        or not isinstance(cookie_file, str) or len(cookie_file) > 1024 or "\x00" in cookie_file
    ):
        return {"ok": False, "error": "invalid_arguments", "message": f"Cần 1–{url_limit} URL HTTP(S) và cookie_file tùy chọn."}
    if len(urls) > 8:
        try:
            origins = {web_origin(url) for url in urls}
        except ValueError as error:
            return {"ok": False, "error": "invalid_arguments", "message": str(error)}
        if len(origins) != 1:
            return {"ok": False, "error": "mixed_origins", "message": "Lô trên 8 URL phải thuộc cùng origin."}
    return await collect_web_pages(environment, arguments)


def normalize_web_read(arguments, sources):
    urls = arguments.get('urls')
    if isinstance(urls, str) and len(urls) <= 65_536:
        try:
            decoded = json.loads(urls)
        except ValueError:
            decoded = None
        if isinstance(decoded, list):
            arguments = {**arguments, 'urls': decoded}
            urls = decoded
    if 'cookie_file' in arguments or not sources or not isinstance(urls, list) or not 1 <= len(urls) <= 32:
        return arguments
    if not all(isinstance(url, str) for url in urls):
        return arguments
    try:
        origins = {web_origin(url) for url in urls}
        cookies = {source['cookie_file'] for url, source in sources.items()
                   if source.get('cookie_file') and web_origin(url) in origins}
    except ValueError:
        return arguments
    if len(origins) == len(cookies) == 1:
        return {**arguments, 'cookie_file': cookies.pop()}
    return arguments


async def read_web_rows(environment, arguments, web_sources):
    path = arguments.get('data_path')
    selection = arguments.get('row_indices')
    prefix = arguments.get('cell_prefix')
    valid_prefix = prefix is None or (
        isinstance(prefix, dict) and prefix.keys() == {'column', 'value'}
        and type(prefix['column']) is int and prefix['column'] >= 0
        and isinstance(prefix['value'], str) and 1 <= len(prefix['value']) <= 100 and bool(prefix['value'].strip())
        and '\x00' not in prefix['value']
    )
    index_keys = ('table_index', 'link_index')
    if (arguments.keys() - {'data_path', 'row_indices', 'cell_prefix', 'download_attachments', *index_keys}
            or not isinstance(path, str) or not 1 <= len(path) <= 1024 or '\x00' in path
            or 'table_index' not in arguments
            or any(type(arguments.get(key, 0)) is not int or arguments.get(key, 0) < 0 for key in index_keys)
            or selection is not None and (not isinstance(selection, list) or not 1 <= len(selection) <= 32
                                         or any(type(index) is not int or index < 0 for index in selection))
            or not valid_prefix or selection is not None and prefix is not None
            or type(arguments.get('download_attachments', False)) is not bool):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Chọn bảng và hàng đã quan sát bằng chỉ số từ 0.'}
    source = next((source for source in (web_sources or {}).values() if source.get('data_path') == path), None)
    if source is None:
        return {
            'ok': False, 'error': 'unobserved_page',
            'message': 'Dùng data_path của trang có bảng. Nếu đã có batch_index.path, đọc tệp chỉ mục để dùng lại trang đã tải.',
        }
    if 'tables' in source and arguments['table_index'] not in source['tables']:
        return {'ok': False, 'error': 'unobserved_table', 'message': 'Trang đã đọc không hiển thị bảng có chỉ số này.',
                'data_path': path, 'table_indices': source['tables']}
    table = {**arguments, 'path': path}
    attachments = table.pop('download_attachments', False)
    table.pop('data_path')
    result = await collect_web_pages(environment, {'table': table, 'download_attachments': attachments,
                                                    'cookie_file': source.get('cookie_file')})
    return {**result, 'cookie_file': source.get('cookie_file')}


def read_prefetched_web_rows(arguments, prefetched):
    if arguments == prefetched['arguments']:
        return {**prefetched['result'], 'reused_prefetch': True}
    result = prefetched['result']
    path = (result.get('batch_index') or {}).get('path')
    if not path or arguments.get('data_path') != path:
        return None
    if arguments.keys() - {'data_path', 'table_index', 'row_indices', 'download_attachments'} or (
        type(arguments.get('table_index')) is not int or arguments['table_index'] != 0
        or type(arguments.get('download_attachments', False)) is not bool
    ):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Chỉ mục đã nạp dùng table_index=0 và row_indices tính theo vị trí trong lô.'}
    if arguments.get('download_attachments') and not prefetched['arguments'].get('download_attachments'):
        return {'ok': False, 'error': 'attachments_not_downloaded',
                'message': 'Dùng data_path của bảng nguồn để tải tệp.', 'source_arguments': prefetched['arguments']}
    # pages-index.json contains only the pages that were saved successfully.
    pages = [page for page in result['pages'] if page.get('data_path') or page.get('json_path')]
    indices = arguments.get('row_indices')
    if indices is None:
        return {**result, 'pages': pages, 'reused_prefetch': True}
    if not isinstance(indices, list) or not 1 <= len(indices) <= 32 or any(
        type(index) is not int or not 0 <= index < len(pages) for index in indices
    ):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Chọn các vị trí từ 0 đến số trang trong lô trừ 1.'}
    return {**result, 'pages': [pages[index] for index in dict.fromkeys(indices)], 'reused_prefetch': True}


async def selected_mail_evidence(environment, result):
    timeline = result.get('inbox_batch', {}).get('attachment_index', {}).get('mail_timeline', {})
    path = timeline.get('evidence_path')
    pages = result['pages']
    if not path or not 1 <= len(pages) <= 8:
        return []
    sources = [page.get('data_path') or page.get('json_path') for page in pages]
    program = (
        'import json, sys; sys.path.insert(0, sys.argv[1]); '
        'from task_web import read_mail_evidence; '
        'print(json.dumps(read_mail_evidence(sys.argv[2], json.loads(sys.argv[3])), ensure_ascii=False))'
    )
    command = shlex.join(['python3', '-X', 'utf8', '-c', program, result['helper_dir'], path, json.dumps(sources)])
    try:
        loaded = await exec_in_container(environment, command, 8)
    except TimeoutError:
        return []
    if loaded.return_code == 0 and loaded.stdout and len(loaded.stdout) <= 16_000:
        try:
            records = json.loads(loaded.stdout)
        except ValueError:
            return []
        if isinstance(records, list):
            return records
    return []


async def collect_web_pages(environment, arguments):
    command = shlex.join(["python3", "-X", "utf8", "-c", WEB_ENTRYPOINT, WEB_READER_PROGRAM, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, 60)
    except TimeoutError:
        return {"ok": False, "error": "timeout", "message": "GET hết giờ. Thử ít trang hơn mỗi lượt."}
    if result.return_code == 0 and result.stdout:
        try:
            return json.loads(result.stdout)
        except ValueError:
            pass
    return {"ok": False, "error": "read_failed", "message": (result.stderr or "Không đọc được trang.")[-500:]}


def web_origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('Cần URL HTTP(S) tuyệt đối của ứng dụng.')
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)


def web_field_names(fields):
    return {re.split(r'[^\w]+', key.casefold().rstrip(']'))[-1]: value for key, value in fields.items()}


def mail_field_issues(fields, labels):
    if not labels:
        return {}
    form_fields = web_field_names(fields)
    recipient_keys = ('to', 'recipient', 'to_addr', 'email', 'den', 'nguoi_nhan')
    if not form_fields.keys() & {*recipient_keys, 'inreplyto', 'in_reply_to', 'tra_loi'}:
        return {}
    body = next((form_fields[key] for key in ('body', 'noi_dung', 'content', 'message')
                 if isinstance(form_fields.get(key), str)), None)
    if body is None:
        return {}
    recipient = next((form_fields[key] for key in recipient_keys if key in form_fields), None)
    issues = {}
    if isinstance(recipient, str) and '@' not in recipient:
        issues['recipient'] = 'Dùng địa chỉ thư điện tử của người nhận đã xác minh từ thư gốc.'
    lines = {}
    for line in unicodedata.normalize('NFC', body).splitlines():
        label, separator, value = line.partition(':')
        if separator:
            lines.setdefault(label.strip().casefold(), []).append(bool(value.strip()))
    if missing := [label for label in labels if lines.get(unicodedata.normalize('NFC', label).casefold()) != [True]]:
        issues['labels'] = missing
    return issues


def line_delimited_mail_fields(fields, labels):
    """Move an unambiguous literal field after a sentence onto its own line."""
    if not web_field_names(fields).keys() & {'to', 'recipient', 'to_addr', 'email', 'den', 'nguoi_nhan',
                                           'inreplyto', 'in_reply_to', 'tra_loi'}:
        return fields
    updated = fields
    for key, body in fields.items():
        if not isinstance(body, str) or not web_field_names({key: body}).keys() & {'body', 'noi_dung', 'content', 'message'}:
            continue
        normalized = unicodedata.normalize('NFC', body)
        for label in labels:
            literal = re.escape(unicodedata.normalize('NFC', label))
            if len(re.findall(rf'(?<!\w){literal}:', normalized, flags=re.IGNORECASE)) != 1:
                continue
            normalized = re.sub(rf'(?m)([.!?])[^\S\n]+({literal}:[^\r\n]+)$', r'\1\n\2', normalized)
        if normalized != unicodedata.normalize('NFC', body):
            updated = {**updated, key: normalized}
    return updated


async def submit_web(environment, name, arguments, web_helper, web_sources, *, mail_labels=()):
    json_request = name == 'submit_web_json'
    if json_request:
        if arguments.keys() - {'operation_key'} != {'url', 'body'} or not isinstance(arguments['body'], dict):
            return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần URL và nội dung JSON của thao tác đã thấy.'}
        page_url = arguments['url']
    else:
        fields = arguments.get('fields')
        if (arguments.keys() - {'page_url', 'form_url', 'fields', 'captured_page', 'operation_key'}
                or not {'page_url', 'form_url', 'fields'} <= arguments.keys()
                or not isinstance(fields, dict) or len(fields) > 100
                or any(not key or len(key) > 200 or not isinstance(value, str) or len(value) > 10_000
                       or '\x00' in key or '\x00' in value for key, value in fields.items())):
            return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần URL trang, action và các trường form đã thấy.'}
        page_url = arguments['page_url']
    if any(not isinstance(value, str) or (not value and key != 'captured_page') or len(value) > 2000 or '\x00' in value
           for key, value in arguments.items() if key not in ('fields', 'body')):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'URL hoặc đường dẫn form không hợp lệ.'}
    if 'operation_key' in arguments and (not arguments['operation_key'].strip() or len(arguments['operation_key']) > 160):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần mã thao tác ổn định, tối đa 160 ký tự.'}
    if issues := mail_field_issues(arguments['body'] if json_request else fields, mail_labels):
        return {'ok': False, 'error': 'invalid_mail_fields', **issues,
                'message': 'Kiểm địa chỉ người nhận và dùng đúng một dòng có giá trị cho mỗi nhãn. Thư chưa được gửi.'}
    try:
        origin = web_origin(page_url)
        candidates = {url: source for url, source in (web_sources or {}).items() if web_origin(url) == origin}
        if not json_request and web_origin(urljoin(page_url, arguments['form_url'])) != origin:
            raise ValueError('Action của form phải cùng origin với trang đã đọc.')
    except ValueError as error:
        return {'ok': False, 'error': 'invalid_arguments', 'message': str(error)}
    if not web_helper or not candidates or not (json_request or page_url in web_sources or arguments.get('captured_page')):
        return {'ok': False, 'error': 'unobserved_form', 'message': 'Dùng read_web mở trang liên quan của ứng dụng trước.'}
    if not json_request and not arguments.get('captured_page'):
        action = urljoin(page_url, arguments['form_url'])
        matching = [url for url, source in candidates.items() for form in source.get('forms', ())
                    if form['url'] == action and form['method'] == 'POST'
                    and fields.keys() <= {field['name'] for field in form['fields']}]
        if len(set(matching)) == 1 and page_url not in matching:
            page_url = matching[0]
            arguments = {**arguments, 'page_url': page_url, 'form_url': action}
    preferred = candidates.get(page_url, {})
    cookie_file = preferred.get('cookie_file') or next((item['cookie_file'] for item in candidates.values()
                                                        if item.get('cookie_file')), None)
    params = {**arguments, 'cookie_file': cookie_file}
    try:
        payload = json.dumps(params, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Dữ liệu phải biểu diễn được bằng JSON hợp lệ.'}
    if len(payload.encode('utf-8')) > 48_000:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Dữ liệu form vượt 48 kB.'}
    helper = str(PurePosixPath(web_helper) / 'task_web.py')
    command = shlex.join(['python3', '-X', 'utf8', '-c', WEB_WRITE_ENTRYPOINT, helper, payload])
    try:
        result = await exec_in_container(environment, command, 35)
    except TimeoutError:
        return {'ok': False, 'error': 'timeout', 'message': 'Đọc lại trạng thái đã lưu trước khi thử lại thao tác.'}
    stdout, receipts = web_write_receipts(getattr(result, 'stdout', '') or '')
    stderr, error_receipts = web_write_receipts(getattr(result, 'stderr', '') or '')
    receipts.extend(error_receipts)
    parsed = {'ok': False, 'error': 'write_failed',
              'message': (stderr or stdout or 'Đọc lại trạng thái ứng dụng.')[-500:]}
    if result.return_code == 0 and stdout:
        try:
            reported = json.loads(stdout)
        except ValueError:
            pass
        else:
            if isinstance(reported, dict):
                parsed = reported
    if receipts:
        parsed['http_write_responses'] = {'total': len(receipts), 'sample': receipts[:8]}
    if not json_request and parsed.get('ok') and parsed.get('forms') and web_sources is not None:
        final_url = parsed.get('url', '')
        try:
            same_origin = web_origin(final_url) == origin
        except (TypeError, ValueError):
            same_origin = False
        if same_origin:
            web_sources[final_url] = {**web_sources.get(final_url, {}), 'cookie_file': cookie_file,
                                      'forms': parsed['forms']}
    return parsed


def json_tool_for(outputs, requirements=None):
    if len(outputs) != 1:
        return JSON_TOOL
    function = JSON_TOOL["function"]
    parameters = function["parameters"]
    shape = (requirements or {}).get(outputs[0], ())
    contract = ''
    if isinstance(shape, dict):
        mapping = f"result[{shape['container_key']!r}]" if 'container_key' in shape else 'result'
        contract = (f" {mapping} lấy mã thực tế với tiền tố {shape['key_prefix']!r} làm khóa, "
                    f"mỗi giá trị có các trường {shape['entry_fields']}.")
    elif shape:
        contract = f" result là đối tượng có các khóa {list(shape)}."
    return {"type": "function", "function": {
        **function, "description": f"Ghi tệp đích {outputs[0]}. " + function["description"] + contract,
        "parameters": {**parameters, "properties": {name: schema for name, schema in parameters["properties"].items()
                                                    if name != "path"},
                       "required": ["script"]},
    }}


def output_writer_tool_for(outputs):
    return {
        "type": "function",
        "function": {
            **SHELL_TOOL["function"],
            "name": "write_outputs",
            "description": (
                f"Chạy Bash hoặc Python để ghi các tệp đích {list(outputs)} từ dữ liệu đã kiểm tra. "
                "Triển khai quy tắc còn lại, lưu kết quả thực, sau đó mở lại kiểm tra định dạng và số bản ghi. "
                "Công cụ trả lỗi nếu tệp bắt buộc còn thiếu. Nếu script lỗi, sửa và chạy lại script_path "
                "sau khi xác nhận thao tác nào đã thành công."
            ),
        },
    }


def rules_tool_for(keys):
    return {
        "type": "function",
        "function": {
            "name": "record_rules",
            "description": (
                "Lập đặc tả thực thi ngắn từ đề và tài liệu đã đọc. Với từng khóa đích, liệt kê nguồn, "
                "công thức và những trường hợp biên cần áp dụng. Ghi riêng các bộ lọc của từng khóa; "
                "với quy tắc có nhiều nhánh, mô tả hành vi ở từng nhánh."
            ),
            "parameters": {
                "type": "object",
                "properties": {key: {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 8}
                               for key in keys},
                "required": list(keys),
                "additionalProperties": False,
            },
        },
    }


def is_web_write_attempt(name, arguments):
    if name in {'submit_web_form', 'submit_web_json', 'update_web_state'}:
        return True
    code = arguments.get('script' if name == 'build_json' else 'command')
    if name not in {'run_shell', 'write_outputs', 'build_json'} or not isinstance(code, str):
        return False
    code = code.replace('\\\n', ' ')
    calls_web_helper = re.search(r'\b(?:fetch_json|fetch_page|Request)\s*\(', code)
    sets_write_method = re.search(r'\bmethod\s*=\s*["\'](?:POST|PUT|PATCH|DELETE)["\']', code, re.I)
    return bool(calls_web_helper and sets_write_method or re.search(
        r'''\bcurl\b[^\n;&|]*?(?:(?:-X\s*|--request[=\s]+)["']?(?:POST|PUT|PATCH|DELETE)\b|'''
        r'''\s(?:-d|--data(?:-raw|-binary|-urlencode)?|--json|-F|--form)(?:[=\s]|["']))'''
        r'''|\bsubmit_form\s*\(|\b(?:requests|client|session)\.(?:post|put|patch|delete)\s*\(''',
        code, re.IGNORECASE,
    ))


async def save_web_plan(environment, arguments, *, mail_labels=(), mail_day=None, mail_scope=None,
                        web_helper='', web_sources=None):
    changes, checks = arguments.get('changes'), arguments.get('checks')
    pending = arguments.get('pending', [])

    def has_text(value, max_length):
        return isinstance(value, str) and 0 < len(value.strip()) <= max_length and '\x00' not in value

    keys = {'source_key', 'action', 'values', 'basis'}
    if (arguments.keys() - {'changes', 'checks', 'pending'} or not isinstance(changes, list) or not 1 <= len(changes) <= 64
            or not isinstance(checks, list) or not 1 <= len(checks) <= 16 or not all(has_text(check, 600) for check in checks)
            or not isinstance(pending, list) or len(pending) > 16 or not all(has_text(item, 600) for item in pending)
            or any(not isinstance(change, dict) or change.keys() != keys or not isinstance(change['values'], dict)
                   or not has_text(change['source_key'], 160)
                   or not has_text(change['action'], 160) or not has_text(change['basis'], 1200) for change in changes)):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần ghi thao tác, dữ liệu gửi, căn cứ và các điều kiện đã kiểm.'}
    if pending:
        return {'ok': False, 'error': 'plan_incomplete', 'pending': pending,
                'message': 'Kiểm các mục còn thiếu rồi gửi lại kế hoạch đã hoàn chỉnh trước khi ghi lên ứng dụng.'}
    if any(not change['values'] for change in changes):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Các thao tác đã lên kế hoạch phải có giá trị để gửi. Ghi mục bị loại trong checks.'}
    identifiers = {(change['source_key'].strip(), change['action'].strip()) for change in changes}
    if len(identifiers) != len(changes):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Mỗi khóa nguồn và thao tác chỉ xuất hiện một lần.'}
    if mail_labels:
        changes = [{**change, 'values': line_delimited_mail_fields(change['values'], mail_labels)} for change in changes]
        arguments = {**arguments, 'changes': changes}
    mail_issues = [{'source_key': change['source_key'], **issues} for change in changes
                   if (issues := mail_field_issues(change['values'], mail_labels))]
    if mail_issues:
        return {
            'ok': False, 'error': 'invalid_mail_fields', 'changes': mail_issues,
            'message': 'Sửa thư trong kế hoạch và đặt từng nhãn bắt buộc trên một dòng riêng có giá trị.',
        }
    replies = []
    if mail_day:
        for change in changes:
            fields = web_field_names(change['values'])
            recipient = next((fields[key] for key in ('to', 'recipient', 'to_addr', 'den', 'nguoi_nhan')
                              if isinstance(fields.get(key), str)), None)
            reply_to = next((fields[key] for key in ('inreplyto', 'in_reply_to', 'tra_loi')
                             if isinstance(fields.get(key), str)), None)
            if recipient and reply_to:
                replies.append({'source_key': change['source_key'], 'recipient': recipient, 'reply_to': reply_to})
    missing = []
    if mail_scope:
        covered = ' '.join(checks).casefold()
        recipients = {reply['recipient'].strip().casefold() for reply in replies}
        for sender, message in mail_scope.items():
            reference = re.escape(message['id'].casefold())
            if sender not in recipients and not re.search(rf'(?<![\w-]){reference}(?![\w-])', covered):
                missing.append({'sender': sender, **message})
        if missing:
            outdated = []
            for reply in replies:
                sender = reply['recipient'].strip().casefold()
                latest = mail_scope.get(sender)
                if latest and reply['reply_to'] not in latest.get('tied_ids', [latest['id']]):
                    outdated.append({**reply, 'later_messages': latest.get('tied_ids', [latest['id']])})
            return {
                'ok': False, 'error': 'mail_scope_incomplete', 'missing': missing, 'outdated_replies': outdated,
                'message': 'Mở các thư còn thiếu và các thư mới hơn trong outdated_replies. '
                           'Thêm phản hồi cho trường hợp cần gửi, hoặc nêu mã thư mới nhất và lý do bỏ qua trong checks. '
                           'Kiểm cả yêu cầu có dữ liệu ngay trong thân thư.',
            }
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Kế hoạch phải là JSON hợp lệ.'}
    if len(payload.encode('utf-8')) > 40_000:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Kế hoạch vượt 40 kB.'}
    if replies and web_helper and web_sources:
        paths = list(dict.fromkeys(source[key] for source in web_sources.values()
                                   for key in ('data_path', 'json_path') if source.get(key)))[-64:]
        helper = str(PurePosixPath(web_helper) / 'task_web.py')
        program = (
            "import json,runpy,sys\n"
            "check = runpy.run_path(sys.argv[1])['recent_reply_issues']\n"
            "print(json.dumps(check(*json.loads(sys.argv[2]))[:8], ensure_ascii=False))"
        )
        command = shlex.join(['python3', '-X', 'utf8', '-c', program, helper, json.dumps([mail_day, paths, replies])])
        checked = await run_shell(environment, {'command': command, 'timeout_sec': 12})
        if checked.get('ok'):
            try:
                outdated = json.loads(checked['stdout'])
            except (KeyError, ValueError):
                outdated = None
            if outdated:
                return {
                    'ok': False, 'error': 'outdated_mail_reply', 'changes': outdated,
                    'message': 'Đọc thư mới hơn cùng khách, kiểm lại có yêu cầu lập đơn hay chỉ báo giá rồi sửa kế hoạch.',
                }
    command = shlex.join(['python3', '-X', 'utf8', '-c', SAVE_IMAGE_TEXT, payload, 'web-plan-'])
    result = await run_shell(environment, {'command': command, 'timeout_sec': 12})
    if result.get('ok'):
        try:
            return {'ok': True, 'path': json.loads(result['stdout'])['path'], 'change_count': len(changes)}
        except (ValueError, TypeError, KeyError):
            return {'ok': False, 'error': 'write_failed', 'message': 'Không tìm thấy đường dẫn kế hoạch đã lưu.'}
    return result


async def run_tool(environment, function, *, expected_outputs=(), json_outputs=(), json_requirements=None,
                   web_helper="", web_sources=None, remote_desktop=None, observed_image_paths=None, mail_labels=(),
                   web_plan_required=False, web_plan_path=None, mail_plan_day=None, prefetched_web_batch=None,
                   observed_web_batches=None):
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {"ok": False, "error": "invalid_arguments", "message": "Tham số phải là đối tượng JSON hợp lệ."}
    if web_plan_required and is_web_write_attempt(function.name, arguments):
        return arguments, {'ok': False, 'error': 'web_plan_required',
                           'message': 'Chưa gửi thao tác. Tính và gọi record_web_plan trước, rồi dùng kế hoạch ở lượt sau.'}
    if function.name == 'record_web_plan':
        batch = (prefetched_web_batch or {}).get('result', {}).get('inbox_batch', {})
        mail_scope = (batch.get('attachment_index', {}).get('mail_timeline', {}).get('latest_by_sender')
                      if mail_plan_day else None)
        return arguments, await save_web_plan(environment, arguments, mail_labels=mail_labels, mail_day=mail_plan_day,
                                              mail_scope=mail_scope, web_helper=web_helper, web_sources=web_sources)
    if function.name == "run_shell":
        return arguments, await run_shell(environment, arguments)
    if function.name in ('submit_web_form', 'submit_web_json'):
        return arguments, await submit_web(environment, function.name, arguments, web_helper, web_sources,
                                           mail_labels=mail_labels)
    if function.name == 'read_web_rows':
        if prefetched_web_batch and (saved := read_prefetched_web_rows(arguments, prefetched_web_batch)) is not None:
            if saved.get('ok') and arguments.get('row_indices'):
                if evidence := await selected_mail_evidence(environment, saved):
                    saved['mail_evidence'] = evidence
            return arguments, saved
        path = arguments.get('data_path')
        if isinstance(path, str) and (batch := (observed_web_batches or {}).get(path)):
            saved = read_prefetched_web_rows(arguments, batch)
            if saved is not None:
                return arguments, saved
        return arguments, await read_web_rows(environment, arguments, web_sources)
    if function.name == "view_remote_screen" and remote_desktop:
        return arguments, await run_remote_screen(environment, remote_desktop, arguments)
    if function.name == "record_image_text":
        sources = arguments.get("sources")
        if (set(arguments) != {"sources"} or not isinstance(sources, list) or not 1 <= len(sources) <= 4
                or any(not isinstance(source, dict) or set(source) != {"path", "text"}
                       or not isinstance(source["path"], str) or not 1 <= len(source["path"]) <= 1024
                       or not isinstance(source["text"], str) or len(source["text"]) > 6000 or not source["text"].strip()
                       for source in sources)):
            return arguments, {"ok": False, "error": "invalid_arguments", "message": "Cần 1–4 ảnh có đường dẫn và nội dung."}
        if observed_image_paths is not None:
            unseen = [source["path"] for source in sources if source["path"] not in observed_image_paths]
            if unseen:
                return arguments, {"ok": False, "error": "unobserved_source", "paths": unseen,
                                   "message": "Dùng view_image mở nguồn này trước khi lưu bản chép."}
        command = shlex.join(["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, json.dumps(sources)])
        result = await run_shell(environment, {"command": command, "timeout_sec": 20})
        if result["ok"]:
            try:
                result["path"] = json.loads(result["stdout"])["path"]
            except (ValueError, TypeError, KeyError):
                result.update(ok=False, error="write_failed", message="Không xác nhận được tệp ghi nhận ảnh.")
        return arguments, result
    if function.name == "write_outputs" and expected_outputs:
        result = await run_shell(environment, arguments, save_script=True)
        if result["ok"]:
            output_checks = await check_outputs(environment, expected_outputs, json_requirements)
            result["output_checks"] = output_checks
            if any(entry["status"] != "ok" for entry in output_checks):
                result.update(ok=False, error="output_incomplete",
                              message="Script phải ghi các tệp đích. Đọc trạng thái từng tệp và sửa nguyên nhân.")
        return arguments, result
    if function.name == "record_rules" and len(json_outputs) == 1:
        keys = (json_requirements or {}).get(json_outputs[0], ())
        if isinstance(keys, dict):
            keys = ()
        normalized = {key: [rules] if isinstance(rules, str) else rules for key, rules in arguments.items()}
        if keys and set(arguments) == set(keys) and all(
            isinstance(rules, list) and 1 <= len(rules) <= 8
            and all(isinstance(rule, str) and 0 < len(rule.strip()) <= 700 for rule in rules)
            for rules in normalized.values()
        ):
            return arguments, {"ok": True, "rules": normalized}
        return arguments, {"ok": False, "error": "invalid_arguments", "message": f"Nêu quy tắc cho từng khóa {list(keys)}."}
    if function.name in {"build_json", "update_web_state"}:
        updating = function.name == "update_web_state"
        if updating and (not web_helper or len(json_outputs) != 1 or "path" in arguments):
            return arguments, {"ok": False, "error": "invalid_arguments",
                               "message": "Cần báo cáo JSON duy nhất đã lưu và nguồn ứng dụng đã đọc."}
        if updating and "report" in arguments:
            # Some completions pass the preloaded variable as a tool argument.
            # The validated file in the container is the only source for it.
            arguments = {key: value for key, value in arguments.items() if key != "report"}
        path = arguments.get("path", json_outputs[0] if len(json_outputs) == 1 else None)
        script = arguments.get("script")
        seconds = arguments.get("timeout_sec", 90)
        if updating and type(seconds) is int and 90 < seconds <= 120:
            seconds = 90
            arguments = {**arguments, "timeout_sec": seconds}
        if (path not in json_outputs or not isinstance(script, str) or not script.strip()
                or len(script) > 30_000 or "\x00" in script or set(arguments) - {"path", "script", "timeout_sec"}):
            return arguments, {
                "ok": False, "error": "invalid_arguments",
                "message": ("Truyền script Python. Biến report được đọc từ tệp đã lưu trước khi chạy."
                            if updating else f"Cần script hợp lệ gán biến result cho tệp đích trong {list(json_outputs)}."),
            }
        if type(seconds) is not int or not 1 <= seconds <= 90:
            return arguments, {"ok": False, "error": "invalid_arguments", "message": "timeout_sec phải từ 1 đến 90."}
        keys = (json_requirements or {}).get(path, ())
        program = UPDATE_WEB_STATE if updating else BUILD_JSON
        command_args = ["python3", "-X", "utf8", "-c", program, path, web_helper, script,
                        json.dumps(web_sources or {}), json.dumps(keys)]
        if web_plan_path:
            command_args.append(web_plan_path)
        command = shlex.join(command_args)
        return arguments, await run_shell(environment, {"command": command, "timeout_sec": seconds}, python_source=True)
    if function.name == "read_web":
        arguments = normalize_web_read(arguments, web_sources)
        result = await read_web(environment, arguments)
        if result.get("ok") and not arguments.get("download"):
            result["python_usage"] = (
                f"import sys; sys.path.insert(0, {result['helper_dir']!r}); from task_web import fetch_page, fetch_json, fetch_json_pages, load_web_batch, load_web_records, read_pages, submit_form\n"
                f"page = fetch_page(url, cookie_file={arguments.get('cookie_file')!r})\n"
                "# page là dict giống JSON tại data_path. Dùng page['text'], page['forms'] hoặc page['tables'].\n"
                "# read_pages(urls, cookie_file, directory, download_attachments=True) tải các link tệp cùng origin "
                "vào cùng thư mục tạm (đối số directory là pathlib.Path). Dùng batch_index.path từ kết quả.\n"
                f"page = fetch_page(form_url, cookie_file={arguments.get('cookie_file')!r}, method='POST', data=fields)\n"
                "# fields là dict hoặc danh sách cặp (tên trường, giá trị). Đọc lại trạng thái với GET trước khi gửi lại.\n"
                "# submit_form(page_url, fields, form_url=form_url, cookie_file=...) giữ trường ẩn của form POST đã chọn.\n"
                "# capture_forms=True giữ form trả về. Nếu có bước xác nhận, đọc page['forms'] rồi gọi submit_form("
                "page['url'], fields, form_url=action, captured_page=page['captured_page'], cookie_file=...).\n"
                "# POST giống hệt có phản hồi trước được dùng lại. Chỉ đặt allow_repeat=True khi đã kiểm tra "
                "trạng thái và quy trình cần gửi thao tác đó thêm một lần.\n"
                f"data = fetch_json(api_url, cookie_file={arguments.get('cookie_file')!r})\n"
                "# fetch_json_pages(api_url, cookie_file=..., rows_key='items', next_key='nextOffset', cursor_key='offset') đọc hết các trang.\n"
                "# Gửi JSON theo giao diện đã kiểm tra với fetch_json(api_url, cookie_file=..., method='POST', body=payload)."
            )
        return arguments, result
    if function.name in FILE_TOOL_PARAMETERS:
        result = await run_file_tool(environment, function.name, arguments)
        try:
            observation = json.loads(result)
        except ValueError:
            return arguments, {"ok": False, "error": "read_failed", "message": "Công cụ đọc trả dữ liệu JSON không hợp lệ."}
        if function.name == "read_table" and observation.get("sheets"):
            observation["python_usage"] = (
                "Khi đọc sheet thành công, có thể dùng openpyxl ngay với python3 trong run_shell hoặc build_json."
            )
        return arguments, observation
    return arguments, {"ok": False, "error": "unknown_tool", "message": "Công cụ không được hỗ trợ."}


def output_paths(instruction):
    files = []
    for match in OUTPUT_PATH.finditer(instruction):
        quoted, bare = match.groups()
        name = quoted or bare.rstrip(".?!:")
        if name.endswith("/") or any(char in name for char in "*?[]{}\\`\x00"):
            continue
        path = PurePosixPath(name)
        if path.suffix and ".." not in path.parts:
            files.append(str(path))
    return list(dict.fromkeys(files))


def package_output_path(instruction):
    paths = {str(PurePosixPath(match[1])) for match in PACKAGE_PATH.finditer(instruction)
             if not set(PurePosixPath(match[1]).parts) & {'..', '.'}}
    return paths.pop() if len(paths) == 1 else None


def document_package_catalog(result):
    if result.get('format') != 'pdf' or result.get('ocr'):
        return {}
    if result.get('page', 1) != 1 or result.get('next_page') or result.get('next_line'):
        return {}
    lines = result.get('lines', [])
    for index, line in enumerate(lines):
        if PACKAGE_HEADER.search(line):
            rows = (PACKAGE_ROW.fullmatch(candidate) for candidate in lines[index + 1:index + 65])
            catalog = {match[1]: match[2] for match in rows if match}
            return catalog if len(catalog) >= 2 else {}
    return {}


def package_report_code_fields(instruction, path):
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(r'\r?\n[ \t]*\r?\n', instruction[:match.start()].rstrip())[-1]
        if path in preceding:
            return re.findall(r'"([\w]+)"\s*:\s*\[\s*"<mã(?: loại)?>"\s*(?:,\s*\.\.\.)?\s*\]',
                              match[1], flags=re.I)
    return []


def template_entry_types(template, fields):
    enums = {}
    dates = {}
    for field in fields:
        start = re.search(rf'"{re.escape(field)}"\s*:\s*', template)
        if start is None:
            continue
        token = JSON_TEMPLATE_TOKEN.match(template, start.end())
        if token is None:
            continue
        try:
            options = [json.loads(value) for value in re.findall(JSON_TEMPLATE_VALUE, token[0])]
        except ValueError:
            continue
        if 'YYYY-MM-DD' in options and all(value is None or value == 'YYYY-MM-DD' for value in options):
            dates[field] = None in options
        elif token['choices']:
            enums[field] = options
    return {name: values for name, values in (('entry_enums', enums), ('entry_dates', dates)) if values}


def json_output_requirements(instruction, outputs, *, dynamic_maps=False):
    """Recognize an explicit key list or an adjacent fenced JSON template."""
    requirements = {}
    for paragraph in re.split(r"\r?\n\s*\r?\n", instruction):
        paths = [path for path in outputs if path in paragraph]
        matches = KEY_LIST.findall(paragraph)
        if len(paths) == len(matches) == 1:
            requirements[paths[0]] = tuple(re.findall(r"`([^`]+)`", matches[0]))
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(r"\r?\n[ \t]*\r?\n", instruction[:match.start()].rstrip())[-1]
        paths = [path for path in outputs if path in preceding]
        if len(paths) != 1 or paths[0] in requirements:
            continue
        def json_token(token):
            if token['ellipsis']:
                return ''
            return 'null' if token['choices'] or token['value'].startswith('<') else token['value']

        template = JSON_TEMPLATE_TOKEN.sub(json_token, match[1])
        try:
            schema = json.loads(template)
        except ValueError:
            continue
        if not isinstance(schema, dict) or not schema:
            continue
        if dynamic_maps and len(schema) == 1:
            key, example = next(iter(schema.items()))
            container = None
            if '...' not in key and isinstance(example, dict) and len(example) == 1:
                container = key
                key, example = next(iter(example.items()))
            marker = re.fullmatch(r'([A-Z][A-Z0-9_-]*-)\.\.\.', key)
            if marker and isinstance(example, dict) and example and all(
                re.fullmatch(r'[a-zA-Z_]\w*', field) for field in example
            ):
                requirements[paths[0]] = {'key_prefix': marker[1], 'entry_fields': list(example)}
                if container is not None:
                    requirements[paths[0]]['container_key'] = container
                requirements[paths[0]].update(template_entry_types(match[1], example))
                continue
        if all('...' not in key and not key.startswith('<') for key in schema):
            requirements[paths[0]] = tuple(schema)
    return requirements


async def check_outputs(environment, paths, requirements=None):
    try:
        command = shlex.join(["python3", "-X", "utf8", "-c", CHECK_OUTPUTS, json.dumps(requirements or {}), *paths])
        result = await exec_in_container(environment, command, 8)
        if result.return_code == 0:
            return json.loads(result.stdout)
    except (TimeoutError, ValueError):
        pass
    return [{"path": path, "status": "check_unavailable"} for path in paths]
