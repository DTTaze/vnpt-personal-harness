"""Acquire and prepare evidence for stock reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.agent.trajectory import record_system_step
from personal_harness.web.transport.reads import collect_web_pages

from .sources import saved_web_sources
from .stock import observed_stock_report_sources, stock_cutoff_sources
from .stock_pages import (
    observed_stock_adjustment_page,
    observed_stock_api,
    observed_stock_history,
    observed_stock_snapshot,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

STOCK_SOURCE_READ_RESERVE_SECONDS = 60
STOCK_CUTOFF_READ_RESERVE_SECONDS = 30

_STOCK_READ_DESCRIPTIONS = {
    "history": "Đọc chứng từ phát sinh sau ngày chốt kiểm kê.",
    "snapshot": "Đọc đủ bảng tồn hiện tại theo kho kiểm kê.",
    "api": "Đọc bảng tồn và chi tiết phiếu kho từ giao diện API.",
}


@dataclass(frozen=True, slots=True)
class StockSources:
    """Reconciliation evidence collected from the available stock listings."""

    history: dict | None = None
    snapshot: dict | None = None
    api: dict | None = None


@dataclass(frozen=True, slots=True)
class _ObservedStock:
    window: tuple[str, str]
    pages: list[dict]
    cookie_file: str


@dataclass(frozen=True, slots=True)
class _StockSnapshot:
    specification: dict
    summary: dict


async def collect_stock_sources(run: RunState) -> StockSources:
    window = run.task.web_task.stock_count_window
    if not window or not _has_stock_read_time(run, STOCK_SOURCE_READ_RESERVE_SECONDS):
        return StockSources()
    cookie = COOKIE_PATH.search(run.instruction)
    if not cookie:
        return StockSources()
    observed = _ObservedStock(
        window,
        [
            page
            for source in run.sources.prepared
            if source["tool"] == "read_web"
            for page in source["result"].get("pages", ())
        ],
        cookie[1],
    )
    history = await _collect_history(run, observed)
    snapshot = None
    if _has_stock_read_time(run, STOCK_SOURCE_READ_RESERVE_SECONDS):
        snapshot = await _collect_snapshot(run, observed, history)
    api = None
    if (
        not (history and snapshot)
        and _has_stock_read_time(run, STOCK_SOURCE_READ_RESERVE_SECONDS)
        and (specification := observed_stock_api(run.instruction, window, observed.pages))
    ):
        result = await _read_stock_source(run, "api", _read_arguments("api", specification, observed))
        if result.get("ok"):
            api = result
    return StockSources(history, snapshot, api)


def _has_stock_read_time(run: RunState, reserve_seconds: int) -> bool:
    return run.time.deadline - run.time.clock() > SERVICE_OUTPUT_RESERVE_SECONDS + reserve_seconds


def _read_arguments(name: str, specification: dict, observed: _ObservedStock) -> dict:
    return {f"stock_{name}": specification, "cookie_file": observed.cookie_file}


async def _read_stock_source(run: RunState, name: str, arguments: dict) -> dict:
    result = await collect_web_pages(run.environment, arguments)
    record_system_step(
        run,
        _STOCK_READ_DESCRIPTIONS[name],
        {"initial_read": {"tool": f"read_stock_{name}", "arguments": arguments, "result": result}},
    )
    return result


async def _collect_history(run: RunState, observed: _ObservedStock) -> dict | None:
    specification = observed_stock_history(run.instruction, observed.window, observed.pages)
    if not specification:
        return None
    result = await _read_stock_source(run, "history", _read_arguments("history", specification, observed))
    if not result.get("ok"):
        return None
    pages = result.get("pages", ())
    run.web.sources.update(saved_web_sources(pages, observed.cookie_file, run.web.sources))
    history = {
        key: result[key] for key in ("listing_url", "count", "documents", "batch_index") if key in result
    }
    if len(pages) == 1:
        history["data_path"] = pages[0]["data_path"]
    return history


async def _collect_snapshot(run: RunState, observed: _ObservedStock, history: dict | None) -> dict | None:
    specification = observed_stock_snapshot(run.instruction, observed.pages)
    if not specification:
        return None
    result = await _read_stock_source(run, "snapshot", _read_arguments("snapshot", specification, observed))
    if not result.get("ok"):
        return None
    summary = {key: result[key] for key in ("listing_url", "records", "pages")}
    if forms_path := _remember_stock_forms(run, observed.cookie_file, result):
        summary["forms_path"] = forms_path
    if not history or not _has_stock_read_time(run, STOCK_CUTOFF_READ_RESERVE_SECONDS):
        return summary
    cutoff = stock_cutoff_sources(run.sources.prepared, history, result, specification, observed.window)
    if cutoff:
        balances = await collect_web_pages(run.environment, {"stock_cutoff": cutoff})
        record_system_step(
            run, "Quy ngược tồn của kho từ các chứng từ đã đối chiếu.", {"stock_cutoff": balances}
        )
        if balances.get("ok"):
            summary["cutoff_balances"] = balances
            _prepare_stock_report(run, observed, _StockSnapshot(specification, summary))
    return summary


def _remember_stock_forms(run: RunState, cookie_file: str, result: dict) -> str | None:
    web = run.web
    web.stock_forms_path = result.get("forms_path")
    if web.stock_forms_path:
        for page in result.get("form_sources", ()):
            source = web.sources.setdefault(page["url"], {"cookie_file": cookie_file})
            source["forms"] = page["forms"]
    return web.stock_forms_path


def _prepare_stock_report(run: RunState, observed: _ObservedStock, snapshot: _StockSnapshot) -> None:
    if not run.stock.write_scope:
        return
    run.stock.report_sources = observed_stock_report_sources(
        run.instruction, run.sources.prepared, snapshot.summary
    )
    adjust_page = observed_stock_adjustment_page(observed.pages, snapshot.summary["listing_url"])
    if (
        run.stock.report_sources
        and not snapshot.specification.get("saved_page")
        and (run.web.stock_forms_path or adjust_page)
    ):
        run.stock.batch_inputs = {
            "snapshot": snapshot.specification,
            "snapshot_path": snapshot.summary["records"]["path"],
            "forms_path": run.web.stock_forms_path,
            "adjust_page": adjust_page,
            "cookie_file": observed.cookie_file,
        }
