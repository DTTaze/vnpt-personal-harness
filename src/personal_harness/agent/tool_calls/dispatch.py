"""Execute a validated tool request in the Harbor environment."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.x11_request import x11_write_rejection
from personal_harness.desktop.workflows.correspondence.execution import (
    write_correspondence_report,
)
from personal_harness.desktop.workflows.credit.execution import execute_credit_ledger
from personal_harness.desktop.workflows.progress import update_desktop_progress
from personal_harness.operations.tree.execution import execute_tree_plan

from ..settings import REMOTE_NO_CHANGE
from .context import context_for_tool

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def execute_tool(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    history = run.history
    task = run.task
    tree = run.tree
    if tool.rejection:
        tool.arguments = {"requested_tool": tool.call.function.name}
        tool.result = {"ok": False, "error": "verified_plan_protected", "message": tool.rejection}
    elif tool.correspondence_error:
        tool.arguments = {}
        tool.result = tool.correspondence_error
    elif turn.structured_correspondence_tool and tool.call.function.name == "build_json":
        await write_correspondence_report(run, turn, tool)
    elif reject_or_replay_tool(run, turn, tool):
        return
    elif task.credit_review and tool.call.function.name == "check_credit_ledger":
        await execute_credit_ledger(run, turn, tool)
    elif (
        task.remote_json_workflow or task.local_desktop
    ) and tool.call.function.name == "record_desktop_progress":
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.arguments = {}
        if not isinstance(tool.arguments, dict):
            tool.arguments = {}
        tool.result = update_desktop_progress(desktop.progress, tool.arguments)
    elif tree.copy_index and (
        tool.call.function.name == tree.plan_writer or tool.call.function.name in tree.writer_choices
    ):
        await execute_tree_plan(run, tool)
    elif tool.call.function.name in task.excluded_tools:
        tool.arguments = {}
        if task.local_desktop:
            tool.result = {
                "ok": False,
                "error": "desktop_ui_only",
                "message": "Dùng view_screen để đọc và thao tác ứng dụng.",
            }
        else:
            tool.result = {
                "ok": False,
                "error": "desktop_json_workflow",
                "message": "Dùng view_remote_screen cho ứng dụng, ocr_image cho ảnh và build_json cho báo cáo.",
            }
    else:
        tool.screen_connection = task.remote_desktop
        if tool.remote_call and desktop.remote_view and desktop.remote_view.get("size"):
            tool.screen_connection = {**task.remote_desktop, "viewport": desktop.remote_view["size"]}
            if (panel := desktop.remote_view.get("taskbar_top")) is not None:
                tool.screen_connection["taskbar_top"] = panel
        tool.arguments, tool.result = await run.run_tool(
            run.environment,
            tool.execution_function
            if tool.quotation_inputs is not None or turn.reviewing_expansion
            else tool.call.function,
            tool_context=context_for_tool(run, turn, tool),
        )
        if tool.quotation_inputs is not None:
            tool.arguments = tool.quotation_inputs
        history.last_shell_arguments = (
            tool.call.function.arguments if tool.shell_call and tool.result.get("ok") else None
        )


def reject_or_replay_tool(run: RunState, turn: TurnState, tool: ToolState) -> bool:
    """Resolve a rejected, blocked or replayed call before tool dispatch."""
    history = run.history
    task = run.task
    if tool.credit_check:
        tool.arguments, tool.result = tool.credit_arguments, tool.credit_check
    elif tool.repeated_confirmation:
        tool.arguments, tool.result = tool.repeated_confirmation
    elif not tool.valid_review_crop:
        tool.arguments = {}
        tool.result = {
            "ok": False,
            "error": "observed_crop_required",
            "message": "Chọn region trong một ảnh nguồn đã thấy ở lượt này.",
        }
    elif task.document_task.enabled and tool.call.function.name == "view_image" and len(turn.images) >= 8:
        tool.arguments = {"requested_arguments": tool.call.function.arguments}
        tool.result = {
            "ok": False,
            "error": "image_batch_limit",
            "message": "Lượt này đã đủ bốn ảnh hoặc vùng cắt. Ghi lại kết quả nhóm trước "
            "khi mở tiếp các vùng cần đọc.",
        }
    elif (
        turn.local_build
        and tool.shell_call
        and history.last_shell_arguments is not None
        and tool.call.function.arguments == history.last_shell_arguments
    ):
        history.repeat_blocked = True
        tool.arguments = json.loads(history.last_shell_arguments)
        tool.result = {
            "ok": False,
            "error": "repeated_command",
            "message": "Lệnh này đã chạy thành công. Dùng kết quả đã có để tiến tới ghi và kiểm tra đầu ra.",
        }
    elif rejection := x11_write_rejection(run, turn, tool):
        tool.arguments, tool.result = tool.pointer, rejection
    elif tool.replay:
        if tool.x11_call:
            tool.arguments = tool.x11_action
        if tool.x11_call and tool.x11_action.get("fields"):
            message = (
                "Lần điền vừa rồi chưa đổi màn hình. Nếu giá trị chưa đúng, dùng nhãn OCR "
                "và khung ô trên ảnh mới nhất để chọn lại điểm bên trong từng ô."
            )
        elif tool.x11_call:
            message = (
                "Điểm bấm vừa dùng chưa đổi màn hình. Dùng click_label hoặc đọc lại tọa độ OCR "
                "trên ảnh mới nhất rồi chọn điểm khác."
            )
        else:
            message = REMOTE_NO_CHANGE
        tool.result = {"ok": False, "error": "unchanged_screen", "message": message}
    else:
        return False
    return True
