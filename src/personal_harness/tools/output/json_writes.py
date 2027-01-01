"""Prepare and run validated JSON artifact and service-write requests."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from personal_harness.web.transport.script_sources import web_script_sources
from personal_harness.web.transport.tool_schemas import STOCK_REPORT_ROWS

from ..parameters import valid_field
from ..shell import ShellCapture, run_shell
from .programs.json_output import (
    BUILD_JSON,
    UPDATE_WEB_STATE,
    reconciliation_report_script,
    stock_count_report_script,
    with_receipt_rejections,
)
from .programs.service_readback import verified_record_count
from .python_source import strip_shell_terminator, valid_python_source

if TYPE_CHECKING:
    from ..context import ToolRequest

JSON_WRITE_TIMEOUT_SECONDS = 90
RECONCILIATION_RULE_COUNT = 4
RECONCILIATION_RULE_VALUE_LIMIT = 80
VISUAL_ORDER_ROW_LIMIT = 32
VISUAL_ORDER_TEXT_LIMIT = 240
STOCK_ADJUSTMENTS = re.compile(r"^HARNESS_STOCK_ADJUSTMENTS=(\{[^\n]*\})$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class _JsonSource:
    arguments: dict
    script: object
    reconciliation_sources: dict | None
    stock_basis: str | None = None


@dataclass(frozen=True, slots=True)
class _PreparedJsonWrite:
    arguments: dict
    path: str
    script: str
    timeout_seconds: int
    reconciliation_sources: dict | None
    stock_basis: str | None


class _JsonWriteRejected(ValueError):
    def __init__(self, arguments: dict, message: str, **details: object) -> None:
        super().__init__(message)
        self.arguments = arguments
        self.observation = {"ok": False, "error": "invalid_arguments", "message": message, **details}


async def run_json_output(request: ToolRequest) -> tuple[dict, dict]:
    try:
        prepared = _prepare_json_write(request)
    except _JsonWriteRejected as error:
        return error.arguments, error.observation

    script = strip_shell_terminator(prepared.script)
    command = _json_write_command(request, prepared, script)
    result = await run_shell(
        request.environment,
        {"command": command, "timeout_sec": prepared.timeout_seconds},
        capture=ShellCapture.SAVED_PYTHON,
        stock_write_scope=request.context.web.writes.stock_scope,
    )
    if prepared.stock_basis:
        _record_stock_report(result, prepared.stock_basis)
    if script != prepared.script:
        result["removed_shell_terminator"] = True
    if request.name == "update_web_state":
        _record_verified_update(result)
    return prepared.arguments, result


def _prepare_json_write(request: ToolRequest) -> _PreparedJsonWrite:
    source = _prepare_json_source(request)
    outputs = request.context.outputs.json_paths
    arguments = source.arguments
    path = arguments.get("path", outputs[0] if len(outputs) == 1 else None)
    seconds = arguments.get("timeout_sec", JSON_WRITE_TIMEOUT_SECONDS)
    updating = request.name == "update_web_state"
    if updating and type(seconds) is int and seconds > JSON_WRITE_TIMEOUT_SECONDS:
        seconds = JSON_WRITE_TIMEOUT_SECONDS
        arguments = {**arguments, "timeout_sec": seconds}
    allowed = {"path", "script", "timeout_sec"}
    if source.stock_basis:
        allowed.add("rows")
    if (
        path not in outputs
        or not valid_python_source(source.script)
        or (request.name != "build_reconciliation_report" and arguments.keys() - allowed)
    ):
        message = (
            "Truyền script Python. Biến report được đọc từ tệp đã lưu trước khi chạy."
            if updating
            else f"Cần script hợp lệ gán biến result cho tệp đích trong {list(outputs)}."
        )
        raise _JsonWriteRejected(arguments, message)
    if type(seconds) is not int or not 1 <= seconds <= JSON_WRITE_TIMEOUT_SECONDS:
        raise _JsonWriteRejected(arguments, f"timeout_sec phải từ 1 đến {JSON_WRITE_TIMEOUT_SECONDS}.")
    if source.stock_basis:
        arguments = {"rows": arguments["rows"]}
    return _PreparedJsonWrite(
        arguments, path, source.script, seconds, source.reconciliation_sources, source.stock_basis
    )


def _prepare_json_source(request: ToolRequest) -> _JsonSource:
    arguments = request.arguments
    web = request.context.web
    scope = web.writes.reconciliation_sources
    if request.name == "build_reconciliation_report":
        return _prepare_reconciliation_source(arguments, scope)
    if request.name == "update_web_state":
        if not web.helper or len(request.context.outputs.json_paths) != 1 or "path" in arguments:
            raise _JsonWriteRejected(arguments, "Cần báo cáo JSON duy nhất đã lưu và nguồn ứng dụng đã đọc.")
        if "report" in arguments:
            # Service writes use the report saved at the declared output path.
            arguments = {key: value for key, value in arguments.items() if key != "report"}
    if request.name == "build_json" and web.writes.stock_report_sources and "rows" in arguments:
        return _prepare_stock_source(arguments, web.writes.stock_report_sources, scope)
    return _JsonSource(arguments, arguments.get("script"), scope)


def _prepare_stock_source(arguments: dict, sources: dict, scope: dict | None) -> _JsonSource:
    if arguments.keys() != {"rows"} or not valid_field(arguments["rows"], STOCK_REPORT_ROWS):
        raise _JsonWriteRejected(arguments, "Chép mỗi dòng với số thứ tự, mã, số đếm và có giữ hộ hay không.")
    basis = str(PurePosixPath(sources["cutoff_path"]).with_name("stock-report-plan.json"))
    script = stock_count_report_script(arguments["rows"], sources, basis)
    return _JsonSource({**arguments, "script": script}, script, scope, basis)


def _prepare_reconciliation_source(arguments: dict, scope: dict | None) -> _JsonSource:
    rules = arguments.get("rules")
    if (
        arguments.keys() - {"rules", "visual_order_rows"}
        or not isinstance(rules, list)
        or len(rules) != RECONCILIATION_RULE_COUNT
        or any(
            not isinstance(rule, dict)
            or rule.keys() != {"condition", "code"}
            or any(
                not isinstance(value, str) or not 1 <= len(value) <= RECONCILIATION_RULE_VALUE_LIMIT
                for value in rule.values()
            )
            for rule in rules
        )
    ):
        raise _JsonWriteRejected(arguments, "Cần bốn điều kiện và mã đúng quy chế.")
    sources = _validated_visual_orders(arguments, scope)
    return _JsonSource(arguments, reconciliation_report_script(rules), sources)


def _validated_visual_orders(arguments: dict, scope: dict | None) -> dict | None:
    sources = scope or {}
    visual_orders = set(sources.get("visual_order_files", ()))
    indexed_orders = set(sources.get("indexed_order_files", ()))
    submitted_rows = arguments.get("visual_order_rows", {})
    if (
        not isinstance(submitted_rows, dict)
        or not visual_orders <= submitted_rows.keys()
        or submitted_rows.keys() - (visual_orders | indexed_orders)
    ):
        raise _JsonWriteRejected(
            arguments,
            "Chép các dòng có dấu ✓ cho đúng các PDF được yêu cầu.",
            visual_order_files=sorted(visual_orders),
        )
    visual_rows = {name: rows for name, rows in submitted_rows.items() if name in visual_orders}
    if any(
        not isinstance(rows, list)
        or not 1 <= len(rows) <= VISUAL_ORDER_ROW_LIMIT
        or any(
            not isinstance(row, str) or not 1 <= len(row.strip()) <= VISUAL_ORDER_TEXT_LIMIT for row in rows
        )
        for rows in visual_rows.values()
    ):
        raise _JsonWriteRejected(
            arguments,
            "Thiếu dòng có dấu ✓ hoặc bản chép sai định dạng.",
            visual_order_files=sorted(visual_orders),
        )
    return {**sources, "visual_order_rows": visual_rows} if visual_rows else scope


def _json_write_command(request: ToolRequest, prepared: _PreparedJsonWrite, script: str) -> str:
    web = request.context.web
    requirements = request.context.outputs.requirements or {}
    program = UPDATE_WEB_STATE if request.name == "update_web_state" else BUILD_JSON
    if request.name == "build_json" and web.writes.receipt_rejections and web.helper:
        script = with_receipt_rejections(script, web.writes.receipt_rejections)
    command = [
        "python3",
        "-X",
        "utf8",
        "-c",
        program,
        prepared.path,
        web.helper,
        script,
        json.dumps(web_script_sources(web.sources or {})),
        json.dumps(requirements.get(prepared.path, ())),
    ]
    if web.writes.plan_path or prepared.reconciliation_sources:
        command.append(web.writes.plan_path or "")
    if prepared.reconciliation_sources:
        command.append(json.dumps(prepared.reconciliation_sources))
    return shlex.join(command)


def _record_stock_report(result: dict, basis: str) -> None:
    if result.get("ok"):
        result["stock_basis_path"] = basis
        if match := STOCK_ADJUSTMENTS.search(result.get("stdout", "")):
            result["stock_adjustments"] = json.loads(match[1])


def _record_verified_update(result: dict) -> None:
    if result.get("ok") is True and (count := verified_record_count(result.get("stdout", ""))):
        result["verified_report_records"] = count
