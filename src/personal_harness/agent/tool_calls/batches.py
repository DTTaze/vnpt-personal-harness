"""Apply reviewed approval, order, and shop actions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import ToolTurnAction
from personal_harness.agent.settings import WEB_RECORDS_VERIFIED
from personal_harness.web.evidence.write_observation import observe_service_writes
from personal_harness.web.workflows.approval import run_approval
from personal_harness.web.workflows.orders import run_orders
from personal_harness.web.workflows.promotions import DISCOUNT_CHECKS

from ..trajectory import persist_trajectory
from .transcript import ToolTurnTranscript

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState
    from personal_harness.web.runtime_state import PreparedShopBatch


async def apply_reviewed_batch(run: RunState, turn: TurnState, tool: ToolState) -> ToolTurnAction | None:
    batches = run.batches
    if shop := batches.shop_batch:
        await _apply_shop(run, tool, shop)
        mismatch_reason = f"{shop.transaction.kind}_state_mismatch"
    elif batches.order_batch:
        await _apply_order(run, tool)
        mismatch_reason = "order_state_mismatch"
    elif batches.approval_batch:
        await _apply_approval(run, tool)
        mismatch_reason = "approval_state_mismatch"
    else:
        return None

    observe_service_writes(run, tool)
    ToolTurnTranscript(run.history.messages, turn.step).append_result(tool)
    run.outputs.invalidate_output_check()
    action = ToolTurnAction.END_BATCH
    if tool.result.get("ok") is True:
        run.context.metadata["stop_reason"] = WEB_RECORDS_VERIFIED
        action = ToolTurnAction.END_RUN
    elif tool.result.get("terminal") is True:
        run.context.metadata["stop_reason"] = mismatch_reason
        action = ToolTurnAction.END_RUN
    persist_trajectory(run)
    return action


async def _apply_shop(run: RunState, tool: ToolState, shop: PreparedShopBatch) -> None:
    result = tool.result = await _shop_result(run, tool, shop)
    batches = run.batches
    kind = shop.transaction.kind
    if result.get("ok") is True:
        metric = "verified_warranties" if kind == "warranty" else f"verified_{kind}s"
        run.context.metadata[metric] = result["verified"]
        if kind == "discount":
            run.context.metadata["discount_orders_read_back"] = result["orders_read_back"]
    elif result.get("terminal") is not True:
        if result.get("fallback") or batches.shop_repair:
            batches.shop_batch = None
        else:
            batches.shop_repair = " Đối chiếu lại căn cứ: " + str(result.get("message", ""))


async def _shop_result(run: RunState, tool: ToolState, shop: PreparedShopBatch) -> dict:
    transaction = shop.transaction
    function = transaction.tool_name
    arguments = _reviewed_arguments(tool, function)
    if arguments is None:
        return {"ok": False, "message": f"Cần gọi {function} với dữ liệu đã đối chiếu."}
    if transaction.kind == "discount" and arguments.get("supported") is False:
        return {
            "ok": False,
            "fallback": True,
            "message": "Thể lệ cần xử lý bằng công cụ web chung.",
        }

    rules = {}
    if transaction.kind == "discount":
        rules = {"codes": shop.rules["codes"], "checks": DISCOUNT_CHECKS}
    elif transaction.kind == "refund":
        rules = {"rules": shop.rules}
    return await transaction.run_operation(
        run.environment, run.web.helper, "apply",
        source=shop.source_path, policy=arguments, cookie=shop.cookie_file, **rules,
    )


async def _apply_order(run: RunState, tool: ToolState) -> None:
    batches = run.batches
    batch = batches.order_batch
    arguments = _reviewed_arguments(tool, "apply_order_batch")
    if arguments is None:
        tool.result = {"ok": False, "message": "Cần gọi apply_order_batch với requests và updates."}
    else:
        tool.result = await run_orders(
            run.environment,
            run.web.helper,
            "apply",
            source=batch["source"],
            requests=arguments.get("requests"),
            updates=arguments.get("updates"),
            policy=batch["policy"] or arguments.get("policy"),
            cookie=batch["cookie"],
        )

    if tool.result.get("ok") is True:
        run.context.metadata["verified_orders"] = tool.result["orders"]
        run.context.metadata["verified_order_replies"] = tool.result["replies"]
    elif tool.result.get("terminal") is not True:
        batches.order_repair = " Sửa kế hoạch cho lỗi sau trước khi gọi lại: " + str(tool.result.get("message", ""))


async def _apply_approval(run: RunState, tool: ToolState) -> None:
    batches = run.batches
    batch = batches.approval_batch
    arguments = _reviewed_arguments(tool, "apply_approval_batch")
    if arguments is None:
        tool.result = {"ok": False, "message": "Cần gọi apply_approval_batch với entries."}
    else:
        tool.result = await run_approval(
            run.environment,
            run.web.helper,
            "apply",
            review_path=batch["review_path"],
            entries=arguments.get("entries"),
            cookie=batches.approval_cookie,
            checks=batch["policy_checks"],
        )

    if tool.result.get("ok") is True:
        run.context.metadata["verified_approval_records"] = tool.result["verified"]


def _reviewed_arguments(tool: ToolState, expected_function: str) -> dict | None:
    try:
        arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        arguments = None
    tool.arguments = arguments if isinstance(arguments, dict) else {}
    if tool.call.function.name == expected_function and isinstance(arguments, dict):
        return arguments
    return None
