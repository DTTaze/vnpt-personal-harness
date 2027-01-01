"""Select the starting desktop prompt and any workflow-specific instructions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .remote_guidance import remote_desktop_prompt
from .x11_guidance import local_x11_prompt, screen_decision_prompt

if TYPE_CHECKING:
    from personal_harness.agent.run_state import TaskProfile


def desktop_system_prompt(system_prompt: str, task: TaskProfile) -> str:
    if task.screen_decisions:
        system_prompt = screen_decision_prompt(task)
    elif task.local_desktop:
        system_prompt = local_x11_prompt(task)
    elif task.remote_desktop:
        system_prompt = remote_desktop_prompt(task)

    return system_prompt + _desktop_workflow_instructions(task)


def _desktop_workflow_instructions(task: TaskProfile) -> str:
    sections = []
    if task.desktop_pending_review:
        sections.append(_PENDING_DECISIONS)
    if retail_receipts := task.document_task.retail_receipts:
        sections.append(_retail_transcription_instructions(retail_receipts["unreadable"]))
    if task.app_write and not task.web_task.enabled:
        sections.append(_SERVICE_REPORT)
    if task.customer_correspondence:
        sections.append(_CUSTOMER_CORRESPONDENCE)
    if task.quotations:
        sections.append(_QUOTATIONS)
    if task.credit_review:
        sections.append(_CREDIT_REVIEW)
    return "".join(sections)


def _retail_transcription_instructions(unreadable: str) -> str:
    return (
        " Dùng record_image_text cho từng hóa đơn. Dòng đầu chỉ ghi Cửa hàng và tên nguyên văn trên ảnh, "
        "gồm đúng kiểu viết hoa. Ghi địa chỉ trên dòng riêng nếu cần. Dòng Tổng tiền thanh toán ghi số tiền cuối cùng. Nếu trường tiền "
        f"bị mờ và không đọc được, ghi {unreadable!r} thay cho số. "
        "Khi bản chép đã đủ nguồn, công cụ sẽ cộng tổng, ghi và đọc lại workbook."
    )


_PENDING_DECISIONS = (
    " Chốt tập mã đang chờ duyệt đúng phạm vi từ danh sách trước lần lưu đầu tiên. "
    "Đọc cả bộ lọc, cột trạng thái và chú thích. Nếu trạng thái một hàng chưa rõ, mở chi tiết để kiểm. "
    "Giữ lại mã, trạng thái ban đầu và phạm vi đã đọc trong ghi chép. Chỉ đổi trạng thái và đưa vào JSON "
    "các mã đã xác nhận đang chờ khi bắt đầu; giữ quyết định trong báo cáo dựa trên ảnh đọc lại sau lưu."
)


_SERVICE_REPORT = (
    " Nếu đề cần cả sửa trên dịch vụ và nộp tệp, dùng một script để thực hiện các thay đổi đã tính, "
    "đọc lại kết quả và ghi báo cáo tương ứng. Ghi báo cáo trong cùng lượt công cụ với thao tác dịch vụ. "
    "Với quyết định khó hoàn tác, kiểm số liệu và mã lý do trên từng bản ghi trong kế hoạch trước khi gửi. "
    "Dùng cùng giá trị đã kiểm cho trường gửi và báo cáo. Nếu dịch vụ đã cập nhật, đọc lại từng giá trị "
    "đã lưu và ghi tệp ngay trong cùng lệnh kiểm tra."
)


_CUSTOMER_CORRESPONDENCE = (
    " Quy trình phiếu và thư: xác định mã phiếu, mã khách và MST từ danh sách hỗ trợ. Nếu MST bị cắt, "
    "đọc tối đa ba chi tiết bằng inspect_visible_links, quay lại danh sách sau mỗi mục. "
    "Nối đúng mã khách với thư trong hộp đến và so cột Nhận lúc để chọn bản mới nhất. "
    "Mở chi tiết thư đã chọn vì ảnh giấy chứng nhận có thể hiện ngay trong thân thư. "
    "Dùng lại ảnh đã có để kiểm dấu và chép địa chỉ đúng dấu tiếng Việt. Khi đã có căn cứ cho từng khách, "
    "ghi JSON rồi dùng khối soạn ở hộp thư để gửi đúng một thư. Nhập đủ bốn trường cùng lúc, "
    "đọc lại thư đã gửi theo mã thư gốc trước khi tiếp tục. Chỉ đóng các phiếu được chấp nhận, "
    "đọc lại trạng thái lưu của đúng mã phiếu. Không mở chứng từ bán hoặc thư cũ để khảo sát thêm."
)


_QUOTATIONS = (
    " Kiểm mọi báo giá trong danh sách, giữ mã nguyên văn từ khung tiêu đề chứng từ và xem đủ chữ ký với dấu. "
    "So ngày hết hiệu lực và thời gian giao với quy chế. Lập bảng số kiện, chiết khấu và phí của từng kho "
    "trong build_json để kiểm tổng. Chỉ đưa báo giá vi phạm điều kiện vào bi_loai. "
    "Ghi JSON đã tính trước khi soạn đúng một thư. Khi PDF hoặc ảnh đính kèm mở tab mới, "
    "trở lại tab hộp thư từ ảnh hoặc dùng return_to_start. "
    "Nếu harness đã gửi thành công, xác minh báo cáo và kết thúc, tránh gửi lại."
)


_CREDIT_REVIEW = (
    " Dùng check_credit_ledger cho từng khách sau khi đã đọc hết hóa đơn, các phân bổ khoản thu và đơn chờ. "
    "Lấy ngày xét từ đề. Lấy ngưỡng quá hạn, ngoại lệ hạng khách, điều kiện trả trước và các mã từ quy chế "
    "đã đọc. Chỉ ghi phân bổ hợp lệ tới từng hóa đơn. Kiểm tổng gốc, số còn lại và số lũy kế trước khi lưu "
    "quyết định theo thứ tự giờ đặt. Ghi kết quả đã xác nhận theo từng mã ngay khi đọc lại trạng thái."
)
