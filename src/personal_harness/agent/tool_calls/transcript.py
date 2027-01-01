"""Keep tool observations in the trajectory and reply to each model call."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.web.evidence.compaction import WEB_READ_TOOLS
from personal_harness.web.evidence.mail import compact_prefetched_inbox

from ..trajectory import persist_trajectory

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ..run_state import RunState, ToolState, TurnState


def record_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    content = json.dumps(tool.result, ensure_ascii=False)
    model_result = tool.result
    if run.task.web_task.enabled and tool.call.function.name in WEB_READ_TOOLS:
        model_result = compact_prefetched_inbox(tool.result)
    reply = content if model_result is tool.result else json.dumps(model_result, ensure_ascii=False)

    _append_exchange(run, turn, tool, {"content": content, "extra": {"sent_chars": len(reply)}}, reply)
    persist_trajectory(run)


def append_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    content = json.dumps(tool.result, ensure_ascii=False)
    _append_exchange(run, turn, tool, {"content": content}, content)


def record_skipped_tool_calls(run: RunState, turn: TurnState, pending: Iterable[ToolState]) -> None:
    if _append_skipped_calls(run, turn, pending):
        persist_trajectory(run)


def record_interrupted_tool_turn(
    run: RunState, turn: TurnState, tool: ToolState, pending: Iterable[ToolState], *, original_error: BaseException
) -> None:
    error_type = type(original_error).__name__
    turn.step.setdefault("extra", {})["tool_call_interruption"] = {
        "tool_call_id": tool.call.id,
        "error_type": error_type,
        "result_recorded": tool.transcript_recorded,
    }
    if not tool.transcript_recorded:
        _append_interrupted_call(run, turn, tool, error_type)
    _append_skipped_calls(run, turn, pending)
    persist_trajectory(run, original_error=original_error)


def _append_interrupted_call(run: RunState, turn: TurnState, tool: ToolState, error_type: str) -> None:
    if not isinstance(getattr(tool, "arguments", None), dict):
        tool.arguments = _requested_arguments(tool)
    interrupted = {
        "ok": False,
        "error": "tool_call_interrupted",
        "error_type": error_type,
        "message": "Lời gọi bị gián đoạn. Nếu công cụ có thể đã ghi, cần đọc lại trạng thái trước khi gửi lại.",
    }
    if isinstance(result := getattr(tool, "result", None), dict):
        interrupted["tool_result"] = _without_image_pixels(result)
    tool.result = interrupted
    append_tool_result(run, turn, tool)


def _without_image_pixels(value):
    if isinstance(value, dict):
        return {key: _without_image_pixels(item) for key, item in value.items() if key != "image_base64"}
    if isinstance(value, (list, tuple)):
        return [_without_image_pixels(item) for item in value]
    return value


def _append_skipped_calls(run: RunState, turn: TurnState, pending: Iterable[ToolState]) -> bool:
    recorded = False
    for tool in pending:
        tool.arguments = _requested_arguments(tool)
        tool.result = {
            "ok": False,
            "error": "tool_call_skipped",
            "message": "Đã dừng xử lý các công cụ còn lại trong lượt. Công cụ này chưa chạy.",
        }
        append_tool_result(run, turn, tool)
        recorded = True
    return recorded


def _requested_arguments(tool: ToolState) -> dict:
    try:
        arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        return {}
    return arguments if isinstance(arguments, dict) else {}


def _append_exchange(run: RunState, turn: TurnState, tool: ToolState, observation: dict, reply: str) -> None:
    call = tool.call
    turn.step["tool_calls"].append(
        {"tool_call_id": call.id, "function_name": call.function.name, "arguments": tool.arguments}
    )
    turn.step["observation"]["results"].append({"source_call_id": call.id, **observation})
    run.history.messages.append({"role": "tool", "tool_call_id": call.id, "content": reply})
    tool.transcript_recorded = True
