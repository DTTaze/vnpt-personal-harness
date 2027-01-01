"""Read reconciliation listings and details from the observed task origin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_system_step
from personal_harness.web.transport.origins import observed_cookie
from personal_harness.web.transport.reads import prefetch_reconciliation_json

from .compaction import compact_web_observation
from .reconciliation import reconciliation_api_reads, remember_pending_report_scope
from .sources import remember_web_batch, saved_web_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def collect_reconciliation_sources(run: RunState) -> None:
    web = run.web
    outputs = run.outputs
    reconciliation = web.reconciliation
    shape = outputs.single_json_shape
    if shape is None or "listing_scope" in shape or not web.helper or not reconciliation.has_observed_order_index:
        return
    for url, source in web.sources.items():
        if requests := reconciliation_api_reads(url, reconciliation.routes_for(url)):
            cookie = observed_cookie(source)
            break
    else:
        return

    prefetched = await prefetch_reconciliation_json(run.environment, web.helper + "/task_web.py", requests, cookie)
    for batch in prefetched:
        record_system_step(
            run,
            "Nạp nguồn từ endpoint trong script giao diện.",
            {"initial_read": {"tool": "read_web", "result": batch}},
        )
        if not batch.get("ok"):
            continue
        pages = batch["pages"]
        if remember_pending_report_scope(run.instruction, shape, pages) and outputs.output_check_current:
            outputs.note_output_change()
        reconciliation.observe_stock_listing(pages)
        web.sources.update(saved_web_sources(pages, cookie, web.sources))
        remember_web_batch(web.record_batches, batch)
        run.sources.prepared.append({"tool": "read_web", "result": compact_web_observation(batch)})
