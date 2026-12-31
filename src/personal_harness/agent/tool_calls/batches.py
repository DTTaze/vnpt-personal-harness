"""Apply reviewed approval, order, and shop actions."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.web.workflows.approval import run_approval
from personal_harness.web.workflows.orders import run_orders
from personal_harness.web.workflows.promotions import DISCOUNT_CHECKS

from ..trajectory import write_trajectory

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def apply_reviewed_batch(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
    batches = run.batches
    history = run.history
    turn.started = run.time.clock()
    if batches.shop_batch:
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.arguments = {}
        if tool.call.function.name != turn.function_name or not isinstance(tool.arguments, dict):
            tool.result = {"ok": False, "message": f"Cần gọi {turn.function_name} với dữ liệu đã đối chiếu."}
        elif batches.shop_kind == "discount" and tool.arguments.get("supported") is False:
            tool.result = {
                "ok": False,
                "fallback": True,
                "message": "Thể lệ cần xử lý bằng công cụ web chung.",
            }
        else:
            rules = {}
            if batches.shop_kind == "discount":
                rules = {"codes": batches.shop_rules["codes"], "checks": DISCOUNT_CHECKS}
            elif batches.shop_kind == "refund":
                rules = {"rules": batches.shop_rules}
            tool.result = await batches.run_shop(
                run.environment,
                run.web.helper,
                "apply",
                source=batches.shop_batch["source"],
                policy=tool.arguments,
                cookie=batches.shop_cookie,
                **rules,
            )
        output = json.dumps(tool.result, ensure_ascii=False)
        turn.step["tool_calls"].append(
            {
                "tool_call_id": tool.call.id,
                "function_name": tool.call.function.name,
                "arguments": tool.arguments,
            }
        )
        turn.step["observation"]["results"].append({"source_call_id": tool.call.id, "content": output})
        history.messages.append({"role": "tool", "tool_call_id": tool.call.id, "content": output})
        run.outputs.output_check_current = False
        turn.reconciliation_verified = tool.result.get("ok", False)
        batches.shop_terminal = tool.result.get("terminal", False)
        if turn.reconciliation_verified:
            metric = (
                "verified_warranties" if batches.shop_kind == "warranty" else f"verified_{batches.shop_kind}s"
            )
            run.context.metadata[metric] = tool.result["verified"]
            if batches.shop_kind == "discount":
                run.context.metadata["discount_orders_read_back"] = tool.result["orders_read_back"]
        elif not batches.shop_terminal and (tool.result.get("fallback") or batches.shop_repair):
            batches.shop_batch = None
        elif not batches.shop_terminal:
            batches.shop_repair = " Đối chiếu lại căn cứ: " + str(tool.result.get("message", ""))
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if turn.reconciliation_verified or batches.shop_terminal:
            return LoopAction.BREAK
        return LoopAction.CONTINUE
    if batches.order_batch:
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.arguments = {}
        if tool.call.function.name == "apply_order_batch" and isinstance(tool.arguments, dict):
            tool.result = await run_orders(
                run.environment,
                run.web.helper,
                "apply",
                source=batches.order_batch["source"],
                requests=tool.arguments.get("requests"),
                updates=tool.arguments.get("updates"),
                policy=batches.order_batch["policy"] or tool.arguments.get("policy"),
                cookie=batches.order_batch["cookie"],
            )
        else:
            tool.result = {"ok": False, "message": "Cần gọi apply_order_batch với requests và updates."}
        output = json.dumps(tool.result, ensure_ascii=False)
        turn.step["tool_calls"].append(
            {
                "tool_call_id": tool.call.id,
                "function_name": tool.call.function.name,
                "arguments": tool.arguments,
            }
        )
        turn.step["observation"]["results"].append({"source_call_id": tool.call.id, "content": output})
        history.messages.append({"role": "tool", "tool_call_id": tool.call.id, "content": output})
        run.outputs.output_check_current = False
        turn.reconciliation_verified = tool.result.get("ok", False)
        batches.order_terminal = tool.result.get("terminal", False)
        if turn.reconciliation_verified:
            run.context.metadata["verified_orders"] = tool.result["orders"]
            run.context.metadata["verified_order_replies"] = tool.result["replies"]
        elif not batches.order_terminal:
            batches.order_repair = " Sửa kế hoạch cho lỗi sau trước khi gọi lại: " + str(
                tool.result.get("message", "")
            )
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if turn.reconciliation_verified or batches.order_terminal:
            return LoopAction.BREAK
        return LoopAction.CONTINUE
    if batches.approval_batch:
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.arguments = {}
        if tool.call.function.name == "apply_approval_batch" and isinstance(tool.arguments, dict):
            tool.result = await run_approval(
                run.environment,
                run.web.helper,
                "apply",
                review_path=batches.approval_batch["review_path"],
                entries=tool.arguments.get("entries"),
                cookie=batches.approval_cookie,
                checks=batches.approval_batch["policy_checks"],
            )
        else:
            tool.result = {"ok": False, "message": "Cần gọi apply_approval_batch với entries."}
        output = json.dumps(tool.result, ensure_ascii=False)
        turn.step["tool_calls"].append(
            {
                "tool_call_id": tool.call.id,
                "function_name": tool.call.function.name,
                "arguments": tool.arguments,
            }
        )
        turn.step["observation"]["results"].append({"source_call_id": tool.call.id, "content": output})
        history.messages.append({"role": "tool", "tool_call_id": tool.call.id, "content": output})
        run.outputs.output_check_current = False
        if tool.result.get("ok"):
            run.context.metadata["verified_approval_records"] = tool.result["verified"]
            turn.reconciliation_verified = True
        batches.approval_terminal = tool.result.get("terminal", False)
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if turn.reconciliation_verified or batches.approval_terminal:
            return LoopAction.BREAK
        return LoopAction.CONTINUE
