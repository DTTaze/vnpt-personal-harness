"""Inspect generated artifacts and record the results in the trajectory."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.tools.output.checks import check_outputs
from personal_harness.web.evidence.reconciliation import package_json_requirements

from .trajectory import add_step

if TYPE_CHECKING:
    from .run_state import RunState


async def inspect_run_outputs(run: RunState) -> list[dict]:
    outputs = run.outputs
    return await inspect_outputs(
        run.environment,
        outputs.expected_outputs,
        outputs.output_requirements,
        run.context,
        run.history.trajectory,
        package=outputs.package_output,
    )


def has_verified_outputs(run: RunState) -> bool:
    outputs = run.outputs
    if not outputs.output_check_current or not outputs.expected_outputs:
        return False
    checks = run.context.metadata.get("output_checks", ())
    verified_paths = {entry["path"] for entry in checks if entry["status"] == "ok"}
    return verified_paths.issuperset(outputs.expected_outputs) and all(
        entry["status"] == "ok" for entry in checks
    )


async def inspect_outputs(environment, paths, requirements, context, trajectory, *, package=None):
    requirements = package_json_requirements(requirements, package)
    if package:
        path, catalog, _, unique_contents = package
        if catalog or unique_contents:
            paths = [*paths, path]
            directory = {"unique_contents": True} if unique_contents else {}
            if catalog:
                directory["allowed_filenames"] = sorted({name for _, name in catalog})
            requirements = {**requirements, path: directory}
    results = await check_outputs(environment, paths, requirements)
    context.metadata["output_checks"] = results
    add_step(
        trajectory,
        "system",
        "Kiểm tra tệp đầu ra trong container.",
        extra={"output_checks": results},
    )
    return [entry for entry in results if entry["status"] not in {"ok", "check_unavailable"}]
