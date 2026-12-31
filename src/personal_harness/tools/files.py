"""Validate file and screen tool requests at the task-container boundary."""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.x11_arguments import (
    prepare_screen_decisions,
    screen_action_issue,
)
from personal_harness.desktop.interaction.x11_tool_schemas import (
    SCREEN_DECISIONS_TOOL,
    SCREEN_TOOL,
)

from .container import exec_in_container
from .file_schemas import FILE_TOOLS, PDF_INDEX_TOOL, PDF_MATCHES_TOOL, REGION
from .parameters import (
    first_argument_issue,
    has_positive_area,
    invalid_arguments,
    valid_field,
)
from .reader_program.runner import READER_PROGRAM

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

    from .context import ToolRequest

__all__ = [
    "FILE_TOOLS",
    "FILE_TOOL_PARAMETERS",
    "PDF_INDEX_TOOL",
    "PDF_MATCHES_TOOL",
    "REGION",
    "SCREEN_DECISIONS_TOOL",
    "SCREEN_TOOL",
    "execute_file_tool",
    "run_file_tool",
    "valid_field",
]

FILE_TOOL_PARAMETERS = {
    tool["function"]["name"]: tool["function"]["parameters"]
    for tool in [*FILE_TOOLS, SCREEN_TOOL, SCREEN_DECISIONS_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL]
}
_FILE_TOOL_TIMEOUT_SECONDS = 120
_ERROR_DETAIL_LIMIT = 500


async def execute_file_tool(request: ToolRequest) -> tuple[dict, dict]:
    if request.name not in FILE_TOOL_PARAMETERS:
        return request.arguments, {
            "ok": False,
            "error": "unknown_tool",
            "message": "Công cụ không được hỗ trợ.",
        }

    output = await run_file_tool(request.environment, request.name, request.arguments)
    try:
        observation = json.loads(output)
    except ValueError:
        observation = None
    if not isinstance(observation, dict):
        return request.arguments, {
            "ok": False,
            "error": "read_failed",
            "message": "Công cụ đọc trả dữ liệu JSON không hợp lệ.",
        }
    if request.name == "read_table" and observation.get("sheets"):
        observation["python_usage"] = (
            "Khi đọc sheet thành công, có thể dùng openpyxl ngay với python3 trong run_shell hoặc build_json."
        )
    return request.arguments, observation


async def run_file_tool(environment: BaseEnvironment, name: str, arguments: dict) -> str:
    if issue := _argument_issue(name, arguments):
        return json.dumps(invalid_arguments(issue), ensure_ascii=False)
    if name == "apply_screen_decisions":
        arguments, rejection = prepare_screen_decisions(arguments)
        if rejection:
            return json.dumps(rejection, ensure_ascii=False)

    command = shlex.join(["python3", "-X", "utf8", "-c", READER_PROGRAM, name, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, _FILE_TOOL_TIMEOUT_SECONDS)
    except TimeoutError:
        return _reader_error("timeout", "Công cụ đọc tệp vượt thời gian chờ trong container.")
    if result.return_code == 0 and result.stdout:
        return result.stdout.strip()
    detail = (result.stderr or result.stdout or "").strip()[-_ERROR_DETAIL_LIMIT:]
    return _reader_error(
        "read_failed", f"Không chạy được công cụ trong container (exit={result.return_code}). {detail}"
    )


def _argument_issue(name: str, arguments: dict) -> str | None:
    if issue := first_argument_issue(arguments, FILE_TOOL_PARAMETERS[name]):
        return issue
    if "region" in arguments and not has_positive_area(arguments["region"]):
        return "Chiều rộng và chiều cao của vùng OCR phải lớn hơn 0."
    if "region" in arguments and "section" in arguments:
        return "Chọn region hoặc section cho mỗi lần xem ảnh."
    if name == "view_screen":
        return screen_action_issue(arguments)
    if "encoding" in arguments and "encodings" in arguments:
        return "Chọn encoding để đọc hoặc encodings để so mẫu."
    if name == "view_pdf_matches" and arguments.keys() >= {"files", "start"}:
        return "Chọn files hoặc start."
    return None


def _reader_error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "error": code, "message": message}, ensure_ascii=False)
