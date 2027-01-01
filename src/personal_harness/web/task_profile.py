"""Identify web workflows and declared evidence requirements."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from personal_harness.agent.task_sources import (
    COOKIE_PATH,
    TASK_URL,
    XML_ATTACHMENT,
    declared_mail_labels,
    needs_web_plan,
    reads_web_attachments,
    requested_inbox_day,
    requires_web_write,
)
from personal_harness.tools.output.requirements import package_output_path

from .evidence.stock import declared_stock_write_scope, inventory_count_window
from .workflows.approval import approval_scope
from .workflows.orders import order_scope
from .workflows.promotions import (
    DISCOUNT_PROMPT,
    DISCOUNT_TOOL,
    discount_policy,
    discount_scope,
    run_discounts,
)
from .workflows.refunds import (
    REFUND_PROMPT,
    REFUND_TOOL,
    refund_policy,
    refund_scope,
    run_refunds,
)
from .workflows.tenders import TENDER_PROMPT, TENDER_TOOL, run_tenders, tender_scope
from .workflows.warranties import (
    WARRANTY_PROMPT,
    WARRANTY_TOOL,
    run_warranties,
    warranty_scope,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from datetime import date


@dataclass(frozen=True, slots=True, kw_only=True)
class ShopTransaction:
    kind: Literal["discount", "refund", "warranty", "tender"]
    scope: dict
    run_operation: Callable[..., Awaitable[dict]]
    tool: dict
    prompt: str
    read_rules: Callable[[list[dict]], dict | None] | None = None

    @property
    def tool_name(self) -> str:
        return self.tool["function"]["name"]


@dataclass(frozen=True)
class WebTask:
    enabled: bool
    visual_marks: bool
    attachment_rows: bool
    reconcile_xml: bool
    inbox_day: date | None
    mail_plan_day: str | None
    mail_labels: tuple[str, ...]
    package_path: str | None
    service_write: bool
    record_batch: bool
    delivery_receipts: bool
    price_update: bool
    stock_count: bool
    stock_count_window: tuple[str, str] | None
    verify_plan: bool
    stock_write_scope: dict | None
    approval: dict | None
    sales: dict | None
    shop_transaction: ShopTransaction | None


def analyze_web_task(
    instruction: str,
    expected_outputs: list[str],
    json_outputs: tuple[str, ...],
    *,
    desktop: bool,
    app_write: bool,
) -> WebTask:
    task_text = instruction.casefold()
    web_workflow = bool(
        not desktop and expected_outputs and COOKIE_PATH.search(instruction) and TASK_URL.search(instruction)
    )
    web_visual_marks = web_workflow and "✓" in instruction and "✗" in instruction
    web_attachment_rows = web_workflow and reads_web_attachments(instruction)
    xml_reconciliation = bool(web_attachment_rows and re.search(XML_ATTACHMENT, instruction, re.IGNORECASE))
    inbox_day = requested_inbox_day(instruction) if web_workflow else None
    mail_plan_day = (
        inbox_day.isoformat()
        if inbox_day
        and re.search(
            r"\bmã thư mới nhất của khách\b",
            task_text,
        )
        else None
    )
    mail_labels = declared_mail_labels(instruction) if web_workflow else ()
    package_path = package_output_path(instruction) if web_workflow else None
    service_write = app_write or web_workflow and requires_web_write(instruction, include_form_actions=True)
    web_record_batch = bool(
        web_workflow
        and service_write
        and not web_attachment_rows
        and re.search(r"\b(?:giá nhập|phiếu nhập|kiểm kê)\b", task_text)
    )
    delivery_receipts = web_record_batch and all(
        re.search(rf"\b{term}\b", task_text) for term in ("phiếu giao", "phiếu nhập")
    )
    price_update = web_record_batch and all(
        re.search(rf"\b{field}\b", task_text) for field in ("giá nhập", "giá bán")
    )
    stock_count = web_record_batch and bool(re.search(r"\bkiểm kê\b", task_text))
    stock_count_window = inventory_count_window(instruction) if stock_count else None
    verify_web_plan = web_workflow and service_write and needs_web_plan(instruction)
    stock_write_scope = declared_stock_write_scope(instruction, json_outputs) if stock_count_window else None
    approval = (
        approval_scope(instruction, json_outputs[0])
        if verify_web_plan and len(json_outputs) == len(expected_outputs) == 1
        else None
    )
    sales = (
        order_scope(instruction, inbox_day, json_outputs[0], mail_labels)
        if web_workflow and service_write and len(json_outputs) == len(expected_outputs) == 1
        else None
    )
    shop_transaction = (
        _declared_shop_transaction(instruction, json_outputs[0], package_path, mail_labels)
        if web_workflow and service_write and len(json_outputs) == len(expected_outputs) == 1
        else None
    )
    return WebTask(
        enabled=web_workflow,
        visual_marks=web_visual_marks,
        attachment_rows=web_attachment_rows,
        reconcile_xml=xml_reconciliation,
        inbox_day=inbox_day,
        mail_plan_day=mail_plan_day,
        mail_labels=mail_labels,
        package_path=package_path,
        service_write=service_write,
        record_batch=web_record_batch,
        delivery_receipts=delivery_receipts,
        price_update=price_update,
        stock_count=stock_count,
        stock_count_window=stock_count_window,
        verify_plan=verify_web_plan,
        stock_write_scope=stock_write_scope,
        approval=approval,
        sales=sales,
        shop_transaction=shop_transaction,
    )


def _declared_shop_transaction(
    instruction: str, output: str, package_path: str | None, mail_labels: tuple[str, ...]
) -> ShopTransaction | None:
    entry = TASK_URL.search(instruction)[0].rstrip(".,;)")
    if scope := discount_scope(instruction, output, entry):
        return ShopTransaction(
            kind="discount", scope=scope, run_operation=run_discounts, tool=DISCOUNT_TOOL,
            prompt=DISCOUNT_PROMPT, read_rules=discount_policy,
        )
    if scope := refund_scope(instruction, output, entry):
        return ShopTransaction(
            kind="refund", scope=scope, run_operation=run_refunds, tool=REFUND_TOOL,
            prompt=REFUND_PROMPT, read_rules=refund_policy,
        )
    if scope := warranty_scope(instruction, output, entry):
        return ShopTransaction(
            kind="warranty", scope=scope, run_operation=run_warranties, tool=WARRANTY_TOOL, prompt=WARRANTY_PROMPT,
        )
    if scope := tender_scope(instruction, output, entry, package_path, mail_labels):
        return ShopTransaction(
            kind="tender", scope=scope, run_operation=run_tenders, tool=TENDER_TOOL, prompt=TENDER_PROMPT,
        )
    return None
