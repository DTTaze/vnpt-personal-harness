"""Prepare or materialize workbook output from initial evidence."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.output_review import has_verified_outputs
from personal_harness.agent.run_state import LoopAction
from personal_harness.agent.trajectory import record_source_step

from .payroll import payroll_workbook_command

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


PAYROLL_WRITE_TIMEOUT_SECONDS = 30


async def prepare_workbook_sources(run: RunState) -> LoopAction | None:
    workbook = run.task.workbook
    prepared = run.sources.prepared
    expected_outputs = run.outputs.expected_outputs
    if workbook.monthly_maxima:
        scope = workbook.requirements[expected_outputs[0]]
        run.outputs.maxima_notes_complete = _has_complete_maxima_notes(prepared, scope)
    if not workbook.reads or workbook.edits or len(expected_outputs) != 1:
        return None
    if command := payroll_workbook_command(run.instruction, prepared, expected_outputs[0]):
        return await _write_payroll(run, command)
    return None


def _has_complete_maxima_notes(prepared: list[dict], scope: dict) -> bool:
    (area,) = scope["workbook_edit_ranges"]
    final_row = int(re.search(r"\d+$", area["cells"])[0])
    for entry in prepared:
        if entry["tool"] != "read_table":
            continue
        source = entry["result"]
        if (
            source.get("path") == scope["workbook_source"]
            and source.get("overview")
            and not source.get("overview_partial")
            and not source.get("text_profiles_partial")
            and any(
                _complete_note_profile(profile, area["sheet"], final_row)
                for profile in source.get("text_profiles", ())
            )
        ):
            return True
    return False


def _complete_note_profile(profile: dict, sheet: str, final_row: int) -> bool:
    notes = profile.get("values", ())
    return (
        profile["sheet"] == sheet
        and str(profile.get("label")).casefold() == "ghi chú"
        and profile.get("sampled_through_row", 0) >= final_row
        and not profile.get("values_partial")
        and profile.get("distinct_count") == len(notes)
        and all(not note.get("text_truncated") for note in notes)
    )


async def _write_payroll(run: RunState, command: str) -> LoopAction | None:
    outputs = run.outputs
    writer = SimpleNamespace(
        name="write_outputs",
        arguments=json.dumps({"command": command, "timeout_sec": PAYROLL_WRITE_TIMEOUT_SECONDS}),
    )
    _, written = await run.run_tool(
        run.environment,
        writer,
        expected_outputs=outputs.expected_outputs,
        json_requirements=outputs.output_requirements,
    )
    metadata = run.context.metadata
    outputs.output_check_current = bool(written.get("ok"))
    if outputs.output_check_current:
        metadata["output_checks"] = written.get("output_checks") or []
    verified = has_verified_outputs(run)
    outputs.output_check_current = verified
    if verified:
        metadata["stop_reason"] = "payroll_workbook_verified"
    record_source_step(
        run,
        "Nối bảng công và làm thêm theo mã nhân viên, tính và đọc lại bảng lương.",
        {"payroll_workbook": written},
    )
    return LoopAction.BREAK if verified else None
