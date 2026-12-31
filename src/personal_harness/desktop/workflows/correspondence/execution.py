"""Write a correspondence report using verified case evidence."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.correspondence.reports import (
    correspondence_report,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def write_correspondence_report(run: RunState, turn: TurnState, tool: ToolState) -> None:
    outputs = run.outputs
    tool.arguments = {}
    try:
        tool.proposed = json.loads(tool.call.function.arguments)
        if isinstance(tool.proposed, dict):
            tool.arguments = tool.proposed
        if run.correspondence.send_attempts:
            raise ValueError("Báo cáo đã dùng để gửi thư. Đọc lại thư đã gửi theo mã gốc.")
        tool.report, tool.verified_correspondence_plan = correspondence_report(
            tool.arguments,
            run.instruction,
            run.correspondence.tickets,
            run.correspondence.inbox,
            run.correspondence.frames,
        )
    except (ValueError, TypeError) as error:
        tool.result = {"ok": False, "error": "invalid_correspondence_report", "message": str(error)}
    else:
        writer = SimpleNamespace(
            name="build_json",
            arguments=json.dumps(
                {
                    "script": f"result = {tool.report!r}",
                },
                ensure_ascii=False,
            ),
        )
        _, tool.result = await run.run_tool(
            run.environment,
            writer,
            json_outputs=outputs.json_outputs,
            json_requirements=outputs.json_requirements,
        )
