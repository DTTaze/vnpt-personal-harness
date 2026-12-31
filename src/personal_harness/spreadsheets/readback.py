"""Decide whether a verified workbook needs a follow-up review."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .review import numeric_expansion_review

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

EXPANSION_REVIEW_RESERVE_SECONDS = 50


def finish_verified_workbook_write(run: RunState, turn: TurnState, tool: ToolState) -> bool:
    workbook = run.task.workbook
    result = tool.result
    if (
        tool.call.function.name != "write_outputs"
        or workbook.plan not in tool.arguments
        or not result.get("ok")
        or not any(check.get("workbook_values_verified") for check in result.get("output_checks", ()))
    ):
        return False

    metadata = run.context.metadata
    outputs = run.outputs
    metadata["output_checks"] = result["output_checks"]
    outputs.output_check_current = True
    if outputs.expansion_review:
        metadata["numeric_expansion_review"] = "verified"
    elif (
        workbook.plan == "numeric_expansion"
        and turn.remaining
        and run.time.deadline - run.time.clock() >= EXPANSION_REVIEW_RESERVE_SECONDS
    ):
        outputs.expansion_review = numeric_expansion_review(tool.arguments[workbook.plan], result)
        if outputs.expansion_review:
            return True
    if workbook.merged_group_steps:
        return False
    metadata["stop_reason"] = "workbook_values_verified"
    return True
