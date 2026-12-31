"""Identify web workflows and declared evidence requirements."""

import re
from dataclasses import dataclass
from datetime import date

from ..agent.task_sources import (
    COOKIE_PATH,
    TASK_URL,
    XML_ATTACHMENT,
    declared_mail_labels,
    needs_web_plan,
    reads_web_attachments,
    requested_inbox_day,
    requires_web_write,
)
from ..tools.outputs.requirements import package_output_path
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
    shop_transaction: tuple | None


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
        not desktop
        and expected_outputs
        and COOKIE_PATH.search(instruction)
        and TASK_URL.search(instruction)
    )
    web_visual_marks = web_workflow and "✓" in instruction and "✗" in instruction
    web_attachment_rows = web_workflow and reads_web_attachments(instruction)
    xml_reconciliation = bool(
        web_attachment_rows and re.search(XML_ATTACHMENT, instruction, re.I)
    )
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
    service_write = (
        app_write
        or web_workflow
        and requires_web_write(instruction, include_form_actions=True)
    )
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
    stock_write_scope = (
        declared_stock_write_scope(instruction, json_outputs)
        if stock_count_window
        else None
    )
    approval = (
        approval_scope(instruction, json_outputs[0])
        if verify_web_plan and len(json_outputs) == len(expected_outputs) == 1
        else None
    )
    sales = (
        order_scope(instruction, inbox_day, json_outputs[0], mail_labels)
        if web_workflow
        and service_write
        and len(json_outputs) == len(expected_outputs) == 1
        else None
    )
    shop_transaction = None
    if (
        web_workflow
        and service_write
        and len(json_outputs) == len(expected_outputs) == 1
    ):
        entry = TASK_URL.search(instruction)[0].rstrip(".,;)")
        if scope := discount_scope(instruction, json_outputs[0], entry):
            shop_transaction = (
                "discount",
                scope,
                discount_policy,
                run_discounts,
                DISCOUNT_TOOL,
                DISCOUNT_PROMPT,
            )
        elif scope := refund_scope(instruction, json_outputs[0], entry):
            shop_transaction = (
                "refund",
                scope,
                refund_policy,
                run_refunds,
                REFUND_TOOL,
                REFUND_PROMPT,
            )
        elif scope := warranty_scope(instruction, json_outputs[0], entry):
            shop_transaction = (
                "warranty",
                scope,
                None,
                run_warranties,
                WARRANTY_TOOL,
                WARRANTY_PROMPT,
            )
        elif scope := tender_scope(
            instruction, json_outputs[0], entry, package_path, mail_labels
        ):
            shop_transaction = (
                "tender",
                scope,
                None,
                run_tenders,
                TENDER_TOOL,
                TENDER_PROMPT,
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
