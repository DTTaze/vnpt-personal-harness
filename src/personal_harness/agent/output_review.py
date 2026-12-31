"""Inspect generated artifacts and record the results in the trajectory."""

from personal_harness.tools.output.checks import check_outputs
from personal_harness.web.evidence.reconciliation import package_json_requirements

from .trajectory import add_step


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
