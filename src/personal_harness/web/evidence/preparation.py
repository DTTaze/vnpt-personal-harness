"""Collect stock, pricing and reconciliation evidence from observed task services."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.agent.trajectory import add_step, write_trajectory
from personal_harness.agent.turns.history import web_read_pointer
from personal_harness.web.transport.reads import (
    collect_web_pages,
    prefetch_reconciliation_json,
)

from .reconciliation import (
    json_stock_listing,
    pending_report_scope,
    reconciliation_api_reads,
)
from .sources import remember_web_batch, saved_web_sources
from .stock import (
    observed_stock_adjustment_page,
    observed_stock_api,
    observed_stock_history,
    observed_stock_report_sources,
    observed_stock_snapshot,
    stock_cutoff_sources,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


@dataclass(frozen=True, slots=True)
class StockSources:
    """Reconciliation evidence collected from the available stock listings."""

    history: dict | None
    snapshot: dict | None
    api: dict | None


async def collect_stock_sources(run: RunState) -> StockSources:
    gateway = run.gateway
    history_state = run.history
    sources = run.sources
    task = run.task
    timing = run.time
    web = run.web
    stock_history = None
    stock_snapshot = None
    stock_api = None
    if (
        task.web_task.stock_count_window
        and timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
    ):
        observed_pages = [
            page
            for source in sources.prepared
            if source["tool"] == "read_web"
            for page in source["result"].get("pages", ())
        ]
        if history_spec := observed_stock_history(
            run.instruction, task.web_task.stock_count_window, observed_pages
        ):
            arguments = {
                "stock_history": history_spec,
                "cookie_file": COOKIE_PATH.search(run.instruction)[1],
            }
            history = await collect_web_pages(run.environment, arguments)
            add_step(
                history_state.trajectory,
                "system",
                "Đọc chứng từ phát sinh sau ngày chốt kiểm kê.",
                extra={
                    "initial_read": {
                        "tool": "read_stock_history",
                        "arguments": arguments,
                        "result": history,
                    },
                },
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
            if history.get("ok"):
                history_pages = history.get("pages", ())
                web.sources.update(saved_web_sources(history_pages, arguments["cookie_file"], web.sources))
                stock_history = {
                    key: history[key]
                    for key in ("listing_url", "count", "documents", "batch_index")
                    if key in history
                }
                if len(history_pages) == 1:
                    stock_history["data_path"] = history_pages[0]["data_path"]
        if timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60 and (
            snapshot_spec := observed_stock_snapshot(run.instruction, observed_pages)
        ):
            arguments = {
                "stock_snapshot": snapshot_spec,
                "cookie_file": COOKIE_PATH.search(run.instruction)[1],
            }
            snapshot = await collect_web_pages(run.environment, arguments)
            add_step(
                history_state.trajectory,
                "system",
                "Đọc đủ bảng tồn hiện tại theo kho kiểm kê.",
                extra={
                    "initial_read": {
                        "tool": "read_stock_snapshot",
                        "arguments": arguments,
                        "result": snapshot,
                    },
                },
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
            if snapshot.get("ok"):
                stock_snapshot = {key: snapshot[key] for key in ("listing_url", "records", "pages")}
                web.stock_forms_path = snapshot.get("forms_path")
                if web.stock_forms_path:
                    stock_snapshot["forms_path"] = web.stock_forms_path
                    for page in snapshot.get("form_sources", ()):
                        web.sources.setdefault(page["url"], {"cookie_file": arguments["cookie_file"]})
                        web.sources[page["url"]]["forms"] = page["forms"]
                if (
                    stock_history
                    and timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 30
                    and (
                        cutoff_sources := stock_cutoff_sources(
                            sources.prepared,
                            stock_history,
                            snapshot,
                            snapshot_spec,
                            task.web_task.stock_count_window,
                        )
                    )
                ):
                    cutoff_result = await collect_web_pages(run.environment, {"stock_cutoff": cutoff_sources})
                    add_step(
                        history_state.trajectory,
                        "system",
                        "Quy ngược tồn của kho từ các chứng từ đã đối chiếu.",
                        extra={"stock_cutoff": cutoff_result},
                    )
                    write_trajectory(
                        history_state.path, history_state.trajectory, run.context, gateway.api_key
                    )
                    if cutoff_result.get("ok"):
                        stock_snapshot["cutoff_balances"] = cutoff_result
                        if run.stock.write_scope:
                            run.stock.report_sources = observed_stock_report_sources(
                                run.instruction, sources.prepared, stock_snapshot
                            )
                            adjust_page = observed_stock_adjustment_page(
                                observed_pages, snapshot["listing_url"]
                            )
                            if (
                                run.stock.report_sources
                                and not snapshot_spec.get("saved_page")
                                and (web.stock_forms_path or adjust_page)
                            ):
                                run.stock.batch_inputs = {
                                    "snapshot": snapshot_spec,
                                    "snapshot_path": snapshot["records"]["path"],
                                    "forms_path": web.stock_forms_path,
                                    "adjust_page": adjust_page,
                                    "cookie_file": arguments["cookie_file"],
                                }
        if (
            not (stock_history and stock_snapshot)
            and timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
            and (
                api_spec := observed_stock_api(
                    run.instruction, task.web_task.stock_count_window, observed_pages
                )
            )
        ):
            arguments = {"stock_api": api_spec, "cookie_file": COOKIE_PATH.search(run.instruction)[1]}
            api_sources = await collect_web_pages(run.environment, arguments)
            add_step(
                history_state.trajectory,
                "system",
                "Đọc bảng tồn và chi tiết phiếu kho từ giao diện API.",
                extra={
                    "initial_read": {
                        "tool": "read_stock_api",
                        "arguments": arguments,
                        "result": api_sources,
                    },
                },
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
            if api_sources.get("ok"):
                stock_api = api_sources
    return StockSources(stock_history, stock_snapshot, stock_api)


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
