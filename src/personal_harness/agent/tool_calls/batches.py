"""Apply reviewed approval, order, and shop actions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.web.workflows.approval import run_approval
from personal_harness.web.workflows.orders import run_orders
from personal_harness.web.workflows.promotions import DISCOUNT_CHECKS

from ..trajectory import persist_trajectory
from .transcript import ToolTurnTranscript

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState
    from personal_harness.web.runtime_state import PreparedShopBatch


async def apply_reviewed_batch(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
    batches = run.batches
    turn.started = run.time.clock()
    if shop := batches.shop_batch:
        terminal = await _apply_shop(run, turn, tool, shop)
    elif batches.order_batch:
        terminal = await _apply_order(run, turn, tool)
    elif batches.approval_batch:
        terminal = await _apply_approval(run, turn, tool)
    else:
        return None

    persist_trajectory(run)
    if turn.reconciliation_verified or terminal:
        return LoopAction.BREAK
    return LoopAction.CONTINUE


async def _apply_shop(run: RunState, turn: TurnState, tool: ToolState, shop: PreparedShopBatch) -> bool:
    tool.result = await _shop_result(run, tool, shop)
    _record_reviewed_result(run, turn, tool)
    result = tool.result
    batches = run.batches
    kind = shop.transaction.kind
    terminal = bool(result.get("terminal"))
    batches.shop_terminal_kind = kind if terminal else None
    if turn.reconciliation_verified:
        metric = "verified_warranties" if kind == "warranty" else f"verified_{kind}s"
        run.context.metadata[metric] = result["verified"]
        if kind == "discount":
            run.context.metadata["discount_orders_read_back"] = result["orders_read_back"]
    elif not terminal and (result.get("fallback") or batches.shop_repair):
        batches.shop_batch = None
    elif not terminal:
        batches.shop_repair = " Đối chiếu lại căn cứ: " + str(result.get("message", ""))
    return terminal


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


async def _apply_order(run: RunState, turn: TurnState, tool: ToolState) -> bool:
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

    _record_reviewed_result(run, turn, tool)
    batches.order_terminal = tool.result.get("terminal", False)
    if turn.reconciliation_verified:
        run.context.metadata["verified_orders"] = tool.result["orders"]
        run.context.metadata["verified_order_replies"] = tool.result["replies"]
    elif not batches.order_terminal:
        batches.order_repair = " Sửa kế hoạch cho lỗi sau trước khi gọi lại: " + str(tool.result.get("message", ""))
    return batches.order_terminal


async def _apply_approval(run: RunState, turn: TurnState, tool: ToolState) -> bool:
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

    _record_reviewed_result(run, turn, tool)
    if turn.reconciliation_verified:
        run.context.metadata["verified_approval_records"] = tool.result["verified"]
    batches.approval_terminal = tool.result.get("terminal", False)
    return batches.approval_terminal


def _record_reviewed_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    ToolTurnTranscript(run.history.messages, turn.step).append_result(tool)
    run.outputs.output_check_current = False
    turn.reconciliation_verified = tool.result.get("ok", False)


def _reviewed_arguments(tool: ToolState, expected_function: str) -> dict | None:
    try:
        arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        arguments = None
    tool.arguments = arguments if isinstance(arguments, dict) else {}
    if tool.call.function.name == expected_function and isinstance(arguments, dict):
        return arguments
    return None
