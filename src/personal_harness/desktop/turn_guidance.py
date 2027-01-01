"""Add observed desktop controls and decisions to the next model request."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .workflows.correspondence.compose import compose_guide
from .workflows.correspondence.support import close_status_key
from .workflows.credit.turn_guidance import add_credit_turn_reminders

if TYPE_CHECKING:
    from collections.abc import Iterator

    from personal_harness.agent.run_state import RunState, TurnState

    from .runtime_state import DesktopEvidence


def add_desktop_guidance(run: RunState, turn: TurnState) -> None:
    if turn.unread_handwritten:
        turn.reminders.append(
            "Ảnh đã liệt kê và chưa xem: " + ", ".join(turn.unread_handwritten) + ". "
            "Mở mỗi ảnh trước khi xác định trùng phiếu hoặc tính kết quả từ ảnh đó."
        )
    turn.reminders.extend(_screen_reminders(run))
    add_credit_turn_reminders(run, turn)
    turn.reminders.extend(_correspondence_reminders(run))
    if run.task.uses_reason_codes and turn.index > 1:
        turn.reminders.append(
            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
        )


def _screen_reminders(run: RunState) -> Iterator[str]:
    desktop = run.desktop
    if not (view := desktop.remote_view):
        return
    yield from _navigation_reminders(desktop, view)
    if preview := view.get("decision_preview"):
        yield _confirmation_reminder(preview)
    if document_label := view.get("document_label"):
        yield from _document_reminders(run, document_label)


def _navigation_reminders(desktop: DesktopEvidence, view: dict) -> Iterator[str]:
    if desktop.unchanged_clicks >= 2 and (links := view.get("link_labels")):
        yield (
            "Các cú bấm gần đây chưa đổi danh sách. Dùng nhãn của liên kết đúng mục đã thấy với "
            "click_label hoặc inspect_visible_links. Các liên kết ở ảnh mới nhất là "
            + json.dumps(links[:12], ensure_ascii=False)
        )
    if desktop.crop_reads.get(view.get("path"), 0) >= 2:
        yield (
            "Đã phóng ảnh màn hình hiện tại nhiều lần. Nếu đã thấy toàn bộ ô cần xét, ghi nhận bằng "
            "chứng và tiếp tục thao tác. Nếu ô bị cắt, cuộn hoặc đổi cỡ trang rồi chụp vị trí mới."
        )


def _confirmation_reminder(preview: dict) -> str:
    record = preview["record"]
    if preview["already_saved"]:
        return f"Phiếu {record} đã được xác nhận và đọc lại. Về danh sách để làm tiếp."
    if preview.get("reason_value_unread"):
        return (
            f"Trang xem trước từ chối {record} chưa đọc được giá trị ở dòng Mã lý do. "
            "Kiểm dòng đó trên ảnh. Nếu thiếu mã theo quy chế, dùng nút Quay lại trên trang để "
            "trở về form của cùng bản ghi, điền mã ở ô nhập rồi mở lại xem trước. "
            "Chỉ xác nhận khi giá trị ở bảng xem trước đã khớp."
        )
    return (
        f"Trang đang mở là xem trước của {record}. So quyết định và mã lý do trên ảnh "
        f"với quy chế. Nếu đã khớp, bấm nút Xác nhận ở {preview['confirm_center']} và đọc lại cùng "
        "bản ghi trước khi đưa vào báo cáo. Nếu còn sai, dùng Quay lại để sửa."
    )


def _document_reminders(run: RunState, document_label: str) -> Iterator[str]:
    desktop = run.desktop
    task = run.task
    if document_label in desktop.recorded_desktop_documents:
        yield "Đã ghi quy tắc sau khi quan sát PDF đang mở. Nếu phần đã ghi đủ, áp dụng và trở lại giao diện tác vụ."
        if task.remote_desktop and task.remote_desktop.get("start_url") and desktop.unchanged_clicks >= 2:
            yield "Nếu không còn thấy tab làm việc hoặc quay lại không đổi trang, dùng return_to_start."
    elif desktop.remote_view.get("document_text_unreadable"):
        yield (
            "Chưa đọc được nội dung vùng PDF đang hiện. Quan sát ảnh và đưa trang tài liệu vào "
            "vùng nhìn hoặc điều chỉnh mức phóng của trình xem trước khi ghi quy tắc. "
            "Nếu vừa chờ và ảnh chưa đổi, đổi cách xem thay vì tiếp tục chờ."
        )
    elif task.planned_keys and not run.outputs.rules_recorded and not run.gateway.recovering_timeout:
        yield (
            "Ảnh đang hiển thị tài liệu PDF. Đọc document_text cùng ảnh. Chụp phần còn thiếu nếu cần. "
            "Khi đã đọc đủ, ghi quy tắc vào record_rules để dùng sau khi quay lại tab ứng dụng."
        )


def _correspondence_reminders(run: RunState) -> Iterator[str]:
    if run.task.customer_correspondence and (compose := compose_guide(run.desktop.remote_view)):
        yield compose
    if status_codes := run.correspondence.status_codes:
        yield (
            "Mã trạng thái đọc từ chú thích bảng phiếu: "
            + json.dumps(status_codes, ensure_ascii=False)
            + ". Dùng trạng thái đã đóng cho đúng hàng phiếu được chấp nhận, bấm Lưu và đọc lại."
        )
        if key := close_status_key(status_codes):
            yield (
                "Nếu menu chỉ có hai trạng thái trong chú thích, sau khi mở ô chọn, "
                f"có thể dùng phím {key} rồi Enter để chọn trạng thái đóng. "
                "Đọc mã trạng thái trên đúng hàng trước khi bấm Lưu."
            )
