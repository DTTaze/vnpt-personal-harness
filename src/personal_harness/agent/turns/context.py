"""Assemble bounded conversation history and choose a model route."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.desktop.runtime_state import MAX_CORRESPONDENCE_REPORT_ATTEMPTS
from personal_harness.desktop.workflows.correspondence.evidence import (
    correspondence_ready,
    correspondence_report_images,
)
from personal_harness.desktop.workflows.correspondence.reports import (
    correspondence_report_tool,
)
from personal_harness.desktop.workflows.progress import desktop_checkpoint_message
from personal_harness.desktop.workflows.quotations import MAX_QUOTATION_BUILD_ATTEMPTS

from .history import (
    REMOTE_TOOL_CONTEXT_CHARS,
    TOOL_CONTEXT_CHARS,
    WEB_TOOL_CONTEXT_CHARS,
    WORKBOOK_TOOL_CONTEXT_CHARS,
    bounded_messages,
    solving_messages,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def prepare_model_context(run: RunState, turn: TurnState) -> None:
    correspondence = run.correspondence
    gateway = run.gateway
    task = run.task
    recent_picture = (turn.index == 1 and run.sources.initial_picture) or (
        run.documents.last_image_turn > 0 and turn.index - run.documents.last_image_turn == 1
    )
    use_specialist = gateway.specialist and (recent_picture or turn.phase != "work")
    turn.request_model = gateway.specialist if use_specialist else gateway.model
    turn.route_reason = gateway.initial_reason
    if use_specialist:
        turn.route_reason = (
            "specialist_for_observed_image" if recent_picture else f"specialist_for_{turn.phase}"
        )
    turn.model_order = (turn.request_model,)
    if run.agent.options.allow_model_fallback:
        turn.model_order = tuple(dict.fromkeys((turn.request_model, *gateway.recovery_models)))
    if gateway.recovering_timeout:
        if run.agent.options.allow_model_fallback and gateway.specialist:
            turn.model_order = tuple(
                dict.fromkeys((turn.request_model, gateway.specialist, *turn.model_order))
            )
        remaining_models = tuple(name for name in turn.model_order if name not in gateway.timed_out_models)
        if remaining_models:
            turn.model_order = remaining_models
            if turn.request_model != turn.model_order[0]:
                turn.request_model, turn.route_reason = turn.model_order[0], "gateway_timeout_fallback"
    turn.execution_mode = bool(
        turn.local_build
        and gateway.local_execution_without_reasoning
        or gateway.web_execution_without_reasoning
        or turn.mail_plan_due
        or turn.repair_mail_plan
        or turn.planned_web_build
        or turn.web_state_update
        or turn.reconciliation_repair
        or turn.reconciliation_rules_due
        or run.batches.approval_batch
        or run.batches.order_batch
        or run.batches.shop_batch
        or turn.stock_draft_due
    )
    turn.recovering_response = gateway.recovering_length or gateway.recovering_timeout
    turn.execution_request = (
        turn.recovering_response
        or turn.execution_mode
        or turn.transcribe_now
        or turn.document_visual_review
        or (turn.write_due and run.tree.plan_writer == "classify_tree")
    )
    turn.thinking_allowed = run.agent.options.enable_thinking and not turn.execution_request
    turn.request_history = (
        solving_messages(run.history.messages)
        if turn.build_now and run.outputs.rules_recorded
        else run.history.messages
    )
    has_saved_source_text = run.context.metadata.get("image_transcription_saved", False)
    turn.image_limit = (
        0
        if has_saved_source_text
        and turn.index - run.documents.last_image_turn > 3
        and not task.document_task.handwritten
        else 4
    )
    if task.document_task.handwritten and turn.transcribe_now:
        turn.image_limit = 1
    if task.remote_desktop:
        latest_content = run.history.messages[-1]["content"]
        latest_images = (
            sum(part["type"] == "image_url" for part in latest_content)
            if isinstance(latest_content, list)
            else 0
        )
        turn.image_limit = min(turn.image_limit, max(1, min(latest_images, 4)))
    if gateway.recovering_timeout:
        turn.image_limit = min(turn.image_limit, 2 if gateway.consecutive_gateway_errors == 1 else 0)
    turn.quotation_report_due = (
        run.quotations.evidence
        and not run.quotations.send_attempted
        and run.quotations.build_attempts < MAX_QUOTATION_BUILD_ATTEMPTS
    )
    correspondence_sources_ready = task.customer_correspondence and correspondence_ready(
        correspondence.tickets,
        correspondence.inbox,
        correspondence.frames,
    )
    turn.structured_correspondence_tool = (
        correspondence_report_tool(run.instruction, correspondence.tickets)
        if correspondence_sources_ready and len(run.outputs.json_outputs) == 1
        else None
    )
    turn.correspondence_report_due = (
        correspondence_sources_ready
        and not correspondence.plan
        and not correspondence.send_attempts
        and correspondence.report_attempts < MAX_CORRESPONDENCE_REPORT_ATTEMPTS
    )
    turn.report_images = (
        correspondence_report_images(correspondence.inbox, correspondence.frames, correspondence.previews)
        if turn.correspondence_report_due
        else []
    )
    if turn.report_images or turn.quotation_report_due and run.quotations.images:
        turn.image_limit = 0
    turn.saved_checkpoints = (
        desktop_checkpoint_message(run.desktop.checkpoints) if task.remote_json_workflow else None
    )
    tool_limit = (
        WORKBOOK_TOOL_CONTEXT_CHARS
        if task.workbook.reads or task.document_task.enabled
        else TOOL_CONTEXT_CHARS
    )
    if task.web_task.enabled:
        tool_limit = WEB_TOOL_CONTEXT_CHARS
    if task.remote_desktop:
        tool_limit = REMOTE_TOOL_CONTEXT_CHARS - (
            len(turn.saved_checkpoints["content"]) if turn.saved_checkpoints else 0
        )
    turn.request_messages, turn.compacted, turn.tool_chars = bounded_messages(
        turn.request_history,
        image_limit=turn.image_limit,
        tool_char_limit=tool_limit,
        remote=task.remote_desktop is not None,
        web=task.web_task.enabled,
    )
    if turn.saved_checkpoints:
        turn.request_messages.insert(2, turn.saved_checkpoints)
