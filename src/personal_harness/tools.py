"""Model tool schemas and dispatch to the task environment."""

import asyncio
import json
import shlex

from .container_scripts import CAPTURE_SHELL
from .output_progress import MAX_OUTPUT_UPDATES, OUTPUT_RECEIPT_BYTES, output_actions
from .output_reader import (
    MAX_OUTPUT_SECTIONS,
    MAX_RANGE_LINES,
    MAX_SEARCH_KEYWORDS,
    READ_OUTPUT_BYTES,
    capture_progress,
    format_read_results,
    format_search_results,
    prepare_read,
    read_output_command,
    read_output_sections,
    search_output_section,
)
from .shell_output import STDERR_PREVIEW_BYTES, STDOUT_PREVIEW_BYTES, format_shell_output


SHELL_TIMEOUT_SECONDS = 60

OUTPUT_UPDATES = {
    "type": "array", "maxItems": MAX_OUTPUT_UPDATES,
    "description": "Theo dõi từng đầu ra bằng id ổn định. write và check chỉ dùng với run_shell.",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "maxLength": 48},
            "action": {"type": "string", "enum": ["missing", "ready", "write", "check"]},
        },
        "required": ["id", "action"],
        "additionalProperties": False,
    },
}

SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": "Chạy lệnh shell trong container. Văn bản ngắn được trả nguyên văn. "
        "Đầu ra dài hoặc nhị phân trả đường dẫn đến dữ liệu đầy đủ, kèm trích đoạn nếu là văn bản.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}, "outputs": OUTPUT_UPDATES},
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}

READ_OUTPUT_TOOL = {
    "type": "function",
    "function": {
        "name": "read_output",
        "description": "Đọc văn bản đã lưu theo vị trí. Dùng search_output để tìm nội dung.",
        "parameters": {
            "type": "object",
            "properties": {
                "output_id": {"type": "string", "description": "Mã do run_shell trả về."},
                "outputs": OUTPUT_UPDATES,
                "sections": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_OUTPUT_SECTIONS,
                    "items": {
                        "type": "object",
                        "description": f"Dải dòng tối đa {MAX_RANGE_LINES} dòng mỗi trang. "
                        "Để đọc tiếp dùng riêng resume.",
                        "properties": {
                            "stream": {"type": "string", "enum": ["stdout", "stderr"], "default": "stdout"},
                            "resume": {"type": "string", "description": "Mã resume do công cụ trả về."},
                            "reread": {"type": "boolean", "description": "Đọc lại hoặc chủ động đọc tiếp một dòng dài."},
                            "start_line": {
                                "type": "integer", "minimum": 1, "default": 1,
                                "description": "Dòng bắt đầu đọc.",
                            },
                            "end_line": {"type": "integer", "minimum": 1},
                            "start_column": {
                                "type": "integer", "minimum": 1, "default": 1,
                                "description": "Vị trí ký tự trên dòng đầu, lấy từ next_column khi đọc tiếp.",
                            },
                        },
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["output_id", "sections"],
            "additionalProperties": False,
        },
    },
}

SEARCH_OUTPUT_TOOL = {
    "type": "function",
    "function": {
        "name": "search_output",
        "description": "Tìm nhiều từ khóa nguyên văn trong cùng một output đã lưu. "
        "Trả số lần khớp, vị trí dòng:cột và trích đoạn ngắn theo thứ tự từ khóa.",
        "parameters": {
            "type": "object",
            "properties": {
                "output_id": {"type": "string"},
                "outputs": OUTPUT_UPDATES,
                "stream": {"type": "string", "enum": ["stdout", "stderr"], "default": "stdout"},
                "keywords": {
                    "type": "array", "minItems": 1, "maxItems": MAX_SEARCH_KEYWORDS,
                    "items": {"type": "string", "minLength": 1, "maxLength": 128},
                },
            },
            "required": ["output_id", "keywords"],
            "additionalProperties": False,
        },
    },
}


async def run_tool(environment, call, deadline, captures):
    name = call.function.name
    if name not in ("run_shell", "read_output", "search_output"):
        return {}, "Dùng công cụ run_shell, read_output hoặc search_output.", None
    try:
        arguments = json.loads(call.function.arguments)
    except ValueError:
        return {}, "Hãy gửi tham số JSON hợp lệ cho công cụ.", None
    if not isinstance(arguments, dict):
        return {}, "Tham số công cụ phải là một đối tượng JSON.", None

    if name == "read_output":
        try:
            capture, sections = read_output_sections(arguments, captures)
        except ValueError as error:
            return arguments, str(error), None
        reads = [(spec["stream"], *prepare_read(capture, spec, reread)) for spec, reread in sections]
        pending = [spec for _, _, spec, _ in reads if spec is not None]
        if not pending:
            output, statuses = format_read_results(capture, reads, [])
            return arguments, output, statuses
        budget = READ_OUTPUT_BYTES * len(pending) // len(reads)
        command = read_output_command(capture, pending, budget)
    elif name == "search_output":
        try:
            capture, spec = search_output_section(arguments, captures)
        except ValueError as error:
            return arguments, str(error), None
        pending = [spec]
        command = read_output_command(capture, pending, READ_OUTPUT_BYTES)
    else:
        command = arguments.get("command")
        if not isinstance(command, str) or not command.strip() or len(command) > 16000 or "\x00" in command:
            return arguments, "command phải là chuỗi lệnh hợp lệ, dài tối đa 16000 ký tự.", None
        actions = output_actions(arguments, name)
        receipt_bytes = OUTPUT_RECEIPT_BYTES if any(action in ("write", "check") for action in actions.values()) else 0
        command = shlex.join((
            "bash", "-c", CAPTURE_SHELL, "--", command, str(STDOUT_PREVIEW_BYTES), str(STDERR_PREVIEW_BYTES),
            str(receipt_bytes),
        ))

    remaining = deadline - asyncio.get_running_loop().time()
    timeout = min(SHELL_TIMEOUT_SECONDS, int(remaining))
    if timeout < 1:
        return arguments, "Đã hết thời gian chạy lệnh.", None
    try:
        async with asyncio.timeout(timeout):
            result = await environment.exec(command, timeout_sec=timeout)
    except TimeoutError:
        if name != "run_shell":
            return arguments, "Đọc đầu ra hết thời gian chờ. Hãy lọc nguồn đã lưu trong container.", None
        return arguments, "Lệnh hết thời gian chờ. Hãy kiểm tra trạng thái trước khi ghi lại.", None
    except (OSError, RuntimeError) as error:
        return arguments, f"Chạy lệnh thất bại ({type(error).__name__}).", None

    if name != "run_shell":
        if result.return_code == 0:
            try:
                sections = json.loads(result.stdout or "")
            except ValueError:
                return arguments, f"Không đọc được kết quả từ {name}.", None
            if (not isinstance(sections, list) or len(sections) != len(pending)
                    or not all(isinstance(section, dict) for section in sections)):
                return arguments, f"Không đọc được kết quả từ {name}.", None
            if name == "search_output":
                output, statuses = format_search_results(capture, spec["stream"], sections[0])
            else:
                output, statuses = format_read_results(capture, reads, sections)
            return arguments, output, statuses
        return arguments, f"Đọc đầu ra thất bại. {(result.stderr or '')[:256]}", None

    output, output_stats = format_shell_output(result)
    if output_stats["mode"] == "summary":
        captures[output_stats["output_id"]] = capture_progress(output_stats)
    return arguments, output, output_stats
