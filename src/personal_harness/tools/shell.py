"""Run a validated Bash request in the task container."""

import re
import shlex

from personal_harness.tools.container import EXCEL_DEPENDENCIES, exec_in_container
from personal_harness.tools.parameters import invalid_arguments
from personal_harness.web.transport.command_output import WebCommandOutput
from personal_harness.web.transport.write_context import with_stock_write_scope

from .shell_output import ShellCapture, shell_observation

MIN_SHELL_TIMEOUT_SECONDS = 1
DEFAULT_SHELL_TIMEOUT_SECONDS = 60
MAX_SHELL_TIMEOUT_SECONDS = 120
_WEB_HELPER_PATH = re.compile(r"/tmp/harness-web-[a-zA-Z0-9_-]+")


async def run_shell(
    environment,
    arguments,
    *,
    capture: ShellCapture = ShellCapture.OUTPUT,
    web_helper: str | None = "",
    stock_write_scope=None,
):
    command = arguments.get("command")
    timeout_seconds = arguments.get("timeout_sec", DEFAULT_SHELL_TIMEOUT_SECONDS)
    if issue := _shell_argument_issue(arguments.keys(), command, timeout_seconds):
        return invalid_arguments(issue)

    command = _shell_command(command, capture, web_helper)
    try:
        result = await exec_in_container(environment, with_stock_write_scope(command, stock_write_scope), timeout_seconds)
    except TimeoutError:
        return {
            "ok": False,
            "exit_code": None,
            "error": "timeout",
            "message": "Lệnh hết thời gian chờ. Nếu lệnh có thể đã ghi dữ liệu, kiểm tra trạng thái trước khi thử lại.",
        }
    return shell_observation(WebCommandOutput.capture(result), capture)


def _shell_argument_issue(keys, command, timeout_seconds) -> str | None:
    if not isinstance(command, str) or not command.strip() or "\x00" in command or keys - {"command", "timeout_sec"}:
        return "command phải là script Bash hợp lệ."
    if (
        type(timeout_seconds) is not int
        or not MIN_SHELL_TIMEOUT_SECONDS <= timeout_seconds <= MAX_SHELL_TIMEOUT_SECONDS
    ):
        return "timeout_sec phải từ 1 đến 120."
    return None


def _shell_command(command: str, capture: ShellCapture, web_helper: str | None) -> str:
    if capture.saves_shell_script:
        command = _save_shell_script(command)
    command = (
        f"if [ -d {shlex.quote(EXCEL_DEPENDENCIES)} ]; then\n"
        f'  export PYTHONPATH="{EXCEL_DEPENDENCIES}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f"fi\n{command}"
    )
    if isinstance(web_helper, str) and _WEB_HELPER_PATH.fullmatch(web_helper):
        command = f'export PYTHONPATH="{web_helper}${{PYTHONPATH:+:$PYTHONPATH}}"\n{command}'
    return command


def _save_shell_script(command: str) -> str:
    return (
        "script=$(mktemp /tmp/harness-write-XXXXXXXX.sh) || exit 1\n"
        f"printf '%s\\n' {shlex.quote(command)} > \"$script\" || exit 1\n"
        'printf "HARNESS_SCRIPT=%s\\n" "$script"\n'
        'bash "$script"'
    )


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
