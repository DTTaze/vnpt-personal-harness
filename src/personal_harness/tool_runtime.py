"""Run and validate agent operations inside the Harbor task container."""

import json
import re
import shlex
from pathlib import PurePosixPath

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
            "GET tối đa 8 URL của nhiệm vụ; trả văn bản, link, form (URL, phương thức, tên trường) và mẫu bảng. "
            "Nếu URL trả JSON, đọc mẫu và dùng json_path để xử lý toàn bộ dữ liệu trong container. "
            "Truyền cookie_file của đề. Dùng download=true cho URL tệp đính kèm rồi đọc file_path bằng công cụ tệp. "
            "Toàn bộ trang đã parse lưu tại data_path; mỗi bảng có headers, rows và row_links thẳng hàng. "
            "Nếu trang chia bảng theo tiêu đề, heading giữ tiêu đề đứng trước bảng để lọc đúng phạm vi. "
            "HTML gốc để đọc action và giá trị form nằm tại html_path trong container. "
            "Cột bảng có ô nhập liệu trả giá trị đang hiển thị. Nếu ứng dụng tải dữ liệu qua JavaScript, "
            "scripts liệt kê tài nguyên cùng origin được trang sử dụng. inspect_scripts=true đọc tối đa hai script "
            "trong trang động, trả đường dẫn tệp và dòng chứa đường dẫn yêu cầu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 8},
                "cookie_file": {"type": "string", "description": "Đường dẫn tệp chứa Cookie nếu đề cung cấp."},
                "download": {"type": "boolean", "description": "Lưu tệp đính kèm vào /tmp và trả file_path."},
                "inspect_scripts": {"type": "boolean", "description": "Tóm tắt các đường dẫn trong JavaScript cùng origin của trang động."},
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
}
JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "build_json",
        "description": (
            "Nộp tệp JSON theo đề. Chạy script Python và ghi biến result do script gán vào tệp đích. "
            "Sau read_web, có thể gọi load_page(url) để dùng bảng đã tải hoặc lấy trang chi tiết với cookie "
            "cùng origin. Kết quả có tables, mỗi bảng có headers, rows và row_links. Với API JSON dùng "
            "load_json(url) cho dữ liệu đã tải và fetch_json(url) cho trạng thái hiện tại. "
            "Dùng một script cho toàn bộ kết quả, gồm lọc, nối và kiểm tra số liệu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "maxLength": 30000},
                "path": {"type": "string", "description": "Tệp JSON đích được ghi rõ trong đề."},
            },
            "required": ["script", "path"],
            "additionalProperties": False,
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
    result = runpy.run_path(str(helper))['read_pages'](
        arguments['urls'], arguments.get('cookie_file'), directory, arguments.get('download', False),
        arguments.get('inspect_scripts', False),
    )
except ValueError as error:
    result = {'ok': False, 'error': 'invalid_arguments', 'message': str(error)}
print(json.dumps(result, ensure_ascii=False))
"""

BUILD_JSON = """
import json
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
if not path.resolve().is_relative_to(Path('/app/output').resolve()):
    raise ValueError('Đường dẫn phải nằm trong /app/output.')
namespace = {'__name__': '__main__'}
if sys.argv[2]:
    sys.path.insert(0, sys.argv[2])
    from task_web import fetch_json as _fetch_json, fetch_json_pages as _fetch_json_pages, fetch_page as _fetch_page, origin
    from task_web import submit_form as _submit_form
    sources = json.loads(sys.argv[4])
    cookies = {origin(url): source['cookie_file'] for url, source in sources.items() if source['cookie_file']}

    def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
        return _fetch_page(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, data=data, allow_repeat=allow_repeat)

    def load_page(url):
        saved = sources.get(url, {}).get('data_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_page(url)

    def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False):
        return _fetch_json(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, body=body, allow_repeat=allow_repeat)

    def load_json(url):
        saved = sources.get(url, {}).get('json_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_json(url)

    def fetch_json_pages(url, cookie_file=None, **kwargs):
        return _fetch_json_pages(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)), **kwargs)

    def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False):
        return _submit_form(page_url, fields, form_url=form_url,
                            cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(page_url)),
                            allow_repeat=allow_repeat)

    namespace['fetch_page'] = fetch_page
    namespace['load_page'] = load_page
    namespace['fetch_json'] = fetch_json
    namespace['fetch_json_pages'] = fetch_json_pages
    namespace['load_json'] = load_json
    namespace['submit_form'] = submit_form
exec(compile(sys.argv[3], '<build_json>', 'exec'), namespace)
if 'result' not in namespace:
    raise ValueError('Script phải gán toàn bộ kết quả vào biến result.')
result = namespace['result']
required = json.loads(sys.argv[5])
missing = [key for key in required if not isinstance(result, dict) or key not in result]
if missing:
    raise ValueError(f'Kết quả thiếu khóa theo đề: {missing}')
if required and (unexpected := sorted(set(result) - set(required))):
    raise ValueError(f'Kết quả có khóa ngoài cấu trúc đã khai báo: {unexpected}')
content = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
path.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=path.parent) as directory:
    temporary = Path(directory) / path.name
    temporary.write_text(content + '\\n', encoding='utf-8')
    temporary.replace(path)
print(f'Đã ghi {path}: {content[:2000]}')
"""

SAVE_IMAGE_TEXT = """
import json
import sys
import tempfile

with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix='image-text-',
                                 suffix='.json', delete=False) as stream:
    stream.write(sys.argv[1])
print(json.dumps({'ok': True, 'path': stream.name}))
"""

# Only concrete file paths in the task's output directory are checked automatically.
OUTPUT_PATH = re.compile(r"`(/app/output/[^`\r\n]+)`|(/app/output/[^\s`'\"<>|,;()]+)")
KEY_LIST = re.compile(r"(?:\bkhóa|\bkeys?)\s*\(\s*(`[^`\r\n]+`(?:\s*,\s*`[^`\r\n]+`)+)\s*\)", re.IGNORECASE)
JSON_FENCE = re.compile(r"^[ \t]*```json[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.IGNORECASE | re.MULTILINE | re.DOTALL)
JSON_TEMPLATE_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|<[^<>\r\n]+>')
CHECK_OUTPUTS = """
import json
import sys
from pathlib import Path

results = []
requirements = json.loads(sys.argv[1])
for name in sys.argv[2:]:
    path = Path(name)
    status = 'ok'
    missing = unexpected = []
    try:
        if not path.is_file():
            status = 'missing_file'
        elif path.suffix.lower() == '.json':
            with path.open(encoding='utf-8-sig') as stream:
                content = json.load(stream)
            required = requirements.get(name, [])
            missing = [key for key in required if not isinstance(content, dict) or key not in content]
            if missing:
                status = 'missing_keys'
            elif required and (unexpected := sorted(set(content) - set(required))):
                status = 'unexpected_keys'
        else:
            with path.open('rb') as stream:
                if not stream.read(1):
                    status = 'empty_file'
    except ValueError:
        status = 'invalid_json'
    except OSError:
        status = 'unreadable_file'
    record = {'path': name, 'status': status}
    if missing:
        record['missing_keys'] = missing
    if unexpected:
        record['unexpected_keys'] = unexpected
    results.append(record)
print(json.dumps(results, ensure_ascii=False))
"""


def excerpt(value, limit):
    if len(value) <= limit:
        return value
    tail = limit // 4
    head = limit - tail
    return f"{value[:head]}\n[… đã lược {len(value) - limit} ký tự …]\n{value[-tail:]}"


async def run_shell(environment, arguments, *, save_script=False):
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
    for field, limit in (("stdout", 4000), ("stderr", 1600)):
        value = getattr(result, field) or ""
        if field == "stderr" and "HARNESS_WEB_WRITE=" in value:
            writes = []
            remaining = []
            for line in value.splitlines(keepends=True):
                if line.startswith("HARNESS_WEB_WRITE="):
                    writes.append(line.removeprefix("HARNESS_WEB_WRITE=").strip()[:300])
                else:
                    remaining.append(line)
            if writes:
                output["http_write_responses"] = {"total": len(writes), "sample": writes[:8]}
                value = "".join(remaining)
        if save_script and field == "stdout":
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(r"HARNESS_SCRIPT=/tmp/harness-write-[a-zA-Z0-9]+\.sh", marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        output[field] = excerpt(value, limit)
        output[f"{field}_chars"] = len(value)
        if len(value) > limit:
            truncated.append(field)
    if truncated:
        output["truncated"] = truncated
        output["hint"] = "Parse trong container và chỉ in các trường cần dùng. Với HTML một dòng, head theo dòng vẫn trả cả bảng."
    return output


async def read_web(environment, arguments):
    urls = arguments.get("urls")
    cookie_file = arguments.get("cookie_file", "")
    if (
        set(arguments) - {"urls", "cookie_file", "download", "inspect_scripts"}
        or not isinstance(urls, list) or not 1 <= len(urls) <= 8
        or type(arguments.get("download", False)) is not bool
        or type(arguments.get("inspect_scripts", False)) is not bool
        or any(not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls)
        or not isinstance(cookie_file, str) or len(cookie_file) > 1024 or "\x00" in cookie_file
    ):
        return {"ok": False, "error": "invalid_arguments", "message": "Cần 1–8 URL HTTP(S) và cookie_file tùy chọn."}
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


def json_tool_for(outputs, requirements=None):
    if len(outputs) != 1:
        return JSON_TOOL
    function = JSON_TOOL["function"]
    parameters = function["parameters"]
    keys = (requirements or {}).get(outputs[0], ())
    contract = f" result là đối tượng có các khóa {list(keys)}." if keys else ""
    return {"type": "function", "function": {
        **function, "description": f"Ghi tệp đích {outputs[0]}. " + function["description"] + contract,
        "parameters": {**parameters, "properties": {"script": parameters["properties"]["script"]},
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


async def run_tool(environment, function, *, expected_outputs=(), json_outputs=(), json_requirements=None,
                   web_helper="", web_sources=None, remote_desktop=None, observed_image_paths=None):
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {"ok": False, "error": "invalid_arguments", "message": "Tham số phải là đối tượng JSON hợp lệ."}
    if function.name == "run_shell":
        return arguments, await run_shell(environment, arguments)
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
        normalized = {key: [rules] if isinstance(rules, str) else rules for key, rules in arguments.items()}
        if keys and set(arguments) == set(keys) and all(
            isinstance(rules, list) and 1 <= len(rules) <= 8
            and all(isinstance(rule, str) and 0 < len(rule.strip()) <= 700 for rule in rules)
            for rules in normalized.values()
        ):
            return arguments, {"ok": True, "rules": normalized}
        return arguments, {"ok": False, "error": "invalid_arguments", "message": f"Nêu quy tắc cho từng khóa {list(keys)}."}
    if function.name == "build_json":
        path = arguments.get("path", json_outputs[0] if len(json_outputs) == 1 else None)
        script = arguments.get("script")
        if (path not in json_outputs or not isinstance(script, str) or not script.strip()
                or len(script) > 30_000 or "\x00" in script or set(arguments) - {"path", "script"}):
            return arguments, {
                "ok": False, "error": "invalid_arguments",
                "message": f"Cần script hợp lệ gán biến result cho tệp đích trong {list(json_outputs)}.",
            }
        keys = (json_requirements or {}).get(path, ())
        command = shlex.join(["python3", "-X", "utf8", "-c", BUILD_JSON, path, web_helper, script,
                              json.dumps(web_sources or {}), json.dumps(keys)])
        return arguments, await run_shell(environment, {"command": command, "timeout_sec": 90})
    if function.name == "read_web":
        result = await read_web(environment, arguments)
        if result.get("ok") and not arguments.get("download"):
            result["python_usage"] = (
                f"import sys; sys.path.insert(0, {result['helper_dir']!r}); from task_web import fetch_page, fetch_json, fetch_json_pages, submit_form\n"
                f"page = fetch_page(url, cookie_file={arguments.get('cookie_file')!r})\n"
                "# page là dict giống JSON tại data_path. Dùng page['text'], page['forms'] hoặc page['tables'].\n"
                f"page = fetch_page(form_url, cookie_file={arguments.get('cookie_file')!r}, method='POST', data=fields)\n"
                "# fields là dict hoặc danh sách cặp (tên trường, giá trị). Đọc lại trạng thái với GET trước khi gửi lại.\n"
                "# submit_form(page_url, fields, form_url=form_url, cookie_file=...) giữ trường ẩn của form POST đã chọn.\n"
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


def json_output_requirements(instruction, outputs):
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
        template = JSON_TEMPLATE_TOKEN.sub(
            lambda token: "null" if token[0].startswith("<") else token[0], match[1],
        )
        try:
            schema = json.loads(template)
        except ValueError:
            continue
        if isinstance(schema, dict) and schema:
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
