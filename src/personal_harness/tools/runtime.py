"""Dispatch task-container operations after validating tool inputs and scope."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Protocol

from personal_harness.desktop.remote import run_remote_screen
from personal_harness.web.transport.plans import save_web_plan
from personal_harness.web.transport.reads import (
    read_prefetched_web_rows,
    read_task_web,
    read_web_rows,
    selected_mail_evidence,
)
from personal_harness.web.transport.writes import (
    is_web_write_attempt,
    submit_web,
)

from .context import ToolContext, ToolRequest, WebWriteGate, context_from_tool_keywords
from .files import FILE_TOOL_PARAMETERS, run_file_tool
from .output.json_writes import run_json_output
from .output.writes import record_image_text, record_output_rules, write_outputs
from .shell import run_shell

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment


class ModelToolCall(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def arguments(self) -> str: ...


type ToolResult = tuple[dict, dict]
type ToolHandler = Callable[[ToolRequest], Awaitable[ToolResult]]

_DEFAULT_CONTEXT = ToolContext()

_GATE_MESSAGES = {
    WebWriteGate.REPORT_REQUIRED: (
        "Chưa ghi ứng dụng. Gọi build_json để lưu báo cáo dùng dữ liệu đã đối chiếu. "
        "Báo cáo phải qua kiểm tra cấu trúc và dòng sổ trước thao tác ghi."
    ),
    WebWriteGate.PLAN_REQUIRED: (
        "Chưa gửi thao tác. Tính và gọi record_web_plan trước, rồi dùng kế hoạch ở lượt sau."
    ),
}


async def run_tool(
    environment: BaseEnvironment,
    function: ModelToolCall,
    *,
    tool_context: ToolContext | None = None,
    **legacy_options: object,
) -> ToolResult:
    """Validate the model call and return its arguments and structured result."""
    if tool_context is None:
        tool_context = context_from_tool_keywords(legacy_options) if legacy_options else _DEFAULT_CONTEXT
    elif legacy_options:
        raise TypeError("Pass tool_context or the individual tool options")
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Tham số phải là đối tượng JSON hợp lệ.",
        }

    name = function.name
    gate = tool_context.web.writes.gate
    if gate is not WebWriteGate.OPEN and is_web_write_attempt(name, arguments):
        return arguments, {"ok": False, "error": gate.value, "message": _GATE_MESSAGES[gate]}

    request = ToolRequest(environment, name, arguments, tool_context)
    handler = _HANDLERS.get(name, _read_file_or_reject)
    return await handler(request)


async def _save_web_plan(request: ToolRequest) -> ToolResult:
    return request.arguments, await save_web_plan(request)


async def _run_shell(request: ToolRequest) -> ToolResult:
    web = request.context.web
    result = await run_shell(
        request.environment,
        request.arguments,
        web_helper=web.helper,
        stock_write_scope=web.writes.stock_scope,
    )
    return request.arguments, result


async def _submit_web(request: ToolRequest) -> ToolResult:
    return request.arguments, await submit_web(request)


async def _read_web_rows(request: ToolRequest) -> ToolResult:
    web = request.context.web
    arguments = request.arguments
    if (
        web.prefetched_batch
        and (saved := read_prefetched_web_rows(arguments, web.prefetched_batch)) is not None
    ):
        if saved.get("ok") and arguments.get("row_indices"):
            evidence = await selected_mail_evidence(request.environment, saved)
            if evidence:
                saved["mail_evidence"] = evidence
        return arguments, saved
    path = arguments.get("data_path")
    if isinstance(path, str) and (batch := (web.observed_batches or {}).get(path)):
        saved = read_prefetched_web_rows(arguments, batch)
        if saved is not None:
            return arguments, saved
    result = await read_web_rows(
        request.environment,
        arguments,
        web.sources,
        inherit_listing_fields=web.inherit_listing_fields,
        receipt_transcriptions=web.receipt_transcriptions,
    )
    return arguments, result


async def _view_remote_screen(request: ToolRequest) -> ToolResult:
    desktop = request.context.visual.desktop
    if not desktop:
        return await _read_file_or_reject(request)
    result = await run_remote_screen(request.environment, desktop, request.arguments)
    return request.arguments, result


async def _reject_unscoped_visible_links(request: ToolRequest) -> ToolResult:
    if not request.context.visual.desktop:
        return await _read_file_or_reject(request)
    return request.arguments, {
        "ok": False,
        "error": "invalid_arguments",
        "message": "Truyền 1–3 mã trong labels và nhãn danh sách trong list_label. "
        "Với scroll_detail=true, chỉ truyền một mã để chụp đầu và cuối trang.",
    }


async def _record_image_text(request: ToolRequest) -> ToolResult:
    return await record_image_text(
        request.environment, request.arguments, request.context.visual.observed_images
    )


async def _write_outputs(request: ToolRequest) -> ToolResult:
    if not request.context.outputs.expected_paths:
        return await _read_file_or_reject(request)
    return await write_outputs(request)


async def _record_output_rules(request: ToolRequest) -> ToolResult:
    outputs = request.context.outputs
    if len(outputs.json_paths) != 1:
        return await _read_file_or_reject(request)
    return record_output_rules(request.arguments, outputs.json_paths, outputs.requirements)


async def _read_file_or_reject(request: ToolRequest) -> ToolResult:
    if request.name not in FILE_TOOL_PARAMETERS:
        return request.arguments, {
            "ok": False,
            "error": "unknown_tool",
            "message": "Công cụ không được hỗ trợ.",
        }

    result = await run_file_tool(request.environment, request.name, request.arguments)
    try:
        observation = json.loads(result)
    except ValueError:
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


_HANDLERS: dict[str, ToolHandler] = {
    "record_web_plan": _save_web_plan,
    "run_shell": _run_shell,
    "submit_web_form": _submit_web,
    "submit_web_json": _submit_web,
    "read_web_rows": _read_web_rows,
    "view_remote_screen": _view_remote_screen,
    "inspect_visible_links": _reject_unscoped_visible_links,
    "record_image_text": _record_image_text,
    "write_outputs": _write_outputs,
    "record_rules": _record_output_rules,
    "build_json": run_json_output,
    "update_web_state": run_json_output,
    "build_reconciliation_report": run_json_output,
    "read_web": read_task_web,
}
