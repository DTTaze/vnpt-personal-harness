"""Collect pricing and reconciliation evidence from observed task services."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.agent.trajectory import add_step, write_trajectory
from personal_harness.agent.turns.history import web_read_pointer
from personal_harness.web.transport.reads import prefetch_reconciliation_json

from .reconciliation import (
    json_stock_listing,
    pending_report_scope,
    reconciliation_api_reads,
)
from .sources import remember_web_batch, saved_web_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def collect_price_and_invoice_sources(run: RunState) -> None:
    gateway = run.gateway
    history_state = run.history
    sources = run.sources
    timing = run.time
    web = run.web
    outputs = run.outputs
    if web.price_sources:
        web.price_sources["records"] = {}
        for name, url in web.price_sources["listings"].items():
            if timing.deadline - timing.clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + 30:
                break
            read_args = {
                "urls": [url],
                "cookie_file": COOKIE_PATH.search(run.instruction)[1],
                "pagination": {
                    "rows_key": "items",
                    "next_key": "nextOffset",
                    "cursor_key": "offset",
                    "allow_array": True,
                },
            }
            batch_read = SimpleNamespace(name="read_web", arguments=json.dumps(read_args))
            arguments, batch = await run.run_tool(run.environment, batch_read)
            add_step(
                history_state.trajectory,
                "system",
                "Đọc danh sách phục vụ cập nhật giá từ giao diện.",
                extra={
                    "initial_read": {"tool": batch_read.name, "arguments": arguments, "result": batch},
                    "resource": name,
                },
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
            if not batch.get("ok"):
                continue
            web.sources.update(saved_web_sources(batch["pages"], arguments.get("cookie_file"), web.sources))
            if records := batch["pages"][0].get("records"):
                web.price_sources["records"][name] = records
            pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
            sources.prepared.append({"tool": "read_web", "arguments": arguments, "result": pointers})
    if web.reconciliation_pdf_seen and len(outputs.json_outputs) == 1 and web.helper:
        outputs.shape = outputs.json_requirements.get(outputs.json_outputs[0])
        for url, source in list(web.sources.items()):
            routes = web.reconciliation_routes.get(urlsplit(url)[:2], ())
            requests = reconciliation_api_reads(url, routes)
            if not isinstance(outputs.shape, dict) or "listing_scope" in outputs.shape or not requests:
                continue
            cookie = source.get("cookie_file")
            prefetched = await prefetch_reconciliation_json(
                run.environment,
                web.helper + "/task_web.py",
                requests,
                cookie,
            )
            for batch in prefetched:
                add_step(
                    history_state.trajectory,
                    "system",
                    "Nạp nguồn từ endpoint trong script giao diện.",
                    extra={
                        "initial_read": {"tool": "read_web", "result": batch},
                    },
                )
                write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
                if not batch.get("ok"):
                    continue
                pages = batch["pages"]
                if "listing_scope" not in outputs.shape and (
                    scope := pending_report_scope(run.instruction, outputs.shape, pages)
                ):
                    outputs.shape["listing_scope"] = scope
                web.reconciliation_stock_listing = (
                    json_stock_listing(pages) or web.reconciliation_stock_listing
                )
                web.sources.update(saved_web_sources(pages, cookie, web.sources))
                remember_web_batch(web.record_batches, batch)
                pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
                sources.prepared.append({"tool": "read_web", "result": pointers})
            break
