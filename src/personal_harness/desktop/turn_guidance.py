"""Add observed desktop controls and decisions to the next model request."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.correspondence.compose import compose_guide
from personal_harness.desktop.workflows.credit.decisions import (
    credit_modal_button,
    modal_reason_field,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def add_desktop_guidance(run: RunState, turn: TurnState) -> None:
    credit = run.credit
    desktop = run.desktop
    task = run.task
    if turn.unread_handwritten:
        turn.reminders.append(
            "Ảnh đã liệt kê và chưa xem: " + ", ".join(turn.unread_handwritten) + ". "
            "Mở mỗi ảnh trước khi xác định trùng phiếu hoặc tính kết quả từ ảnh đó."
        )
    if desktop.remote_view and desktop.unchanged_clicks >= 2 and desktop.remote_view.get("link_labels"):
        links = desktop.remote_view["link_labels"][:12]
        turn.reminders.append(
            "Các cú bấm gần đây chưa đổi danh sách. Dùng nhãn của liên kết đúng mục đã thấy với "
            "click_label hoặc inspect_visible_links. Các liên kết ở ảnh mới nhất là "
            + json.dumps(links, ensure_ascii=False)
        )
    if desktop.remote_view and desktop.crop_reads.get(desktop.remote_view.get("path"), 0) >= 2:
        turn.reminders.append(
            "Đã phóng ảnh màn hình hiện tại nhiều lần. Nếu đã thấy toàn bộ ô cần xét, ghi nhận bằng "
            "chứng và tiếp tục thao tác. Nếu ô bị cắt, cuộn hoặc đổi cỡ trang rồi chụp vị trí mới."
        )
    if preview := (desktop.remote_view or {}).get("decision_preview"):
        if preview["already_saved"]:
            turn.reminders.append(
                f"Phiếu {preview['record']} đã được xác nhận và đọc lại. Về danh sách để làm tiếp."
            )
        elif preview.get("reason_value_unread"):
            turn.reminders.append(
                f"Trang xem trước từ chối {preview['record']} chưa đọc được giá trị ở dòng Mã lý do. "
                "Kiểm dòng đó trên ảnh. Nếu thiếu mã theo quy chế, dùng nút Quay lại trên trang để "
                "trở về form của cùng bản ghi, điền mã ở ô nhập rồi mở lại xem trước. "
                "Chỉ xác nhận khi giá trị ở bảng xem trước đã khớp."
            )
        else:
            turn.reminders.append(
                f"Trang đang mở là xem trước của {preview['record']}. So quyết định và mã lý do trên ảnh "
                f"với quy chế. Nếu đã khớp, bấm nút Xác nhận ở {preview['confirm_center']} và đọc lại cùng "
                "bản ghi trước khi đưa vào báo cáo. Nếu còn sai, dùng Quay lại để sửa."
            )
    if desktop.remote_view and (document_label := desktop.remote_view.get("document_label")):
        if document_label in desktop.recorded_desktop_documents:
            turn.reminders.append(
                "Đã ghi quy tắc sau khi quan sát PDF đang mở. Nếu phần đã ghi đủ, áp dụng và trở lại giao diện tác vụ."
            )
            if task.remote_desktop.get("start_url") and desktop.unchanged_clicks >= 2:
                turn.reminders.append(
                    "Nếu không còn thấy tab làm việc hoặc quay lại không đổi trang, dùng return_to_start."
                )
        elif desktop.remote_view.get("document_text_unreadable"):
            turn.reminders.append(
                "Chưa đọc được nội dung vùng PDF đang hiện. Quan sát ảnh và đưa trang tài liệu vào "
                "vùng nhìn hoặc điều chỉnh mức phóng của trình xem trước khi ghi quy tắc. "
                "Nếu vừa chờ và ảnh chưa đổi, đổi cách xem thay vì tiếp tục chờ."
            )
        elif task.planned_keys and not run.outputs.rules_recorded and not run.gateway.recovering_timeout:
            turn.reminders.append(
                "Ảnh đang hiển thị tài liệu PDF. Đọc document_text cùng ảnh. Chụp phần còn thiếu nếu cần. "
                "Khi đã đọc đủ, ghi quy tắc vào record_rules để dùng sau khi quay lại tab ứng dụng."
            )
    turn.credit_queue_departure = None
    if task.credit_review and credit.pending_orders and task.remote_desktop.get("start_url"):
        turn.reminders.append(
            "Sau khi lưu và ghi nhận quyết định, dùng return_to_start để quay về danh sách. "
            "Harness sẽ mở lại hàng đợi khi thấy lối tắt đúng trạng thái và có thể mở đơn còn chờ đầu tiên. "
            "Nếu đã ở chi tiết đơn, xem điều khiển và đối chiếu sổ công nợ trước khi lưu."
        )
        if desktop.remote_view and (confirmed := desktop.remote_view.get("confirmed_credit_order")):
            turn.reminders.append(
                f"Đã đọc lại trạng thái cuối của {confirmed}. "
                "Dùng return_to_start để mở đơn còn chờ hoặc build_json nếu đã xử lý đủ."
            )
        waiting = credit.pending_orders.keys() - credit.order_readbacks.keys()
        if waiting and desktop.remote_view and desktop.remote_view.get("ok"):
            if confirmed := desktop.remote_view.get("confirmed_credit_order"):
                turn.credit_queue_departure = ("saved", confirmed)
            elif evidence := desktop.remote_view.get("customer_reference_read"):
                customer = evidence["customer"]
                if not evidence.get("returned_to_order", {}).get("matches") and any(
                    record in credit.calculated_orders
                    and credit.pending_orders[record].get("customer") == customer
                    for record in waiting
                ):
                    turn.credit_queue_departure = ("profile", customer)
            if turn.credit_queue_departure in credit.queue_departures:
                turn.credit_queue_departure = None
            if turn.credit_queue_departure:
                turn.reminders.append(
                    "Gọi view_remote_screen với return_to_start để mở đơn tiếp theo từ hàng đợi."
                )
    if task.credit_review and (modal_button := credit_modal_button(desktop.remote_view)):
        x, y = modal_button["center"]
        turn.reminders.append(
            f"Nút {modal_button['text']} trong hộp thoại hiện tại ở x={x}, y={y}. "
            "Kiểm mã đơn và trường đang nhập trước khi bấm. Đọc lại trạng thái sau lưu."
        )
        if reason_point := modal_reason_field(desktop.remote_view, modal_button):
            x, y = reason_point
            turn.reminders.append(
                f"Ô Mã lý do ở x={x}, y={y}, ngay dưới nhãn. "
                "Điền nguyên văn mã quy chế vào ô này trước khi gửi."
            )
    if task.customer_correspondence and (compose := compose_guide(desktop.remote_view)):
        turn.reminders.append(compose)
    if run.correspondence.status_codes:
        turn.reminders.append(
            "Mã trạng thái đọc từ chú thích bảng phiếu: "
            + json.dumps(run.correspondence.status_codes, ensure_ascii=False)
            + ". Dùng trạng thái đã đóng cho đúng hàng phiếu được chấp nhận, bấm Lưu và đọc lại."
        )
        closed = run.correspondence.status_codes.get("closed", "")
        opened = run.correspondence.status_codes.get("open", "")
        if closed and opened and closed[0] != opened[0] and closed[0].isalpha():
            turn.reminders.append(
                f"Nếu menu chỉ có hai trạng thái trong chú thích, sau khi mở ô chọn, "
                f"có thể dùng phím {closed[0]} rồi Enter để chọn trạng thái đóng. "
                "Đọc mã trạng thái trên đúng hàng trước khi bấm Lưu."
            )
    if task.uses_reason_codes and turn.index > 1:
        turn.reminders.append(
            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
        )
