"""Accept usable model responses and recover from incomplete replies."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.spreadsheets.readback import finish_unconfirmed_expansion_review

from ..run_state import LoopAction
from ..settings import MODEL_REQUEST_TIMEOUT_SECONDS, SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import persist_trajectory
from .no_tool_response import handle_no_tool_response

if TYPE_CHECKING:
    from ..gateway.completion import ModelReply
    from ..run_state import RunState, TurnState

INCOMPLETE_FINISH_REASONS = frozenset({"length", "content_filter"})


async def handle_completion(run: RunState, turn: TurnState, reply: ModelReply | None) -> LoopAction | None:
    turn.content = reply.content if reply else ""
    turn.calls = []
    if reply is None or reply.finish_reason in INCOMPLETE_FINISH_REASONS:
        if _accept_workbook_revision(run, turn):
            return _recover_incomplete_reply(run, turn, reply.finish_reason if reply else None)
        return LoopAction.BREAK

    turn.calls = [call for call in reply.tool_calls if call.type == "function"]
    call_ids = [call.id for call in turn.calls]
    invalid_ids = any(not isinstance(call_id, str) or not call_id.strip() for call_id in call_ids)
    if invalid_ids or len(set(call_ids)) != len(call_ids):
        return _reject_invalid_call_ids(run, turn)
    if not _accept_workbook_revision(run, turn):
        return LoopAction.BREAK
    _accept_reply(run, turn)
    if turn.calls:
        return None
    return await handle_no_tool_response(run, turn)


def _reject_invalid_call_ids(run: RunState, turn: TurnState) -> LoopAction:
    turn.step["extra"]["tool_calls_rejected"] = {"reason": "invalid_call_ids", "count": len(turn.calls)}
    turn.calls = []
    action = LoopAction.BREAK
    if _accept_workbook_revision(run, turn):
        if turn.remaining:
            run.gateway.pending_reminder = (
                "Các lời gọi vừa rồi không có mã riêng cho từng công cụ nên chưa chạy. "
                "Gọi lại công cụ cần thiết với mỗi lời gọi có mã riêng."
            )
            action = LoopAction.CONTINUE
        else:
            run.context.metadata["stop_reason"] = "incomplete_response"
    persist_trajectory(run)
    return action


def _accept_workbook_revision(run: RunState, turn: TurnState) -> bool:
    review = run.outputs.expansion_review
    if review is None:
        return True
    turn.reviewed_expansion_arguments = review.revision_arguments(turn.calls)
    if turn.reviewed_expansion_arguments is None:
        finish_unconfirmed_expansion_review(run, "incomplete")
        return False
    return True


def _recover_incomplete_reply(run: RunState, turn: TurnState, finish_reason: str | None) -> LoopAction:
    gateway = run.gateway
    if turn.credit_request_for and turn.remaining:
        gateway.recovering_length = bool(run.credit.calculation_for and finish_reason == "length")
        gateway.pending_reminder = (
            "Lượt đối chiếu vừa rồi chưa trả đối số hợp lệ. Truyền JSON ngắn cho check_credit_ledger. "
            "Dùng dữ liệu nguồn đã đọc và điền các trường còn yêu cầu."
        )
        return LoopAction.CONTINUE

    if finish_reason == "length" and turn.remaining and _retry_truncated_reply(run, turn):
        return LoopAction.CONTINUE
    run.context.metadata["stop_reason"] = "incomplete_response"
    return LoopAction.BREAK


def _retry_truncated_reply(run: RunState, turn: TurnState) -> bool:
    gateway = run.gateway
    web = run.task.web_task
    service_write = web.enabled and web.service_write
    if gateway.recovering_length and (not service_write or gateway.web_execution_without_reasoning):
        return False
    gateway.recovering_length = True
    gateway.local_execution_without_reasoning |= turn.local_build
    if service_write and (
        run.time.deadline - run.time.clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + MODEL_REQUEST_TIMEOUT_SECONDS
    ):
        gateway.web_execution_without_reasoning = True
    gateway.pending_reminder = (
        "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
        "Dùng lượt này để thực thi: gọi công cụ với một script ngắn, ghi ngay đầu ra đã tính "
        "và in kết quả kiểm tra. Tách script lớn thành các phần có thể chạy và xác minh."
    )
    return True


def _accept_reply(run: RunState, turn: TurnState) -> None:
    gateway = run.gateway
    gateway.recovering_length = False
    gateway.recovering_timeout = False
    gateway.timed_out_models.clear()
    if turn.credit_request_for and any(call.function.name == "check_credit_ledger" for call in turn.calls):
        run.credit.calculation_for = None
        run.credit.calculation_attempts = 0
