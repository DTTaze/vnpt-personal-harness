"""Update desktop evidence for subsequent actions and reporting."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.settings import REMOTE_NO_CHANGE
from personal_harness.desktop.interaction.actions import remote_action_list
from personal_harness.desktop.interaction.navigation import (
    matching_task_labels,
    pending_queue_action,
    same_page_controls,
    same_screen,
)
from personal_harness.desktop.workflows.approval_reports import (
    approval_checkpoint_report,
    approval_checkpoint_script,
    approval_report_readback,
    attempted_approval_records,
    final_approval_confirmation,
    remember_approval_detail,
)
from personal_harness.desktop.workflows.confirmations import (
    confirmation_preview_summary,
    remember_confirmation_readback,
)
from personal_harness.desktop.workflows.correspondence.evidence import (
    correspondence_list,
    observed_correspondence_visits,
    observed_inbox_rows,
    observed_support_rows,
    remember_correspondence_frames,
    support_row_saved,
    support_status_codes,
    support_ticket_closed,
    visible_sent_replies,
)
from personal_harness.desktop.workflows.correspondence.reports import case_reply_plan
from personal_harness.desktop.workflows.credit.decisions import (
    confirmed_credit_order,
    credit_report_decision,
    observed_credit_readback,
)
from personal_harness.desktop.workflows.credit.evidence import (
    credit_customer_heading,
    customer_reference_batch,
    next_credit_order_link,
    observed_credit_order,
    observed_order_customer,
    pending_credit_orders,
    pending_customer_link,
    visible_credit_sources,
    visible_customer_limit,
)
from personal_harness.desktop.workflows.decisions import observed_x11_table_maximum
from personal_harness.desktop.workflows.progress import (
    remember_desktop_checkpoints,
    remember_document_text,
    visible_balance_rows,
)

from .workflows.quotations import (
    observed_quotation_reply,
    send_quotation_reply,
    supplier_reply,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def observe_credit_workflow(run: RunState, tool: ToolState) -> None:
    credit = run.credit
    task = run.task
    if tool.remote_call and task.credit_review and (frame_hash := tool.result.get("frame_sha256")):
        queue_attempt = (frame_hash, frozenset(credit.order_readbacks))
        if queue_attempt not in credit.queue_attempts and (
            jump := pending_queue_action(run.instruction, tool.result)
        ):
            credit.queue_attempts.add(queue_attempt)
            queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
            queue_connection = {
                **task.remote_desktop,
                "viewport": tool.result.get("size"),
                "taskbar_top": tool.result.get("taskbar_top"),
            }
            tool.requested, queue = await run.run_tool(
                run.environment, queue_call, remote_desktop=queue_connection
            )
            origin = {
                "arguments": tool.requested,
                "ok": queue.get("ok"),
                "previous_path": tool.result.get("path"),
            }
            if queue.get("frame_sha256"):
                tool.result = queue
            tool.result["pending_queue_open"] = origin
        if (
            task.credit_pending_status
            and (run.outputs.rules_recorded or credit.calculated_orders or credit.order_readbacks)
            and run.time.deadline - run.time.clock() >= 90
            and (
                next_order := next_credit_order_link(
                    tool.result, task.credit_pending_status, credit.pending_orders, credit.order_readbacks
                )
            )
        ):
            record, action = next_order
            attempt = (tool.result["frame_sha256"], record)
            if attempt not in credit.order_open_attempts:
                credit.order_open_attempts.add(attempt)
                link_call = SimpleNamespace(
                    name="view_remote_screen", arguments=json.dumps({"actions": [action]})
                )
                link_connection = {
                    **task.remote_desktop,
                    "viewport": tool.result.get("size"),
                    "taskbar_top": tool.result.get("taskbar_top"),
                }
                tool.requested, detail = await run.run_tool(
                    run.environment, link_call, remote_desktop=link_connection
                )
                if detail.get("frame_sha256"):
                    detail["credit_pending_order_open"] = {
                        "record": record,
                        "arguments": tool.requested,
                        "queue_path": tool.result.get("path"),
                    }
                    tool.result = detail
    credit_origin_view = run.desktop.remote_view
    if (
        tool.remote_call
        and task.credit_pending_status
        and run.outputs.rules_recorded
        and run.time.deadline - run.time.clock() >= 90
        and (
            profile_link := pending_customer_link(
                tool.result,
                task.credit_pending_status,
                credit.pending_orders,
                credit.order_readbacks,
            )
        )
    ):
        record, customer, action = profile_link
        if (
            customer not in credit.profiles_attempted
            and customer not in credit.sources_attempted
            and record not in credit.calculated_orders
        ):
            credit.profiles_attempted.add(customer)
            pending_order = credit.pending_orders[record]
            pending_order.setdefault("customer", customer)
            profile_call = SimpleNamespace(
                name="view_remote_screen", arguments=json.dumps({"actions": [action]})
            )
            profile_connection = {
                **task.remote_desktop,
                "viewport": tool.result.get("size"),
                "taskbar_top": tool.result.get("taskbar_top"),
            }
            visited, profile = await run.run_tool(
                run.environment, profile_call, remote_desktop=profile_connection
            )
            heading = credit_customer_heading(profile)
            if profile.get("frame_sha256"):
                credit_origin_view = tool.result
                profile["credit_profile_open"] = {
                    "record": record,
                    "customer": customer,
                    "arguments": visited,
                    "order_path": tool.result.get("path"),
                    "verified": bool(heading and heading["text"].split()[-1] == customer),
                }
                tool.result = profile
    if (
        tool.remote_call
        and task.credit_review
        and (related := customer_reference_batch(tool.result))
        and tool.result.get("credit_profile_open", {}).get("verified", True)
    ):
        customer, references = related
        if customer not in credit.sources_attempted:
            credit.sources_attempted.add(customer)
            origin_order = observed_credit_order(
                credit_origin_view,
                customer,
                observed_orders=credit.pending_orders,
            )
            related_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(references))
            related_connection = {
                **task.remote_desktop,
                "viewport": tool.result.get("size"),
                "reference_tables": True,
                "taskbar_top": tool.result.get("taskbar_top"),
            }
            visited, related_result = await run.run_tool(
                run.environment, related_call, remote_desktop=related_connection
            )
            evidence = {
                "customer": customer,
                "arguments": visited,
                "ok": related_result.get("ok"),
                "opened_from": tool.result.get("path"),
                "opening_actions_applied": tool.result.get("actions_applied"),
                "visible_base_limit": visible_customer_limit(tool.result),
            }
            if profile_open := tool.result.get("credit_profile_open"):
                evidence["profile_open"] = profile_open
            if related_result.get("frame_sha256"):
                heading = credit_customer_heading(related_result)
                if (
                    heading
                    and heading["text"].split()[-1] == customer
                    and (returned_limit := visible_customer_limit(related_result)) is not None
                ):
                    evidence["initial_base_limit"] = evidence["visible_base_limit"]
                    evidence["visible_base_limit"] = returned_limit
                for frame in related_result.get("checkpoints", ()):
                    if label := frame.get("target_label"):
                        frame["target_label"] = f"{customer} · {label}"
                tool.result = related_result
                if evidence["ok"] and len(tool.result.get("checkpoints", ())) == 2:
                    credit.sources_read.add(customer)
                    credit.calculation_for = customer
                    if (
                        normalized := visible_credit_sources(customer, *tool.result["checkpoints"])
                    ) is not None:
                        evidence["ocr_rows"] = normalized
                        credit.source_rows[customer] = normalized
                    if (
                        origin_order
                        and observed_credit_order(
                            tool.result,
                            customer,
                            observed_orders=credit.pending_orders,
                        )
                        is None
                    ):
                        back = SimpleNamespace(
                            name="view_remote_screen", arguments='{"actions":[{"type":"back"}]}'
                        )
                        reverted, order_frame = await run.run_tool(
                            run.environment, back, remote_desktop=related_connection
                        )
                        if order_frame.get("frame_sha256"):
                            returned_order = observed_credit_order(
                                order_frame,
                                customer,
                                observed_orders=credit.pending_orders,
                            )
                            evidence["returned_to_order"] = {
                                "arguments": reverted,
                                "record": origin_order,
                                "matches": returned_order == origin_order,
                            }
                            order_frame["checkpoints"] = tool.result["checkpoints"]
                            tool.result = order_frame
            if credit_origin_view and (opened := credit_origin_view.get("credit_pending_order_open")):
                evidence["pending_order_open"] = opened
            if evidence["visible_base_limit"] is not None:
                credit.profile_limits[customer] = evidence["visible_base_limit"]
            tool.result["customer_reference_read"] = evidence
    if (
        tool.remote_call
        and task.credit_review
        and not credit.policy_scrolled
        and tool.result.get("document_text")
        and tool.result.get("document_label")
        and tool.result.get("size")
        and not tool.result.get("region")
    ):
        credit.policy_scrolled = True
        width, height = tool.result["size"]
        scroll = {"type": "scroll", "x": width // 2, "y": height * 2 // 3, "dy": 2}
        policy_call = SimpleNamespace(
            name="view_remote_screen",
            arguments=json.dumps(
                {
                    "actions": [scroll, {"type": "capture"}, scroll],
                }
            ),
        )
        tool.requested, policy_end = await run.run_tool(
            run.environment, policy_call, remote_desktop=tool.screen_connection
        )
        if policy_end.get("frame_sha256") and policy_end.get("document_text"):
            policy_end["checkpoints"] = [tool.result, *policy_end.get("checkpoints", ())]
            policy_end["document_continuation"] = {
                "arguments": tool.requested,
                "source": tool.result.get("path"),
            }
            tool.result = policy_end


async def observe_correspondence(run: RunState, turn: TurnState, tool: ToolState) -> None:
    correspondence = run.correspondence
    quotations = run.quotations
    if tool.manual_reply_submit and tool.result.get("actions_applied", 0) > 0:
        correspondence.send_attempts.add(tool.manual_reply_submit)
        correspondence.draft = None
        tool.result["correspondence_send_attempted"] = tool.manual_reply_submit
    if tool.remote_call and run.task.customer_correspondence and tool.result.get("frame_sha256"):
        if tool.planned_reply and tool.result.get("ok"):
            if (
                tool.result.get("actions_applied", 0) > 0
                and tool.planned_reply not in correspondence.send_attempts
            ):
                correspondence.draft = tool.planned_reply
            elif tool.planned_reply in correspondence.send_attempts:
                correspondence.draft = None
        if tool.draft_pending:
            tool.result["correspondence_draft_preview"] = (
                "Mới nhập bản nháp. Đọc lại người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung rồi mới gửi."
            )
        tickets = observed_support_rows(tool.result)
        if tickets:
            correspondence.status_codes.update(support_status_codes(tool.result))
            support_heading = correspondence_list(tool.result)
            correspondence.support_label = support_heading["text"].strip("'’‘ .")
        known_customers = {item["customer"] for item in correspondence.tickets.values()}
        for record, entry in tickets.items():
            if record in correspondence.tickets or entry["customer"] not in known_customers:
                correspondence.tickets[record] = entry
        known_customers.update(item["customer"] for item in correspondence.tickets.values())
        inbox = observed_inbox_rows(tool.result, known_customers)
        if tickets and not correspondence.inbox and correspondence.initial_inbox:
            correspondence.inbox.update(observed_inbox_rows(correspondence.initial_inbox, known_customers))
        for customer, entry in inbox.items():
            previous = correspondence.inbox.get(customer)
            if previous is None or entry["received"] > previous["received"]:
                correspondence.inbox[customer] = entry
        source_ids = [record for record, entry in tickets.items() if entry["registration"] is None]
        source_ids.extend(
            item["record"]
            for customer, item in inbox.items()
            if item["record"] == correspondence.inbox[customer]["record"]
        )
        unread = [
            record
            for record in source_ids
            if record not in correspondence.reads and record not in correspondence.frames
        ]
        actions = remote_action_list(tool.arguments.get("actions")) or ()
        editing = any(action["type"] in {"fill", "fill_label", "type", "choose_option"} for action in actions)
        if not editing and (related := observed_correspondence_visits(tool.result, unread)):
            correspondence.reads.update(related["actions"][0]["values"])
            batch_call = SimpleNamespace(
                name="view_remote_screen", arguments=json.dumps(related, ensure_ascii=False)
            )
            batch_connection = {
                **run.task.remote_desktop,
                "viewport": tool.result.get("size"),
                "taskbar_top": tool.result.get("taskbar_top"),
            }
            tool.requested, readback = await run.run_tool(
                run.environment, batch_call, remote_desktop=batch_connection
            )
            if readback.get("frame_sha256"):
                readback["correspondence_reference_read"] = {
                    "arguments": tool.requested,
                    "source": tool.result.get("path"),
                }
                tool.result = readback
        if sent := visible_sent_replies(tool.result, correspondence.inbox):
            correspondence.sent.update(sent)
            tool.result["correspondence_sent_readback"] = sent
            if correspondence.draft in sent:
                correspondence.draft = None
        if tool.result.get("ok") and (
            closed := support_ticket_closed(
                tool.result,
                correspondence.accepted,
                correspondence.status_codes.get("closed"),
            )
        ):
            correspondence.closed.update(closed)
            tool.result["correspondence_closed_readback"] = sorted(closed)
        elif tool.planned_ticket_row_save and support_row_saved(
            tool.result, tool.planned_ticket_row_save, correspondence.status_codes
        ):
            correspondence.closed.add(tool.planned_ticket_row_save)
            tool.result["correspondence_closed_readback"] = [tool.planned_ticket_row_save]
    if (
        run.task.customer_correspondence
        and tool.call.function.name == "build_json"
        and tool.result.get("ok")
        and not correspondence.send_attempts
        and len(run.outputs.json_outputs) == 1
    ):
        plan = tool.verified_correspondence_plan or case_reply_plan(
            run.instruction,
            run.outputs.json_outputs[0],
            tool.result.get("stdout", ""),
            correspondence.tickets,
            correspondence.inbox,
            correspondence.frames,
        )
        if plan:
            correspondence.plan, correspondence.accepted = plan
            tool.result["correspondence_planned_replies"] = sorted(correspondence.plan)
            tool.result["correspondence_accepted_tickets"] = sorted(correspondence.accepted)
    if (
        tool.remote_call
        and quotations.expected_reply
        and (not quotations.reply_verified)
        and tool.result.get("ok")
        and (readback := observed_quotation_reply(tool.result, quotations.expected_reply))
    ):
        quotations.reply_verified = True
        tool.result["quotation_reply_readback"] = readback
    if (
        quotations.evidence
        and tool.call.function.name == "build_json"
        and tool.result.get("ok")
        and not quotations.send_attempted
        and quotations.build_attempts <= 3
        and run.time.deadline - run.time.clock() >= 40
    ):
        if reply := supplier_reply(
            run.outputs.json_outputs[0], tool.result.get("stdout", ""), quotations.evidence
        ):
            quotations.expected_reply = reply
            frame, attempted, verified = await send_quotation_reply(
                run.desktop.remote_view,
                reply,
                quotations.capture,
                quotations.draft_text,
            )
            quotations.send_attempted = attempted
            quotations.reply_verified = verified
            if frame.get("frame_sha256"):
                run.desktop.remote_view = frame
            tool.result["quotation_reply"] = {
                "attempted": attempted,
                "verified": verified,
                "original": reply[2],
                "readback": frame.get("path"),
            }
            if not attempted and not verified:
                quotations.build_attempts = 3
                tool.result["quotation_reply"]["instructions"] = (
                    "Thư chưa gửi. Đọc ảnh ở đường dẫn readback và tiếp tục soạn từ JSON đã lưu."
                )
            elif not verified:
                tool.result["quotation_reply"]["instructions"] = (
                    "Đã bấm Gửi một lần. Kiểm tra thư đã gửi theo mã gốc trước khi thao tác thêm."
                )
            if not verified:
                turn.images.extend(quotations.current_image)
        else:
            tool.result["quotation_report_issue"] = (
                "Đối chiếu mã nhà cung cấp nguyên văn và các mã lý do trong quy chế. Thư chưa gửi."
            )


async def observe_desktop_controls(run: RunState, turn: TurnState, tool: ToolState) -> None:
    credit = run.credit
    desktop = run.desktop
    task = run.task
    if tool.remote_call and tool.result.get("frame_sha256"):
        before_action = desktop.remote_view
        if task.credit_pending_status:
            for entry in pending_credit_orders(tool.result, task.credit_pending_status):
                record = credit.pending_orders.get(entry["id"], {})
                credit.pending_orders[entry["id"]] = {**record, **entry}
            if identity := observed_order_customer(tool.result):
                record, customer = identity
                pending_order = credit.pending_orders.get(record)
                if pending_order and "customer" not in pending_order:
                    pending_order["customer"] = customer
                    if customer in credit.sources_read and record not in credit.calculated_orders:
                        credit.calculation_for = customer
        actions = remote_action_list(tool.arguments.get("actions", [])) or []
        if (
            task.approval_department
            and turn.remaining <= 1
            and run.time.deadline - run.time.clock() > 40
            and (
                confirm := final_approval_confirmation(
                    tool.result, actions, desktop.approval_details, desktop.confirmed
                )
            )
        ):
            preview_frame = tool.result
            confirm_call = SimpleNamespace(
                name="view_remote_screen", arguments=json.dumps({"actions": [confirm]})
            )
            run.gateway.connection = {
                **task.remote_desktop,
                "viewport": tool.result.get("size"),
                "taskbar_top": tool.result.get("taskbar_top"),
            }
            _, confirmed_frame = await run.run_tool(
                run.environment, confirm_call, remote_desktop=run.gateway.connection
            )
            if confirmed_frame.get("frame_sha256"):
                before_action, tool.result, actions = preview_frame, confirmed_frame, [confirm]
                preview_frame.pop("image_base64", None)
            tool.result["last_turn_confirmation"] = {
                "action": confirm,
                "before": preview_frame.get("path"),
                "ok": confirmed_frame.get("ok"),
            }
        unchanged = same_screen(desktop.remote_view, tool.result)
        if task.remote_json_workflow:
            for frame in [*tool.result.get("checkpoints", []), tool.result]:
                if balances := visible_balance_rows(frame.get("labels", ())):
                    frame["balance_rows"] = balances
                remember_document_text(desktop.policy_text, frame, policy_only=not task.credit_review)
                if task.customer_correspondence:
                    remember_correspondence_frames(run.correspondence.frames, frame)
            remember_desktop_checkpoints(desktop.checkpoints, tool.result)
            if preview := confirmation_preview_summary(tool.result, desktop.confirmed):
                tool.result["decision_preview"] = preview
            if remember_confirmation_readback(
                desktop.checkpoints, before_action, tool.result, actions, confirmed=desktop.confirmed
            ):
                saved_record = next(reversed(desktop.checkpoints))
                if desktop.checkpoints[saved_record].get("decision_verified"):
                    tool.result["confirmed_desktop_record"] = saved_record
                tool.result["screen_notice"] = (
                    "Đã ghi nhớ ảnh xem trước và trạng thái của bản ghi sau xác nhận. "
                    "Đọc lại trạng thái rồi cập nhật báo cáo đang làm."
                )
                if task.credit_review:
                    checkpoint = next(reversed(desktop.checkpoints.values()))
                    if saved := confirmed_credit_order(checkpoint, credit.pending_orders):
                        tool.result["confirmed_credit_order"] = saved
                        credit.order_readbacks[saved] = checkpoint["read_back_ocr"].partition(":")[2].strip()
            if task.credit_review and (
                readback := observed_credit_readback(tool.result, credit.pending_orders)
            ):
                saved, status = readback
                tool.result["confirmed_credit_order"] = saved
                tool.result["credit_order_status"] = status
                credit.order_readbacks[saved] = status
                desktop.checkpoints.setdefault(
                    saved, {"link_label": saved, "path": tool.result["path"], "read_back_ocr": status}
                )
            if task.verified_credit_report and (record := tool.result.get("confirmed_credit_order")):
                policy = "\n".join(entry["text"] for parts in desktop.policy_text.values() for entry in parts)
                if saved_decision := credit_report_decision(
                    tool.result, credit.order_readbacks[record], policy
                ):
                    credit.saved_decisions[record] = saved_decision
        if (
            tool.result.get("region")
            and desktop.remote_view
            and (panel := desktop.remote_view.get("taskbar_top")) is not None
        ):
            tool.result["taskbar_top"] = panel
        desktop.observed_desktop_documents.update(
            frame["document_label"]
            for frame in [*tool.result.get("checkpoints", []), tool.result]
            if frame.get("document_label")
        )
        clicked = any(
            action["type"] in {"click", "click_label", "click_link", "click_control", "double_click"}
            for action in actions
        )
        if clicked and (unchanged or same_page_controls(desktop.remote_view, tool.result)):
            desktop.unchanged_clicks += 1
        elif not unchanged:
            desktop.unchanged_clicks = 0
        if matches := matching_task_labels(
            run.instruction, tool.result.get("labels", []), tool.result.get("link_labels", ())
        ):
            tool.result["task_label_matches"] = matches
        if task.approval_department:
            remember_approval_detail(desktop.approval_details, tool.result, task.approval_department)
            if desktop.approval_attempted is not None:
                attempted = attempted_approval_records(
                    desktop.approval_details, before_action, tool.result, actions
                )
                if attempted is None:
                    desktop.approval_attempted = None
                else:
                    desktop.approval_attempted.update(attempted)
            approval_report_readback(
                desktop.approval_details,
                desktop.approval_readbacks,
                before_action,
                tool.result,
                actions,
                desktop.confirmed,
            )
            if desktop.approval_readbacks and run.time.deadline - run.time.clock() > 8:
                tool.report = approval_checkpoint_report(desktop.approval_readbacks)
                if tool.report != desktop.saved_approval_report:
                    script = approval_checkpoint_script(
                        run.outputs.json_outputs[0], tool.report, desktop.saved_approval_report
                    )
                    writer = SimpleNamespace(
                        name="build_json",
                        arguments=json.dumps(
                            {
                                "script": script,
                                "timeout_sec": 5,
                            }
                        ),
                    )
                    _, written = await run.run_tool(
                        run.environment,
                        writer,
                        json_outputs=run.outputs.json_outputs,
                        json_requirements=run.outputs.output_requirements,
                    )
                    if written.get("ok"):
                        desktop.saved_approval_report = tool.report
                        if "HARNESS_APPROVAL_REPORT_EXISTS" not in written.get("stdout", ""):
                            tool.result["approval_report_readback"] = tool.report
                            tool.result["approval_report_notice"] = (
                                "Đã ghi báo cáo tạm từ các quyết định đã đọc lại. "
                                "Tiếp tục xử lý mọi phiếu còn chờ đúng phòng ban."
                            )
        if (
            unchanged
            and (
                tool.result.get("steps_applied", tool.result.get("actions_applied"))
                or tool.result.get("action_error")
            )
            and not tool.result.get("checkpoints")
            and any(action.get("type") != "wait" for action in actions)
        ):
            desktop.unchanged_remote_actions = actions
            tool.result["screen_notice"] = REMOTE_NO_CHANGE
        elif not unchanged:
            desktop.unchanged_remote_actions = None
        desktop.remote_view = tool.result
    elif (
        task.approval_department
        and tool.remote_call
        and tool.result.get("error")
        not in {
            "invalid_arguments",
            "outside_viewport",
            "desktop_taskbar",
        }
    ):
        desktop.approval_attempted = None
    if task.approval_department and tool.call.function.name in {"run_shell", "write_outputs"}:
        desktop.approval_attempted = None
    if tool.x11_call and tool.result.get("form_readback"):
        turn.x11_form_edited = True
    if tool.x11_call and tool.result.get("frame_sha256"):
        unchanged = desktop.x11_view and desktop.x11_view.get("frame_sha256") == tool.result["frame_sha256"]
        if not unchanged and (table := observed_x11_table_maximum(tool.result, run.instruction)):
            if table not in desktop.x11_table_maxima:
                desktop.x11_table_maxima = [*desktop.x11_table_maxima[-2:], table]
            tool.result["visible_table_maximum"] = table
        if (
            tool.x11_action
            and unchanged
            and not tool.result.get("action_error")
            and (
                tool.result.get("form_readback")
                or desktop.x11_view.get("region") == tool.result.get("region")
            )
        ):
            desktop.x11_unchanged_action = tool.x11_action
            tool.result["screen_notice"] = (
                "Các ô chưa đổi trên ảnh. Kiểm giá trị hiện tại và chọn lại điểm bên trong ô nếu cần."
                if tool.result.get("form_readback")
                else "Nội dung chưa đổi. Kiểm tra lại mục và tọa độ trước khi bấm tiếp."
            )
        elif not unchanged:
            desktop.x11_unchanged_action = None
        desktop.x11_view = tool.result
