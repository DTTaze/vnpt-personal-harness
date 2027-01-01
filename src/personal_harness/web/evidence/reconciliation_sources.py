"""Select the observed source batches used to build a reconciliation report."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .reconciliation_state import ReconciliationEvidence, ReconciliationOrderIndex


def invoice_batch_paths(batches: dict[str, dict]) -> tuple[str, ...]:
    return tuple(path for path, batch in batches.items() if batch.get("invoices"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconciliationSources:
    invoice_batches: tuple[str, ...]
    order_index: ReconciliationOrderIndex | None
    stock_batches: tuple[str, ...]
    stock_listing: str | None
    can_build_report: bool
    has_complete_stock_listing: bool

    @classmethod
    def from_observations(cls, evidence: ReconciliationEvidence, batches: dict[str, dict]) -> ReconciliationSources:
        order_index = evidence.order_index
        stock_listing = evidence.stock_listing
        stock_batches = tuple(path for path, batch in batches.items() if _contains_stock_movements(batch))
        has_complete_stock_batch = any(
            batches[path].get("full_listing") and batches[path].get("complete") for path in stock_batches
        )
        has_invoice_attachments = any(batch.get("xml_attachments") for batch in batches.values())
        has_records = any(_contains_records(batch) for batch in batches.values())
        return cls(
            invoice_batches=invoice_batch_paths(batches),
            order_index=order_index,
            stock_batches=stock_batches,
            stock_listing=stock_listing,
            can_build_report=bool(order_index and has_invoice_attachments and has_records),
            has_complete_stock_listing=bool(stock_listing or has_complete_stock_batch),
        )

    def tool_arguments(self) -> dict:
        arguments = {}
        if self.invoice_batches:
            arguments["invoice_batches"] = self.invoice_batches
        if orders := self.order_index:
            arguments["pdf_index"] = orders.path
            arguments["indexed_order_files"] = list(orders.indexed_files)
            if orders.visual_files:
                arguments["visual_order_files"] = list(orders.visual_files)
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
