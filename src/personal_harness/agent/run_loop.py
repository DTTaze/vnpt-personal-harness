"""Coordinate the Harbor task lifecycle and its bounded turn loop."""

import asyncio
from time import time

from personal_harness.desktop.preparation import prepare_desktop_sources
from personal_harness.desktop.turn_guidance import add_desktop_guidance
from personal_harness.documents.visual_guidance import add_visual_guidance
from personal_harness.operations.tree.preparation import prepare_tree_sources
from personal_harness.web.preparation import (
    prepare_receipt_reports,
    prepare_web_sources,
)
from personal_harness.web.turn_guidance import add_web_guidance, prepare_stock_draft

from .deadline import watch_wall_deadline
from .final_outputs import finalize_outputs
from .gateway.completion import request_completion
from .run_state import LoopAction, RunState, TurnState
from .settings import MODEL_REQUEST_TIMEOUT_SECONDS
from .source_reads import read_initial_sources
from .startup import configure_task, start_trajectory
from .tool_calls.execution import process_tool_calls
from .trajectory import write_trajectory
from .turns.context import prepare_model_context
from .turns.guidance import (
    add_output_guidance,
    add_tree_guidance,
    add_workflow_evidence,
)
from .turns.planning import plan_turn, plan_visual_review
from .turns.response import handle_completion
from .turns.tool_selection import select_turn_tools


async def run_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    action = await plan_turn(run, turn)
    if action is not None:
        return action
    plan_visual_review(run, turn)
    prepare_model_context(run, turn)
    add_workflow_evidence(run, turn)
    await add_tree_guidance(run, turn)
    add_desktop_guidance(run, turn)
    add_web_guidance(run, turn)
    add_output_guidance(run, turn)
    prepare_stock_draft(run, turn)
    add_visual_guidance(run, turn)
    select_turn_tools(run, turn)
    action = await request_completion(run, turn)
    if action is not None:
        return action
    action = await handle_completion(run, turn)
    if action is not None:
        return action
    return await process_tool_calls(run, turn)


async def run_agent(agent, instruction, environment, context, *, usable_seconds, run_tool, client_factory):
    run = RunState(agent, instruction, environment, context, run_tool)
    run.time.clock = asyncio.get_running_loop().time
    run.time.deadline = run.time.clock() + usable_seconds
    run.time.wall_started = time()
    run.time.wall_deadline = run.time.wall_started + usable_seconds
    configure_task(run)
    start_trajectory(run)

    run.time.timeout = asyncio.timeout_at(run.time.deadline)
    wall_watcher = None
    try:
        async with (
            run.time.timeout,
            client_factory(
                api_key=run.gateway.api_key,
                base_url=run.gateway.connection.resolved_base_url,
                timeout=MODEL_REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            ) as client,
        ):
            run.gateway.client = client
            wall_watcher = asyncio.create_task(watch_wall_deadline(run.time.timeout, run.time.wall_deadline))
            await prepare_tree_sources(run)
            action = await read_initial_sources(run)
            if action is not None:
                return
            action = await prepare_web_sources(run)
            if action is not None:
                return
            await prepare_desktop_sources(run)
            prepare_receipt_reports(run)
            for index in range(1, agent.max_turns + 1):
                action = await run_turn(run, TurnState(index))
                if action is LoopAction.BREAK:
                    break
                if action is LoopAction.CONTINUE:
                    continue
            await finalize_outputs(run)
    except TimeoutError:
        if not run.time.timeout.expired():
            raise
        context.metadata["stop_reason"] = "time_budget"
    finally:
        if wall_watcher is not None:
            wall_watcher.cancel()
            await asyncio.gather(wall_watcher, return_exceptions=True)
        context.metadata["elapsed_wall_seconds"] = round(time() - run.time.wall_started, 3)
        write_trajectory(run.history.path, run.history.trajectory, context, run.gateway.api_key)
