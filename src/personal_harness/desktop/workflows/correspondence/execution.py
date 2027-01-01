"""Write a correspondence report using verified case evidence."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.correspondence.reports import (
    correspondence_report,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState


async def write_correspondence_report(run: RunState, tool: ToolState) -> None:
    outputs = run.outputs
    tool.arguments = {}
    tool.published_correspondence_plan = None
    try:
        proposed = json.loads(tool.call.function.arguments)
        if isinstance(proposed, dict):
            tool.arguments = proposed
        if run.correspondence.send_attempts:
            raise ValueError("Báo cáo đã dùng để gửi thư. Đọc lại thư đã gửi theo mã gốc.")
        if len(outputs.json_outputs) != 1:
            raise ValueError("Cần đúng một tệp JSON đích để lưu báo cáo phản hồi.")
        report, plan = correspondence_report(tool.arguments, run.instruction, run.correspondence)
    except (ValueError, TypeError) as error:
        tool.result = {"ok": False, "error": "invalid_correspondence_report", "message": str(error)}
        return

    writer = SimpleNamespace(
        name="build_json",
        arguments=json.dumps({"script": f"result = {report!r}"}, ensure_ascii=False),
    )
    _, tool.result = await run.run_tool(
        run.environment,
        writer,
        json_outputs=outputs.json_outputs,
        json_requirements=outputs.json_requirements,
    )
    if tool.result.get("ok") is True:
        tool.published_correspondence_plan = plan
