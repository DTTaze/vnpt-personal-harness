"""Prepare model routing, execution mode and the conversation for one turn."""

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

from ..model_request import ModelContext, ModelPrompt
from .history import (
    DEFAULT_HISTORY_IMAGES,
    REMOTE_TOOL_CONTEXT_CHARS,
    TOOL_CONTEXT_CHARS,
    WEB_TOOL_CONTEXT_CHARS,
    WORKBOOK_TOOL_CONTEXT_CHARS,
    bounded_messages,
    solving_messages,
)

if TYPE_CHECKING:
    from personal_harness.agent.gateway.routing import ModelRoute
    from personal_harness.agent.run_state import RunState, TaskProfile, TurnState

TRANSCRIBED_IMAGE_RETENTION_TURNS = 3
FIRST_TIMEOUT_HISTORY_IMAGES = 2


def prepare_model_context(run: RunState, turn: TurnState) -> ModelContext:
    route = _select_turn_route(run, turn)
    execution_without_reasoning = _execution_without_reasoning(run, turn)
    recovering_response = run.gateway.recovering_length or run.gateway.recovering_timeout
    execution_request = (
        recovering_response
        or execution_without_reasoning
        or turn.transcribe_now
        or turn.document_visual_review
        or (turn.write_due and run.tree.plan_writer == "classify_tree")
    )
    dedicated_report_images = _plan_desktop_reports(run, turn)
    prompt, history_trace, checkpoint_chars = _prepare_request_history(
        run, turn, dedicated_report_images=dedicated_report_images
    )
    return ModelContext(
        route=route,
        prompt=prompt,
        thinking_allowed=run.agent.options.enable_thinking and not execution_request,
        recovering_response=recovering_response,
        execution_request=bool(execution_request),
        history_trace={**history_trace, "execution_without_reasoning": execution_without_reasoning},
        desktop_checkpoint_chars=checkpoint_chars,
    )


def _select_turn_route(run: RunState, turn: TurnState) -> ModelRoute:
    gateway = run.gateway
    last_image_turn = run.documents.last_image_turn
    initial_picture = turn.index == 1 and run.sources.initial_picture
    previous_turn_had_image = last_image_turn > 0 and turn.index == last_image_turn + 1
    return gateway.model_configuration.route(
        phase=turn.phase,
        recent_image=initial_picture or previous_turn_had_image,
        timed_out_models=gateway.timed_out_models if gateway.recovering_timeout else None,
    )


def _execution_without_reasoning(run: RunState, turn: TurnState) -> bool:
    gateway = run.gateway
    return bool(
        (turn.local_build and gateway.local_execution_without_reasoning)
        or gateway.web_execution_without_reasoning
        or turn.mail_plan_due
        or turn.repair_mail_plan
        or turn.planned_web_build
        or turn.web_state_update
        or turn.reconciliation_repair
        or turn.reconciliation_rules_due
        or run.batches.has_prepared_batch
        or turn.stock_draft_due
    )


def _plan_desktop_reports(run: RunState, turn: TurnState) -> bool:
    """Plan reports and indicate whether their requests supply dedicated images."""
    quotations = run.quotations
    turn.quotation_report_due = bool(
        quotations.evidence
        and not quotations.send_attempted
        and quotations.build_attempts < MAX_QUOTATION_BUILD_ATTEMPTS
    )
    correspondence = run.correspondence
    sources_ready = run.task.customer_correspondence and correspondence_ready(
        correspondence.tickets,
        correspondence.inbox,
        correspondence.frames,
    )
    turn.structured_correspondence_tool = (
        correspondence_report_tool(run.instruction, correspondence.tickets)
        if sources_ready and len(run.outputs.json_outputs) == 1
        else None
    )
    turn.correspondence_report_due = (
        sources_ready
        and not correspondence.plan
        and not correspondence.send_attempts
        and correspondence.report_attempts < MAX_CORRESPONDENCE_REPORT_ATTEMPTS
    )
    turn.report_images = (
        correspondence_report_images(correspondence.inbox, correspondence.frames, correspondence.previews)
        if turn.correspondence_report_due
        else []
    )
    return bool(turn.report_images or (turn.quotation_report_due and quotations.images))


def _prepare_request_history(
    run: RunState, turn: TurnState, *, dedicated_report_images: bool
) -> tuple[ModelPrompt, dict[str, int], int | None]:
    task = run.task
    messages = run.history.messages
    history = solving_messages(messages) if turn.build_now and run.outputs.rules_recorded else messages
    image_limit = 0 if dedicated_report_images else _history_image_budget(run, turn)
    checkpoints = desktop_checkpoint_message(run.desktop.checkpoints) if task.remote_json_workflow else None
    request_messages, compacted, tool_chars = bounded_messages(
        history,
        image_limit=image_limit,
        tool_char_limit=_history_tool_budget(task, checkpoints),
        remote=task.remote_desktop is not None,
        web=task.web_task.enabled,
    )
    if checkpoints:
        request_messages.insert(2, checkpoints)
    history_trace = {
        "compacted_tool_results": compacted,
        "tool_context_chars": tool_chars,
        "excluded_messages": len(messages) - len(history),
    }
    checkpoint_chars = len(checkpoints["content"]) if checkpoints else None
    return ModelPrompt(request_messages, [], image_limit), history_trace, checkpoint_chars


def _history_image_budget(run: RunState, turn: TurnState) -> int:
    task = run.task
    handwritten = task.document_task.handwritten
    transcription_suffices = (
        run.context.metadata.get("image_transcription_saved")
        and turn.index - run.documents.last_image_turn > TRANSCRIBED_IMAGE_RETENTION_TURNS
        and not handwritten
    )
    budget = 0 if transcription_suffices else DEFAULT_HISTORY_IMAGES
    if handwritten and turn.transcribe_now:
        budget = 1
    if task.remote_desktop:
        latest = run.history.messages[-1]["content"]
        latest_images = sum(part["type"] == "image_url" for part in latest) if isinstance(latest, list) else 0
        budget = min(budget, max(1, latest_images))
    if run.gateway.recovering_timeout:
        recovery_limit = FIRST_TIMEOUT_HISTORY_IMAGES if run.gateway.consecutive_gateway_errors == 1 else 0
        budget = min(budget, recovery_limit)
    return budget


def _history_tool_budget(task: TaskProfile, checkpoints: dict | None) -> int:
    if task.remote_desktop:
        checkpoint_chars = len(checkpoints["content"]) if checkpoints else 0
        return REMOTE_TOOL_CONTEXT_CHARS - checkpoint_chars
    if task.web_task.enabled:
        return WEB_TOOL_CONTEXT_CHARS
    if task.workbook.reads or task.document_task.enabled:
        return WORKBOOK_TOOL_CONTEXT_CHARS
    return TOOL_CONTEXT_CHARS
