"""Inspect generated artifacts and record the results in the trajectory."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.tools.context import OutputToolContext
from personal_harness.tools.output.checks import (
    CHECK_UNAVAILABLE,
    check_outputs,
    match_output_checks,
    output_checks_passed,
)
from personal_harness.web.evidence.reconciliation import package_json_requirements

from .trajectory import add_step

if TYPE_CHECKING:
    from .run_state import OutputProgress, RunState


async def inspect_run_outputs(run: RunState) -> list[dict]:
    review = output_review_context(run.outputs)
    results = await check_outputs(run.environment, review.expected_paths, review.requirements)
    run.context.metadata["output_checks"] = results
    add_step(
        run.history.trajectory,
        "system",
        "Kiểm tra tệp đầu ra trong container.",
        extra={"output_checks": results},
    )
    return [entry for entry in results if entry["status"] not in {"ok", CHECK_UNAVAILABLE}]


def has_verified_outputs(run: RunState) -> bool:
    outputs = run.outputs
    if not outputs.output_check_current:
        return False
    checks = match_output_checks(outputs.paths_to_check, run.context.metadata.get("output_checks"))
    return output_checks_passed(checks)


def remember_verified_output_checks(run: RunState, checks: list[dict]) -> None:
    run.context.metadata["output_checks"] = checks
    run.outputs.output_issues = []
    run.outputs.outputs_changed = False
    run.outputs.output_check_current = True


def output_review_context(outputs: OutputProgress) -> OutputToolContext:
    requirements = package_json_requirements(outputs.output_requirements, outputs.package_output)
    if path := outputs.package_check_path:
        _, catalog, _, unique_contents = outputs.package_output
        directory = {"unique_contents": True} if unique_contents else {}
        if catalog:
            directory["allowed_filenames"] = sorted({name for _, name in catalog})
        requirements = {**requirements, path: directory}
    return OutputToolContext(
        expected_paths=outputs.paths_to_check,
        json_paths=outputs.json_outputs,
        requirements=requirements,
    )
