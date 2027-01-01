"""Render observed desktop evidence for the model's next turn."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .workflows.approval_reports import approval_checkpoint_report
from .workflows.progress import desktop_progress_message, document_text_message

if TYPE_CHECKING:
    from collections.abc import Iterator

    from personal_harness.agent.run_state import RunState, TurnState

    from .runtime_state import (
        CorrespondenceEvidence,
        CreditEvidence,
        DesktopEvidence,
        QuotationEvidence,
    )


def desktop_evidence_messages(run: RunState) -> Iterator[dict]:
    desktop = run.desktop
    task = run.task
    if run.quotations.evidence:
        yield _quotation_message(run.quotations)
    yield from _correspondence_messages(run.correspondence)
    if (task.credit_review or task.remote_json_workflow and not run.outputs.rules_recorded) and (
        policy_text := document_text_message(desktop.policy_text)
    ):
        yield policy_text
    if run.credit.pending_orders:
        yield _credit_queue_message(run.credit)
    if (task.remote_json_workflow or task.local_desktop) and (
        progress := desktop_progress_message(desktop.progress)
    ):
        yield progress


def _quotation_message(quotations: QuotationEvidence) -> dict:
    content = (
        "Thư yêu cầu, quy chế đọc từ PDF và báo giá trong ảnh đã đối chiếu theo mã. "
        "Mã nhà cung cấp ở trường supplier là đúng nguyên văn tiêu đề, giữ y nguyên mã. "
        + json.dumps(quotations.evidence, ensure_ascii=False)
    )
    if quotations.facts:
        content += "\nDữ kiện đọc rõ đối chiếu theo mã: " + json.dumps(quotations.facts, ensure_ascii=False)
    return {"role": "user", "content": content}


def _correspondence_messages(correspondence: CorrespondenceEvidence) -> Iterator[dict]:
    if correspondence.frames:
        yield {
            "role": "user",
            "content": (
                "Các chi tiết phiếu và thư đã đọc theo mã. Dùng ảnh đã lưu để xác minh dấu hoặc chữ còn mơ hồ. "
                "Đọc các mục còn thiếu rồi thực hiện thay đổi và kiểm lại trên giao diện. "
                + json.dumps(list(correspondence.frames.values())[-8:], ensure_ascii=False)
            ),
        }
    if correspondence.tickets:
        yield {
            "role": "user",
            "content": (
                "Phạm vi đã OCR từ các phiếu đang mở và thư mới nhất nhận diện được cho từng khách. "
                "Đối chiếu với ảnh nếu thiếu người gửi hoặc MST. Dùng mã thư gốc này khi soạn. "
                + json.dumps(
                    {
                        "tickets": list(correspondence.tickets.values()),
                        "latest_inbox": list(correspondence.inbox.values()),
                        "sent_readback": correspondence.sent,
                    },
                    ensure_ascii=False,
                )
            ),
        }


def _credit_queue_message(credit: CreditEvidence) -> dict:
    queue_rows = [
        {**entry, "saved_status": credit.order_readbacks[record]}
        if record in credit.order_readbacks
        else entry
        for record, entry in credit.pending_orders.items()
    ]
    return {
        "role": "user",
        "content": (
            "Các đơn đã đọc từ hàng đợi ban đầu và trạng thái đã kiểm lại sau lưu, nếu có. "
            "Hoàn thành các đơn còn chờ và ghi JSON theo bằng chứng. "
            + json.dumps(queue_rows, ensure_ascii=False)
        ),
    }


def add_screen_evidence_reminders(desktop: DesktopEvidence, reminders: list[str]) -> None:
    if desktop.x11_decision_panel:
        observations = json.dumps(desktop.x11_decision_panel["observed_controls"], ensure_ascii=False)
        reminders.append(
            "Tọa độ OCR thấy trong khung quyết định trước thao tác là "
            + observations
            + ". Kiểm lại các tọa độ từ ảnh và dùng apply_screen_decisions với mã bản ghi hiện trong chi tiết. "
            "Nếu một điều khiển chưa có tọa độ OCR, xem ảnh toàn màn hình hoặc phóng riêng khu vực đó."
        )
    if desktop.x11_running_balance:
        reminders.append(
            "Quy chế yêu cầu xét theo thứ tự với số dư còn lại. Trước khi lưu, dùng số nguyên "
            "và kiểm số dư ngay trước từng hàng theo thứ tự trong tài liệu. Đưa vào apply_screen_decisions "
            "balance={remaining: số dư đọc lại trước lô, insufficient_reason: mã quy chế nếu thiếu số dư}, "
            "và amount cho mọi mục. Mục từ chối giữ nguyên số dư. Chỉ dùng mã thiếu số dư khi tiền mục "
            "lớn hơn số dư ngay trước mục đó và các điều kiện ưu tiên cao hơn đều đạt."
        )
    if desktop.x11_reject_marks:
        reminders.append(
            "Đọc dấu trên từng ảnh trước khi kết luận hợp lệ. document_marks cho biết dấu màu "
            "đã nhận dạng, kèm clipped nếu mép ảnh khuất chữ. Đối chiếu ảnh và quy chế trước khi lưu. "
            + json.dumps(desktop.x11_reject_marks, ensure_ascii=False)
        )
    if desktop.x11_document_field:
        reminders.append(
            "Kiểm ô chứng từ của từng phiếu trên ảnh trước khi áp dụng lý do thiếu số dư. "
            "Khi nhiều điều kiện vi phạm cùng lúc, áp thứ tự ưu tiên trong quy chế. "
            + json.dumps(desktop.x11_document_field, ensure_ascii=False)
        )


def add_credit_calculation_reminders(credit: CreditEvidence, turn: TurnState) -> None:
    customer = credit.calculation_for
    if not customer or turn.remaining < 3:
        return
    turn.reminders.append(
        f"Hai ảnh bảng nguồn của {customer} vừa được chụp và giữ theo mã khách. "
        "Gọi check_credit_ledger với hóa đơn, phân bổ, ngày và các đơn đã đối chiếu trên ảnh. "
        "Khai báo theo dữ liệu đọc được để công cụ kiểm độ đầy đủ trước khi xét."
    )
    if (ocr_rows := credit.source_rows.get(customer)) is not None:
        turn.reminders.append(
            "OCR đã nối các dòng nguồn. Kiểm số trên ảnh và dùng các dòng này. "
            "Công cụ sẽ điền hóa đơn và phân bổ theo mã khách đã đọc. "
            + json.dumps(ocr_rows, ensure_ascii=False)
        )
    if (base_limit := credit.profile_limits.get(customer)) is not None:
        turn.reminders.append(
            f"Hạn mức đọc trên hồ sơ khách là {base_limit} đồng. "
            "Dùng mức đã đọc hoặc trích điều khoản cho phép điều chỉnh."
        )


def add_desktop_output_reminders(run: RunState, turn: TurnState) -> None:
    desktop = run.desktop
    if (
        run.task.remote_json_workflow
        and turn.index in (7, max(8, run.agent.max_turns // 2))
        and not desktop.progress
    ):
        turn.reminders.append(
            "Ghi dữ kiện đã đọc theo mã bằng record_desktop_progress. Ngay trong lượt này có thể gọi "
            "thêm công cụ desktop để tiếp tục thao tác đang làm."
        )
    if desktop.initial_scoped_review_rows and not desktop.progress:
        turn.reminders.append(
            "Kiểm trạng thái trên ảnh của các hàng cùng phòng ban ở danh sách ban đầu trước khi cuộn. "
            "Nếu OCR trạng thái thiếu nét, chụp cận đúng ô của hàng đó. Chỉ mở để xử lý và đưa vào "
            "báo cáo phiếu đã xác minh chờ duyệt khi bắt đầu. Ghi các mã đầu tiên qua "
            "record_desktop_progress và mở chi tiết trong cùng lượt. Hàng và trạng thái đọc trên ảnh đầu: "
            + json.dumps(desktop.initial_scoped_review_rows, ensure_ascii=False)
        )
    if desktop.approval_readbacks:
        turn.reminders.append(
            "Các quyết định vừa thực hiện đã được đọc lại trên giao diện. Dùng chúng làm mốc kiểm báo cáo: "
            + json.dumps(approval_checkpoint_report(desktop.approval_readbacks), ensure_ascii=False)
            + ". Với mỗi mã bổ sung, đối chiếu trạng thái chờ duyệt trước thao tác và trạng thái đã lưu "
            "sau thao tác trong phiên này. Tính tổng từ đúng các phiếu vừa được duyệt."
        )
    if desktop.x11_table_maxima:
        turn.reminders.append(
            "Các dòng số liệu đã thấy cho yêu cầu tìm giá trị cao nhất: "
            + json.dumps(desktop.x11_table_maxima, ensure_ascii=False)
            + ". Đối chiếu số và nguyên văn tên trên cùng dòng của ảnh. Nếu OCR thiếu tên, "
            "quay về trang chứa bảng rồi mở candidate_region để đọc rõ trước khi điền hoặc đổi đáp án."
        )
    if (
        run.task.remote_json_workflow
        and turn.index % 6 == 0
        and any(note.get("to_do") for note in desktop.progress.values())
    ):
        turn.reminders.append(
            "Đối chiếu các mục to_do với dữ kiện đã ghi. Nếu một mục độc lập đã đủ căn cứ, dùng lượt "
            "này để đi tới điều khiển lưu của mục đó, ghi và kiểm lại trước khi mở lại các nguồn đã đọc."
        )
