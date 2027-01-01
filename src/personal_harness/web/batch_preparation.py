"""Prepare reviewed sales, approvals, and shop batches from observed data."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.agent.trajectory import record_system_step
from personal_harness.documents.visual_frames import ObservedImage

from .evidence.sources import observed_pages
from .runtime_state import PreparedShopBatch
from .workflows.approval import filing_deadlines, reimbursement_checks, run_approval
from .workflows.orders import prepare_orders
from .workflows.tenders import prepare_tender

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

    from .task_profile import ShopTransaction

WARRANTY_IMAGE_LIMIT = 4


async def prepare_sales_and_approvals(run: RunState) -> list | dict:
    sales = await _prepare_sales(run)
    approval = await _prepare_approval(run)
    return approval or sales or run.sources.prepared


async def _prepare_sales(run: RunState) -> dict | None:
    scope = run.task.web_task.sales
    if not (scope and run.web.helper):
        return None

    def trace_order_preparation(message, result):
        record_system_step(run, message, {"order_preparation": result})

    sources = run.sources
    batch, images = await prepare_orders(
        run.environment,
        run.web.helper,
        scope,
        sources.prepared,
        COOKIE_PATH.search(run.instruction)[1],
        trace_order_preparation,
    )
    run.batches.order_batch = batch
    if not batch:
        return None
    sources.source_images.extend(images)
    return {key: batch[key] for key in ("evidence", "policy", "policies")}


async def _prepare_approval(run: RunState) -> dict | None:
    scope = run.task.web_task.approval
    if not (scope and run.web.helper):
        return None

    sources = run.sources
    policies = _observed_policies(sources.prepared)
    if not (
        policies
        and len(policies) == len(run.documents.initial_sources.pdf_paths)
        and all(policy.get("lines") and not policy.get("next_args") for policy in policies)
    ):
        return None

    cookie = COOKIE_PATH.search(run.instruction)[1]
    run.batches.approval_cookie = cookie
    batch = await run_approval(
        run.environment,
        run.web.helper,
        "collect",
        scope=scope,
        pages=observed_pages(sources.prepared),
        cookie=cookie,
    )
    if batch.get("ok"):
        records = batch["records"]
        deadlines = filing_deadlines(policies, records)
        batch["filing_deadlines"] = deadlines
        batch["policy_checks"] = reimbursement_checks(policies, records, deadlines)
        run.batches.approval_batch = batch
    record_system_step(
        run,
        "Đọc danh sách, hồ sơ và PDF trong phạm vi duyệt.",
        {"approval_scope": scope, "result": batch},
    )
    return {"policies": policies, "scoped_review": batch} if batch.get("ok") else None


async def prepare_shop_batch(run: RunState) -> None:
    transaction = run.task.web_task.shop_transaction
    if not (transaction and run.web.helper):
        return
    cookie = COOKIE_PATH.search(run.instruction)[1]
    if transaction.kind == "tender":
        batch = await _prepare_tender_batch(run, transaction, cookie)
    elif transaction.kind == "warranty":
        batch = await _prepare_warranty_batch(run, transaction, cookie)
    else:
        batch = await _prepare_policy_batch(run, transaction, cookie)

    run.batches.shop_batch = batch
    if batch and (batch.images or transaction.kind == "tender"):
        run.sources.source_images = batch.images


async def _prepare_tender_batch(run: RunState, transaction: ShopTransaction, cookie: str) -> PreparedShopBatch | None:
    def trace_tender_preparation(message, result):
        record_system_step(run, message, {"tender_preparation": result})

    batch, images = await prepare_tender(
        run.environment, run.web.helper, transaction.scope, run.sources.prepared, cookie, trace_tender_preparation
    )
    if not (path := _prepared_shop_source(batch)):
        return None
    prompt = run.instruction + "\n\n" + json.dumps(batch["evidence"], ensure_ascii=False)
    return PreparedShopBatch(
        transaction=transaction, source_path=path, cookie_file=cookie, prompt_source=prompt, images=images,
    )


async def _prepare_policy_batch(run: RunState, transaction: ShopTransaction, cookie: str) -> PreparedShopBatch | None:
    policies = _observed_policies(run.sources.prepared)
    if not transaction.read_rules or len(policies) != len(run.documents.initial_sources.pdf_paths):
        return None
    rules = transaction.read_rules(policies)
    if not rules:
        return None

    evidence = {}
    if transaction.kind == "refund":
        evidence["pages"] = observed_pages(run.sources.prepared)
    batch = await transaction.run_operation(
        run.environment, run.web.helper, "collect", scope=transaction.scope, cookie=cookie, **evidence
    )
    _record_shop_collection(run, transaction.kind, batch)
    if not (path := _prepared_shop_source(batch)):
        return None
    prompt = run.instruction + "\n\nThể lệ đã đọc từ PDF:\n" + rules["text"]
    if transaction.kind == "refund":
        refund = batch["evidence"]
        prompt += "\n\nNội dung phiếu và sản phẩm đã ghép với đơn:\n" + json.dumps(
            {"request": refund["ticket"]["request"], "requested_items": refund["requested_items"]},
            ensure_ascii=False,
        )
    return PreparedShopBatch(
        transaction=transaction, source_path=path, cookie_file=cookie, prompt_source=prompt, rules=rules,
    )


async def _prepare_warranty_batch(run: RunState, transaction: ShopTransaction, cookie: str) -> PreparedShopBatch | None:
    prepared = run.sources.prepared
    policies = _observed_policies(prepared)
    named_pdfs = len(run.documents.initial_sources.pdf_paths)
    if not (snapshot := _warranty_snapshot(prepared, policies, named_pdfs)):
        return None
    batch = await transaction.run_operation(
        run.environment, run.web.helper, "collect",
        scope=transaction.scope, cookie=cookie, snapshot=snapshot, documents=policies,
    )
    path = _prepared_shop_source(batch)
    images = await _read_warranty_images(run, batch.get("images")) if path else None
    _record_shop_collection(run, transaction.kind, batch)
    if path is None or images is None:
        return None
    prompt = run.instruction + "\n\nCăn cứ đã đọc:\n" + json.dumps(batch["evidence"], ensure_ascii=False)
    return PreparedShopBatch(
        transaction=transaction, source_path=path, cookie_file=cookie, prompt_source=prompt, images=images,
    )


def _warranty_snapshot(prepared: list[dict], policies: list[dict], named_pdfs: int) -> str | None:
    snapshots = [
        read["result"]["snapshot_path"]
        for read in prepared
        if read["tool"] == "read_table" and read["result"].get("snapshot_path")
    ]
    listed_pdfs = {
        path
        for read in prepared
        for path in read["result"].get("source_paths", ())
        if path.casefold().endswith(".pdf")
    }
    if (
        len(snapshots) == 1
        and len(policies) >= named_pdfs
        and listed_pdfs <= {policy.get("path") for policy in policies}
    ):
        return snapshots[0]
    return None


async def _read_warranty_images(run: RunState, candidates: object) -> list[dict] | None:
    if not isinstance(candidates, list) or len(candidates) > WARRANTY_IMAGE_LIMIT:
        return None
    images = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            return None
        path, page, label = candidate.get("path"), candidate.get("page"), candidate.get("label")
        if not (isinstance(path, str) and path and type(page) is int and page > 0 and isinstance(label, str)):
            return None
        call = SimpleNamespace(name="view_image", arguments=json.dumps({"path": path, "page": page}))
        arguments, result = await run.run_tool(run.environment, call)
        image = ObservedImage.take(result, path)
        record_system_step(
            run,
            "Chuẩn bị ảnh xác minh bảo hành.",
            {"initial_read": {"tool": call.name, "arguments": arguments, "result": result}, "label": label},
        )
        if image is None or result.get("ok") is False:
            return None
        images.extend([{"type": "text", "text": label}, image.image_part()])
    return images


def _observed_policies(prepared: list[dict]) -> list[dict]:
    return [read["result"] for read in prepared if read["tool"] == "read_document"]


def _prepared_shop_source(batch: dict | None) -> str | None:
    if batch and batch.get("ok"):
        path = batch.get("source")
        if isinstance(path, str) and path:
            return path
    return None


def _record_shop_collection(run: RunState, kind: str, result: dict) -> None:
    record_system_step(
        run,
        "Đọc phiếu, đơn và dữ liệu nghiệp vụ trong phạm vi yêu cầu.",
        {f"{kind}_preparation": result},
    )
