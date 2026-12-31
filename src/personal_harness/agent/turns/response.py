"""Review model responses and recover from missing or unusable tool calls."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.spreadsheets.review import valid_expansion_review

from ..output_review import inspect_outputs
from ..settings import MODEL_REQUEST_TIMEOUT_SECONDS, SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import write_trajectory

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


async def handle_completion(run: RunState, turn: TurnState) -> LoopAction | None:
    correspondence = run.correspondence
    credit = run.credit
    desktop = run.desktop
    documents = run.documents
    gateway = run.gateway
    history = run.history
    outputs = run.outputs
    task = run.task
    timing = run.time
    web = run.web
    turn.calls = (
        [call for call in (turn.choice.message.tool_calls or ()) if call.type == "function"]
        if turn.choice
        else []
    )
    if outputs.expansion_review and (
        turn.finish_reason in {"length", "content_filter"}
        or not valid_expansion_review(turn.calls, outputs.expansion_review)
    ):
        run.context.metadata["numeric_expansion_review"] = "incomplete"
        run.context.metadata["stop_reason"] = "workbook_values_verified"
        return LoopAction.BREAK
    if turn.choice is None or turn.finish_reason in {"length", "content_filter"}:
        if turn.credit_request_for and turn.remaining:
            gateway.recovering_length = bool(credit.calculation_for and turn.finish_reason == "length")
            gateway.pending_reminder = (
                "Lượt đối chiếu vừa rồi chưa trả đối số hợp lệ. Truyền JSON ngắn cho check_credit_ledger. "
                "Dùng dữ liệu nguồn đã đọc và điền các trường còn yêu cầu."
            )
            return LoopAction.CONTINUE
        if (
            turn.finish_reason == "length"
            and turn.remaining
            and (
                not gateway.recovering_length
                or task.web_task.enabled
                and task.web_task.service_write
                and not gateway.web_execution_without_reasoning
            )
        ):
            gateway.recovering_length = True
            gateway.local_execution_without_reasoning |= turn.local_build
            if (
                task.web_task.enabled
                and task.web_task.service_write
                and timing.deadline - timing.clock()
                <= SERVICE_OUTPUT_RESERVE_SECONDS + MODEL_REQUEST_TIMEOUT_SECONDS
            ):
                gateway.web_execution_without_reasoning = True
            gateway.pending_reminder = (
                "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
                "Dùng lượt này để thực thi: gọi công cụ với một script ngắn, ghi ngay đầu ra đã tính "
                "và in kết quả kiểm tra. Tách script lớn thành các phần có thể chạy và xác minh."
            )
            return LoopAction.CONTINUE
        run.context.metadata["stop_reason"] = "incomplete_response"
        return LoopAction.BREAK
    if turn.required_tool == "record_web_plan":
        web.mail_plan_requested |= bool(turn.mail_plan_due)
        web.mail_plan_needs_repair &= not turn.repair_mail_plan
    elif turn.required_tool == "build_json":
        web.record_build_requested |= bool(turn.web_record_build_due)
        web.planned_web_build_requested |= bool(turn.planned_web_build)
    elif turn.required_tool == "update_web_state":
        web.state_update_requested = True
    gateway.recovering_length = False
    gateway.recovering_timeout = False
    gateway.timed_out_models.clear()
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
    if turn.credit_request_for and any(call.function.name == "check_credit_ledger" for call in turn.calls):
        credit.calculation_for = None
        credit.calculation_attempts = 0
    if not turn.calls:
        if run.tree.config_pending and turn.remaining and not run.tree.config_review_retried:
            run.tree.config_review_retried = True
            reminders_text = json.dumps(run.tree.config_pending, ensure_ascii=False)
            gateway.pending_reminder = (
                "Cây đích chưa khớp các dòng phụ lục sau. Kiểm tra hiệu lực, sửa đúng các khóa "
                "còn thiếu nếu được phép, rồi đọc lại cấu hình đã ghi. " + reminders_text
            )
            return LoopAction.CONTINUE
        if turn.remaining and (
            turn.crop_candidates
            or turn.refine_payers
            or turn.refine_reasons
            or turn.resolve_payers
            and documents.disputed_payers.keys() - documents.receipt_review_attempted
            or turn.read_reasons
            and documents.receipt_source_numbers.keys() - documents.receipt_reason_attempted
        ):
            return LoopAction.CONTINUE
        if turn.correspondence_report_due and turn.remaining and correspondence.report_attempts < 3:
            gateway.pending_reminder = (
                "Cần gọi build_json để lưu đối chiếu đã đọc trước khi gửi thư hoặc đóng phiếu."
            )
            return LoopAction.CONTINUE
        if turn.credit_request_for and turn.remaining:
            gateway.pending_reminder = (
                "Gọi check_credit_ledger với đối số ngắn từ hàng đợi và hai ảnh nguồn đã đọc."
            )
            return LoopAction.CONTINUE
        if run.batches.shop_batch and turn.remaining:
            run.batches.shop_batch = None
            return LoopAction.CONTINUE
        if (
            task.local_desktop
            and not turn.content.strip()
            and turn.remaining
            and not desktop.x11_empty_recovery_used
        ):
            desktop.x11_empty_recovery_used = desktop.x11_require_action = True
            gateway.pending_reminder = (
                "Phản hồi trước không có nội dung hoặc thao tác. Tiếp tục từ ảnh và ghi chú đã có. "
                "Gọi công cụ cho bước còn thiếu, rồi xác minh trạng thái đã lưu."
            )
            return LoopAction.CONTINUE
        if outputs.expected_outputs and not outputs.output_check_current:
            outputs.output_issues = await inspect_outputs(
                run.environment,
                outputs.expected_outputs,
                outputs.output_requirements,
                run.context,
                history.trajectory,
                package=outputs.package_output,
            )
            outputs.output_check_current = True
            write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
        if outputs.output_issues and turn.remaining and not outputs.output_repair_used:
            outputs.output_repair_used = True
            desktop.x11_require_action = task.local_desktop
            history.messages.append({"role": "assistant", "content": turn.content})
            gateway.pending_reminder = (
                "Kiểm tra đầu ra trước khi dừng phát hiện "
                + json.dumps(outputs.output_issues, ensure_ascii=False)
                + ". Đối chiếu yêu cầu và lưu hoặc sửa tệp cần thiết, rồi kiểm tra lại."
            )
            return LoopAction.CONTINUE
        if task.customer_correspondence and turn.remaining and not correspondence.resume_requested:
            unchecked = {
                mail["record"] for mail in correspondence.inbox.values()
            } - correspondence.sent.keys()
            if unchecked:
                correspondence.resume_requested = True
                gateway.pending_reminder = (
                    "Chưa có ảnh xác minh dòng thư đã gửi cho các mã "
                    + ", ".join(sorted(unchecked))
                    + ". Đọc hộp thư đã gửi và chỉ gửi các mục thực sự còn thiếu."
                )
                return LoopAction.CONTINUE
        if (
            turn.remaining
            and not credit.resume_requested
            and (unchecked := credit.pending_orders.keys() - credit.order_readbacks.keys())
        ):
            credit.resume_requested = True
            gateway.pending_reminder = (
                "Còn đơn trong hàng đợi chưa có ảnh trạng thái cuối. Kiểm tra các mã "
                + ", ".join(sorted(unchecked))
                + " và cập nhật báo cáo theo trạng thái đã lưu."
            )
            return LoopAction.CONTINUE
        if task.remote_json_workflow and turn.remaining and not desktop.pending_review_used:
            pending = [
                item
                for item, note in desktop.progress.items()
                if note.get("to_do")
                and not note.get("read_back")
                and not desktop.checkpoints.get(item, {}).get("read_back_ocr")
            ]
            if pending:
                desktop.pending_review_used = True
                gateway.pending_reminder = (
                    "Kiểm lại trạng thái đã lưu của các mục còn ghi việc cần làm: "
                    + ", ".join(pending[:12])
                    + ". Chỉ xử lý mục thực sự còn chờ và cập nhật JSON theo trạng thái đọc lại."
                )
                return LoopAction.CONTINUE
        if (
            turn.stock_adjustments_without_ack
            and turn.remaining
            and timing.deadline - timing.clock() > 45
            and not run.stock.resume_requested
        ):
            run.stock.resume_requested = True
            history.messages.append({"role": "assistant", "content": turn.content})
            return LoopAction.CONTINUE
        if (
            turn.verify_web_report
            and not outputs.output_issues
            and web.helper
            and web.record_batches
            and turn.remaining
            and timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS
            and not web.readback_retry_used
        ):
            web.readback_retry_used = True
            web.state_update_requested = False
            history.messages.append({"role": "assistant", "content": turn.content})
            gateway.pending_reminder = (
                "Báo cáo đã lưu. Dùng update_web_state để đọc lại từng quyết định và thư đã gửi. "
                "Chỉ thực hiện phần còn thiếu. Khi khớp toàn bộ, ghi verified_records từ dữ liệu đọc lại."
            )
            return LoopAction.CONTINUE
        if (
            outputs.expected_outputs
            and turn.remaining
            and not outputs.output_review_used
            and all(entry["status"] == "ok" for entry in run.context.metadata["output_checks"])
        ):
            history.messages.append({"role": "assistant", "content": turn.content})
            return LoopAction.CONTINUE
        run.context.metadata["stop_reason"] = (
            "output_incomplete" if outputs.output_issues else "model_finished"
        )
        return LoopAction.BREAK
