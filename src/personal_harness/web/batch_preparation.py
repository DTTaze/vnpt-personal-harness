"""Prepare reviewed sales, approvals, and shop batches from observed data."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.agent.trajectory import add_step, write_trajectory

from .workflows.approval import filing_deadlines, reimbursement_checks, run_approval
from .workflows.orders import prepare_orders
from .workflows.tenders import prepare_tender

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def prepare_sales_and_approvals(run: RunState, general_sources: list) -> list | dict:
    gateway = run.gateway
    history_state = run.history
    sources = run.sources
    task = run.task
    web = run.web
    batches = run.batches
    if task.web_task.sales and web.helper:

        def trace_order_preparation(message, result):
            add_step(history_state.trajectory, "system", message, extra={"order_preparation": result})
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)

        batches.order_batch, attachment_images = await prepare_orders(
            run.environment,
            web.helper,
            task.web_task.sales,
            sources.prepared,
            COOKIE_PATH.search(run.instruction)[1],
            trace_order_preparation,
        )
        if batches.order_batch:
            general_sources = {key: batches.order_batch[key] for key in ("evidence", "policy", "policies")}
            sources.source_images.extend(attachment_images)
    if task.web_task.approval and web.helper:
        policies = [read["result"] for read in sources.prepared if read["tool"] == "read_document"]
        if (
            len(policies) == sources.named_pdfs
            and policies
            and all(policy.get("lines") and not policy.get("next_args") for policy in policies)
        ):
            pages = [
                page
                for read in sources.prepared
                if read["tool"] == "read_web"
                for page in read["result"]["pages"]
            ]
            batches.approval_cookie = COOKIE_PATH.search(run.instruction)[1]
            batch = await run_approval(
                run.environment,
                web.helper,
                "collect",
                scope=task.web_task.approval,
                pages=pages,
                cookie=batches.approval_cookie,
            )
            if batch.get("ok"):
                batches.approval_batch = batch
                batch["filing_deadlines"] = filing_deadlines(policies, batch["records"])
                batch["policy_checks"] = reimbursement_checks(
                    policies, batch["records"], batch["filing_deadlines"]
                )
                general_sources = {"policies": policies, "scoped_review": batch}
            add_step(
                history_state.trajectory,
                "system",
                "Đọc danh sách, hồ sơ và PDF trong phạm vi duyệt.",
                extra={
                    "approval_scope": task.web_task.approval,
                    "result": batch,
                },
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
    return general_sources


async def prepare_shop_batch(run: RunState) -> None:
    gateway = run.gateway
    history_state = run.history
    sources = run.sources
    task = run.task
    web = run.web
    batches = run.batches
    if task.web_task.shop_transaction and task.web_task.shop_transaction[0] == "tender" and web.helper:
        batches.shop_kind, scope, _, batches.run_shop, batches.shop_tool, batches.shop_prompt = (
            task.web_task.shop_transaction
        )
        batches.shop_cookie = COOKIE_PATH.search(run.instruction)[1]

        def trace_tender_preparation(message, result):
            add_step(history_state.trajectory, "system", message, extra={"tender_preparation": result})
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)

        batches.shop_batch, batches.shop_images = await prepare_tender(
            run.environment,
            web.helper,
            scope,
            sources.prepared,
            batches.shop_cookie,
            trace_tender_preparation,
        )
        if batches.shop_batch:
            batches.shop_source = (
                run.instruction + "\n\n" + json.dumps(batches.shop_batch["evidence"], ensure_ascii=False)
            )
            sources.source_images = batches.shop_images
    elif task.web_task.shop_transaction and web.helper:
        batches.shop_kind, scope, read_rules, batches.run_shop, batches.shop_tool, batches.shop_prompt = (
            task.web_task.shop_transaction
        )
        policies = [read["result"] for read in sources.prepared if read["tool"] == "read_document"]
        batches.shop_rules = (
            read_rules(policies) if read_rules and len(policies) == sources.named_pdfs else None
        )
        snapshots = [
            read["result"]["snapshot_path"]
            for read in sources.prepared
            if read["tool"] == "read_table" and read["result"].get("snapshot_path")
        ]
        listed_pdfs = {
            item
            for read in sources.prepared
            for item in read["result"].get("source_paths", ())
            if item.casefold().endswith(".pdf")
        }
        warranty_ready = (
            batches.shop_kind == "warranty"
            and len(snapshots) == 1
            and len(policies) >= sources.named_pdfs
            and listed_pdfs <= {policy.get("path") for policy in policies}
        )
        if batches.shop_rules or warranty_ready:
            batches.shop_cookie = COOKIE_PATH.search(run.instruction)[1]
            collect = {"scope": scope, "cookie": batches.shop_cookie}
            if batches.shop_kind == "refund":
                collect["pages"] = [
                    page
                    for read in sources.prepared
                    if read["tool"] == "read_web"
                    for page in read["result"]["pages"]
                ]
            elif batches.shop_kind == "warranty":
                collect.update(snapshot=snapshots[0], documents=policies)
            batch = await batches.run_shop(run.environment, web.helper, "collect", **collect)
            if batch.get("ok"):
                batches.shop_batch = batch
                if batches.shop_kind == "warranty":
                    batches.shop_source = (
                        run.instruction
                        + "\n\nCăn cứ đã đọc:\n"
                        + json.dumps(
                            batch["evidence"],
                            ensure_ascii=False,
                        )
                    )
                    if len(batch["images"]) <= 4:
                        for candidate in batch["images"]:
                            call = SimpleNamespace(
                                name="view_image",
                                arguments=json.dumps(
                                    {
                                        "path": candidate["path"],
                                        "page": candidate["page"],
                                    }
                                ),
                            )
                            arguments, image = await run.run_tool(run.environment, call)
                            encoded = image.pop("image_base64", None)
                            add_step(
                                history_state.trajectory,
                                "system",
                                "Chuẩn bị ảnh xác minh bảo hành.",
                                extra={
                                    "initial_read": {
                                        "tool": call.name,
                                        "arguments": arguments,
                                        "result": image,
                                    },
                                    "label": candidate["label"],
                                },
                            )
                            write_trajectory(
                                history_state.path, history_state.trajectory, run.context, gateway.api_key
                            )
                            if not encoded:
                                batches.shop_batch = None
                                break
                            batches.shop_images.extend(
                                [
                                    {"type": "text", "text": candidate["label"]},
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:{image['media_type']};base64,{encoded}",
                                        },
                                    },
                                ]
                            )
                    else:
                        batches.shop_batch = None
                    if batches.shop_batch and batches.shop_images:
                        sources.source_images = batches.shop_images
                else:
                    batches.shop_source = (
                        run.instruction + "\n\nThể lệ đã đọc từ PDF:\n" + batches.shop_rules["text"]
                    )
                if batches.shop_kind == "refund":
                    evidence = batch["evidence"]
                    batches.shop_source += "\n\nNội dung phiếu và sản phẩm đã ghép với đơn:\n" + json.dumps(
                        {
                            "request": evidence["ticket"]["request"],
                            "requested_items": evidence["requested_items"],
                        },
                        ensure_ascii=False,
                    )
            add_step(
                history_state.trajectory,
                "system",
                "Đọc phiếu, đơn và dữ liệu nghiệp vụ trong phạm vi yêu cầu.",
                extra={f"{batches.shop_kind}_preparation": batch},
            )
            write_trajectory(history_state.path, history_state.trajectory, run.context, gateway.api_key)
