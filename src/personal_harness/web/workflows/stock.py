"""Apply a saved stock-count report and record confirmed adjustments."""

from __future__ import annotations

import json
import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.tools.runtime import run_tool

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

STOCK_COUNT_SUBMISSION_RESERVE_SECONDS = 80


async def observe_stock_result(run: RunState, tool: ToolState) -> None:
    stock = run.stock
    if path := tool.result.get("stock_basis_path"):
        stock.record_report_basis(path, tool.result.get("stock_adjustments", {}))
        if (
            stock.batch_inputs
            and run.web.helper
            and not run.context.metadata.get("service_write_responses")
            and run.time.deadline - run.time.clock() > STOCK_COUNT_SUBMISSION_RESERVE_SECONDS
        ):
            await _apply_stock_report(run, tool, stock.batch_inputs)
    stock.record_saved_adjustments(tool.result.get("stock_saved_adjustments"))


async def _apply_stock_report(run: RunState, tool: ToolState, inputs: dict) -> None:
    stock = run.stock
    scope = stock.write_scope
    batch = await apply_saved_stock_count(
        run.environment, run.web.helper, scope, {**inputs, "basis_path": stock.basis_path, "scope": scope}
    )
    stock.batch_inputs = None
    tool.result["stock_adjustment_batch"] = batch
    if writes := batch.get("http_write_responses"):
        tool.result["http_write_responses"] = writes
    if not (read_back := batch.get("read_back")):
        return
    stock.acknowledged_stock_adjustments.update(read_back.get("saved", {}))
    if read_back.get("verified"):
        run.context.metadata["stop_reason"] = "stock_count_verified"
        run.outputs.output_check_current = False
    else:
        run.gateway.pending_reminder = (
            "Đọc phần đã lưu và phần còn thiếu trong stock_adjustment_batch. "
            "Nếu có confirmation, đối chiếu từng dòng xem trước với bản tính "
            "và xác nhận từ captured_page đang mở trước khi gửi phiếu khác. "
            "Dùng chứng từ cùng số biên bản để đọc lại trước khi bổ sung."
        )


async def apply_saved_stock_count(environment, web_helper, scope, inputs):
    program = (
        "import json\nfrom task_web import apply_stock_count_snapshot\n"
        f"print(json.dumps(apply_stock_count_snapshot(**{inputs!r}), ensure_ascii=False))"
    )
    operation = SimpleNamespace(
        name="run_shell",
        arguments=json.dumps(
            {
                "command": shlex.join(["python3", "-X", "utf8", "-c", program]),
                "timeout_sec": 60,
            }
        ),
    )
    _, result = await run_tool(environment, operation, web_helper=web_helper, stock_write_scope=scope)
    if result.get("ok") and result.get("stdout"):
        try:
            result["read_back"] = json.loads(result["stdout"])
        except ValueError:
            pass
    return result
