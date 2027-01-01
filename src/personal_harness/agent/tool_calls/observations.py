"""Coordinate workflow observations for one executed tool call."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.observation import (
    note_undo_checkpoint,
    remember_desktop_tool_evidence,
)
from personal_harness.desktop.workflows.approval_observation import (
    restore_approval_report_scope,
)
from personal_harness.tools.output.requirements import document_package_catalog
from personal_harness.web.evidence.read_observation import observe_web_read
from personal_harness.web.evidence.write_observation import (
    observe_web_plan,
    observe_write_requirements,
)
from personal_harness.web.workflows.delivery import observe_delivery_result
from personal_harness.web.workflows.stock import observe_stock_result

if TYPE_CHECKING:
    from ..run_state import RunState, ToolState, TurnState

JSON_REPORT_BUILDERS = frozenset({"build_json", "build_reconciliation_report"})
REPAIRABLE_SCRIPT_WRITERS = frozenset({"build_json", "update_web_state"})
TEMP_JSON_PATH = r"/tmp/(?:[\w-]+/)*[\w.-]+\.json"
SAVED_JSON_LINE = re.compile(rf"(?im)^\s*(?:đã (?:lưu|ghi)|saved(?: to)?|wrote)\s+({TEMP_JSON_PATH})(?=\s|$)")
JSON_WRITE_TARGET = re.compile(
    rf"""\bopen\s*\(\s*['"]({TEMP_JSON_PATH})['"]\s*,\s*(?:mode\s*=\s*)?['"][wax][bt]?['"]"""
)


async def observe_tool_result(run: RunState, tool: ToolState) -> None:
    await observe_stock_result(run, tool)
    note_undo_checkpoint(tool)
    await observe_delivery_result(run, tool)
    observe_write_requirements(run, tool.result)
    remember_desktop_tool_evidence(run, tool)


async def observe_source_reads(run: RunState, turn: TurnState, tool: ToolState) -> None:
    _remember_shell_result(run, tool)
    await observe_web_read(run, turn, tool)
    observe_web_plan(run, tool)
    _remember_package_catalog(run, tool)
    _remember_json_report(run, tool)
    await restore_approval_report_scope(run, tool)
    _report_output_script_failure(run, tool)
    _remember_recorded_rules(run, tool)


def _remember_shell_result(run: RunState, tool: ToolState) -> None:
    if tool.call.function.name != "run_shell":
        return
    result = tool.result
    gateway = run.gateway
    gateway.truncation_streak = gateway.truncation_streak + 1 if result.get("truncated") else 0
    if not (run.task.web_task.enabled and result.get("ok")):
        return
    saved = SAVED_JSON_LINE.findall(result.get("stdout", ""))
    if not saved:
        saved = JSON_WRITE_TARGET.findall(tool.arguments.get("command", ""))
    if saved:
        run.web.recent_web_json = saved[-1]
        result["json_write_target"] = saved[-1]


def _remember_package_catalog(run: RunState, tool: ToolState) -> None:
    if (
        run.task.web_task.package_path
        and tool.call.function.name == "read_document"
        and tool.result.get("ok")
        and (catalog := document_package_catalog(tool.result))
    ):
        run.outputs.package_names.update(catalog.items())
        run.outputs.output_check_current = False
        run.outputs.outputs_changed = True
        tool.result["package_catalog"] = catalog


def _remember_json_report(run: RunState, tool: ToolState) -> None:
    name = tool.call.function.name
    if name not in JSON_REPORT_BUILDERS:
        return
    if name == "build_reconciliation_report":
        run.web.reconciliation_rules_attempts += 1
    run.context.metadata["json_builder_used"] = True
    if run.task.web_task.reconcile_xml and tool.result.get("ok"):
        run.web.state_update_requested = False
    run.outputs.json_builder_succeeded |= tool.result.get("ok", False)


def _report_output_script_failure(run: RunState, tool: ToolState) -> None:
    if (
        tool.call.function.name in REPAIRABLE_SCRIPT_WRITERS
        and not tool.result.get("ok")
        and (script_path := tool.result.get("script_path"))
    ):
        run.gateway.pending_reminder = (
            f"Script vừa chạy được lưu ở {script_path}. Dùng traceback sửa đúng dòng lỗi. "
            "Nếu đã có phản hồi ghi, GET kiểm trạng thái trước khi chạy phần còn thiếu. "
            "Có thể dùng lại Python đã sửa trong cùng công cụ bằng "
            f"exec(compile(open({script_path!r}, encoding='utf-8').read(), {script_path!r}, 'exec'))."
        )


def _remember_recorded_rules(run: RunState, tool: ToolState) -> None:
    if tool.call.function.name == "record_rules" and tool.result.get("ok"):
        desktop = run.desktop
        run.outputs.rules_recorded = True
        run.context.metadata["rules_recorded"] = True
        desktop.recorded_desktop_documents.update(desktop.observed_desktop_documents)
        desktop.observed_desktop_documents.clear()
