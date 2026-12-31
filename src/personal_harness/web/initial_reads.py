"""Follow observed web sources before model turns and record their evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_source_step
from personal_harness.agent.turns.history import web_read_pointer
from personal_harness.tools.context import ToolContext, ToolRequest, WebToolContext

from .evidence.read_observation import (
    prefetch_observed_inbox,
    remember_attachment_batch,
    remember_fresh_read_batches,
)
from .evidence.reconciliation import (
    ledger_reference_rule,
    observed_price_sources,
    pending_report_scope,
    reconciliation_listing_reads,
    remember_script_routes,
)
from .evidence.sources import named_web_links, remember_web_batch, saved_web_sources
from .transport.row_reads import read_observed_rows

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState
    from personal_harness.agent.source_reads import InitialObservation

STOCK_NAVIGATION_LABELS = ("kho", "tồn kho", "chứng từ kho", "danh sách phiếu kho", "lịch sử kho")


@dataclass(slots=True)
class InitialWebNavigation:
    rounds_left: int
    labels: tuple[str, ...] = ()
    seen: set[str] = field(default_factory=set)

    def follow(self, instruction: str, observation: InitialObservation) -> SimpleNamespace | None:
        if self.rounds_left == 0:
            return None
        self.rounds_left -= 1
        arguments = observation.arguments
        pages = observation.result["pages"]
        self.seen.update(arguments["urls"])
        self.seen.update(page["url"] for page in pages)
        links = named_web_links(instruction, pages, seen=self.seen, navigation_labels=self.labels)
        if not links:
            return None
        return SimpleNamespace(
            name="read_web",
            arguments=json.dumps(
                {"urls": links, "cookie_file": arguments["cookie_file"], "inspect_scripts": not self.labels}
            ),
        )


async def prefetch_initial_inbox(run: RunState, observation: InitialObservation) -> None:
    if run.web.inbox_day and not run.task.web_task.sales and observation.result.get("ok"):
        await prefetch_observed_inbox(run, observation.result, observation.arguments.get("cookie_file"))


def observe_initial_reconciliation(run: RunState, observation: InitialObservation) -> None:
    if not run.task.web_task.reconcile_xml:
        return
    if observation.tool == "read_table":
        _record_ledger_rule(run, observation.result)
    elif observation.tool == "index_pdfs":
        _record_reconciliation_index(run, observation.result)


def remember_initial_web_page(run: RunState, observation: InitialObservation) -> None:
    result = observation.result
    pages = result["pages"]
    arguments = observation.arguments
    task = run.task.web_task
    outputs = run.outputs
    web = run.web
    web.helper = result["helper_dir"]
    if task.price_update and web.price_sources is None:
        web.price_sources = observed_price_sources(pages)
    if task.reconcile_xml:
        remember_script_routes(web.reconciliation_routes, pages)
        if len(outputs.json_outputs) == 1:
            outputs.shape = outputs.json_requirements.get(outputs.json_outputs[0])
            if (
                isinstance(outputs.shape, dict)
                and "listing_scope" not in outputs.shape
                and (scope := pending_report_scope(run.instruction, outputs.shape, pages))
            ):
                outputs.shape["listing_scope"] = scope
    web.sources.update(saved_web_sources(pages, arguments.get("cookie_file"), web.sources))
    remember_fresh_read_batches(run, arguments, result)
    remember_attachment_batch(run, result)


async def read_initial_reconciliation_details(run: RunState, pages: list[dict]) -> None:
    web = run.web
    outputs = run.outputs
    if not (
        web.reconciliation_pdf_seen and len(outputs.json_outputs) == 1 and isinstance(outputs.shape, dict)
    ):
        return
    context = ToolContext(web=WebToolContext(sources=web.sources, inherit_listing_fields=True))
    for selection, filters in reconciliation_listing_reads(pages, outputs.shape.get("listing_scope")):
        request = ToolRequest(run.environment, "read_web_rows", selection, context)
        details = await read_observed_rows(request, cell_filters=filters)
        record_source_step(
            run,
            "Nạp chi tiết từ bảng nguồn đã đọc.",
            {
                "initial_read": {
                    "tool": "read_web_rows",
                    "arguments": selection,
                    "cell_filters": filters,
                    "result": details,
                },
            },
        )
        if not details.get("ok"):
            continue
        remember_web_batch(web.record_batches, details)
        batch_path = details.get("batch_index", {}).get("path")
        if batch_path and not filters:
            batch = web.record_batches.get(batch_path)
            listing_count = next(
                table["row_count"]
                for page in pages
                if page.get("data_path") == selection["data_path"]
                for table in page.get("tables", ())
                if table.get("index") == selection["table_index"]
            )
            if batch and batch["count"] == listing_count:
                batch["full_listing"] = True
        web.sources.update(saved_web_sources(details["pages"], details.get("cookie_file"), web.sources))
        if batch_path:
            web.page_batches[batch_path] = {"arguments": selection, "result": details}
        pointers = json.loads(web_read_pointer(json.dumps(details, ensure_ascii=False)))
        run.sources.prepared.append({"tool": "read_web_rows", "arguments": selection, "result": pointers})


def _record_ledger_rule(run: RunState, table: dict) -> None:
    outputs = run.outputs
    if len(outputs.json_outputs) != 1:
        return
    outputs.shape = outputs.json_requirements.get(outputs.json_outputs[0])
    if (
        isinstance(outputs.shape, dict)
        and "dated_references" not in outputs.shape
        and (rule := ledger_reference_rule(run.instruction, outputs.shape, table))
    ):
        outputs.shape["dated_references"] = rule
        run.context.metadata["ledger_reference_cutoff"] = rule["cutoff"]
        history = run.history
        history.system_prompt += (
            f" Báo cáo kiểm mã dòng từ {rule['path']} theo ngày chốt {rule['cutoff']}. "
            "Tạo danh sách mã cùng vòng lọc và tính tổng, tránh chép mã thủ công."
        )
        history.messages[0] = {"role": "system", "content": history.system_prompt}


def _record_reconciliation_index(run: RunState, result: dict) -> None:
    index_path = result.get("index_path")
    if not index_path:
        return
    web = run.web
    web.reconciliation_pdf_seen = True
    if result.get("unindexed_files"):
        return
    documents = result.get("documents", ())
    unread = [document["file"] for document in documents if document.get("unread")]
    observed = {panel["file"] for frame in result.get("checkpoints", ()) for panel in frame.get("panels", ())}
    if set(unread) <= observed:
        web.reconciliation_pdf_index = index_path
        web.reconciliation_visual_orders = unread
        web.reconciliation_indexed_orders = [document["file"] for document in documents]
        web.reconciliation_indexed_orders.extend(
            name for duplicates in (result.get("duplicates") or {}).values() for name in duplicates
        )
