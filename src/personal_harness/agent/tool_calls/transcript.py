"""Keep tool observations in the trajectory and reply to each model call."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.web.evidence.compaction import WEB_READ_TOOLS
from personal_harness.web.evidence.mail import compact_prefetched_inbox

from ..trajectory import persist_trajectory

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ..run_state import Conversation, RunState, ToolState, TurnState


def record_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    content = json.dumps(tool.result, ensure_ascii=False)
    model_result = tool.result
    if run.task.web_task.enabled and tool.call.function.name in WEB_READ_TOOLS:
        model_result = compact_prefetched_inbox(tool.result)
    reply = content if model_result is tool.result else json.dumps(model_result, ensure_ascii=False)

    _record_observation(turn, tool, {"content": content, "extra": {"sent_chars": len(reply)}})
    persist_trajectory(run)
    _append_tool_reply(run.history, tool.call.id, reply)


def append_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    content = json.dumps(tool.result, ensure_ascii=False)
    _record_observation(turn, tool, {"content": content})
    _append_tool_reply(run.history, tool.call.id, content)


def record_skipped_tool_calls(run: RunState, turn: TurnState, pending: Iterable[ToolState]) -> None:
    recorded = False
    for tool in pending:
        try:
            arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            arguments = None
        tool.arguments = arguments if isinstance(arguments, dict) else {}
        tool.result = {
            "ok": False,
            "error": "tool_call_skipped",
            "message": "Đã dừng xử lý các công cụ còn lại trong lượt. Công cụ này chưa chạy.",
        }
        append_tool_result(run, turn, tool)
        recorded = True
    if recorded:
        persist_trajectory(run)


def _record_observation(turn: TurnState, tool: ToolState, observation: dict) -> None:
    call = tool.call
    turn.step["tool_calls"].append(
        {"tool_call_id": call.id, "function_name": call.function.name, "arguments": tool.arguments}
    )
    turn.step["observation"]["results"].append({"source_call_id": call.id, **observation})


def _append_tool_reply(history: Conversation, call_id: str, content: str) -> None:
    history.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
