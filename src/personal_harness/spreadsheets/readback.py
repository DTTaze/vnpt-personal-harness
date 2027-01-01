"""Decide whether a verified workbook needs a follow-up review."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.output_review import remember_verified_output_checks
from personal_harness.tools.output.checks import (
    match_output_checks,
    output_checks_passed,
)

from .review import NumericExpansionReview

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

EXPANSION_REVIEW_RESERVE_SECONDS = 50


def finish_verified_workbook_write(run: RunState, turn: TurnState, tool: ToolState) -> bool:
    workbook = run.task.workbook
    result = tool.result
    if (
        tool.call.function.name != "write_outputs"
        or workbook.plan not in tool.arguments
        or result.get("ok") is not True
    ):
        return False
    checks = _verified_workbook_checks(run, result.get("output_checks"))
    if checks is None:
        return False

    metadata = run.context.metadata
    outputs = run.outputs
    remember_verified_output_checks(run, checks)
    if outputs.expansion_review:
        metadata["numeric_expansion_review"] = "verified"
        outputs.expansion_review = None
    elif (
        workbook.plan == "numeric_expansion"
        and turn.remaining
        and run.time.deadline - run.time.clock() >= EXPANSION_REVIEW_RESERVE_SECONDS
    ):
        outputs.expansion_review = NumericExpansionReview.from_write(tool.arguments[workbook.plan], result)
        if outputs.expansion_review:
            return True
    if workbook.merged_group_steps:
        return False
    metadata["stop_reason"] = "workbook_values_verified"
    return True


def finish_unconfirmed_expansion_review(run: RunState, outcome: str) -> None:
    outputs = run.outputs
    metadata = run.context.metadata
    retained = outputs.output_check_current and _verified_workbook_checks(run, metadata.get("output_checks"))
    metadata["numeric_expansion_review"] = outcome
    metadata["stop_reason"] = "workbook_values_verified" if retained else "output_unverified"
    outputs.expansion_review = None


def _verified_workbook_checks(run: RunState, records: object) -> list[dict] | None:
    checks = match_output_checks(run.outputs.paths_to_check, records)
    if len(checks) == 1 and output_checks_passed(checks) and checks[0].get("workbook_values_verified") is True:
        return checks
    return None
