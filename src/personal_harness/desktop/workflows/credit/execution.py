"""Calculate and verify one desktop credit ledger request."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.credit.evidence import observed_credit_order
from personal_harness.desktop.workflows.credit.ledger import (
    apply_observed_limit,
    check_credit_ledger,
    credit_ledger_inputs,
    matches_observed_order,
)
from personal_harness.desktop.workflows.progress import update_desktop_progress

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def execute_credit_ledger(run: RunState, turn: TurnState, tool: ToolState) -> None:
    credit = run.credit
    desktop = run.desktop
    task = run.task
    try:
        tool.arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        tool.arguments = {}
    if isinstance(tool.arguments, dict) and isinstance(customer := tool.arguments.get("customer"), str):
        tool.arguments = credit_ledger_inputs(tool.arguments, credit.source_rows.get(customer, {}))
        policy = (entry["text"] for parts in desktop.policy_text.values() for entry in parts)
        tool.arguments, limit_error = apply_observed_limit(
            tool.arguments, credit.profile_limits.get(customer), policy
        )
        tool.result = limit_error or check_credit_ledger(tool.arguments)
    else:
        tool.result = check_credit_ledger(tool.arguments)
    if tool.result.get("ok"):
        related_ids = {
            item["id"]
            for item in credit.pending_orders.values()
            if item.get("customer") == tool.result["customer"]
        }
        submitted_ids = {item["id"] for item in tool.arguments["orders"]}
        if not related_ids <= submitted_ids:
            tool.result = {
                "ok": False,
                "missing_orders": sorted(related_ids - submitted_ids),
                "message": "Tính cùng các đơn đang chờ ban đầu của khách theo giờ đặt.",
            }
    if tool.result.get("ok"):
        for order in tool.arguments["orders"]:
            if (observed := credit.pending_orders.get(order["id"])) and not matches_observed_order(
                order,
                observed,
                tool.result["customer"],
            ):
                tool.result = {
                    "ok": False,
                    "observed_order": observed,
                    "message": "Số liệu đơn khác ảnh hàng đợi. Đối chiếu rồi gọi tính lại.",
                }
                break
    if tool.result.get("ok"):
        credit.calculated_orders.update((order["id"], order) for order in tool.result["orders"])
        credit.input_repairs.discard(tool.result["customer"])
        if current_order := observed_credit_order(
            desktop.remote_view,
            tool.result["customer"],
            observed_orders=credit.pending_orders,
        ):
            tool.result["current_order"] = current_order
            tool.result["next_step"] = "Áp kết quả cho đơn đang mở, lưu và đọc lại trạng thái của đơn."
        elif task.remote_desktop.get("start_url"):
            tool.result["next_step"] = "Dùng return_to_start rồi mở đơn chưa xử lý từ hàng đợi."
        summary = {key: tool.result[key] for key in ("balance", "limit", "overdue_invoice_ids", "orders")}
        update_desktop_progress(
            desktop.progress,
            {
                "items": [
                    {
                        "item": f"Đối chiếu công nợ {tool.result['customer']}",
                        "observed": json.dumps(summary, ensure_ascii=False)[:880],
                        "to_do": "Áp quy chế cho các kết quả tính, lưu từng đơn trong phạm vi, kiểm lại và cập nhật JSON.",
                    }
                ]
            },
        )
    elif turn.credit_request_for and turn.credit_request_for not in credit.input_repairs:
        credit.input_repairs.add(turn.credit_request_for)
        credit.calculation_for = turn.credit_request_for
