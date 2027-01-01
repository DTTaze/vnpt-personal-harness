"""Keep web observations available for later reads, checks, and reports."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS

from .attachments import link_web_pdf_index, web_pdf_batch
from .compaction import WEB_READ_TOOLS
from .mail import inbox_day_rows, prefetch_inbox_day
from .reconciliation import (
    bind_report_invoice_indexes,
    json_stock_listing,
    remember_pending_report_scope,
    remember_script_routes,
)
from .reconciliation_sources import invoice_batch_paths
from .sources import remember_web_batch, saved_web_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

INBOX_PREFETCH_RESERVE_SECONDS = 80
INBOX_ATTACHMENT_RESERVE_SECONDS = 180
ATTACHMENT_IMAGE_RESERVE_SECONDS = 30
MAX_RECENT_PDF_BATCHES = 6


async def observe_web_read(run: RunState, tool: ToolState) -> None:
    name = tool.call.function.name
    if name in WEB_READ_TOOLS and tool.result.get("ok"):
        await _record_read_pages(run, tool)
    if name == "index_pdfs" and run.web.pdf_batches:
        await _record_attachment_index(run, tool)


async def _record_read_pages(run: RunState, tool: ToolState) -> None:
    web = run.web
    result = tool.result
    web.helper = result["helper_dir"]
    cookie = result.get("cookie_file", tool.arguments.get("cookie_file"))
    if (
        web.inbox_day
        and tool.call.function.name == "read_web"
        and run.time.deadline - run.time.clock() >= INBOX_PREFETCH_RESERVE_SECONDS
    ):
        await prefetch_observed_inbox(run, result, cookie)

    pages = result["pages"]
    web.tables.update(page["url"] for page in pages if page.get("tables"))
    web.sources.update(saved_web_sources(pages, cookie, web.sources))
    if run.task.web_task.reconcile_xml:
        _remember_reconciliation_sources(run, pages)
    if not result.get("reused_prefetch"):
        remember_fresh_read_batches(run, tool.arguments, result)
        if run.task.web_task.reconcile_xml:
            bind_report_invoice_indexes(run.outputs, invoice_batch_paths(web.record_batches))
    remember_attachment_batch(run, result)


async def prefetch_observed_inbox(run: RunState, result: dict, cookie: str | None) -> None:
    web = run.web
    rows = inbox_day_rows(result["pages"], web.inbox_day, attachments=run.task.web_task.attachment_rows)
    if not rows:
        return
    remaining = run.time.deadline - run.time.clock()
    web.prefetched_inbox = await prefetch_inbox_day(
        run.environment,
        result,
        rows,
        cookie,
        index_attachments=remaining >= SERVICE_OUTPUT_RESERVE_SECONDS + INBOX_ATTACHMENT_RESERVE_SECONDS,
    )
    web.inbox_day = None


def remember_fresh_read_batches(run: RunState, arguments: dict, result: dict) -> None:
    task = run.task.web_task
    if not task.enabled:
        return
    web = run.web
    if task.service_write:
        remember_web_batch(web.record_batches, result)
    if "inbox_batch" not in result and (path := result.get("batch_index", {}).get("path")):
        web.page_batches[path] = {"arguments": arguments, "result": result}


def remember_attachment_batch(run: RunState, result: dict) -> None:
    if batch := web_pdf_batch(result):
        run.web.pdf_batches[batch["directory"]] = batch


def _remember_reconciliation_sources(run: RunState, pages: list[dict]) -> None:
    web = run.web
    remember_script_routes(web.reconciliation_routes, pages)
    shape = run.outputs.single_json_shape if run.outputs.has_single_json_report else None
    if shape is None:
        return
    if remember_pending_report_scope(run.instruction, shape, pages):
        run.outputs.note_output_change()
    web.reconciliation_stock_listing = json_stock_listing(pages) or web.reconciliation_stock_listing


async def _record_attachment_index(run: RunState, tool: ToolState) -> None:
    result = tool.result
    batches = run.web.pdf_batches
    if result.get("ok"):
        batch = batches.get(result.get("path", tool.arguments.get("path")))
        recognize_images = (
            run.time.deadline - run.time.clock()
            >= SERVICE_OUTPUT_RESERVE_SECONDS + ATTACHMENT_IMAGE_RESERVE_SECONDS
        )
        if linked := await link_web_pdf_index(
            run.environment, batch, result, recognize_images=recognize_images
        ):
            result["attachment_index"] = linked
            result["duration_ms"] = tool.elapsed_ms(run.time.clock())
    elif result.get("error") in {"invalid_arguments", "not_found"}:
        result["downloaded_pdf_batches"] = [
            {"directory": directory, "count": batch["count"]}
            for directory, batch in list(batches.items())[-MAX_RECENT_PDF_BATCHES:]
        ]
