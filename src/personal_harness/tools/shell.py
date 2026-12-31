"""Run shell commands within the task container and record write evidence."""

import json
import re
import shlex
from enum import Enum

from personal_harness.tools.container import EXCEL_DEPENDENCIES, exec_in_container

MIN_SHELL_TIMEOUT_SECONDS = 1
DEFAULT_SHELL_TIMEOUT_SECONDS = 60
MAX_SHELL_TIMEOUT_SECONDS = 120
SHELL_OUTPUT_LIMITS = {"stdout": 4000, "stderr": 1600}
SAVED_SHELL_SCRIPT = r"HARNESS_SCRIPT=/tmp/harness-write-[a-zA-Z0-9]+\.sh"
SAVED_PYTHON_SCRIPT = r"HARNESS_PYTHON_SCRIPT=/tmp/harness-python-[\w-]+\.py"


class ShellCapture(Enum):
    OUTPUT = "output"
    SAVED_SHELL = "saved_shell"
    SCOPED_WORKBOOK = "scoped_workbook"
    SAVED_PYTHON = "saved_python"

    @property
    def saves_shell_script(self) -> bool:
        return self in (ShellCapture.SAVED_SHELL, ShellCapture.SCOPED_WORKBOOK)

    @property
    def script_marker(self) -> str | None:
        if self.saves_shell_script:
            return SAVED_SHELL_SCRIPT
        if self is ShellCapture.SAVED_PYTHON:
            return SAVED_PYTHON_SCRIPT
        return None


def excerpt(value, limit):
    if len(value) <= limit:
        return value
    tail = limit // 4
    head = limit - tail
    return f"{value[:head]}\n[… đã lược {len(value) - limit} ký tự …]\n{value[-tail:]}"


def web_write_receipts(value):
    writes, replays, remaining = [], [], []
    for line in value.splitlines(keepends=True):
        prefix, _, detail = line.partition("=")
        if prefix == "HARNESS_WEB_WRITE":
            writes.append(detail.strip()[:300])
        elif prefix == "HARNESS_WEB_REPLAY":
            replays.append(detail.strip()[:300])
        else:
            remaining.append(line)
    return "".join(remaining), writes, replays


def web_write_evidence(writes, replays):
    evidence = {}
    if writes:
        evidence["http_write_responses"] = {"total": len(writes), "sample": writes[:8]}
    if replays:
        evidence["http_write_replays"] = {"total": len(replays), "sample": replays[:8]}
        evidence["state_check"] = (
            "Các POST trong http_write_replays đã dùng phản hồi cũ. "
            "Đọc lại trạng thái hiện tại của từng bản ghi đó trước khi tiếp tục."
        )
    return evidence


def with_stock_write_scope(command, scope):
    if scope:
        return (
            f"export VNPT_HARNESS_STOCK_SCOPE={shlex.quote(json.dumps(scope, ensure_ascii=False))}\n{command}"
        )
    return command


async def run_shell(
    environment,
    arguments,
    *,
    capture: ShellCapture = ShellCapture.OUTPUT,
    web_helper="",
    stock_write_scope=None,
):
    command = arguments.get("command")
    timeout_sec = arguments.get("timeout_sec", DEFAULT_SHELL_TIMEOUT_SECONDS)
    if (
        not isinstance(command, str)
        or not command.strip()
        or "\x00" in command
        or set(arguments) - {"command", "timeout_sec"}
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "command phải là script Bash hợp lệ.",
        }
    if (
        type(timeout_sec) is not int
        or not MIN_SHELL_TIMEOUT_SECONDS <= timeout_sec <= MAX_SHELL_TIMEOUT_SECONDS
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "timeout_sec phải từ 1 đến 120.",
        }
    if capture.saves_shell_script:
        command = (
            "script=$(mktemp /tmp/harness-write-XXXXXXXX.sh) || exit 1\n"
            f"printf '%s\\n' {shlex.quote(command)} > \"$script\" || exit 1\n"
            'printf "HARNESS_SCRIPT=%s\\n" "$script"\n'
            'bash "$script"'
        )
    # Reuse the copy installed by read_table in the same container.
    command = (
        f"if [ -d {shlex.quote(EXCEL_DEPENDENCIES)} ]; then\n"
        f'  export PYTHONPATH="{EXCEL_DEPENDENCIES}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f"fi\n{command}"
    )
    if re.fullmatch(r"/tmp/harness-web-[a-zA-Z0-9_-]+", web_helper):
        command = f'export PYTHONPATH="{web_helper}${{PYTHONPATH:+:$PYTHONPATH}}"\n{command}'
    try:
        result = await exec_in_container(
            environment, with_stock_write_scope(command, stock_write_scope), timeout_sec
        )
    except TimeoutError:
        return {
            "ok": False,
            "exit_code": None,
            "error": "timeout",
            "message": "Lệnh hết thời gian chờ. Nếu lệnh có thể đã ghi dữ liệu, kiểm tra trạng thái trước khi thử lại.",
        }

    output = {"ok": result.return_code == 0, "exit_code": result.return_code}
    truncated = []
    writes, replays = [], []
    for field, limit in SHELL_OUTPUT_LIMITS.items():
        value, field_writes, field_replays = web_write_receipts(getattr(result, field) or "")
        writes.extend(field_writes)
        replays.extend(field_replays)
        if field == "stdout" and (pattern := capture.script_marker):
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(pattern, marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        if field == "stdout" and capture is ShellCapture.SCOPED_WORKBOOK:
            stdout, separator, record = value.rstrip().rpartition("\nHARNESS_WORKBOOK_CHECK=")
            if separator:
                try:
                    output["workbook_check"] = json.loads(record)
                except ValueError:
                    pass
                value = stdout
        output[field] = excerpt(value, limit)
        output[f"{field}_chars"] = len(value)
        if len(value) > limit:
            truncated.append(field)
    output.update(web_write_evidence(writes, replays))
    if truncated:
        output["truncated"] = truncated
        output["hint"] = (
            "Parse trong container và chỉ in các trường cần dùng. Với HTML một dòng, head theo dòng vẫn trả cả bảng."
        )
    return output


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
                "timeout_sec": {
                    "type": "integer",
                    "minimum": MIN_SHELL_TIMEOUT_SECONDS,
                    "maximum": MAX_SHELL_TIMEOUT_SECONDS,
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}
