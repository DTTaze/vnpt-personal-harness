"""Prepare or materialize workbook output from initial evidence."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.agent.trajectory import add_step, write_trajectory

from .payroll import payroll_workbook_command

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def prepare_workbook_sources(run: RunState) -> tuple[list, LoopAction | None]:
    gateway = run.gateway
    history_state = run.history
    outputs = run.outputs
    sources = run.sources
    task = run.task
    general_sources = sources.prepared
    if task.workbook.monthly_maxima:
        scope = task.workbook.requirements[outputs.expected_outputs[0]]
        (area,) = scope["workbook_edit_ranges"]
        final_row = int(re.search(r"\d+$", area["cells"])[0])
        for entry in sources.prepared:
            source = entry["result"]
            if (
                entry["tool"] != "read_table"
                or source.get("path") != scope["workbook_source"]
                or not source.get("overview")
                or source.get("overview_partial")
                or source.get("text_profiles_partial")
            ):
                continue
            outputs.maxima_notes_complete = any(
                profile["sheet"] == area["sheet"]
                and str(profile.get("label")).casefold() == "ghi chú"
                and profile.get("sampled_through_row", 0) >= final_row
                and not profile.get("values_partial")
                and profile.get("distinct_count") == len(profile.get("values", ()))
                and all(not note.get("text_truncated") for note in profile.get("values", ()))
                for profile in source.get("text_profiles", ())
            )
            if outputs.maxima_notes_complete:
                break
    if (
        task.workbook.reads
        and not task.workbook.edits
        and len(outputs.expected_outputs) == 1
        and (
            payroll := payroll_workbook_command(
                run.instruction, sources.prepared, outputs.expected_outputs[0]
            )
        )
    ):
        writer = SimpleNamespace(
            name="write_outputs",
            arguments=json.dumps(
                {
                    "command": payroll,
                    "timeout_sec": 30,
                }
            ),
        )
        _, written = await run.run_tool(
            run.environment,
            writer,
            expected_outputs=outputs.expected_outputs,
            json_requirements=outputs.output_requirements,
        )
        add_step(
            history_state.trajectory,
            "system",
            "Nối bảng công và làm thêm theo mã nhân viên, tính và đọc lại bảng lương.",
            extra={"payroll_workbook": written},
        )
        write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
        if written.get("ok"):
            run.context.metadata["stop_reason"] = "payroll_workbook_verified"
            run.context.metadata["output_checks"] = written.get("output_checks", [])
            return general_sources, LoopAction.BREAK
    return general_sources, None
