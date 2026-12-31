"""Execute a validated tool request in the Harbor environment."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.correspondence.execution import (
    write_correspondence_report,
)
from personal_harness.desktop.workflows.credit.execution import execute_credit_ledger
from personal_harness.desktop.workflows.decisions import invalid_decision_control
from personal_harness.desktop.workflows.progress import update_desktop_progress
from personal_harness.operations.tree.execution import execute_tree_plan
from personal_harness.web.evidence.reconciliation import package_json_requirements

from ..settings import REMOTE_NO_CHANGE

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def execute_tool(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    history = run.history
    outputs = run.outputs
    task = run.task
    tree = run.tree
    web = run.web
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
        await execute_tree_plan(run, turn, tool)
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
            expected_outputs=outputs.expected_outputs,
            json_outputs=outputs.json_outputs,
            web_helper=web.helper,
            web_sources=web.sources,
            json_requirements=package_json_requirements(outputs.output_requirements, outputs.package_output),
            remote_desktop=tool.screen_connection,
            mail_labels=task.web_task.mail_labels,
            observed_image_paths=turn.review_image_paths
            or (run.documents.opened_handwritten_images if task.document_task.handwritten else None),
            web_plan_required=turn.web_plan_required,
            web_plan_path=web.plan_path,
            mail_plan_day=task.web_task.mail_plan_day,
            prefetched_web_batch=web.prefetched_inbox,
            observed_web_batches=web.page_batches,
            inherit_listing_fields=task.web_task.reconcile_xml,
            reconciliation_sources=turn.reconciliation_sources,
            web_report_required=tool.web_report_required,
            stock_write_scope=run.stock.write_scope,
            stock_report_sources=run.stock.report_sources,
            receipt_rejections={
                entry["delivery"]: code
                for entry in run.delivery.rejections.values()
                if (code := run.delivery.refusal_codes.get(entry.get("reason", "invalid_order")))
            },
            receipt_transcriptions=run.documents.image_text_paths[-8:]
            if task.web_task.delivery_receipts and not (run.context.metadata.get("service_write_responses"))
            else (),
        )
        if tool.quotation_inputs is not None:
            tool.arguments = tool.quotation_inputs
        history.last_shell_arguments = (
            tool.call.function.arguments if tool.shell_call and tool.result.get("ok") else None
        )


def reject_or_replay_tool(run: RunState, turn: TurnState, tool: ToolState) -> bool:
    """Resolve a rejected, blocked or replayed call before tool dispatch."""
    desktop = run.desktop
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
    elif (
        tool.x11_call
        and turn.x11_form_edited
        and isinstance(tool.pointer, dict)
        and tool.pointer.keys() - {"display", "region", "coordinates", "labels", "prepare_ocr"}
    ):
        tool.arguments = tool.pointer
        tool.result = {
            "ok": False,
            "error": "form_readback_required",
            "message": "Xem ảnh các ô vừa điền trước khi tiếp tục thao tác hoặc bấm lưu.",
        }
    elif tool.x11_write_blocked:
        tool.arguments = tool.pointer
        tool.result = {
            "ok": False,
            "error": "use_screen_decisions",
            "observed_controls": desktop.x11_decision_panel["observed_controls"],
            "message": "Dùng apply_screen_decisions cho các điều khiển này để xác minh mã hàng "
            "và lý do trước khi ghi. view_screen vẫn có thể chụp khung điều khiển.",
        }
    elif (
        task.irreversible_menu
        and tool.call.function.name == "view_screen"
        and isinstance(tool.pointer, dict)
        and "option" in tool.pointer
        and isinstance(tool.pointer.get("clicks"), list)
        and len(tool.pointer["clicks"]) > 1
    ):
        tool.arguments = tool.pointer
        tool.result = {
            "ok": False,
            "error": "separate_menu_selection_required",
            "message": "Chọn hàng và đọc lại trước. Dùng click cho đúng ô mở menu và option "
            "cho mã cần chọn. Truyền nút ghi bằng commit_click để kiểm mã trước khi lưu.",
        }
    elif (
        tool.call.function.name == "apply_screen_decisions"
        and isinstance(tool.pointer, dict)
        and desktop.x11_running_balance
        and not tool.pointer.get("balance")
    ):
        tool.arguments = tool.pointer
        tool.result = {
            "ok": False,
            "error": "decision_balance_required",
            "message": "Truyền balance và amount từng hàng để tính số dư trước khi lưu.",
        }
    elif (
        tool.call.function.name == "apply_screen_decisions"
        and isinstance(tool.pointer, dict)
        and desktop.x11_decision_panel
        and (invalid_control := invalid_decision_control(tool.pointer, desktop.x11_decision_panel))
    ):
        tool.arguments = tool.pointer
        tool.result = {
            "ok": False,
            "error": "decision_control_unverified",
            "control": invalid_control,
            "observed_controls": desktop.x11_decision_panel["observed_controls"],
            "message": "Đối chiếu lại tọa độ nút trên ảnh toàn màn hình.",
        }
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
