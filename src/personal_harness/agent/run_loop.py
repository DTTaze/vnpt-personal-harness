"""Coordinate the Harbor task lifecycle and its bounded turn loop."""

import asyncio

from personal_harness.desktop.preparation import prepare_desktop_sources
from personal_harness.desktop.turn_guidance import add_desktop_guidance
from personal_harness.desktop.workflows.credit.turn_guidance import (
    planned_credit_queue_departure,
)
from personal_harness.documents.visual_guidance import (
    add_document_reminders,
    apply_visual_review_prompt,
)
from personal_harness.documents.visual_review import plan_visual_review
from personal_harness.operations.tree.preparation import prepare_tree_sources
from personal_harness.operations.tree.turn_guidance import add_tree_guidance
from personal_harness.web.preparation import (
    prepare_receipt_reports,
    prepare_web_sources,
)
from personal_harness.web.turn_guidance import add_web_guidance, prepare_stock_draft

from .final_outputs import finalize_outputs
from .gateway.completion import request_completion
from .run_state import LoopAction, RunState, TurnState
from .settings import MODEL_REQUEST_TIMEOUT_SECONDS
from .source_reads import read_initial_sources
from .startup import configure_task, start_trajectory
from .tool_calls.execution import process_tool_calls
from .trajectory import persist_trajectory
from .turns.context import prepare_model_context
from .turns.guidance import (
    add_output_guidance,
    add_workflow_evidence,
    install_turn_system_prompt,
)
from .turns.planning import plan_turn, select_turn_phase
from .turns.response import handle_completion
from .turns.tool_selection import select_turn_tools


async def run_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    action = await plan_turn(run, turn)
    if action is not None:
        return action
    plan_visual_review(run, turn)
    turn.phase = select_turn_phase(turn)
    context = prepare_model_context(run, turn)
    prompt = context.prompt
    add_workflow_evidence(run, turn, prompt)
    await add_tree_guidance(run, turn, prompt)
    turn.credit_queue_departure = planned_credit_queue_departure(run)
    add_desktop_guidance(run, turn)
    add_web_guidance(run, turn)
    add_output_guidance(run, turn)
    prepare_stock_draft(run, turn)
    add_document_reminders(run, turn)
    install_turn_system_prompt(run, turn, prompt)
    apply_visual_review_prompt(run, turn, prompt)
    request = select_turn_tools(run, turn, context)
    reply = await request_completion(run, turn, request)
    if isinstance(reply, LoopAction):
        return reply
    action = await handle_completion(run, turn, reply)
    if action is not None:
        return action
    return await process_tool_calls(run, turn)


async def run_agent(run: RunState, client_factory) -> None:
    configure_task(run)
    start_trajectory(run)
    try:
        await _run_with_deadline(run, client_factory)
    except BaseException as error:
        _finish_trajectory(run, original_error=error)
        raise
    else:
        _finish_trajectory(run)


async def _run_with_deadline(run: RunState, client_factory) -> None:
    timing = run.time
    try:
        async with (
            timing.enforce(),
            client_factory(
                api_key=run.gateway.api_key,
                base_url=run.gateway.connection.resolved_base_url,
                timeout=MODEL_REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            ) as client,
        ):
            run.gateway.client = client
            await _run_task(run)
    except TimeoutError:
        if not timing.timeout.expired():
            raise
        run.context.metadata["stop_reason"] = "time_budget"
    except asyncio.CancelledError:
        run.context.metadata["stop_reason"] = "cancelled"
        raise


def _finish_trajectory(run: RunState, *, original_error: BaseException | None = None) -> None:
    run.context.metadata["elapsed_wall_seconds"] = round(run.time.elapsed_wall_seconds(), 3)
    persist_trajectory(run, original_error=original_error)


async def _run_task(run: RunState) -> None:
    await prepare_tree_sources(run)
    if await read_initial_sources(run) is not None:
        return
    if await prepare_web_sources(run) is not None:
        return
    await prepare_desktop_sources(run)
    prepare_receipt_reports(run)

    for index in range(1, run.agent.max_turns + 1):
        if await run_turn(run, TurnState(index)) is LoopAction.BREAK:
            break
    await finalize_outputs(run)
