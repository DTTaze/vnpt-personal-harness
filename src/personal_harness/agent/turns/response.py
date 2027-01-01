"""Accept usable model responses and recover from incomplete replies."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.spreadsheets.readback import finish_unconfirmed_expansion_review

from ..run_state import LoopAction
from ..settings import MODEL_REQUEST_TIMEOUT_SECONDS, SERVICE_OUTPUT_RESERVE_SECONDS
from .no_tool_response import handle_no_tool_response

if TYPE_CHECKING:
    from ..run_state import RunState, TurnState

INCOMPLETE_FINISH_REASONS = frozenset({"length", "content_filter"})


async def handle_completion(run: RunState, turn: TurnState) -> LoopAction | None:
    turn.calls = (
        [call for call in (turn.choice.message.tool_calls or ()) if call.type == "function"]
        if turn.choice
        else []
    )
    review = run.outputs.expansion_review
    incomplete = turn.finish_reason in INCOMPLETE_FINISH_REASONS
    if review:
        turn.reviewed_expansion_arguments = None if incomplete else review.revision_arguments(turn.calls)
        if turn.reviewed_expansion_arguments is None:
            finish_unconfirmed_expansion_review(run, "incomplete")
            return LoopAction.BREAK
    if turn.choice is None or incomplete:
        return _recover_incomplete_reply(run, turn)

    _accept_reply(run, turn)
    if turn.calls:
        return None
    return await handle_no_tool_response(run, turn)


def _recover_incomplete_reply(run: RunState, turn: TurnState) -> LoopAction:
    gateway = run.gateway
    if turn.credit_request_for and turn.remaining:
        gateway.recovering_length = bool(run.credit.calculation_for and turn.finish_reason == "length")
        gateway.pending_reminder = (
            "Lượt đối chiếu vừa rồi chưa trả đối số hợp lệ. Truyền JSON ngắn cho check_credit_ledger. "
            "Dùng dữ liệu nguồn đã đọc và điền các trường còn yêu cầu."
        )
        return LoopAction.CONTINUE

    if turn.finish_reason == "length" and turn.remaining and _retry_truncated_reply(run, turn):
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
    _remember_requested_web_step(run, turn)
    gateway = run.gateway
    gateway.recovering_length = False
    gateway.recovering_timeout = False
    gateway.timed_out_models.clear()
    _remember_document_review_attempts(run, turn)
    if turn.credit_request_for and any(call.function.name == "check_credit_ledger" for call in turn.calls):
        run.credit.calculation_for = None
        run.credit.calculation_attempts = 0


def _remember_requested_web_step(run: RunState, turn: TurnState) -> None:
    web = run.web
    if turn.required_tool == "record_web_plan":
        web.mail_plan_requested |= bool(turn.mail_plan_due)
        web.mail_plan_needs_repair &= not turn.repair_mail_plan
    elif turn.required_tool == "build_json":
        web.record_build_requested |= bool(turn.web_record_build_due)
        web.planned_web_build_requested |= bool(turn.planned_web_build)
    elif turn.required_tool == "update_web_state":
        web.state_update_requested = True


def _remember_document_review_attempts(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    if turn.transcribe_now:
        documents.transcription_requested = True
    if turn.resolve_payers:
        documents.receipt_review_attempted.update(turn.pending_payers)
    if turn.refine_payers:
        documents.receipt_refinement_attempted.update(turn.refine_payers)
    if turn.refine_reasons:
        documents.receipt_reason_crop_attempted.update(turn.refine_reasons)
    if turn.read_reasons:
        documents.receipt_reason_attempted.update(turn.pending_reasons)
