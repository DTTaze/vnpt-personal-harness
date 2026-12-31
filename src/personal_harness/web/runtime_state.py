"""Observed web pages and write progress for one task."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True, repr=False)
class WebEvidence:
    helper: str = ""
    image_paths: set = field(default_factory=set)
    inbox_day: Any = field(init=False)
    mail_plan_needs_repair: bool = False
    mail_plan_requested: bool = False
    page_batches: dict = field(default_factory=dict)
    pdf_batches: dict = field(default_factory=dict)
    plan_path: Any = None
    planned_web_build_requested: bool = False
    prefetched_inbox: Any = None
    price_sources: Any = None
    readback_retry_used: bool = False
    recent_web_json: Any = None
    reconciliation_indexed_orders: list = field(init=False)
    reconciliation_pdf_index: Any = field(init=False)
    reconciliation_pdf_seen: bool = field(init=False)
    reconciliation_routes: dict = field(default_factory=dict)
    reconciliation_rules_attempts: int = 0
    reconciliation_stock_listing: Any = None
    reconciliation_visual_orders: list = field(init=False)
    record_batches: dict = field(default_factory=dict)
    record_build_requested: bool = False
    sources: dict = field(default_factory=dict)
    state_update_requested: bool = False
    stock_forms_path: Any = None
    tables: set = field(default_factory=set)
    write_blocked_by_plan: bool = False


@dataclass(slots=True, repr=False)
class ReviewedBatches:
    approval_batch: Any = None
    approval_cookie: Any = None
    approval_terminal: bool = False
    order_batch: Any = None
    order_repair: str = ""
    order_terminal: bool = False
    run_shop: Any = field(init=False)
    shop_batch: Any = None
    shop_cookie: Any = field(init=False)
    shop_images: list = field(default_factory=list)
    shop_kind: Any = field(init=False)
    shop_prompt: Any = field(init=False)
    shop_repair: str = ""
    shop_rules: Any = field(init=False)
    shop_source: Any = field(init=False)
    shop_terminal: bool = False
    shop_tool: Any = field(init=False)


@dataclass(slots=True, repr=False)
class StockEvidence:
    acknowledged_stock_adjustments: dict = field(default_factory=dict)
    basis_path: Any = None
    batch_inputs: dict | None = None
    report_adjustments: dict = field(default_factory=dict)
    report_attempts: int = 0
    report_sources: Any = None
    resume_requested: bool = False
    write_scope: dict = field(init=False)


@dataclass(slots=True, repr=False)
class DeliveryEvidence:
    api_attempted: bool = False
    automatic_receipt_confirmations: set = field(default_factory=set)
    codes: Any = field(init=False)
    html_attempted: bool = False
    plans: dict = field(default_factory=dict)
    preview: Any = None
    refusal_codes: Any = field(init=False)
    rejections: dict = field(default_factory=dict)
    routes: set = field(init=False)
    saved_delivery_receipts: dict = field(default_factory=dict)
    sources: set = field(init=False)
