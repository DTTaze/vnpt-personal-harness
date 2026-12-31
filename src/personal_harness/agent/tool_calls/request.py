"""Normalize tool arguments and enforce the observed scope before execution."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.actions import (
    desktop_action_arguments,
    remote_action_list,
)
from personal_harness.desktop.interaction.guards import (
    return_to_queue_after_save,
    stop_before_preview_history,
)
from personal_harness.desktop.interaction.navigation import wrapped_record_open
from personal_harness.desktop.workflows.confirmations import (
    repeated_desktop_confirmation,
    stop_before_visible_undo,
)
from personal_harness.desktop.workflows.correspondence.compose import (
    check_compose_draft,
    compose_parent_visible,
    compose_submit_action,
    preview_correspondence_draft,
)
from personal_harness.desktop.workflows.correspondence.evidence import (
    safe_correspondence_reads,
)
from personal_harness.desktop.workflows.correspondence.support import closed_ticket_edit
from personal_harness.desktop.workflows.credit.decisions import (
    credit_decision_request,
    positioned_credit_decision,
)
from personal_harness.desktop.workflows.decisions import (
    fill_visible_reason_first,
    observed_x11_option_commit,
    uses_decision_panel,
)
from personal_harness.desktop.workflows.quotations import quotation_report
from personal_harness.web.evidence.sources import observed_mail_table
from personal_harness.web.transport.writes import is_web_write_attempt

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


def prepare_tool_request(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    web = run.web
    tool.web_report_required = (
        turn.verify_web_report and not (turn.verified_outputs and run.outputs.output_check_current)
    ) or (turn.structured_stock_due and not run.stock.basis_path)
    tool_defaults = None
    if desktop.x11_decision_panel and tool.call.function.name == "apply_screen_decisions":
        tool_defaults = desktop.x11_decision_panel["observed_controls"]
    elif run.task.web_task.visual_marks and tool.call.function.name == "index_pdfs":
        tool_defaults = {"visual_check": True}
    elif run.task.web_task.attachment_rows and tool.call.function.name == "read_web_rows":
        try:
            selected = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            selected = None
        if isinstance(selected, dict) and observed_mail_table(selected, web.sources):
            tool_defaults = {"download_attachments": True}
    screen_call_with_marks = desktop.x11_reject_marks and tool.call.function.name in {
        "view_screen",
        "apply_screen_decisions",
    }
    if screen_call_with_marks:
        tool_defaults = {**(tool_defaults or {}), "reject_marks": desktop.x11_reject_marks}
    if desktop.x11_document_field and tool.call.function.name == "apply_screen_decisions":
        tool_defaults = {**(tool_defaults or {}), "required_document_field": desktop.x11_document_field}
    if tool_defaults:
        try:
            tool.requested = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.requested = None
        if isinstance(tool.requested, dict):
            resolved = (
                {**tool.requested, **tool_defaults}
                if screen_call_with_marks or tool.call.function.name == "apply_screen_decisions"
                else {**tool_defaults, **tool.requested}
            )
        else:
            resolved = tool.requested
        if resolved != tool.requested:
            function = {"name": tool.call.function.name, "arguments": json.dumps(resolved)}
            tool.assistant_call["function"] = function
            tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
    if run.task.remote_desktop and (
        converted := desktop_action_arguments(
            tool.call.function.name,
            tool.call.function.arguments,
        )
    ):
        function = {"name": "view_remote_screen", "arguments": json.dumps(converted, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
    tool.rejection = ""
    tool.quotation_inputs = None
    tool.verified_correspondence_plan = None
    tool.execution_function = tool.call.function
    if turn.reviewing_expansion:
        tool.arguments = json.loads(tool.call.function.arguments)
        tool.arguments["numeric_expansion"] = {
            **run.outputs.expansion_review[0],
            **tool.arguments["numeric_expansion"],
        }
        tool.execution_function = SimpleNamespace(
            name=tool.call.function.name, arguments=json.dumps(tool.arguments, ensure_ascii=False)
        )
    if run.tree.protected_plan:
        try:
            tool.proposed = json.loads(tool.call.function.arguments)
        except (ValueError, TypeError):
            tool.proposed = None
        tool.rejection = run.tree.protected_plan.rejection(tool.call.function.name, tool.proposed)
    if (run.tree.partial_labels or turn.require_labels) and tool.call.function.name in (
        "run_shell",
        "write_outputs",
    ):
        tool.rejection = "Bổ sung qua classify_tree để giữ nhãn đã có."
    if (
        not tool.rejection
        and run.quotations.structured_quotation_tool
        and tool.call.function.name == "build_json"
    ):
        if run.quotations.send_attempted:
            tool.rejection = "Báo cáo đã lưu và đã bấm gửi thư. Xác minh thư đã gửi theo mã gốc."
        else:
            try:
                tool.quotation_inputs = json.loads(tool.call.function.arguments)
                if not isinstance(tool.quotation_inputs, dict):
                    raise TypeError("Cần dữ kiện của các kho và báo giá dưới dạng đối tượng.")
                tool.report = quotation_report(tool.quotation_inputs, run.quotations.evidence)
            except (TypeError, ValueError) as error:
                tool.rejection = str(error)
            else:
                tool.execution_function = SimpleNamespace(
                    name="build_json",
                    arguments=json.dumps(
                        {
                            "script": f"result = {tool.report!r}",
                        },
                        ensure_ascii=False,
                    ),
                )
    if not tool.rejection and tool.call.function.name in {
        "build_json",
        "build_reconciliation_report",
        "run_shell",
        "write_outputs",
        "update_web_state",
        run.tree.plan_writer,
    }:
        run.outputs.output_check_current = False
        run.outputs.outputs_changed = True
    if (
        (web.prefetched_inbox or web.page_batches)
        and not (turn.web_plan_required or tool.web_report_required)
        and tool.call.function.name
        in {
            "build_json",
            "run_shell",
            "write_outputs",
            "submit_web_form",
            "submit_web_json",
            "update_web_state",
        }
    ):
        try:
            tool.proposed = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.proposed = {}
        if isinstance(tool.proposed, dict) and is_web_write_attempt(tool.call.function.name, tool.proposed):
            web.prefetched_inbox = None
            web.page_batches.clear()
    tool.shell_call = tool.call.function.name == "run_shell"
    tool.planned_reply = None
    tool.planned_ticket_row_save = None


def prepare_desktop_action(run: RunState, turn: TurnState, tool: ToolState) -> None:
    correspondence = run.correspondence
    credit = run.credit
    desktop = run.desktop
    task = run.task
    if turn.correspondence_action and tool.call.function.name == "view_remote_screen":
        tool.planned_reply, action = turn.correspondence_action
        turn.correspondence_action = None
        function = {
            "name": tool.call.function.name,
            "arguments": json.dumps({"actions": [action]}, ensure_ascii=False),
        }
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["correspondence_planned_action"] = {
            "record": tool.planned_reply,
            "action": action["type"],
        }
        if action["type"] == "click":
            correspondence.send_attempts.add(tool.planned_reply)
        elif action["type"] == "key":
            correspondence.compose_reveal.add(desktop.remote_view.get("frame_sha256"))
    elif turn.close_action and tool.call.function.name == "view_remote_screen":
        record, actions = turn.close_action
        correspondence.close_visited.add((desktop.remote_view.get("frame_sha256"), record))
        turn.close_action = None
        function = {
            "name": tool.call.function.name,
            "arguments": json.dumps({"actions": actions}, ensure_ascii=False),
        }
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["correspondence_ticket_action"] = record
        if any(action["type"] == "click_control" for action in actions):
            tool.planned_ticket_row_save = record
    if task.customer_correspondence and (
        reads := safe_correspondence_reads(tool.call.function, desktop.remote_view)
    ):
        function = {"name": "view_remote_screen", "arguments": json.dumps(reads, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["correspondence_checked_visits"] = True
    tool.remote_call = tool.call.function.name == "view_remote_screen" and task.remote_desktop is not None
    tool.correspondence_error = None
    if tool.remote_call and task.customer_correspondence:
        tool.correspondence_error = closed_ticket_edit(
            tool.call.function.arguments, desktop.remote_view, correspondence.closed
        ) or check_compose_draft(
            tool.call.function.arguments,
            desktop.remote_view,
            correspondence.inbox,
            correspondence.frames,
            correspondence.sent,
        )
    tool.draft_pending = False
    tool.manual_reply_submit = None
    if (
        tool.remote_call
        and task.customer_correspondence
        and (
            draft := preview_correspondence_draft(
                tool.call.function.arguments,
                desktop.remote_view,
            )
        )
    ):
        function = {"name": tool.call.function.name, "arguments": json.dumps(draft, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        tool.draft_pending = turn.step["extra"]["correspondence_draft_preview"] = True
    elif (
        tool.remote_call
        and task.customer_correspondence
        and (
            submit := compose_submit_action(
                tool.call.function.arguments,
                desktop.remote_view,
            )
        )
    ):
        function = {"name": tool.call.function.name, "arguments": json.dumps(submit, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["correspondence_compose_submit"] = True
        if correspondence.draft and compose_parent_visible(desktop.remote_view, correspondence.draft):
            tool.manual_reply_submit = correspondence.draft
    if (
        tool.remote_call
        and task.remote_json_workflow
        and (
            reason_first := fill_visible_reason_first(
                desktop.remote_view,
                tool.call.function.arguments,
            )
        )
    ):
        function = {
            "name": tool.call.function.name,
            "arguments": json.dumps(reason_first, ensure_ascii=False),
        }
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["reason_field_before_submit"] = True
    tool.before_undo = (
        tool.remote_call
        and task.remote_json_workflow
        and stop_before_visible_undo(
            desktop.remote_view,
            tool.call.function.arguments,
        )
    )
    if tool.before_undo:
        function = {
            "name": tool.call.function.name,
            "arguments": json.dumps(tool.before_undo, ensure_ascii=False),
        }
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["desktop_undo_deferred"] = True
    tool.credit_check = None
    tool.credit_arguments = None
    if tool.remote_call and task.credit_review and credit.pending_orders:
        try:
            tool.credit_arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            pass
        if decision := credit_decision_request(
            desktop.remote_view, tool.credit_arguments, credit.pending_orders
        ):
            record, approve = decision
            customer = credit.pending_orders[record].get("customer")
            calculation = credit.calculated_orders.get(record)
            if calculation is None and customer in credit.sources_read:
                credit.calculation_for = customer
                tool.credit_check = {
                    "ok": False,
                    "customer": customer,
                    "order": credit.pending_orders[record],
                    "message": "Tính theo hóa đơn và phân bổ đã ghi nhận trước khi lưu đơn.",
                }
            elif calculation and approve == (calculation["overdue"] or calculation["above_limit"]):
                tool.credit_check = {
                    "ok": False,
                    "calculation": calculation,
                    "message": "Thao tác không khớp kết quả đối chiếu vừa tính. Kiểm lại quy chế và ảnh.",
                }
            elif (
                calculation
                and record not in credit.order_readbacks
                and (
                    positioned := positioned_credit_decision(
                        desktop.remote_view, tool.credit_arguments, approve
                    )
                )
            ):
                function = {
                    "name": tool.call.function.name,
                    "arguments": json.dumps(positioned, ensure_ascii=False),
                }
                tool.assistant_call["function"] = function
                tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
                turn.step["extra"]["credit_decision_positioned"] = record
    if tool.remote_call and desktop.remote_view and task.remote_desktop.get("start_url"):
        saved_record = desktop.remote_view.get("confirmed_credit_order") or desktop.remote_view.get(
            "confirmed_desktop_record"
        )
        if (
            task.department_approval
            and (saved_preview := desktop.remote_view.get("decision_preview"))
            and saved_preview.get("already_saved")
        ):
            saved_record = saved_preview["record"]
        continuing_review = task.department_approval and any(
            item != saved_record
            and note.get("to_do")
            and not note.get("read_back")
            and item not in desktop.confirmed
            for item, note in desktop.progress.items()
        )
        return_to_queue = (
            return_to_queue_after_save(
                tool.call.function.arguments,
                observed_links=desktop.remote_view.get("link_labels", ()) if continuing_review else None,
            )
            if saved_record
            else None
        )
        if turn.credit_queue_departure and turn.credit_queue_departure not in credit.queue_departures:
            credit.queue_departures.add(turn.credit_queue_departure)
            return_to_queue = {"actions": [{"type": "return_to_start"}]}
            turn.step["extra"]["credit_queue_departure"] = turn.credit_queue_departure
        if return_to_queue:
            function = {"name": tool.call.function.name, "arguments": json.dumps(return_to_queue)}
            tool.assistant_call["function"] = function
            tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
            trace_key = (
                "credit_queue_return_after"
                if desktop.remote_view.get("confirmed_credit_order")
                else "desktop_queue_return_after"
            )
            if saved_record:
                turn.step["extra"][trace_key] = saved_record
    if (
        tool.remote_call
        and task.remote_json_workflow
        and (
            safe := stop_before_preview_history(
                tool.call.function.arguments,
                desktop.remote_view,
            )
        )
    ):
        function = {"name": tool.call.function.name, "arguments": json.dumps(safe, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
        turn.step["extra"]["preview_history_navigation_deferred"] = True
    if (
        tool.remote_call
        and task.remote_json_workflow
        and (
            opened := wrapped_record_open(
                tool.call.function.arguments,
                desktop.remote_view,
                run.instruction,
            )
        )
    ):
        function = {"name": tool.call.function.name, "arguments": json.dumps(opened, ensure_ascii=False)}
        tool.assistant_call["function"] = function
        tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
    tool.repeated_confirmation = tool.remote_call and repeated_desktop_confirmation(
        desktop.confirmed,
        desktop.remote_view,
        tool.call.function.arguments,
    )
    tool.x11_call = (
        tool.call.function.name in {"view_screen", "apply_screen_decisions"} and task.local_desktop
    )
    tool.pointer = None
    tool.x11_action = None
    tool.x11_write_blocked = False
    tool.replay = False
    if tool.remote_call and desktop.unchanged_remote_actions:
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
            tool.replay = (
                isinstance(tool.arguments, dict)
                and remote_action_list(tool.arguments.get("actions")) == desktop.unchanged_remote_actions
            )
        except (ValueError, TypeError):
            pass
    if tool.x11_call:
        try:
            tool.pointer = json.loads(tool.call.function.arguments)
            if isinstance(tool.pointer, dict):
                normalized = tool.pointer
                if task.display and "display" not in normalized:
                    normalized = {**normalized, "display": task.display[1]}
                if (
                    task.irreversible_menu
                    and tool.call.function.name == "view_screen"
                    and (
                        menu := observed_x11_option_commit(
                            normalized, desktop.x11_view, task.x11_reason_codes
                        )
                    )
                ):
                    normalized = menu
                    turn.step["extra"]["x11_observed_option"] = menu["option"]
                label = tool.pointer.get("click_label")
                if (
                    tool.call.function.name == "view_screen"
                    and tool.pointer.get("fields")
                    and isinstance(label, str)
                    and re.match(r"^\s*(?:lưu|luu|save|submit)\b", label, re.IGNORECASE)
                    and tool.pointer.keys()
                    <= {
                        "display",
                        "fields",
                        "click_label",
                        "whole_label",
                        "region",
                        "coordinates",
                        "labels",
                        "prepare_ocr",
                    }
                ):
                    normalized = {
                        key: value
                        for key, value in normalized.items()
                        if key not in {"click_label", "whole_label"}
                    }
                    turn.step["extra"]["x11_save_deferred"] = label
                if normalized is not tool.pointer:
                    tool.pointer = normalized
                    function = {
                        "name": tool.call.function.name,
                        "arguments": json.dumps(tool.pointer, ensure_ascii=False),
                    }
                    tool.assistant_call["function"] = function
                    tool.call = SimpleNamespace(id=tool.call.id, function=SimpleNamespace(**function))
            if (
                isinstance(tool.pointer, dict)
                and desktop.x11_decision_panel
                and tool.call.function.name == "view_screen"
            ):
                tool.x11_write_blocked = uses_decision_panel(tool.pointer, desktop.x11_decision_panel)
            if (
                isinstance(tool.pointer, dict)
                and tool.call.function.name == "view_screen"
                and tool.pointer.keys() & {"click", "clicks", "click_label", "fields"}
                and not tool.pointer.keys() & {"fill", "keys"}
            ):
                tool.x11_action = tool.pointer
                tool.replay = tool.x11_action == desktop.x11_unchanged_action
        except (ValueError, TypeError):
            pass
    elif tool.shell_call:
        desktop.x11_unchanged_action = None
    tool.valid_review_crop = True
    if turn.crop_candidates:
        try:
            crop = json.loads(tool.call.function.arguments)
            tool.valid_review_crop = (
                tool.call.function.name == "view_image"
                and isinstance(crop, dict)
                and bool(crop.get("region"))
                and any(
                    crop.get("path") == path and crop.get("page", 1) == (page or 1)
                    for path, page, _ in turn.crop_candidates
                )
            )
        except (ValueError, TypeError):
            tool.valid_review_crop = False
    elif scoped_crops := turn.refine_payers or turn.refine_reasons:
        try:
            crop = json.loads(tool.call.function.arguments)
            tool.valid_review_crop = (
                tool.call.function.name == "view_image"
                and isinstance(crop, dict)
                and crop.get("path") in scoped_crops
                and bool(crop.get("region"))
                and not crop.get("enhance")
                and not crop.get("adaptive")
            )
        except (ValueError, TypeError):
            tool.valid_review_crop = False
