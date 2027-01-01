"""Keep web observations available for later reads, checks, and reports."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.turns.history import WEB_READ_TOOLS

from .attachments import link_web_pdf_index, web_pdf_batch
from .mail import inbox_day_rows, prefetch_inbox_day
from .reconciliation import (
    json_stock_listing,
    pending_report_scope,
    remember_script_routes,
)
from .sources import remember_web_batch, saved_web_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

INBOX_PREFETCH_RESERVE_SECONDS = 80
INBOX_ATTACHMENT_RESERVE_SECONDS = 180
ATTACHMENT_IMAGE_RESERVE_SECONDS = 30
MAX_RECENT_PDF_BATCHES = 6


async def observe_web_read(run: RunState, turn: TurnState, tool: ToolState) -> None:
    name = tool.call.function.name
    if name in WEB_READ_TOOLS and tool.result.get("ok"):
        await _record_read_pages(run, turn, tool)
    if name == "index_pdfs" and run.web.pdf_batches:
        await _record_attachment_index(run, turn, tool)


async def _record_read_pages(run: RunState, turn: TurnState, tool: ToolState) -> None:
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
        _remember_reconciliation_sources(run, turn.report_shape, pages)
    if not result.get("reused_prefetch"):
        remember_fresh_read_batches(run, tool.arguments, result)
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


def _remember_reconciliation_sources(run: RunState, report_shape: dict | None, pages: list[dict]) -> None:
    web = run.web
    remember_script_routes(web.reconciliation_routes, pages)
    if not isinstance(report_shape, dict):
        return
    if "listing_scope" not in report_shape and (
        scope := pending_report_scope(run.instruction, report_shape, pages)
    ):
        report_shape["listing_scope"] = scope
        run.outputs.output_check_current = False
        run.outputs.outputs_changed = True
    web.reconciliation_stock_listing = json_stock_listing(pages) or web.reconciliation_stock_listing


async def _record_attachment_index(run: RunState, turn: TurnState, tool: ToolState) -> None:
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
            result["duration_ms"] = round((run.time.clock() - turn.started) * 1000)
    elif result.get("error") in {"invalid_arguments", "not_found"}:
        result["downloaded_pdf_batches"] = [
            {"directory": directory, "count": batch["count"]}
            for directory, batch in list(batches.items())[-MAX_RECENT_PDF_BATCHES:]
        ]
