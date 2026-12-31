"""Execute the model's tool calls and decide when the turn has finished."""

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
from personal_harness.documents.observations import (
    observe_images,
    observe_transcription,
)
from personal_harness.documents.review_scope import valid_review_crop

from ..run_state import LoopAction, RunState, ToolState, TurnState
from .batches import apply_reviewed_batch
from .dispatch import execute_tool
from .observations import observe_source_reads, observe_tool_result
from .readback import record_and_verify_tool_result
from .request import prepare_tool_request


def start_tool_turn(run: RunState, turn: TurnState) -> None:
    turn.assistant_calls = [call.model_dump(include={"id", "type", "function"}) for call in turn.calls]
    run.history.messages.append(
        {
            "role": "assistant",
            "content": turn.content,
            "tool_calls": turn.assistant_calls,
        }
    )
    turn.step["tool_calls"] = []
    turn.step["observation"] = {"results": []}
    turn.images = []
    turn.x11_form_edited = False
    turn.reconciliation_verified = False
    turn.web_plan_required = run.task.web_task.verify_plan and run.web.plan_path is None


def finish_tool_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    if run.context.metadata.get("stop_reason") == "workbook_values_verified":
        return LoopAction.BREAK
    if run.context.metadata.get("stop_reason") in {
        "receipt_payer_verified",
        "receipt_api_batch_verified",
        "receipt_html_batch_verified",
        "stock_count_verified",
    }:
        return LoopAction.BREAK
    if turn.reviewing_expansion:
        run.context.metadata["numeric_expansion_review"] = "write_failed"
        run.context.metadata["stop_reason"] = "workbook_values_verified"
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
    if run.batches.shop_terminal:
        run.context.metadata["stop_reason"] = f"{run.batches.shop_kind}_state_mismatch"
        return LoopAction.BREAK
    if turn.images:
        run.history.messages.append({"role": "user", "content": turn.images})


async def process_tool(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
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
    await observe_images(run, turn, tool)
    await observe_source_reads(run, turn, tool)
    await observe_transcription(run, turn, tool)
    action = await record_and_verify_tool_result(run, turn, tool)
    if action is not None:
        return action


async def process_tool_calls(run: RunState, turn: TurnState) -> LoopAction | None:
    start_tool_turn(run, turn)
    for call, assistant_call in zip(turn.calls, turn.assistant_calls, strict=True):
        action = await process_tool(run, turn, ToolState(call=call, assistant_call=assistant_call))
        if action is LoopAction.BREAK:
            break
        if action is LoopAction.CONTINUE:
            continue
    return finish_tool_turn(run, turn)
