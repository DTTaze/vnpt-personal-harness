"""Normalize model calls and apply task-level restrictions before execution."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.actions import desktop_action_arguments
from personal_harness.desktop.workflows.quotations import quotation_report
from personal_harness.web.evidence.sources import observed_mail_table
from personal_harness.web.transport.writes import is_web_write_attempt

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

OUTPUT_WRITER_TOOLS = {
    "build_json",
    "build_reconciliation_report",
    "run_shell",
    "write_outputs",
    "update_web_state",
}
WEB_CACHE_INVALIDATING_TOOLS = {
    "build_json",
    "run_shell",
    "write_outputs",
    "submit_web_form",
    "submit_web_json",
    "update_web_state",
}


def prepare_tool_request(run: RunState, turn: TurnState, tool: ToolState) -> None:
    tool.web_report_required = (
        turn.verify_web_report and not (turn.verified_outputs and run.outputs.output_check_current)
    ) or (turn.structured_stock_due and not run.stock.basis_path)
    _apply_observed_defaults(run, tool)
    if run.task.remote_desktop and (
        converted := desktop_action_arguments(tool.call.function.name, tool.call.function.arguments)
    ):
        tool.replace_function("view_remote_screen", json.dumps(converted, ensure_ascii=False))

    tool.rejection = ""
    tool.quotation_inputs = None
    tool.verified_correspondence_plan = None
    tool.execution_function = tool.call.function
    if turn.reviewing_expansion:
        tool.arguments = json.loads(tool.call.function.arguments)
        tool.arguments["numeric_expansion"] = {
            **run.outputs.expansion_review[0],
            **tool.arguments["numeric_expansion"],
        }
        tool.execution_function = SimpleNamespace(
            name=tool.call.function.name, arguments=json.dumps(tool.arguments, ensure_ascii=False)
        )

    _protect_tree_plan(run, turn, tool)
    if (
        not tool.rejection
        and run.quotations.structured_quotation_tool
        and tool.call.function.name == "build_json"
    ):
        _prepare_quotation_report(run, tool)
    name = tool.call.function.name
    if not tool.rejection and (name in OUTPUT_WRITER_TOOLS or name == run.tree.plan_writer):
        run.outputs.output_check_current = False
        run.outputs.outputs_changed = True
    _invalidate_web_observations_on_write(run, turn, tool)
    tool.shell_call = name == "run_shell"


def _apply_observed_defaults(run: RunState, tool: ToolState) -> None:
    desktop = run.desktop
    name = tool.call.function.name
    defaults = {}
    if desktop.x11_decision_panel and name == "apply_screen_decisions":
        defaults = desktop.x11_decision_panel["observed_controls"]
    elif run.task.web_task.visual_marks and name == "index_pdfs":
        defaults = {"visual_check": True}
    elif run.task.web_task.attachment_rows and name == "read_web_rows":
        try:
            selected = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            selected = None
        if isinstance(selected, dict) and observed_mail_table(selected, run.web.sources):
            defaults = {"download_attachments": True}

    screen_call_with_marks = desktop.x11_reject_marks and name in {"view_screen", "apply_screen_decisions"}
    if screen_call_with_marks:
        defaults = {**defaults, "reject_marks": desktop.x11_reject_marks}
    if desktop.x11_document_field and name == "apply_screen_decisions":
        defaults = {**defaults, "required_document_field": desktop.x11_document_field}
    if not defaults:
        return
    try:
        tool.requested = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        tool.requested = None
    if not isinstance(tool.requested, dict):
        return

    observed_controls_required = screen_call_with_marks or name == "apply_screen_decisions"
    resolved = (
        {**tool.requested, **defaults} if observed_controls_required else {**defaults, **tool.requested}
    )
    if resolved != tool.requested:
        tool.replace_function(name, json.dumps(resolved))


def _protect_tree_plan(run: RunState, turn: TurnState, tool: ToolState) -> None:
    name = tool.call.function.name
    if plan := run.tree.protected_plan:
        try:
            tool.proposed = json.loads(tool.call.function.arguments)
        except (ValueError, TypeError):
            tool.proposed = None
        tool.rejection = plan.rejection(name, tool.proposed)
    if (run.tree.partial_labels or turn.require_labels) and name in {"run_shell", "write_outputs"}:
        tool.rejection = "Bổ sung qua classify_tree để giữ nhãn đã có."


def _prepare_quotation_report(run: RunState, tool: ToolState) -> None:
    if run.quotations.send_attempted:
        tool.rejection = "Báo cáo đã lưu và đã bấm gửi thư. Xác minh thư đã gửi theo mã gốc."
        return
    try:
        tool.quotation_inputs = json.loads(tool.call.function.arguments)
        if not isinstance(tool.quotation_inputs, dict):
            raise TypeError("Cần dữ kiện của các kho và báo giá dưới dạng đối tượng.")
        tool.report = quotation_report(tool.quotation_inputs, run.quotations.evidence)
    except (TypeError, ValueError) as error:
        tool.rejection = str(error)
    else:
        tool.execution_function = SimpleNamespace(
            name="build_json",
            arguments=json.dumps({"script": f"result = {tool.report!r}"}, ensure_ascii=False),
        )


def _invalidate_web_observations_on_write(run: RunState, turn: TurnState, tool: ToolState) -> None:
    web = run.web
    name = tool.call.function.name
    if turn.web_plan_required or tool.web_report_required or name not in WEB_CACHE_INVALIDATING_TOOLS:
        return
    if not (web.prefetched_inbox or web.page_batches):
        return
    try:
        tool.proposed = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        tool.proposed = {}
    if isinstance(tool.proposed, dict) and is_web_write_attempt(name, tool.proposed):
        web.prefetched_inbox = None
        web.page_batches.clear()
