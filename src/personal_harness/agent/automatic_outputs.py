"""Run automatic output writers and accept their verified destinations."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.tools.output.checks import (
    match_output_checks,
    output_checks_passed,
)

from .output_review import output_review_context, remember_verified_output_checks

if TYPE_CHECKING:
    from .run_state import RunState


async def write_checked_outputs(run: RunState, command: str, *, timeout_seconds: int | None = None) -> dict:
    arguments: dict[str, str | int] = {"command": command}
    if timeout_seconds is not None:
        arguments["timeout_sec"] = timeout_seconds
    writer = SimpleNamespace(name="write_outputs", arguments=json.dumps(arguments))
    outputs = run.outputs
    review = output_review_context(outputs)
    outputs.output_check_current = False
    outputs.outputs_changed = True
    _, written = await run.run_tool(
        run.environment,
        writer,
        expected_outputs=review.expected_paths,
        json_requirements=review.requirements,
    )
    if written.get("ok") is not True:
        return written

    checks = match_output_checks(review.expected_paths, written.get("output_checks"))
    if not output_checks_passed(checks):
        return {
            **written,
            "ok": False,
            "error": "output_incomplete",
            "message": "Chưa xác nhận đủ kết quả kiểm tra cho các tệp đích.",
            "output_checks": checks,
        }
    remember_verified_output_checks(run, checks)
    return {**written, "output_checks": checks}
