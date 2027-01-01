"""Select the tools and response options for the current model request."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.desktop.followups import plan_desktop_followups
from personal_harness.desktop.turn_tools import (
    select_desktop_followup_tool,
    select_desktop_priority_tool,
)
from personal_harness.documents.visual_guidance import select_visual_review_tool
from personal_harness.spreadsheets.tool_schemas import output_writer_tool_for
from personal_harness.spreadsheets.turn_tools import (
    EXPANSION_REVIEW_TIMEOUT_SECONDS,
    request_expansion_review,
    select_workbook_tool,
)
from personal_harness.web.batch_tools import select_batch_tool
from personal_harness.web.transport.tool_schemas import (
    STOCK_REPORT_TOOL,
    reconciliation_rules_tool,
)

from ..model_request import ModelRequest
from ..settings import MODEL_REQUEST_TIMEOUT_SECONDS, RECOVERY_REQUEST_TIMEOUT_SECONDS
from .tool_choice import ToolChoice, resolve_tool_choice

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState

    from ..model_request import ModelContext, ModelPrompt
    from .tool_choice import ToolRequirement

LATE_SERVICE_REPORT_SECONDS = 75
LATE_SERVICE_REQUEST_TIMEOUT_SECONDS = 22


def select_turn_tools(run: RunState, turn: TurnState, context: ModelContext) -> ModelRequest:
    prompt = context.prompt
    turn.credit_request_for = None
    plan_desktop_followups(run, turn)
    requirement = _select_turn_requirement(run, turn, prompt)
    _specialize_json_tool(run, turn, prompt)
    turn.required_tool, choice = resolve_tool_choice(requirement, prompt.tools)

    return ModelRequest(
        route=context.route,
        messages=prompt.messages.copy(),
        tools=prompt.tools.copy(),
        image_limit=prompt.image_limit,
        timeout_limit=_request_timeout(run, turn),
        max_tokens=_response_token_limit(run, turn, context),
        thinking_allowed=context.thinking_allowed,
        parallel_tool_calls=not (turn.reviewing_expansion or turn.resolve_payers),
        tool_choice=choice,
        history_trace=context.history_trace,
        desktop_checkpoint_chars=context.desktop_checkpoint_chars,
    )


def _request_timeout(run: RunState, turn: TurnState) -> int:
    timeout = RECOVERY_REQUEST_TIMEOUT_SECONDS if run.gateway.recovering_timeout else MODEL_REQUEST_TIMEOUT_SECONDS
    if turn.service_report_due and turn.planned_seconds_left <= LATE_SERVICE_REPORT_SECONDS:
        timeout = min(timeout, LATE_SERVICE_REQUEST_TIMEOUT_SECONDS)
    if turn.reviewing_expansion:
        timeout = min(timeout, EXPANSION_REVIEW_TIMEOUT_SECONDS)
    return timeout


def _specialize_json_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    report_tool = turn.structured_correspondence_tool or run.quotations.structured_quotation_tool
    if turn.structured_stock_due or run.stock.basis_path:
        report_tool = STOCK_REPORT_TOOL
    if report_tool:
        prompt.tools = [
            report_tool if tool["function"]["name"] == "build_json" else tool for tool in prompt.tools
        ]


def _response_token_limit(run: RunState, turn: TurnState, context: ModelContext) -> int:
    if run.batches.has_prepared_batch or turn.reviewing_expansion:
        return 4096
    if run.task.remote_desktop and turn.phase == "work" and not context.recovering_response:
        return 4096
    return 8192 if context.thinking_allowed or context.execution_request else 4096


def _select_turn_requirement(run: RunState, turn: TurnState, prompt: ModelPrompt) -> ToolRequirement:
    if turn.reviewing_expansion:
        return request_expansion_review(run, prompt)
    if run.tree.protected_plan:
        return None  # Leave the choice open for reviewing the verified plan.
    return (
        select_batch_tool(run, prompt)
        or select_desktop_priority_tool(run, turn, prompt)
        or select_workbook_tool(run, turn, prompt)
        or _select_evidence_tool(run, turn, prompt)
        or _select_output_tool(run, turn, prompt)
    )


def _select_evidence_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> str | None:
    if visual_tool := select_visual_review_tool(run, turn, prompt):
        return visual_tool
    if turn.transcribe_now and not turn.reconciliation_rules_due:
        return "record_image_text"
    if turn.structured_stock_due:
        _request_stock_report(run, prompt)
        return "build_json"
    if (
        turn.unread_handwritten
        and turn.phase == "work"
        and turn.remaining >= 3
        and run.documents.transcription_saved_for_batch
    ):
        return "view_image"
    if turn.plan_now:
        return "record_rules"
    if turn.mail_plan_due or turn.repair_mail_plan:
        return "record_web_plan"
    if turn.reconciliation_rules_due:
        prompt.tools = [reconciliation_rules_tool(run.web.reconciliation.visual_order_files)]
        return "build_reconciliation_report"
    return select_desktop_followup_tool(run, turn, prompt)


def _request_stock_report(run: RunState, prompt: ModelPrompt) -> None:
    run.stock.report_attempts += 1
    prompt.messages.append(
        {
            "role": "user",
            "content": (
                "Dùng build_json để chép từng dòng của biên bản gồm số thứ tự, mã hàng và số đếm. "
                "Đánh dấu hàng giữ hộ theo ghi chú và giữ cả dòng có thể bị loại. Công cụ sẽ áp quy chế "
                "vào tồn tại ngày chốt, giá vốn và nhóm hàng đã lưu để lập báo cáo trước khi ghi phiếu."
            ),
        }
    )


def _select_output_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> ToolRequirement:
    if (
        turn.build_now
        or turn.web_record_build_due
        or turn.planned_web_build
        or turn.reconciliation_repair
        or turn.stock_draft_due
        or turn.web_json_due
    ):
        return "build_json"

    task = run.task
    web_update_due = turn.web_state_update and not run.web.state_update_attempted
    if web_update_due and task.web_task.stock_count:
        return "update_web_state"
    if turn.service_report_due and task.web_task.enabled:
        _offer_output_writer(run, prompt)
        return ToolChoice.REQUIRED
    if web_update_due:
        return "update_web_state"
    if turn.write_due:
        if not task.workbook.reads and not task.document_task.enabled and not task.tree_workflow:
            _offer_output_writer(run, prompt)
        return turn.tree_writer_required or run.tree.plan_writer or "write_outputs"
    if turn.web_write_review:
        return ToolChoice.REQUIRED
    if turn.review_now and task.workbook.reads:
        return "run_shell"
    if turn.remaining == 0 and run.outputs.output_issues:
        default_writer = "build_json" if task.remote_json_workflow or task.x11_ui_report else "run_shell"
        return turn.tree_writer_required or default_writer
    return None


def _offer_output_writer(run: RunState, prompt: ModelPrompt) -> None:
    if any(tool["function"]["name"] == "write_outputs" for tool in prompt.tools):
        return
    prompt.tools = [*prompt.tools, output_writer_tool_for(run.outputs.expected_outputs)]
