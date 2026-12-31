"""Execute a validated tool request in the Harbor environment."""

import json
from types import SimpleNamespace

from ...desktop.workflows.correspondence import correspondence_report
from ...desktop.workflows.credit_ledger import (
    apply_observed_limit,
    check_credit_ledger,
    credit_ledger_inputs,
    matches_observed_order,
    observed_credit_order,
)
from ...desktop.workflows.progress import (
    invalid_decision_control,
    update_desktop_progress,
)
from ...operations.log_events import (
    apply_maintenance,
    apply_transcribed_aliases,
    log_command,
)
from ...operations.skills import VerifiedPlan, complete_plan
from ...operations.tree.classification import (
    incomplete_labels,
    supplement_labels,
    validate_direct_labels,
)
from ...operations.tree.index import copy_command
from ...web.evidence.reconciliation import package_json_requirements
from ..run_state import RunState, ToolState, TurnState
from ..settings import REMOTE_NO_CHANGE


async def execute_tool(run: RunState, turn: TurnState, tool: ToolState) -> None:
    credit = run.credit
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
        tool.arguments = {}
        try:
            tool.proposed = json.loads(tool.call.function.arguments)
            if isinstance(tool.proposed, dict):
                tool.arguments = tool.proposed
            if run.correspondence.send_attempts:
                raise ValueError("Báo cáo đã dùng để gửi thư. Đọc lại thư đã gửi theo mã gốc.")
            tool.report, tool.verified_correspondence_plan = correspondence_report(
                tool.arguments,
                run.instruction,
                run.correspondence.tickets,
                run.correspondence.inbox,
                run.correspondence.frames,
            )
        except (ValueError, TypeError) as error:
            tool.result = {"ok": False, "error": "invalid_correspondence_report", "message": str(error)}
        else:
            writer = SimpleNamespace(
                name="build_json",
                arguments=json.dumps(
                    {
                        "script": f"result = {tool.report!r}",
                    },
                    ensure_ascii=False,
                ),
            )
            _, tool.result = await run.run_tool(
                run.environment,
                writer,
                json_outputs=outputs.json_outputs,
                json_requirements=outputs.json_requirements,
            )
    elif tool.credit_check:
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
    elif task.credit_review and tool.call.function.name == "check_credit_ledger":
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (TypeError, ValueError):
            tool.arguments = {}
        if isinstance(tool.arguments, dict) and isinstance(customer := tool.arguments.get("customer"), str):
            tool.arguments = credit_ledger_inputs(tool.arguments, credit.source_rows.get(customer, {}))
            policy = (entry["text"] for parts in desktop.policy_text.values() for entry in parts)
            tool.arguments, limit_error = apply_observed_limit(
                tool.arguments, credit.profile_limits.get(customer), policy
            )
            tool.result = limit_error or check_credit_ledger(tool.arguments)
        else:
            tool.result = check_credit_ledger(tool.arguments)
        if tool.result.get("ok"):
            related_ids = {
                item["id"]
                for item in credit.pending_orders.values()
                if item.get("customer") == tool.result["customer"]
            }
            submitted_ids = {item["id"] for item in tool.arguments["orders"]}
            if not related_ids <= submitted_ids:
                tool.result = {
                    "ok": False,
                    "missing_orders": sorted(related_ids - submitted_ids),
                    "message": "Tính cùng các đơn đang chờ ban đầu của khách theo giờ đặt.",
                }
        if tool.result.get("ok"):
            for order in tool.arguments["orders"]:
                if (observed := credit.pending_orders.get(order["id"])) and not matches_observed_order(
                    order,
                    observed,
                    tool.result["customer"],
                ):
                    tool.result = {
                        "ok": False,
                        "observed_order": observed,
                        "message": "Số liệu đơn khác ảnh hàng đợi. Đối chiếu rồi gọi tính lại.",
                    }
                    break
        if tool.result.get("ok"):
            credit.calculated_orders.update((order["id"], order) for order in tool.result["orders"])
            credit.input_repairs.discard(tool.result["customer"])
            if current_order := observed_credit_order(
                desktop.remote_view,
                tool.result["customer"],
                observed_orders=credit.pending_orders,
            ):
                tool.result["current_order"] = current_order
                tool.result["next_step"] = "Áp kết quả cho đơn đang mở, lưu và đọc lại trạng thái của đơn."
            elif task.remote_desktop.get("start_url"):
                tool.result["next_step"] = "Dùng return_to_start rồi mở đơn chưa xử lý từ hàng đợi."
            summary = {key: tool.result[key] for key in ("balance", "limit", "overdue_invoice_ids", "orders")}
            update_desktop_progress(
                desktop.progress,
                {
                    "items": [
                        {
                            "item": f"Đối chiếu công nợ {tool.result['customer']}",
                            "observed": json.dumps(summary, ensure_ascii=False)[:880],
                            "to_do": "Áp quy chế cho các kết quả tính, lưu từng đơn trong phạm vi, kiểm lại và cập nhật JSON.",
                        }
                    ]
                },
            )
        elif turn.credit_request_for and turn.credit_request_for not in credit.input_repairs:
            credit.input_repairs.add(turn.credit_request_for)
            credit.calculation_for = turn.credit_request_for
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
        if tree.writer_choices:
            tree.plan_writer = tool.call.function.name
            run.context.metadata["operation_skill"] = tree.plan_writer
        alias_corrections = {}
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
            if not isinstance(tool.arguments, dict):
                raise ValueError("Invalid plan")
            if tree.plan_writer == "select_versions" and tree.banned:
                phrases = tool.arguments.setdefault("exclude_phrases", [])
                if not isinstance(phrases, list):
                    raise ValueError("Expected a list of exclusions")
                phrases.extend(s for s in tree.banned if s not in phrases)
            if tree.version_groups:
                tool.arguments["duplicates_key"] = tree.version_groups
                tool.report = tool.arguments.get("report")
                if not isinstance(tool.report, dict) or any(
                    not isinstance(tool.report.get(k), list)
                    for k in task.planned_keys
                    if k != tree.version_groups
                ):
                    raise ValueError("Expected a JSON object")
            if tree.plan_writer == "summarize_logs":
                if tree.log_level:
                    tool.arguments["levels"] = [tree.log_level]
                apply_maintenance(tool.arguments, tree.maintenance)
                alias_corrections = apply_transcribed_aliases(tool.arguments, tree.tree_transcriptions)
                command = log_command(
                    tree.copy_index, outputs.json_outputs[0], tool.arguments, task.planned_keys
                )
            else:
                if tree.partial_labels:
                    tool.arguments = supplement_labels(tree.partial_labels, tool.arguments)
                if tree.direct_labels:
                    validate_direct_labels(tool.arguments)
                command = copy_command(
                    tree.copy_index,
                    run.sources.directories[0],
                    outputs.json_outputs[0],
                    tool.arguments,
                    task.planned_keys,
                    operation=tree.plan_writer,
                    manifest=tree.archive_manifest,
                    protected=bool(tree.protected_plan),
                    required_denials=tree.restore_denials,
                )
        except (ValueError, TypeError):
            tool.arguments = {}
            tool.result = {"ok": False, "error": "invalid_copy_plan"}
            if tree.direct_labels:
                tool.result["message"] = (
                    "Chưa ghi. Dùng classify_tree với root, selected_key, excluded_key, "
                    "path_key, labels_key, lookup nếu có bảng tra và visual_labels "
                    "ánh xạ từng tệp còn lại tới danh sách nhãn hoặc []. Bỏ script."
                )
            if tree.version_groups:
                tool.result["message"] = (
                    f"report phải là đối tượng theo mẫu {dict.fromkeys(task.planned_keys, [])}. "
                    f"Đặt duplicates_key={tree.version_groups}. Ghi đường dẫn thật vào danh sách nếu có."
                )
        else:
            writer_call = SimpleNamespace(name="write_outputs", arguments=json.dumps({"command": command}))
            _, tool.result = await run.run_tool(
                run.environment,
                writer_call,
                expected_outputs=outputs.expected_outputs,
                json_requirements=outputs.json_requirements,
            )
            if alias_corrections:
                tool.result["approved_log_aliases"] = alias_corrections
            tree.plan_saved = bool(tree.protected_plan) or tool.result.get("ok", False)
            if tree.plan_saved:
                tree.writer_choices.clear()
            if complete_plan(tree.plan_writer, tree.inventory, tool.result):
                tree.partial_labels = None
                saved = {k: v for k, v in tool.arguments.items() if k != "revision_evidence"}
                tree.protected_plan = VerifiedPlan(tree.plan_writer, saved)
                tool.result["verified_plan"] = tree.plan_writer
            elif tree.plan_writer == "classify_tree" and tool.result.get("ok"):
                missing = incomplete_labels(tool.result)
                tree.partial_labels = tool.arguments if tree.direct_labels and missing else None
                run.gateway.pending_reminder = (
                    "Chưa xác nhận đủ tệp. Kiểm tra unclassified, unmatched_visual_files "
                    "và phần chỉ mục còn thiếu. Phân biệt tệp chưa xét với tệp loại có chủ ý."
                    + (" Còn thiếu: " + ", ".join(missing) if missing else "")
                )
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
