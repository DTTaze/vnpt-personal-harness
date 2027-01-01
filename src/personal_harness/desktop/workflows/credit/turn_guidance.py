"""Plan credit queue navigation and describe observed decision controls."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .decisions import credit_modal_button, modal_reason_field

if TYPE_CHECKING:
    from collections.abc import Iterator

    from personal_harness.agent.run_state import RunState, TurnState

    from ...runtime_state import CreditEvidence


def planned_credit_queue_departure(run: RunState) -> tuple[str, str] | None:
    view = run.desktop.remote_view
    if not _can_reopen_queue(run) or not view or not view.get("ok"):
        return None
    credit = run.credit
    waiting = credit.pending_orders.keys() - credit.order_readbacks.keys()
    if not waiting:
        return None
    if confirmed := _confirmed_order(view):
        departure = ("saved", confirmed)
    else:
        departure = _profile_departure(credit, waiting, view.get("customer_reference_read"))
    return None if departure in credit.queue_departures else departure


def _can_reopen_queue(run: RunState) -> bool:
    setup = run.task.remote_desktop
    return bool(run.task.credit_review and run.credit.pending_orders and setup and setup.get("start_url"))


def _confirmed_order(view: dict) -> str | None:
    record = view.get("confirmed_credit_order")
    return record if isinstance(record, str) and record else None


def _profile_departure(credit: CreditEvidence, waiting: set, evidence: object) -> tuple[str, str] | None:
    if not isinstance(evidence, dict):
        return None
    customer = evidence.get("customer")
    if not isinstance(customer, str) or not customer:
        return None
    returned = evidence.get("returned_to_order", {})
    if not isinstance(returned, dict) or returned.get("matches"):
        return None
    calculated = waiting & credit.calculated_orders.keys()
    if any(credit.pending_orders[record].get("customer") == customer for record in calculated):
        return "profile", customer
    return None


def add_credit_turn_reminders(run: RunState, turn: TurnState) -> None:
    if not run.task.credit_review:
        return
    view = run.desktop.remote_view
    if _can_reopen_queue(run):
        turn.reminders.extend(_queue_reminders(view or {}, turn.credit_queue_departure))
    if view:
        turn.reminders.extend(_dialog_reminders(view))


def _queue_reminders(view: dict, departure: tuple[str, str] | None) -> Iterator[str]:
    yield (
        "Sau khi lưu và ghi nhận quyết định, dùng return_to_start để quay về danh sách. "
        "Harness sẽ mở lại hàng đợi khi thấy lối tắt đúng trạng thái và có thể mở đơn còn chờ đầu tiên. "
        "Nếu đã ở chi tiết đơn, xem điều khiển và đối chiếu sổ công nợ trước khi lưu."
    )
    if confirmed := _confirmed_order(view):
        yield (
            f"Đã đọc lại trạng thái cuối của {confirmed}. "
            "Dùng return_to_start để mở đơn còn chờ hoặc build_json nếu đã xử lý đủ."
        )
    if departure:
        yield "Gọi view_remote_screen với return_to_start để mở đơn tiếp theo từ hàng đợi."


def _dialog_reminders(view: dict) -> Iterator[str]:
    if not (button := credit_modal_button(view)):
        return
    x, y = button["center"]
    yield (
        f"Nút {button['text']} trong hộp thoại hiện tại ở x={x}, y={y}. "
        "Kiểm mã đơn và trường đang nhập trước khi bấm. Đọc lại trạng thái sau lưu."
    )
    if reason_point := modal_reason_field(view, button):
        x, y = reason_point
        yield (
            f"Ô Mã lý do ở x={x}, y={y}, ngay dưới nhãn. "
            "Điền nguyên văn mã quy chế vào ô này trước khi gửi."
        )
