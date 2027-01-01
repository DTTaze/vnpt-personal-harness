"""Execute the model's tool calls and decide when the turn has finished."""

from asyncio import CancelledError

from personal_harness.desktop.interaction.observation import observe_desktop_controls
from personal_harness.desktop.interaction.preparation import prepare_desktop_action
from personal_harness.desktop.workflows.correspondence.observation import (
    observe_correspondence,
)
from personal_harness.desktop.workflows.credit.observation import (
    observe_credit_workflow,
)
from personal_harness.desktop.workflows.quotation_observation import (
    observe_quotation_report,
)
from personal_harness.documents.review_scope import valid_review_crop
from personal_harness.documents.transcription import observe_transcription
from personal_harness.documents.visual_observation import (
    capture_web_ocr_preview,
    observe_images,
)
from personal_harness.spreadsheets.readback import finish_unconfirmed_expansion_review
from personal_harness.web.evidence.write_observation import observe_service_writes
from personal_harness.web.workflows.delivery import apply_html_receipt_batch

from ..run_state import LoopAction, RunState, ToolState, TurnState
from ..settings import VERIFIED_SERVICE_OUTPUT_REASONS
from ..trajectory import persist_trajectory
from .batches import apply_reviewed_batch
from .completion import check_tool_completion
from .dispatch import execute_tool
from .observations import observe_source_reads, observe_tool_result
from .request import prepare_tool_request
from .transcript import ToolTurnTranscript, record_tool_result


def _prepare_tool_turn(run: RunState, turn: TurnState) -> list[ToolState]:
    turn.images = []
    turn.x11_form_edited = False
    turn.reconciliation_verified = False
    turn.web_plan_required = run.task.web_task.verify_plan and run.web.plan_path is None
    return [
        ToolState(call=call, assistant_call=call.model_dump(include={"id", "type", "function"}))
        for call in turn.calls
    ]


def finish_tool_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    if run.context.metadata.get("stop_reason") == "workbook_values_verified":
        return LoopAction.BREAK
    if run.context.metadata.get("stop_reason") in VERIFIED_SERVICE_OUTPUT_REASONS:
        return LoopAction.BREAK
    if turn.reviewing_expansion:
        finish_unconfirmed_expansion_review(run, "write_failed")
        return LoopAction.BREAK
    if turn.reconciliation_verified:
        run.context.metadata["stop_reason"] = "web_records_verified"
        return LoopAction.BREAK
    if run.batches.approval_terminal:
        run.context.metadata["stop_reason"] = "approval_state_mismatch"
        return LoopAction.BREAK
    if run.batches.order_terminal:
        run.context.metadata["stop_reason"] = "order_state_mismatch"
        return LoopAction.BREAK
    if run.batches.shop_terminal_kind:
        run.context.metadata["stop_reason"] = f"{run.batches.shop_terminal_kind}_state_mismatch"
        return LoopAction.BREAK
    if turn.images:
        run.history.messages.append({"role": "user", "content": turn.images})


async def process_tool(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
    tool.started_at = run.time.clock()
    action = await apply_reviewed_batch(run, turn, tool)
    if action is not None:
        return action
    prepare_tool_request(run, turn, tool)
    prepare_desktop_action(run, turn, tool)
    tool.valid_review_crop = valid_review_crop(turn, tool)
    await execute_tool(run, turn, tool)
    await observe_tool_result(run, tool)
    await observe_credit_workflow(run, tool)
    await observe_correspondence(run, tool)
    await observe_quotation_report(run, turn, tool)
    await observe_desktop_controls(run, turn, tool)
    await capture_web_ocr_preview(run, turn, tool)
    tool.result["duration_ms"] = tool.elapsed_ms(run.time.clock())
    observe_service_writes(run, tool)
    observe_images(run, turn, tool)
    await observe_source_reads(run, turn, tool)
    await observe_transcription(run, turn, tool)
    await apply_html_receipt_batch(run, tool)
    record_tool_result(run, turn, tool)
    return await check_tool_completion(run, turn, tool)


async def process_tool_calls(run: RunState, turn: TurnState) -> LoopAction | None:
    tools = _prepare_tool_turn(run, turn)
    transcript = ToolTurnTranscript(run.history.messages, turn.step)
    transcript.begin(turn.content, tools)
    pending = iter(tools)
    for tool in pending:
        try:
            action = await process_tool(run, turn, tool)
        except (Exception, CancelledError) as error:
            transcript.append_interruption(tool, pending, type(error).__name__)
            persist_trajectory(run, original_error=error)
            raise
        if action is not None:
            if transcript.append_skipped_calls(pending):
                persist_trajectory(run)
            break
    return finish_tool_turn(run, turn)
