"""Decide whether observed tool output finishes the current batch."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.spreadsheets.readback import finish_verified_workbook_write
from personal_harness.web.workflows.reconciliation import finish_reconciliation_write

from ..run_state import LoopAction
from ..settings import VERIFIED_SERVICE_OUTPUT_REASONS

if TYPE_CHECKING:
    from ..run_state import RunState, ToolState, TurnState


async def check_tool_completion(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
    if run.context.metadata.get("stop_reason") in VERIFIED_SERVICE_OUTPUT_REASONS:
        return LoopAction.BREAK
    if tool.result.get("retail_receipt_workbook", {}).get("ok"):
        return LoopAction.BREAK
    if finish_verified_workbook_write(run, turn, tool):
        return LoopAction.BREAK
    if await finish_reconciliation_write(run, turn, tool):
        return LoopAction.BREAK
    return None
