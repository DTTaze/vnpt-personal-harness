"""Run and validate agent operations inside the Harbor task container."""

import json
import re
import shlex
from pathlib import PurePosixPath

from .file_tools import FILE_TOOL_PROPERTIES, FILE_TOOLS, run_file_tool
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
            "GET tối đa 4 trang web của nhiệm vụ trong một lượt, trả link, tiêu đề bảng, số hàng và mẫu. "
            "Có thể truyền tệp cookie từ đề. Toàn bộ bảng được parse và lưu vào data_path trong container: "
            "JSON có tables, mỗi bảng có headers, rows và row_links thẳng hàng. "
            "Dùng dữ liệu này hoặc hàm task_web.fetch_page để xử lý hàng loạt trong run_shell."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
                "cookie_file": {"type": "string", "description": "Đường dẫn tệp chứa Cookie nếu đề cung cấp."},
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
            "cùng origin. Kết quả có tables, mỗi bảng có headers, rows và row_links. "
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
    result = runpy.run_path(str(helper))['read_pages'](arguments['urls'], arguments.get('cookie_file'), directory)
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
    from task_web import fetch_page, origin
    sources = json.loads(sys.argv[4])
    cookies = {origin(url): source['cookie_file'] for url, source in sources.items() if source['cookie_file']}

    def load_page(url):
        if url in sources:
            return json.loads(Path(sources[url]['data_path']).read_text(encoding='utf-8'))
        return fetch_page(url, cookie_file=cookies.get(origin(url)))

    namespace['fetch_page'] = fetch_page
    namespace['load_page'] = load_page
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

# Only concrete file paths in the task's output directory are checked automatically.
OUTPUT_PATH = re.compile(r"`(/app/output/[^`\r\n]+)`|(/app/output/[^\s`'\"<>|,;()]+)")
KEY_LIST = re.compile(r"(?:\bkhóa|\bkeys?)\s*\(\s*(`[^`\r\n]+`(?:\s*,\s*`[^`\r\n]+`)+)\s*\)", re.IGNORECASE)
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
                stream.read(1)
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


async def run_shell(environment, arguments):
    command = arguments.get("command")
    timeout_sec = arguments.get("timeout_sec", 60)
    if (not isinstance(command, str) or not command.strip() or "\x00" in command
            or set(arguments) - {"command", "timeout_sec"}):
        return {"ok": False, "error": "invalid_arguments", "message": "command phải là script Bash hợp lệ."}
    if type(timeout_sec) is not int or not 1 <= timeout_sec <= 120:
        return {"ok": False, "error": "invalid_arguments", "message": "timeout_sec phải từ 1 đến 120."}
    try:
        result = await environment.exec(command, timeout_sec=timeout_sec)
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
        set(arguments) - {"urls", "cookie_file"}
        or not isinstance(urls, list) or not 1 <= len(urls) <= 4
        or any(not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls)
        or not isinstance(cookie_file, str) or len(cookie_file) > 1024 or "\x00" in cookie_file
    ):
        return {"ok": False, "error": "invalid_arguments", "message": "Cần 1–4 URL HTTP(S) và cookie_file tùy chọn."}
    command = shlex.join(["python3", "-X", "utf8", "-c", WEB_ENTRYPOINT, WEB_READER_PROGRAM, json.dumps(arguments)])
    try:
        result = await environment.exec(command, timeout_sec=60)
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


async def run_tool(environment, function, *, json_outputs=(), json_requirements=None, web_helper="", web_sources=None):
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {"ok": False, "error": "invalid_arguments", "message": "Tham số phải là đối tượng JSON hợp lệ."}
    if function.name == "run_shell":
        return arguments, await run_shell(environment, arguments)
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
        if result.get("ok"):
            result["python_usage"] = (
                f"import sys; sys.path.insert(0, {result['helper_dir']!r}); from task_web import fetch_page\n"
                f"page = fetch_page(url, cookie_file={arguments.get('cookie_file')!r})\n"
                "# cookie_file là đường dẫn chuỗi; page có cùng cấu trúc với JSON ở data_path"
            )
        return arguments, result
    if function.name in FILE_TOOL_PROPERTIES:
        result = await run_file_tool(environment, function.name, arguments)
        try:
            return arguments, json.loads(result)
        except ValueError:
            return arguments, {"ok": False, "error": "read_failed", "message": "Công cụ đọc trả dữ liệu JSON không hợp lệ."}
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
    """Recognize an explicit list of keys next to a JSON output path in the task."""
    requirements = {}
    for paragraph in re.split(r"\r?\n\s*\r?\n", instruction):
        paths = [path for path in outputs if path in paragraph]
        matches = KEY_LIST.findall(paragraph)
        if len(paths) == len(matches) == 1:
            requirements[paths[0]] = tuple(re.findall(r"`([^`]+)`", matches[0]))
    return requirements


async def check_outputs(environment, paths, requirements=None):
    try:
        command = shlex.join(["python3", "-X", "utf8", "-c", CHECK_OUTPUTS, json.dumps(requirements or {}), *paths])
        result = await environment.exec(command, timeout_sec=8)
        if result.return_code == 0:
            return json.loads(result.stdout)
    except (TimeoutError, ValueError):
        pass
    return [{"path": path, "status": "check_unavailable"} for path in paths]
