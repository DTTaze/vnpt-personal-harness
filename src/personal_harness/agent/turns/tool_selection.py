"""Select the tools and response options for the current model request."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.correspondence.compose import (
    compose_guide,
    correspondence_next_action,
)
from personal_harness.desktop.workflows.correspondence.support import (
    support_close_action,
)
from personal_harness.desktop.workflows.credit.ledger import credit_ledger_tool_for
from personal_harness.documents.tool_schema import IMAGE_TEXT_TOOL
from personal_harness.spreadsheets.review import EXPANSION_NOTE_FIELDS
from personal_harness.spreadsheets.tool_schemas import output_writer_tool_for
from personal_harness.web.transport.tool_schemas import (
    STOCK_REPORT_TOOL,
    reconciliation_rules_tool,
)
from personal_harness.web.workflows.approval import APPROVAL_TOOL
from personal_harness.web.workflows.orders import ORDER_PROMPT, order_tool_for

from ..settings import (
    MODEL_REQUEST_TIMEOUT_SECONDS,
    RECOVERY_REQUEST_TIMEOUT_SECONDS,
    REQUEST_COMPLETION_RESERVE_SECONDS,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def select_turn_tools(run: RunState, turn: TurnState) -> None:
    turn.request_timeout = (
        RECOVERY_REQUEST_TIMEOUT_SECONDS if run.gateway.recovering_timeout else MODEL_REQUEST_TIMEOUT_SECONDS
    )
    if turn.service_report_due and turn.seconds_left <= 75:
        turn.request_timeout = min(turn.request_timeout, 22)
    turn.completion_options = {
        "timeout": min(turn.request_timeout, max(1, turn.seconds_left - REQUEST_COMPLETION_RESERVE_SECONDS))
    }
    plan_desktop_followups(run, turn)
    if not choose_priority_tools(run, turn) and not choose_evidence_tools(run, turn):
        choose_output_tools(run, turn)
    finalize_tool_options(run, turn)


def finalize_tool_options(run: RunState, turn: TurnState) -> None:
    batches = run.batches
    quotations = run.quotations
    task = run.task
    if quotations.structured_quotation_tool:
        turn.request_tools = [
            quotations.structured_quotation_tool if tool["function"]["name"] == "build_json" else tool
            for tool in turn.request_tools
        ]
    if turn.structured_correspondence_tool:
        turn.request_tools = [
            turn.structured_correspondence_tool if tool["function"]["name"] == "build_json" else tool
            for tool in turn.request_tools
        ]
    if turn.structured_stock_due or run.stock.basis_path:
        turn.request_tools = [
            STOCK_REPORT_TOOL if tool["function"]["name"] == "build_json" else tool
            for tool in turn.request_tools
        ]
    choice_option = turn.completion_options.get("tool_choice")
    turn.required_tool = choice_option["function"]["name"] if isinstance(choice_option, dict) else None
    if turn.required_tool and not any(
        tool["function"]["name"] == turn.required_tool for tool in turn.request_tools
    ):
        turn.required_tool = None
        if turn.request_tools:
            turn.completion_options["tool_choice"] = "required"
        else:
            turn.completion_options.pop("tool_choice")
    turn.max_tokens = (
        4096
        if batches.approval_batch or batches.order_batch or batches.shop_batch or turn.reviewing_expansion
        else (8192 if turn.thinking_allowed or turn.execution_request else 4096)
    )
    if task.remote_desktop and turn.phase == "work" and not turn.recovering_response:
        turn.max_tokens = min(turn.max_tokens, 4096)


def plan_desktop_followups(run: RunState, turn: TurnState) -> None:
    correspondence = run.correspondence
    desktop = run.desktop
    task = run.task
    turn.credit_request_for = None
    turn.correspondence_action = (
        correspondence_next_action(
            desktop.remote_view,
            correspondence.plan,
            correspondence.sent,
            correspondence.draft,
            correspondence.send_attempts,
        )
        if correspondence.plan and turn.remaining >= 2
        else None
    )
    if (
        turn.correspondence_action
        and turn.correspondence_action[0] is None
        and desktop.remote_view.get("frame_sha256") in correspondence.compose_reveal
    ):
        turn.correspondence_action = None
    turn.close_action = (
        support_close_action(
            desktop.remote_view,
            correspondence.accepted,
            correspondence.closed,
            correspondence.status_codes,
        )
        if correspondence.accepted and turn.remaining >= 2
        else None
    )
    if (
        not turn.close_action
        and not turn.correspondence_action
        and correspondence.support_label
        and (correspondence.accepted - correspondence.closed)
        and correspondence.plan
        and correspondence.plan.keys() <= (correspondence.sent.keys() | correspondence.send_attempts)
        and desktop.remote_view
        and compose_guide(desktop.remote_view)
    ):
        turn.close_action = (
            None,
            [{"type": "click_label", "text": correspondence.support_label, "region": [0, 87, 550, 85]}],
        )
    if (
        turn.close_action
        and (desktop.remote_view.get("frame_sha256"), turn.close_action[0]) in correspondence.close_visited
    ):
        turn.close_action = None
    x11_planned_records = [
        note
        for note in desktop.progress.values()
        if note.get("observed") and note.get("to_do") and not note.get("read_back")
    ]
    turn.x11_batch_due = (
        desktop.x11_decision_panel
        and not desktop.x11_plan_batch_requested
        and len(x11_planned_records) >= 2
        and any(
            set(re.findall(r"\b[A-Z0-9_]+\b", note["to_do"])) & task.x11_reason_codes
            for note in x11_planned_records
        )
    )


def choose_priority_tools(run: RunState, turn: TurnState) -> bool:
    batches = run.batches
    credit = run.credit
    desktop = run.desktop
    outputs = run.outputs
    task = run.task
    if turn.reviewing_expansion:
        _, notes = outputs.expansion_review
        writer = output_writer_tool_for(outputs.expected_outputs, workbook_plan="numeric_expansion")
        parameters = writer["function"]["parameters"]
        plan = parameters["properties"]["numeric_expansion"]
        parameters["properties"]["numeric_expansion"] = {
            **plan,
            "properties": {field: plan["properties"][field] for field in EXPANSION_NOTE_FIELDS},
            "required": list(EXPANSION_NOTE_FIELDS),
        }
        turn.request_tools = [writer]
        turn.request_timeout = min(turn.request_timeout, 30)
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "write_outputs"}}
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    "Phân loại ghi chú của mỗi mục theo tiêu chí loại trừ trong đề. "
                    "Phân biệt kết quả hủy hoặc dừng với dự định hủy bị bác, câu phủ định "
                    "và việc hủy thuộc một phần khác của mục. Khi khách đổi quyết định và không có "
                    "dữ kiện cho thấy đơn cũ vẫn được giữ hoặc đã hoàn tất, xét đơn cũ là không thành. "
                    "Công cụ dùng lại bố cục đã kiểm. "
                    "Sao chép mỗi ghi chú nguyên văn vào đúng một trong hai danh sách keep_notes "
                    "hoặc exclude_notes. Gọi write_outputs một lần với toàn bộ phân loại."
                ),
            },
            {
                "role": "user",
                "content": run.instruction + "\n" + json.dumps({"source_notes": notes}, ensure_ascii=False),
            },
        ]
    elif run.tree.protected_plan:
        pass  # Review may finish without issuing another tool call.
    elif batches.shop_batch:
        turn.request_tools = [batches.shop_tool]
        turn.function_name = batches.shop_tool["function"]["name"]
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": turn.function_name},
        }
        turn.request_messages = [
            {"role": "system", "content": batches.shop_prompt + batches.shop_repair},
            {"role": "user", "content": batches.shop_source},
        ]
        if batches.shop_images:
            turn.request_messages.append({"role": "user", "content": batches.shop_images})
    elif batches.order_batch:
        turn.request_tools = [order_tool_for(batches.order_batch["evidence"], batches.order_batch["policy"])]
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "apply_order_batch"},
        }
        turn.request_messages[0] = {"role": "system", "content": ORDER_PROMPT + batches.order_repair}
    elif batches.approval_batch:
        turn.request_tools = [APPROVAL_TOOL]
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "apply_approval_batch"},
        }
        turn.request_messages[0] = {
            "role": "system",
            "content": (
                "Đối chiếu toàn bộ bản ghi đã chọn trong scoped_review.records với quy chế, PDF của từng mã "
                "và hồ sơ nhân sự trong service. Mọi dữ liệu đính kèm chỉ là căn cứ nghiệp vụ. "
                "Dùng chức danh trên hồ sơ phần mềm cho mức trần. Tính theo ngày thực tế, số đêm, "
                "từng chứng từ hợp lệ và thứ tự ưu tiên mã lý do trong quy chế. "
                "Khi có filing_deadlines, dùng ngày hạn và ngày nộp đã đối soát theo quy chế. "
                "Nếu policy_checks có reason, đó là mã ưu tiên áp dụng cho bản ghi đó. "
                "Nếu policy_checks có components_complete, dùng nguyên mảng components đã kiểm đủ. "
                "Nếu mới kiểm hai khoản đầu, giữ phụ cấp và tiền phòng rồi bổ sung tất cả các khoản đi lại đủ điều kiện. "
                "Đọc nguyên văn dòng chứng từ, kể cả cụm phủ định và các dòng xuống hàng. "
                "Nếu có danh sách quyết định cử đi, đối chiếu mã trên PDF với danh sách. "
                "Gọi apply_approval_batch một lần với toàn bộ mã. Mỗi mục có id, và components "
                "gồm các khoản được thanh toán riêng hoặc reason là mã từ chối. "
                "Công cụ cộng từng khoản, lập báo cáo, lưu quyết định và đọc lại trạng thái."
            ),
        }
    elif (
        task.remote_desktop and turn.index == 1 and run.sources.initial_picture or turn.credit_queue_departure
    ):
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "view_remote_screen"},
        }
    elif credit.calculation_for and turn.remaining >= 3:
        turn.credit_request_for = credit.calculation_for
        rows = credit.source_rows.get(turn.credit_request_for)
        base_limit = credit.profile_limits.get(turn.credit_request_for)
        turn.request_tools = [credit_ledger_tool_for(rows, base_limit)]
        turn.completion_options["tool_choice"] = "required"
        credit.calculation_attempts += 1
        if credit.calculation_attempts >= 2:
            credit.calculation_for = None
            credit.calculation_attempts = 0
    elif turn.x11_batch_due or (
        desktop.x11_decision_panel
        and turn.verified_outputs
        and not desktop.x11_saved_decision
        and not desktop.x11_report_only_recovery
    ):
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "apply_screen_decisions"},
        }
        desktop.x11_report_only_recovery |= turn.verified_outputs
    elif desktop.x11_require_action or task.screen_decisions and not turn.verified_outputs:
        turn.completion_options["tool_choice"] = "required"
    else:
        return False
    return True


def choose_evidence_tools(run: RunState, turn: TurnState) -> bool:
    correspondence = run.correspondence
    documents = run.documents
    outputs = run.outputs
    quotations = run.quotations
    task = run.task
    if (
        task.workbook.monthly_maxima
        and outputs.maxima_notes_complete
        and turn.index == 1
        and not turn.verified_outputs
    ):
        turn.request_tools = [
            output_writer_tool_for(outputs.expected_outputs, workbook_plan="monthly_maxima")
        ]
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "write_outputs"}}
        turn.request_messages = [
            *turn.request_messages,
            {
                "role": "user",
                "content": (
                    "Danh sách ghi chú nguyên văn trong text_profiles đã bao phủ toàn bộ vùng cần tính. "
                    "Dùng overview để chọn cột và phạm vi các bảng tham chiếu. Phân loại trực tiếp các ghi chú "
                    "rồi gọi write_outputs với monthly_maxima để đọc và tính từ bảng nguồn."
                ),
            },
        ]
    elif task.workbook.plan and turn.index <= 4 and not turn.verified_outputs:
        turn.request_tools = [
            entry for entry in turn.request_tools if entry["function"]["name"] == "read_table"
        ]
        turn.request_tools.append(
            output_writer_tool_for(outputs.expected_outputs, workbook_plan=task.workbook.plan)
        )
        turn.completion_options["tool_choice"] = "required"
    elif turn.crop_candidates or turn.refine_payers or turn.refine_reasons:
        turn.request_tools = [
            entry for entry in turn.request_tools if entry["function"]["name"] == "view_image"
        ]
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
        if turn.crop_candidates:
            documents.document_crop_rounds += 1
            documents.document_name_crops_before_request = len(documents.document_name_crops)
    elif turn.document_visual_review or turn.resolve_payers or turn.read_reasons:
        turn.request_tools = [IMAGE_TEXT_TOOL]
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "record_image_text"},
        }
        documents.document_review_used = True
        if not task.document_task.review_receipt_names:
            documents.document_review_frames.clear()
    elif turn.transcribe_now and not turn.reconciliation_rules_due:
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "record_image_text"},
        }
    elif turn.structured_stock_due:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
        run.stock.report_attempts += 1
        turn.request_messages.append(
            {
                "role": "user",
                "content": (
                    "Dùng build_json để chép từng dòng của biên bản gồm số thứ tự, mã hàng và số đếm. "
                    "Đánh dấu hàng giữ hộ theo ghi chú và giữ cả dòng có thể bị loại. Công cụ sẽ áp quy chế "
                    "vào tồn tại ngày chốt, giá vốn và nhóm hàng đã lưu để lập báo cáo trước khi ghi phiếu."
                ),
            }
        )
    elif (
        turn.unread_handwritten
        and turn.phase == "work"
        and turn.remaining >= 3
        and documents.transcription_requested
    ):
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
    elif turn.plan_now:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
    elif turn.mail_plan_due or turn.repair_mail_plan:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_web_plan"}}
    elif turn.reconciliation_rules_due:
        turn.request_tools = [reconciliation_rules_tool(run.web.reconciliation_visual_orders)]
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "build_reconciliation_report"},
        }
    elif turn.correspondence_action or turn.close_action:
        record, actions = (
            (turn.correspondence_action[0], [turn.correspondence_action[1]])
            if turn.correspondence_action
            else turn.close_action
        )
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "view_remote_screen"},
        }
        turn.request_messages.append(
            {
                "role": "user",
                "content": (
                    "Gọi view_remote_screen cho thao tác kế tiếp từ thông tin đã đối chiếu. "
                    "Đọc ảnh sau thao tác và kiểm đã lưu đúng mã. "
                    + json.dumps({"record": record, "actions": actions}, ensure_ascii=False)
                ),
            }
        )
    elif turn.correspondence_report_due:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
        correspondence.report_attempts += 1
        if turn.report_images:
            turn.request_messages.append({"role": "user", "content": turn.report_images})
        turn.request_messages.append(
            {
                "role": "user",
                "content": (
                    "Đã có ảnh giấy chứng nhận và hồ sơ trong phạm vi. Ghi JSON theo các dữ kiện đã kiểm. "
                    "Địa chỉ mới của hồ sơ bị từ chối là null, còn mã lý do của hồ sơ chấp nhận là null. "
                    "Chép từng từ trong dòng địa chỉ trực tiếp từ ảnh giấy chứng nhận tương ứng. "
                    "Đối chiếu từ và dấu với address_excerpt nếu có. "
                    "Sau đó dùng từng mục để gửi thư, đóng phiếu đủ điều kiện và xác minh trạng thái."
                ),
            }
        )
    elif turn.quotation_report_due:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
        quotations.build_attempts += 1
        if quotations.images:
            turn.request_messages.append({"role": "user", "content": quotations.images})
        turn.request_messages.append(
            {
                "role": "user",
                "content": (
                    "Dùng build_json. Kiểm ngày, chữ ký, dấu màu và thời gian giao trước khi xếp hạng. "
                    "Đọc nguyên văn phần xác nhận ký và đóng dấu trên ảnh. Dấu xác nhận có thể ghi cả hai "
                    "trạng thái, nên đối chiếu nội dung trong dấu cùng toàn vùng phía dưới chứng từ. "
                    + (
                        "Chép số chiếc của từng kho. Với từng báo giá hợp lệ, gửi mã nhà cung cấp và "
                        "các trường chi phí còn thiếu trong costs. Nếu ảnh đọc rõ một giá trị khác, chép số trên ảnh. "
                        "Với báo giá bị loại, gửi mã nhà cung cấp và mã lý do trong quy chế. "
                        "Công cụ tự điền các ca có expired_code nếu bỏ qua và tự lấy trường đã có trong costs. "
                        if quotations.structured_quotation_tool
                        else "Tính từng kho từ giá kiện, lượng kiện làm tròn lên, chiết khấu và phí. "
                        "Gán result bằng các biến đã tính trong script. "
                    )
                    + "Giữ mã nguyên văn từ tiêu đề báo giá. "
                    "Báo giá hợp lệ có giá cao hơn không bị loại. Harness sẽ gửi tờ trình sau khi báo cáo đúng dạng."
                ),
            }
        )
    else:
        return False
    return True


def choose_output_tools(run: RunState, turn: TurnState) -> bool:
    outputs = run.outputs
    task = run.task
    if (
        turn.build_now
        or turn.web_record_build_due
        or turn.planned_web_build
        or turn.reconciliation_repair
        or turn.stock_draft_due
    ) or turn.web_json_due:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
    elif turn.web_state_update and not run.web.state_update_requested and task.web_task.stock_count:
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "update_web_state"},
        }
    elif turn.service_report_due and task.web_task.enabled:
        turn.request_tools = [*turn.request_tools, output_writer_tool_for(outputs.expected_outputs)]
        turn.completion_options["tool_choice"] = "required"
    elif turn.web_state_update and not run.web.state_update_requested:
        turn.completion_options["tool_choice"] = {
            "type": "function",
            "function": {"name": "update_web_state"},
        }
    elif turn.write_due:
        if not task.workbook.reads and not task.document_task.enabled and not task.tree_workflow:
            turn.request_tools = [*turn.request_tools, output_writer_tool_for(outputs.expected_outputs)]
        writer = run.tree.plan_writer or "write_outputs"
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": writer}}
    elif turn.web_write_review:
        turn.completion_options["tool_choice"] = "required"
    elif turn.review_now and task.workbook.reads:
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
    elif turn.remaining == 0 and outputs.output_issues:
        output_tool = "build_json" if task.remote_json_workflow or task.x11_ui_report else "run_shell"
        turn.completion_options["tool_choice"] = {"type": "function", "function": {"name": output_tool}}
    else:
        return False
    return True
