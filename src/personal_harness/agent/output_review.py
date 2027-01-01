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

from .trajectory import record_system_step

if TYPE_CHECKING:
    from .run_state import OutputProgress, RunState


async def refresh_output_checks(run: RunState) -> None:
    checks = await _read_output_checks(run, run.outputs.paths_to_check)
    _publish_output_checks(run, checks)


async def retry_unavailable_output_checks(run: RunState) -> None:
    current = _current_output_checks(run)
    unavailable = [check["path"] for check in current if check["status"] == CHECK_UNAVAILABLE]
    retried = await _read_output_checks(run, unavailable)
    by_path = {check["path"]: check for check in retried}
    _publish_output_checks(run, [by_path.get(check["path"], check) for check in current])


async def _read_output_checks(run: RunState, paths: list[str]) -> list[dict]:
    review = output_review_context(run.outputs)
    return await check_outputs(run.environment, paths, review.requirements)


def _publish_output_checks(run: RunState, checks: list[dict]) -> None:
    _remember_output_checks(run, checks)
    record_system_step(run, "Kiểm tra tệp đầu ra trong container.", {"output_checks": checks})


def has_verified_outputs(run: RunState) -> bool:
    if not run.outputs.output_check_current:
        return False
    return output_checks_passed(_current_output_checks(run))


def output_check_was_unavailable(run: RunState) -> bool:
    return run.outputs.output_check_current and bool(run.context.metadata.get("output_checks")) and any(
        check["status"] == CHECK_UNAVAILABLE for check in _current_output_checks(run)
    )


def remember_verified_output_checks(run: RunState, checks: list[dict]) -> None:
    _remember_output_checks(run, checks)
    run.outputs.outputs_changed = False


def _remember_output_checks(run: RunState, checks: list[dict]) -> None:
    run.context.metadata["output_checks"] = checks
    run.outputs.output_issues = [check for check in checks if check["status"] not in {"ok", CHECK_UNAVAILABLE}]
    run.outputs.output_check_current = True


def _current_output_checks(run: RunState) -> list[dict]:
    return match_output_checks(run.outputs.paths_to_check, run.context.metadata.get("output_checks"))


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
