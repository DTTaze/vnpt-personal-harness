"""Resolve a complete model reply that contains no executable tool calls."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.runtime_state import MAX_CORRESPONDENCE_REPORT_ATTEMPTS

from ..output_review import has_verified_outputs, inspect_run_outputs
from ..run_state import LoopAction
from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import persist_trajectory

if TYPE_CHECKING:
    from ..run_state import RunState, TurnState

STOCK_READBACK_RESERVE_SECONDS = 45
PENDING_DESKTOP_RECORD_LIMIT = 12


async def handle_no_tool_response(run: RunState, turn: TurnState) -> LoopAction:
    if turn.remaining and _resume_pending_tool(run, turn):
        return LoopAction.CONTINUE

    outputs = run.outputs
    if outputs.paths_to_check and not outputs.output_check_current:
        outputs.output_issues = await inspect_run_outputs(run)
        outputs.output_check_current = True
        persist_trajectory(run)

    if turn.remaining and _resume_after_output_check(run, turn):
        return LoopAction.CONTINUE
    if outputs.output_issues:
        run.context.metadata["stop_reason"] = "output_incomplete"
    elif outputs.paths_to_check and not has_verified_outputs(run):
        run.context.metadata["stop_reason"] = "output_unverified"
    else:
        run.context.metadata["stop_reason"] = "model_finished"
    return LoopAction.BREAK


def _resume_pending_tool(run: RunState, turn: TurnState) -> bool:
    if _retry_configuration_review(run):
        return True
    if _has_pending_visual_review(run, turn):
        return True
    if (
        turn.correspondence_report_due
        and run.correspondence.report_attempts < MAX_CORRESPONDENCE_REPORT_ATTEMPTS
    ):
        run.gateway.pending_reminder = (
            "Cần gọi build_json để lưu đối chiếu đã đọc trước khi gửi thư hoặc đóng phiếu."
        )
        return True
    if turn.credit_request_for:
        run.gateway.pending_reminder = (
            "Gọi check_credit_ledger với đối số ngắn từ hàng đợi và hai ảnh nguồn đã đọc."
        )
        return True
    if run.batches.shop_batch:
        run.batches.shop_batch = None
        return True
    return _retry_empty_desktop_reply(run, turn)


def _retry_configuration_review(run: RunState) -> bool:
    tree = run.tree
    if not tree.config_pending or tree.config_review_retried:
        return False
    tree.config_review_retried = True
    run.gateway.pending_reminder = (
        "Cây đích chưa khớp các dòng phụ lục sau. Kiểm tra hiệu lực, sửa đúng các khóa "
        "còn thiếu nếu được phép, rồi đọc lại cấu hình đã ghi. "
        + json.dumps(tree.config_pending, ensure_ascii=False)
    )
    return True


def _has_pending_visual_review(run: RunState, turn: TurnState) -> bool:
    if turn.required_tool == "view_image":
        return bool(turn.crop_candidates or turn.refine_payers or turn.refine_reasons)
    if turn.required_tool != "record_image_text":
        return False
    documents = run.documents
    return bool(
        turn.transcribe_now
        or turn.document_visual_review
        or (turn.resolve_payers and not documents.receipt_review_attempted.issuperset(turn.pending_payers))
        or (turn.read_reasons and not documents.receipt_reason_attempted.issuperset(turn.pending_reasons))
    )


def _retry_empty_desktop_reply(run: RunState, turn: TurnState) -> bool:
    desktop = run.desktop
    if not run.task.local_desktop or turn.content.strip() or desktop.x11_empty_recovery_used:
        return False
    desktop.x11_empty_recovery_used = desktop.x11_require_action = True
    run.gateway.pending_reminder = (
        "Phản hồi trước không có nội dung hoặc thao tác. Tiếp tục từ ảnh và ghi chú đã có. "
        "Gọi công cụ cho bước còn thiếu, rồi xác minh trạng thái đã lưu."
    )
    return True


def _resume_after_output_check(run: RunState, turn: TurnState) -> bool:
    return (
        _retry_output_repair(run, turn)
        or _resume_correspondence(run)
        or _resume_credit_review(run)
        or _resume_desktop_review(run)
        or _resume_stock_readback(run, turn)
        or _resume_web_readback(run, turn)
        or _resume_output_review(run, turn)
    )


def _retry_output_repair(run: RunState, turn: TurnState) -> bool:
    outputs = run.outputs
    if not outputs.output_issues or outputs.output_repair_used:
        return False
    outputs.output_repair_used = True
    run.desktop.x11_require_action = run.task.local_desktop
    _remember_assistant_reply(run, turn)
    run.gateway.pending_reminder = (
        "Kiểm tra đầu ra trước khi dừng phát hiện "
        + json.dumps(outputs.output_issues, ensure_ascii=False)
        + ". Đối chiếu yêu cầu và lưu hoặc sửa tệp cần thiết, rồi kiểm tra lại."
    )
    return True


def _resume_correspondence(run: RunState) -> bool:
    correspondence = run.correspondence
    if not run.task.customer_correspondence or correspondence.resume_requested:
        return False
    unchecked = {mail["record"] for mail in correspondence.inbox.values()} - correspondence.sent.keys()
    if not unchecked:
        return False
    correspondence.resume_requested = True
    run.gateway.pending_reminder = (
        "Chưa có ảnh xác minh dòng thư đã gửi cho các mã "
        + ", ".join(sorted(unchecked))
        + ". Đọc hộp thư đã gửi và chỉ gửi các mục thực sự còn thiếu."
    )
    return True


def _resume_credit_review(run: RunState) -> bool:
    credit = run.credit
    if credit.resume_requested or not (
        unchecked := credit.pending_orders.keys() - credit.order_readbacks.keys()
    ):
        return False
    credit.resume_requested = True
    run.gateway.pending_reminder = (
        "Còn đơn trong hàng đợi chưa có ảnh trạng thái cuối. Kiểm tra các mã "
        + ", ".join(sorted(unchecked))
        + " và cập nhật báo cáo theo trạng thái đã lưu."
    )
    return True


def _resume_desktop_review(run: RunState) -> bool:
    desktop = run.desktop
    if not run.task.remote_json_workflow or desktop.pending_review_used:
        return False
    pending = [
        item
        for item, note in desktop.progress.items()
        if note.get("to_do")
        and not note.get("read_back")
        and not desktop.checkpoints.get(item, {}).get("read_back_ocr")
    ]
    if not pending:
        return False
    desktop.pending_review_used = True
    run.gateway.pending_reminder = (
        "Kiểm lại trạng thái đã lưu của các mục còn ghi việc cần làm: "
        + ", ".join(pending[:PENDING_DESKTOP_RECORD_LIMIT])
        + ". Chỉ xử lý mục thực sự còn chờ và cập nhật JSON theo trạng thái đọc lại."
    )
    return True


def _resume_stock_readback(run: RunState, turn: TurnState) -> bool:
    if not (
        turn.stock_adjustments_without_ack
        and run.time.deadline - run.time.clock() > STOCK_READBACK_RESERVE_SECONDS
        and not run.stock.resume_requested
    ):
        return False
    run.stock.resume_requested = True
    _remember_assistant_reply(run, turn)
    return True


def _resume_web_readback(run: RunState, turn: TurnState) -> bool:
    web = run.web
    report_ready_for_readback = (
        turn.verify_web_report
        and not run.outputs.output_issues
        and web.helper
        and web.record_batches
        and has_verified_outputs(run)
    )
    if not report_ready_for_readback:
        return False
    has_readback_time = run.time.deadline - run.time.clock() > SERVICE_OUTPUT_RESERVE_SECONDS
    if web.readback_retry_used or not has_readback_time:
        return False
    web.readback_retry_used = True
    web.state_update_attempted = False
    _remember_assistant_reply(run, turn)
    run.gateway.pending_reminder = (
        "Báo cáo đã lưu. Dùng update_web_state để đọc lại từng quyết định và thư đã gửi. "
        "Chỉ thực hiện phần còn thiếu. Khi khớp toàn bộ, ghi verified_records từ dữ liệu đọc lại."
    )
    return True


def _resume_output_review(run: RunState, turn: TurnState) -> bool:
    if run.outputs.output_review_used or not has_verified_outputs(run):
        return False
    _remember_assistant_reply(run, turn)
    return True


def _remember_assistant_reply(run: RunState, turn: TurnState) -> None:
    run.history.messages.append({"role": "assistant", "content": turn.content})
