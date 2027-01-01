"""Keep tool observations in the trajectory and reply to each model call."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.web.evidence.compaction import WEB_READ_TOOLS
from personal_harness.web.evidence.mail import compact_prefetched_inbox

from ..trajectory import persist_trajectory

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from ..run_state import RunState, ToolState, TurnState


class ToolTurnTranscript:
    """Append paired replies and observations to one assistant turn."""

    def __init__(self, messages: list[dict], step: dict):
        self._messages = messages
        self._step = step

    def begin(self, content: str | None, tools: Sequence[ToolState]) -> None:
        self._messages.append({
            "role": "assistant",
            "content": content,
            "tool_calls": [tool.assistant_call for tool in tools],
        })
        self._step["tool_calls"] = []
        self._step["observation"] = {"results": []}

    def append_result(self, tool: ToolState) -> None:
        content = _serialize_result(tool.result)
        self._append_exchange(tool, {"content": content}, content)

    def append_observed_result(self, tool: ToolState, model_result: dict) -> None:
        content = _serialize_result(tool.result)
        reply = content if model_result is tool.result else _serialize_result(model_result)
        self._append_exchange(tool, {"content": content, "extra": {"sent_chars": len(reply)}}, reply)

    def append_interruption(self, tool: ToolState, pending: Iterable[ToolState], error_type: str) -> None:
        call_id = tool.call.id
        result_recorded = any(call["tool_call_id"] == call_id for call in self._step["tool_calls"])
        self._step.setdefault("extra", {})["tool_call_interruption"] = {
            "tool_call_id": call_id,
            "error_type": error_type,
            "result_recorded": result_recorded,
        }
        if not result_recorded:
            content = _interrupted_content(getattr(tool, "result", None), error_type)
            self._append_exchange(tool, {"content": content}, content)
        self.append_skipped_calls(pending)

    def append_skipped_calls(self, pending: Iterable[ToolState]) -> bool:
        content = _serialize_result({
            "ok": False,
            "error": "tool_call_skipped",
            "message": "Đã dừng xử lý các công cụ còn lại trong lượt. Công cụ này chưa chạy.",
        })
        recorded = False
        for tool in pending:
            self._append_exchange(tool, {"content": content}, content)
            recorded = True
        return recorded

    def _append_exchange(self, tool: ToolState, observation: dict, reply: str) -> None:
        call = tool.call
        arguments = getattr(tool, "arguments", None)
        self._step["tool_calls"].append({
            "tool_call_id": call.id,
            "function_name": call.function.name,
            "arguments": arguments if isinstance(arguments, dict) else _requested_arguments(tool),
        })
        self._step["observation"]["results"].append({"source_call_id": call.id, **observation})
        self._messages.append({"role": "tool", "tool_call_id": call.id, "content": reply})


def record_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> None:
    model_result = tool.result
    if run.task.web_task.enabled and tool.call.function.name in WEB_READ_TOOLS:
        model_result = compact_prefetched_inbox(tool.result)
    ToolTurnTranscript(run.history.messages, turn.step).append_observed_result(tool, model_result)
    persist_trajectory(run)


def _requested_arguments(tool: ToolState) -> dict:
    try:
        arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError, RecursionError):
        return {}
    return arguments if isinstance(arguments, dict) else {}


def _interrupted_content(result: dict | None, error_type: str) -> str:
    interrupted = {
        "ok": False,
        "error": "tool_call_interrupted",
        "error_type": error_type,
        "message": "Lời gọi bị gián đoạn. Nếu công cụ có thể đã ghi, cần đọc lại trạng thái trước khi gửi lại.",
    }
    if not isinstance(result, dict):
        return _serialize_result(interrupted)
    try:
        return _serialize_result({**interrupted, "tool_result": _without_image_pixels(result)})
    except (TypeError, ValueError, RecursionError) as error:
        return _serialize_result({**interrupted, "tool_result_unavailable": type(error).__name__})


def _without_image_pixels(value):
    if isinstance(value, dict):
        return {key: _without_image_pixels(item) for key, item in value.items() if key != "image_base64"}
    if isinstance(value, (list, tuple)):
        return [_without_image_pixels(item) for item in value]
    return value


def _serialize_result(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)
