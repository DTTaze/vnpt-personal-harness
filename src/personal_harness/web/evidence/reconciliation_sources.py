"""Select the observed source batches used to build a reconciliation report."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..runtime_state import WebEvidence


def invoice_batch_paths(batches: dict[str, dict]) -> tuple[str, ...]:
    return tuple(path for path, batch in batches.items() if batch.get("invoices"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationSources:
    invoice_batches: tuple[str, ...]
    pdf_index: str | None
    indexed_order_files: tuple[str, ...]
    visual_order_files: tuple[str, ...]
    stock_batches: tuple[str, ...]
    stock_listing: str | None
    can_build_report: bool
    has_complete_stock_listing: bool

    @classmethod
    def from_observations(cls, web: WebEvidence) -> ReconciliationSources:
        batches = web.record_batches
        stock_batches = tuple(path for path, batch in batches.items() if _contains_stock_movements(batch))
        has_complete_stock_batch = any(
            batches[path].get("full_listing") and batches[path].get("complete") for path in stock_batches
        )
        has_invoice_attachments = any(batch.get("xml_attachments") for batch in batches.values())
        has_records = any(_contains_records(batch) for batch in batches.values())
        return cls(
            invoice_batches=invoice_batch_paths(batches),
            pdf_index=web.reconciliation_pdf_index,
            indexed_order_files=tuple(web.reconciliation_indexed_orders),
            visual_order_files=tuple(web.reconciliation_visual_orders),
            stock_batches=stock_batches,
            stock_listing=web.reconciliation_stock_listing,
            can_build_report=bool(web.reconciliation_pdf_index and has_invoice_attachments and has_records),
            has_complete_stock_listing=bool(web.reconciliation_stock_listing or has_complete_stock_batch),
        )

    def tool_arguments(self) -> dict:
        arguments = {}
        if self.invoice_batches:
            arguments["invoice_batches"] = self.invoice_batches
        if self.pdf_index:
            arguments["pdf_index"] = self.pdf_index
            arguments["indexed_order_files"] = list(self.indexed_order_files)
            if self.visual_order_files:
                arguments["visual_order_files"] = list(self.visual_order_files)
        if self.stock_batches:
            arguments["stock_batches"] = list(self.stock_batches)
        if self.stock_listing:
            arguments["stock_listing"] = self.stock_listing
        return arguments


def _contains_stock_movements(batch: dict) -> bool:
    return bool(batch.get("json_stock")) or any(
        {"Mã hàng", "Số lượng"} <= set(headers) for headers in (batch.get("table_headers") or ())
    )


def _contains_records(batch: dict) -> bool:
    return bool((batch.get("fields") and batch.get("table_headers")) or batch.get("json_records"))
