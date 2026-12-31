"""Read back desktop interactions and remember their visible effects."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import REMOTE_NO_CHANGE

from ..frames import DesktopTransition
from ..workflows.approval_observation import (
    finish_visible_approval,
    invalidate_approval_attempts,
    record_approval_observation,
)
from ..workflows.confirmations import (
    confirmation_preview_summary,
    remember_confirmation_readback,
)
from ..workflows.correspondence.evidence import remember_correspondence_frames
from ..workflows.credit.decisions import (
    confirmed_credit_order,
    credit_report_decision,
    observed_credit_readback,
)
from ..workflows.credit.evidence import observed_order_customer, pending_credit_orders
from ..workflows.decisions import observed_x11_table_maximum
from ..workflows.progress import (
    remember_desktop_checkpoints,
    remember_document_text,
    visible_balance_rows,
)
from .actions import remote_action_list
from .navigation import matching_task_labels, same_page_controls, same_screen

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

REMOTE_CLICK_ACTIONS = frozenset({"click", "click_label", "click_link", "click_control", "double_click"})


def note_undo_checkpoint(tool: ToolState) -> None:
    if tool.before_undo and tool.result.get("ok"):
        tool.result["form_readback"] = (
            "Đã dừng trước điểm bấm Hoàn tác. Kiểm tra trạng thái và mã lý do vừa nhập, "
            "rồi dùng click_control với nhãn Lưu trên ảnh mới để xác nhận."
        )


def remember_desktop_tool_evidence(run: RunState, tool: ToolState) -> None:
    result = tool.result
    desktop = run.desktop
    name = tool.call.function.name
    if name == "apply_screen_decisions":
        desktop.x11_saved_decision |= any(
            item.get("after_row")
            and item["after_row"] != item.get("before_row")
            and not item.get("action_error")
            for item in result.get("outcomes", ())
        )
    if (
        run.task.remote_desktop
        and name == "view_image"
        and result.get("ok")
        and tool.arguments.get("region")
        and (path := tool.arguments.get("path"))
    ):
        desktop.crop_reads[path] = desktop.crop_reads.get(path, 0) + 1


async def observe_desktop_controls(run: RunState, turn: TurnState, tool: ToolState) -> None:
    if tool.remote_call and tool.result.get("frame_sha256"):
        await _observe_remote_screen(run, turn, tool)
    if run.task.approval_department:
        invalidate_approval_attempts(run, tool)
    if tool.x11_call:
        _observe_x11_screen(run, turn, tool)


async def _observe_remote_screen(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    previous_view = desktop.remote_view
    _remember_credit_identity(run, tool.result)

    actions = remote_action_list(tool.arguments.get("actions", [])) or []
    transition = DesktopTransition(previous_view, tool.result, actions)
    if run.task.approval_department:
        transition = await finish_visible_approval(run, turn, transition)
        tool.result = transition.after

    unchanged = same_screen(previous_view, transition.after)
    if run.task.remote_json_workflow:
        _read_remote_evidence(run, transition)
    _remember_remote_navigation(run, transition, unchanged)
    if run.task.approval_department:
        await record_approval_observation(run, tool, transition)
    _remember_remote_replay(run, transition, unchanged)
    desktop.remote_view = transition.after


def _remember_credit_identity(run: RunState, result: dict) -> None:
    if not run.task.credit_pending_status:
        return
    credit = run.credit
    for entry in pending_credit_orders(result, run.task.credit_pending_status):
        record = credit.pending_orders.get(entry["id"], {})
        credit.pending_orders[entry["id"]] = {**record, **entry}

    identity = observed_order_customer(result)
    if not identity:
        return
    record_id, customer = identity
    pending_order = credit.pending_orders.get(record_id)
    if pending_order and "customer" not in pending_order:
        pending_order["customer"] = customer
        if customer in credit.sources_read and record_id not in credit.calculated_orders:
            credit.calculation_for = customer


def _read_remote_evidence(run: RunState, transition: DesktopTransition) -> None:
    desktop = run.desktop
    result = transition.after
    for frame in [*result.get("checkpoints", []), result]:
        if balances := visible_balance_rows(frame.get("labels", ())):
            frame["balance_rows"] = balances
        remember_document_text(desktop.policy_text, frame, policy_only=not run.task.credit_review)
        if run.task.customer_correspondence:
            remember_correspondence_frames(run.correspondence.frames, frame)

    remember_desktop_checkpoints(desktop.checkpoints, result)
    if preview := confirmation_preview_summary(result, desktop.confirmed):
        result["decision_preview"] = preview
    _remember_remote_confirmation(run, transition)
    if run.task.credit_review:
        _remember_credit_readback(run, result)
    if run.task.verified_credit_report and (record := result.get("confirmed_credit_order")):
        policy = "\n".join(entry["text"] for parts in desktop.policy_text.values() for entry in parts)
        if decision := credit_report_decision(result, run.credit.order_readbacks[record], policy):
            run.credit.saved_decisions[record] = decision


def _remember_remote_confirmation(run: RunState, transition: DesktopTransition) -> None:
    desktop = run.desktop
    result = transition.after
    if not remember_confirmation_readback(
        desktop.checkpoints, transition.before, result, transition.actions, confirmed=desktop.confirmed
    ):
        return

    record = next(reversed(desktop.checkpoints))
    checkpoint = desktop.checkpoints[record]
    if checkpoint.get("decision_verified"):
        result["confirmed_desktop_record"] = record
    result["screen_notice"] = (
        "Đã ghi nhớ ảnh xem trước và trạng thái của bản ghi sau xác nhận. "
        "Đọc lại trạng thái rồi cập nhật báo cáo đang làm."
    )
    if run.task.credit_review and (record := confirmed_credit_order(checkpoint, run.credit.pending_orders)):
        result["confirmed_credit_order"] = record
        run.credit.order_readbacks[record] = checkpoint["read_back_ocr"].partition(":")[2].strip()


def _remember_credit_readback(run: RunState, result: dict) -> None:
    credit = run.credit
    readback = observed_credit_readback(result, credit.pending_orders)
    if not readback:
        return
    record, status = readback
    result["confirmed_credit_order"] = record
    result["credit_order_status"] = status
    credit.order_readbacks[record] = status
    run.desktop.checkpoints.setdefault(
        record, {"link_label": record, "path": result["path"], "read_back_ocr": status}
    )


def _remember_remote_navigation(run: RunState, transition: DesktopTransition, unchanged: bool) -> None:
    desktop = run.desktop
    result = transition.after
    previous_view = desktop.remote_view
    if result.get("region") and previous_view and (panel := previous_view.get("taskbar_top")) is not None:
        result["taskbar_top"] = panel
    desktop.observed_desktop_documents.update(
        frame["document_label"]
        for frame in [*result.get("checkpoints", []), result]
        if frame.get("document_label")
    )

    clicked = any(action["type"] in REMOTE_CLICK_ACTIONS for action in transition.actions)
    if clicked and (unchanged or same_page_controls(previous_view, result)):
        desktop.unchanged_clicks += 1
    elif not unchanged:
        desktop.unchanged_clicks = 0
    if matches := matching_task_labels(
        run.instruction, result.get("labels", []), result.get("link_labels", ())
    ):
        result["task_label_matches"] = matches


def _remember_remote_replay(run: RunState, transition: DesktopTransition, unchanged: bool) -> None:
    result = transition.after
    if (
        unchanged
        and (result.get("steps_applied", result.get("actions_applied")) or result.get("action_error"))
        and not result.get("checkpoints")
        and any(action.get("type") != "wait" for action in transition.actions)
    ):
        run.desktop.unchanged_remote_actions = transition.actions
        result["screen_notice"] = REMOTE_NO_CHANGE
    elif not unchanged:
        run.desktop.unchanged_remote_actions = None


def _observe_x11_screen(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    result = tool.result
    form_readback = result.get("form_readback")
    if form_readback:
        turn.x11_form_edited = True
    if not result.get("frame_sha256"):
        return

    previous_view = desktop.x11_view
    unchanged = bool(previous_view and previous_view.get("frame_sha256") == result["frame_sha256"])
    if not unchanged and (table := observed_x11_table_maximum(result, run.instruction)):
        if table not in desktop.x11_table_maxima:
            desktop.x11_table_maxima = [*desktop.x11_table_maxima[-2:], table]
        result["visible_table_maximum"] = table
    if (
        tool.x11_action
        and unchanged
        and not result.get("action_error")
        and (form_readback or previous_view.get("region") == result.get("region"))
    ):
        desktop.x11_unchanged_action = tool.x11_action
        result["screen_notice"] = (
            "Các ô chưa đổi trên ảnh. Kiểm giá trị hiện tại và chọn lại điểm bên trong ô nếu cần."
            if form_readback
            else "Nội dung chưa đổi. Kiểm tra lại mục và tọa độ trước khi bấm tiếp."
        )
    elif not unchanged:
        desktop.x11_unchanged_action = None
    desktop.x11_view = result
