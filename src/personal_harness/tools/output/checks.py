"""Run output validation and return evidence about generated artifacts."""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterable
from typing import TYPE_CHECKING

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.output.programs.output_verification import CHECK_OUTPUTS

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

OUTPUT_CHECK_TIMEOUT_SECONDS = 8
CHECK_UNAVAILABLE = "check_unavailable"


async def check_outputs(
    environment: BaseEnvironment, paths: Iterable[str], requirements: dict | None = None
) -> list[dict]:
    expected_paths = tuple(dict.fromkeys(paths))
    if not expected_paths:
        return []
    records = None
    try:
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                CHECK_OUTPUTS,
                json.dumps(requirements or {}),
                *expected_paths,
            ]
        )
        result = await exec_in_container(environment, command, OUTPUT_CHECK_TIMEOUT_SECONDS)
        if result.return_code == 0:
            records = json.loads(result.stdout)
    except (TimeoutError, TypeError, ValueError):
        pass
    return match_output_checks(expected_paths, records)


def match_output_checks(paths: Iterable[str], records: object) -> list[dict]:
    """Return one check per requested path, in request order."""
    checks: dict[str, dict | None] = dict.fromkeys(paths)
    if isinstance(records, list):
        for record in records:
            path = record.get("path") if isinstance(record, dict) else None
            if not isinstance(path, str) or path not in checks:
                continue
            status = record.get("status")
            checks[path] = (
                record if checks[path] is None and isinstance(status, str) and status.strip()
                else {"path": path, "status": CHECK_UNAVAILABLE}
            )
    return [check or {"path": path, "status": CHECK_UNAVAILABLE} for path, check in checks.items()]


def output_checks_passed(checks: list[dict]) -> bool:
    return bool(checks) and all(check["status"] == "ok" for check in checks)
