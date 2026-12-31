"""Apply receipt batches from verified delivery evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.task_sources import COOKIE_PATH

from ..evidence.receipts import observed_receipt_lookup, verified_receipt_confirmation
from ..evidence.sources import saved_web_sources
from ..transport.reads import collect_web_pages

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

HTML_RECEIPT_RESERVE_SECONDS = 85
RECEIPT_CONFIRMATION_RESERVE_SECONDS = 40
HTML_RECEIPT_SOURCE_TOOLS = frozenset({"read_web", "read_web_rows", "record_image_text"})
RECEIPT_TRANSCRIPTION_LIMIT = 8
RECEIPT_WRITE_SAMPLE_LIMIT = 6


@dataclass(frozen=True, slots=True)
class _ReceiptBatch:
    result_field: str
    stop_reason: str
    timeout_seconds: int
    incomplete_write_reminder: str

    async def apply(self, run: RunState, tool: ToolState, script: str) -> None:
        outputs = run.outputs
        writer = SimpleNamespace(
            name="build_json", arguments=json.dumps({"script": script, "timeout_sec": self.timeout_seconds})
        )
        _, result = await run.run_tool(
            run.environment,
            writer,
            json_outputs=outputs.json_outputs,
            web_helper=run.web.helper,
            json_requirements=outputs.output_requirements,
        )
        tool.result[self.result_field] = result
        self._record_result(run, result)

    def _record_result(self, run: RunState, result: dict) -> None:
        metadata = run.context.metadata
        writes = result.get("http_write_responses")
        if writes:
            metadata["service_write_responses"] = writes["total"]
        if result.get("ok"):
            metadata["stop_reason"] = self.stop_reason
            run.outputs.output_check_current = False
        elif writes:
            run.gateway.pending_reminder = self.incomplete_write_reminder


HTML_RECEIPT_BATCH = _ReceiptBatch(
    "receipt_html_batch",
    "receipt_html_batch_verified",
    60,
    "Lô form nhập đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, "
    "rồi ghi báo cáo dựa trên số lượng đã đọc lại.",
)
API_RECEIPT_BATCH = _ReceiptBatch(
    "receipt_api_batch",
    "receipt_api_batch_verified",
    55,
    "Lô nhập API đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, "
    "rồi ghi báo cáo dựa trên các số lượng đã kiểm.",
)


async def observe_delivery_result(run: RunState, tool: ToolState) -> None:
    if not run.task.web_task.delivery_receipts:
        return
    delivery = run.delivery
    delivery.record_decisions(tool.result)
    name = tool.call.function.name
    if name == "submit_web_form" and tool.result.get("ok"):
        confirmation = tool.result.get("confirmation")
        if confirmation and _shows_receipt_quantities(confirmation):
            delivery.preview = confirmation
            await _confirm_reviewed_receipt(run, tool, confirmation)
        elif delivery.preview and tool.arguments.get("captured_page") == delivery.preview["captured_page"]:
            delivery.preview = None
    if delivery.codes:
        delivery.record_saved_receipt(name, tool.result)


def _shows_receipt_quantities(confirmation: dict) -> bool:
    return any(
        len(row) == 2 and row[0].casefold().startswith("số lượng nhập ")
        for table in confirmation["preview"]
        for row in table
    )


async def _confirm_reviewed_receipt(run: RunState, tool: ToolState, confirmation: dict) -> None:
    delivery = run.delivery
    planned = verified_receipt_confirmation(confirmation, tool.arguments, delivery.plans)
    if not (
        planned
        and run.time.deadline - run.time.clock() > RECEIPT_CONFIRMATION_RESERVE_SECONDS
        and planned["captured_page"] not in delivery.automatic_receipt_confirmations
    ):
        return
    delivery.automatic_receipt_confirmations.add(planned["captured_page"])
    confirm_call = SimpleNamespace(name="submit_web_form", arguments=json.dumps(planned))
    _, confirmed = await run.run_tool(
        run.environment, confirm_call, web_helper=run.web.helper, web_sources=run.web.sources
    )
    tool.result["receipt_confirmation_result"] = confirmed
    if writes := confirmed.get("http_write_responses"):
        _record_receipt_confirmation_writes(tool.result, writes)
    if confirmed.get("ok") and not confirmed.get("confirmation"):
        delivery.preview = None


def _record_receipt_confirmation_writes(result: dict, confirmed: dict) -> None:
    initial = result.get("http_write_responses", {})
    result["http_write_responses"] = {
        "total": initial.get("total", 0) + confirmed["total"],
        "sample": [*initial.get("sample", ()), *confirmed.get("sample", ())][:RECEIPT_WRITE_SAMPLE_LIMIT],
    }


async def observe_delivery_transcription(run: RunState, tool: ToolState) -> None:
    if not (
        run.task.web_task.delivery_receipts
        and not run.context.metadata.get("service_write_responses")
        and run.time.deadline - run.time.clock() > SERVICE_OUTPUT_RESERVE_SECONDS
    ):
        return
    await _read_transcribed_receipts(run, tool)
    await apply_api_receipt_batch(run, tool)


async def _read_transcribed_receipts(run: RunState, tool: ToolState) -> None:
    web = run.web
    observed_pages = [
        page
        for entry in run.sources.prepared
        if entry["tool"] == "read_web"
        for page in entry["result"].get("pages", ())
    ]
    if not (lookup := observed_receipt_lookup(observed_pages, web.sources)):
        return
    cookie = COOKIE_PATH.search(run.instruction)[1]
    loaded = await collect_web_pages(
        run.environment,
        {
            "receipt_lookup": lookup,
            "receipt_transcriptions": run.documents.image_text_paths[-RECEIPT_TRANSCRIPTION_LIMIT:],
            "cookie_file": cookie,
        },
    )
    if loaded.get("ok") and loaded.get("pages"):
        web.sources.update(saved_web_sources(loaded["pages"], cookie, web.sources))
        run.delivery.record_decisions(loaded)
        tool.result["receipt_order_read"] = loaded


async def apply_html_receipt_batch(run: RunState, tool: ToolState) -> None:
    delivery = run.delivery
    if not (
        run.task.web_task.delivery_receipts
        and run.web.helper
        and not delivery.html_attempted
        and not delivery.api_attempted
        and not run.context.metadata.get("service_write_responses")
        and run.time.deadline - run.time.clock() > HTML_RECEIPT_RESERVE_SECONDS
        and tool.call.function.name in HTML_RECEIPT_SOURCE_TOOLS
        and (cookie := COOKIE_PATH.search(run.instruction))
        and (script := delivery.html_batch_script(cookie[1], run.sources.prepared))
    ):
        return
    delivery.html_attempted = True
    await HTML_RECEIPT_BATCH.apply(run, tool, script)


async def apply_api_receipt_batch(run: RunState, tool: ToolState) -> None:
    delivery = run.delivery
    if not (delivery.routes and not delivery.api_attempted and run.web.helper):
        return
    cookie = COOKIE_PATH.search(run.instruction)
    if not (script := delivery.api_batch_script(cookie[1])):
        return
    delivery.api_attempted = True
    await API_RECEIPT_BATCH.apply(run, tool, script)
