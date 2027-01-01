"""Capture quotation evidence using the observed desktop and remaining time."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_system_step

from ..frames import DesktopSample, preserve_desktop_frame
from .quotations import (
    collect_quotation_evidence,
    quotation_report_tool,
    quotation_source_facts,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

QUOTATION_READ_RESERVE_SECONDS = 140
RECENT_QUOTATION_IMAGE_PARTS = 4


@dataclass(slots=True)
class QuotationCapture:
    run: RunState

    def within_budget(self) -> bool:
        timing = self.run.time
        return timing.deadline - timing.clock() >= QUOTATION_READ_RESERVE_SECONDS

    async def screen(self, actions: list[dict], note: str) -> dict:
        run = self.run
        call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": actions}))
        arguments, result = await run.run_tool(run.environment, call, remote_desktop=run.task.remote_desktop)
        sample = DesktopSample.detach_image(arguments, result)
        if sample.image_data:
            run.quotations.current_image[:] = sample.image_parts(f"{note} Ảnh hiện tại {result['path']}.")
            self._preserve(sample)
        record_system_step(run, note, {"quotation_screen": sample.evidence()})
        return result

    async def enlarge(self, path: str, region: list[int], note: str) -> list[dict] | None:
        run = self.run
        call = SimpleNamespace(name="view_image", arguments=json.dumps({"path": path, "region": region}))
        arguments, result = await run.run_tool(run.environment, call)
        sample = DesktopSample.detach_image(arguments, result)
        self._preserve(sample)
        record_system_step(run, note, {"quotation_image": sample.evidence()})
        return sample.image_parts(note) if sample.image_data else None

    async def draft_text(self, frame: dict, top: int) -> str:
        run = self.run
        width, height = frame["size"]
        call = SimpleNamespace(
            name="ocr_image",
            arguments=json.dumps(
                {
                    "path": frame["path"],
                    "language": "eng",
                    "psm": 11,
                    "region": [0, top + 8, width, height - top - 36],
                    "max_lines": 28,
                }
            ),
        )
        arguments, result = await run.run_tool(run.environment, call)
        record_system_step(
            run,
            "Đọc lại người nhận và mã thư trong vùng soạn.",
            {"quotation_draft": {"arguments": arguments, "result": result}},
        )
        return "\n".join(result.get("lines", ()))

    def _preserve(self, sample: DesktopSample) -> None:
        run = self.run
        if sample.image_data and run.agent.options.desktop_trace_frames:
            preserve_desktop_frame(
                run.agent.logs_dir,
                sample.result,
                sample.image_data,
                name=f"quote-{len(run.history.trajectory['steps'])}",
            )


async def prepare_quotation_sources(run: RunState) -> None:
    quotations = run.quotations
    reader = QuotationCapture(run)
    quotations.current_image = []
    quotations.capture = reader.screen
    quotations.draft_text = reader.draft_text
    frame, quotations.evidence, quotations.images = await collect_quotation_evidence(
        run.desktop.remote_view, reader
    )
    if frame.get("frame_sha256"):
        run.desktop.remote_view = frame
    if quotations.evidence:
        run.context.metadata["quotation_source_count"] = len(quotations.evidence["quotes"])
        if len(run.outputs.json_outputs) == 1:
            quotations.structured_quotation_tool = quotation_report_tool(quotations.evidence)
            if quotations.structured_quotation_tool:
                quotations.facts = quotation_source_facts(quotations.evidence)
    elif quotations.current_image:
        run.history.messages.append(
            {
                "role": "user",
                "content": [*quotations.images[-RECENT_QUOTATION_IMAGE_PARTS:], *quotations.current_image],
            }
        )
