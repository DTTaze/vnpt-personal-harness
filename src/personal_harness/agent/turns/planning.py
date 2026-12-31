"""Decide what work fits in the remaining model turns and wall time."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.web.turn_planning import (
    plan_stock_reporting,
    plan_web_output_review,
    plan_web_writes,
    prepare_web_report_scope,
)

from ..output_review import inspect_outputs
from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import write_trajectory

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState

OUTPUT_AUDIT_TURN = 10
OUTPUT_AUDIT_REMAINING_TURNS = 4
VERIFIED_OUTPUT_STOP_RESERVE_SECONDS = 15
DOCUMENT_WRITE_RESERVE_SECONDS = 90
LOCAL_BUILD_FALLBACK_TURN = 10


async def plan_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    timing = run.time
    timing.synchronize()
    turn.remaining = run.agent.max_turns - turn.index
    turn.reviewing_expansion = run.outputs.expansion_review is not None
    prepare_web_report_scope(run, turn)
    write_reserve_started = _write_reserve_started(run)
    turn.config_written = run.tree.config_note and run.outputs.outputs_changed
    plan_stock_reporting(run, turn)

    if _output_check_due(run, turn, write_reserve_started):
        await _verify_outputs(run)
    turn.verified_outputs = run.outputs.output_check_current and all(
        entry["status"] == "ok" for entry in run.context.metadata["output_checks"]
    )
    if run.quotations.reply_verified and turn.verified_outputs:
        run.context.metadata["stop_reason"] = "quotation_reply_verified"
        return LoopAction.BREAK

    turn.review_now = turn.verified_outputs and not run.outputs.output_review_used
    plan_web_output_review(run, turn)
    turn.repeated_root = _has_repeated_output_root(run)
    turn.seconds_left = max(0, int(timing.deadline - timing.clock()))
    if turn.seconds_left <= VERIFIED_OUTPUT_STOP_RESERVE_SECONDS and turn.verified_outputs:
        run.context.metadata["stop_reason"] = "time_budget"
        return LoopAction.BREAK

    turn.reminders = []
    _plan_output_build(run, turn)
    plan_web_writes(run, turn)
    turn.write_due = (
        turn.service_report_due
        or _tree_write_due(run, turn, write_reserve_started)
        or _local_output_write_due(run, turn)
    )
    return None


def _write_reserve_started(run: RunState) -> bool:
    task = run.task
    timing = run.time
    has_write_workflow = task.web_task.service_write or task.document_task.enabled or task.tree_workflow
    return has_write_workflow and timing.deadline - timing.clock() <= SERVICE_OUTPUT_RESERVE_SECONDS


def _output_check_due(run: RunState, turn: TurnState, write_reserve_started: bool) -> bool:
    outputs = run.outputs
    return (
        bool(outputs.expected_outputs)
        and not outputs.output_check_current
        and (
            turn.remaining <= OUTPUT_AUDIT_REMAINING_TURNS
            or outputs.outputs_changed
            or turn.index == OUTPUT_AUDIT_TURN
            or write_reserve_started
            or turn.stock_report_due
        )
    )


async def _verify_outputs(run: RunState) -> None:
    outputs = run.outputs
    history = run.history
    outputs.output_issues = await inspect_outputs(
        run.environment,
        outputs.expected_outputs,
        outputs.output_requirements,
        run.context,
        history.trajectory,
        package=outputs.package_output,
    )
    outputs.output_check_current = True
    outputs.outputs_changed = False
    write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)


def _has_repeated_output_root(run: RunState) -> bool:
    return any(item["status"] == "possible_repeated_directory" for item in run.outputs.output_issues)


def _plan_output_build(run: RunState, turn: TurnState) -> None:
    task, outputs, web = run.task, run.outputs, run.web
    ready_to_build = (
        outputs.has_single_json_report
        and len(web.tables) >= 2
        and turn.index >= min(5, max(2, run.agent.max_turns - 2))
        and not outputs.json_builder_succeeded
        and not turn.verified_outputs
        and not task.web_task.service_write
    )
    turn.plan_now = (
        ready_to_build and bool(task.planned_keys) and not outputs.rules_recorded and turn.remaining >= 3
    )
    turn.build_now = ready_to_build and not turn.plan_now
    turn.local_build = (
        bool(outputs.expected_outputs)
        and not turn.verified_outputs
        and not web.sources
        and not run.documents.image_observed
        and not task.web_task.service_write
        and not task.desktop
    )


def _tree_write_due(run: RunState, turn: TurnState, write_reserve_started: bool) -> bool:
    tree = run.tree
    writer = tree.plan_writer
    if not tree.plan_saved:
        if writer == "restore_layers" and turn.review_now:
            return True
        if (tree.archive_manifest is not None or tree.version_groups) and turn.index in (3, 5):
            return True
        if writer == "summarize_logs" and turn.index in (2, 4):
            return True
    if (
        writer == "classify_tree"
        and (turn.index == 1 or run.gateway.recovering_length and turn.index <= 3)
        and tree.contact_sheets
    ):
        return True
    return (
        run.task.tree_workflow
        and bool(run.outputs.output_issues)
        and not turn.repeated_root
        and (
            turn.index == OUTPUT_AUDIT_TURN
            or writer in ("select_versions", "classify_tree")
            and turn.index == 5
            or tree.copy_index
            and turn.index in (14, 18)
            or turn.remaining <= 2
            or write_reserve_started
        )
    )


def _local_output_write_due(run: RunState, turn: TurnState) -> bool:
    if not run.outputs.output_issues:
        return False
    if (
        turn.local_build
        and not run.task.tree_workflow
        and (run.history.repeat_blocked or turn.index >= LOCAL_BUILD_FALLBACK_TURN)
    ):
        return True
    return run.task.document_task.enabled and (
        turn.remaining <= 2 or turn.seconds_left <= DOCUMENT_WRITE_RESERVE_SECONDS
    )


def select_turn_phase(turn: TurnState) -> str:
    if (
        turn.document_visual_review
        or turn.refine_payers
        or turn.resolve_payers
        or turn.refine_reasons
        or turn.read_reasons
    ):
        return "review"
    if turn.transcribe_now:
        return "transcribe"
    if turn.plan_now:
        return "plan"
    if turn.build_now:
        return "build"
    if turn.write_due:
        return "write"
    if turn.review_now:
        return "review"
    return "work"
