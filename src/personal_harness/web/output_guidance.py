"""Guide the next turn using web writes and delivery evidence."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState

    from .evidence.delivery import DeliveryEvidence


def add_stock_write_reminder(turn: TurnState) -> None:
    if turn.stock_adjustments_without_ack:
        turn.reminders.append(
            "Báo cáo kiểm kê đã lưu. Phản hồi các form đã gửi chưa xác nhận những mã và lượng này: "
            + json.dumps(turn.stock_adjustments_without_ack, ensure_ascii=False)
            + ". Đọc lại phiếu cùng số biên bản, gửi các điều chỉnh thực sự còn thiếu trên đúng trang "
            "của từng mã, rồi đối chiếu đủ các phiếu. Một form chỉ lưu các ô của trang đó."
        )


def add_web_output_reminders(run: RunState, turn: TurnState) -> None:
    service_write_responses = run.context.metadata.get("service_write_responses")
    if run.task.web_task.service_write and (turn.index in (4, 8) or turn.review_now):
        turn.reminders.append(
            "Kiểm tiến độ cập nhật dịch vụ. Nếu dữ liệu nguồn và trường gửi đã rõ, thực thi "
            "ngay nhóm thay đổi đã xác minh, đọc lại trạng thái, rồi lưu báo cáo tương ứng."
        )
        if run.task.web_task.stock_count_window and not service_write_responses:
            turn.reminders.append(
                "Đối soát theo ngày kiểm kê trước khi ghi phiếu. Đọc đủ lịch sử cho kho đã chọn, "
                "ghép theo mã hàng, giữ chứng từ làm căn cứ và kiểm các dòng có chênh lệch bằng 0 "
                "sau khi quy ngược. Gộp lập phiếu và ghi JSON từ cùng danh sách đã kiểm."
            )
    if run.task.web_task.delivery_receipts and service_write_responses:
        turn.reminders.append(
            "Nếu còn bước đóng đơn, đọc lại các dòng đã nhập và ghi chú phiếu giao của đúng đơn. "
            "Dùng close_reason từ check_receipt_close cho ô lý do dạng văn bản, rồi xác minh trạng thái đã lưu."
        )
    _add_delivery_reminders(run.delivery, turn.reminders)


def _add_delivery_reminders(delivery: DeliveryEvidence, reminders: list[str]) -> None:
    if delivery.plans:
        reminders.append(
            "Đối chiếu phiếu giao, kho và trạng thái đơn theo quy trình trước khi dùng bản tính sau. "
            "Nếu đã khớp và có form_arguments, gọi submit_web_form với các tham số đó. "
            "So từng dòng trên phiếu nhập đã lưu với to_receive. Số còn phải giao sau khi nhập là phần "
            "chưa nhận. Giữ phiếu đã khớp và ghi cả damaged, excess, shortage dương theo mã quy chế. "
            + json.dumps(list(delivery.plans.values()), ensure_ascii=False)
        )
    if observed_refusals := delivery.documented_refusals():
        reminders.append(
            "Đối chiếu quy chế cho từng phiếu giao bị từ chối. "
            "Ghi các phiếu dưới đây vào báo cáo và chuyển sang lập phiếu cho đơn đủ điều kiện. "
            + json.dumps(observed_refusals, ensure_ascii=False)
        )
    if delivery.preview:
        reminders.append(
            "Còn bản xem trước phiếu nhập. So mã đơn, số phiếu giao, kho và từng dòng với bản tính nguồn. "
            "Nếu khớp, xác nhận bằng submit_web_form ngay và đọc lại phiếu đã lưu. "
            + json.dumps(delivery.preview, ensure_ascii=False)
        )
