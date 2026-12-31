"""Record observed state changes and new source evidence from tools."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.approval_reports import (
    approval_checkpoint_report,
    approval_report_cleanup_script,
)
from personal_harness.tools.output.requirements import document_package_catalog
from personal_harness.web.evidence.mail import (
    inbox_day_rows,
    link_web_pdf_index,
    prefetch_inbox_day,
    web_pdf_batch,
)
from personal_harness.web.evidence.receipts import (
    remember_receipt_decisions,
    remember_saved_delivery_receipt,
    verified_receipt_confirmation,
)
from personal_harness.web.evidence.reconciliation import (
    json_stock_listing,
    pending_report_scope,
    remember_script_routes,
)
from personal_harness.web.evidence.sources import remember_web_batch, saved_web_sources
from personal_harness.web.evidence.stock import apply_saved_stock_count

from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from ..turns.history import JSON_WRITE_TARGET, SAVED_JSON_LINE, WEB_READ_TOOLS

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def observe_tool_result(run: RunState, tool: ToolState) -> None:
    delivery = run.delivery
    stock = run.stock
    web = run.web
    if basis_path := tool.result.get("stock_basis_path"):
        stock.basis_path = basis_path
        stock.write_scope = {**stock.write_scope, "basis_path": basis_path}
        stock.report_adjustments = tool.result.get("stock_adjustments", {})
        if (
            stock.batch_inputs
            and web.helper
            and not run.context.metadata.get("service_write_responses")
            and run.time.deadline - run.time.clock() > 80
        ):
            batch = await apply_saved_stock_count(
                run.environment,
                web.helper,
                stock.write_scope,
                {
                    **stock.batch_inputs,
                    "basis_path": basis_path,
                    "scope": stock.write_scope,
                },
            )
            stock.batch_inputs = None
            tool.result["stock_adjustment_batch"] = batch
            if writes := batch.get("http_write_responses"):
                tool.result["http_write_responses"] = writes
            if read_back := batch.get("read_back"):
                stock.acknowledged_stock_adjustments.update(read_back.get("saved", {}))
                if read_back.get("verified"):
                    run.context.metadata["stop_reason"] = "stock_count_verified"
                    run.outputs.output_check_current = False
                else:
                    run.gateway.pending_reminder = (
                        "Đọc phần đã lưu và phần còn thiếu trong stock_adjustment_batch. "
                        "Nếu có confirmation, đối chiếu từng dòng xem trước với bản tính "
                        "và xác nhận từ captured_page đang mở trước khi gửi phiếu khác. "
                        "Dùng chứng từ cùng số biên bản để đọc lại trước khi bổ sung."
                    )
    if tool.result.get("stock_saved_adjustments") and stock.write_scope:
        for warehouse, sku, delta, reference in tool.result["stock_saved_adjustments"]:
            if warehouse == stock.write_scope["warehouse"] and reference == stock.write_scope["reference"]:
                stock.acknowledged_stock_adjustments[sku] = int(delta)
    if tool.before_undo and tool.result.get("ok"):
        tool.result["form_readback"] = (
            "Đã dừng trước điểm bấm Hoàn tác. Kiểm tra trạng thái và mã lý do vừa nhập, "
            "rồi dùng click_control với nhãn Lưu trên ảnh mới để xác nhận."
        )
    if run.task.web_task.delivery_receipts:
        remember_receipt_decisions(tool.result, delivery.plans, delivery.rejections)
        if tool.call.function.name == "submit_web_form" and tool.result.get("ok"):
            confirmation = tool.result.get("confirmation")
            if confirmation and any(
                len(row) == 2 and row[0].casefold().startswith("số lượng nhập ")
                for table in confirmation["preview"]
                for row in table
            ):
                delivery.preview = confirmation
                planned = verified_receipt_confirmation(confirmation, tool.arguments, delivery.plans)
                if (
                    planned
                    and run.time.deadline - run.time.clock() > 40
                    and planned["captured_page"] not in delivery.automatic_receipt_confirmations
                ):
                    delivery.automatic_receipt_confirmations.add(planned["captured_page"])
                    confirm_call = SimpleNamespace(name="submit_web_form", arguments=json.dumps(planned))
                    _, confirmed = await run.run_tool(
                        run.environment, confirm_call, web_helper=web.helper, web_sources=web.sources
                    )
                    tool.result["receipt_confirmation_result"] = confirmed
                    if saved_writes := confirmed.get("http_write_responses"):
                        initial_writes = tool.result.get("http_write_responses", {})
                        tool.result["http_write_responses"] = {
                            "total": initial_writes.get("total", 0) + saved_writes["total"],
                            "sample": [*initial_writes.get("sample", ()), *saved_writes.get("sample", ())][
                                :6
                            ],
                        }
                    if confirmed.get("ok") and not confirmed.get("confirmation"):
                        delivery.preview = None
            elif (
                delivery.preview and tool.arguments.get("captured_page") == delivery.preview["captured_page"]
            ):
                delivery.preview = None
        if delivery.codes:
            remember_saved_delivery_receipt(
                tool.call.function.name, tool.result, delivery.plans, delivery.saved_delivery_receipts
            )
    if tool.result.get("error") == "web_plan_required":
        web.write_blocked_by_plan = True
    if tool.result.get("error") == "web_report_required":
        web.record_build_requested = False
    if tool.call.function.name == "apply_screen_decisions":
        run.desktop.x11_saved_decision |= any(
            item.get("after_row")
            and item["after_row"] != item.get("before_row")
            and not item.get("action_error")
            for item in tool.result.get("outcomes", ())
        )
    if (
        run.task.remote_desktop
        and tool.call.function.name == "view_image"
        and tool.result.get("ok")
        and tool.arguments.get("region")
        and (crop_path := tool.arguments.get("path"))
    ):
        run.desktop.crop_reads[crop_path] = run.desktop.crop_reads.get(crop_path, 0) + 1


async def observe_source_reads(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    outputs = run.outputs
    task = run.task
    timing = run.time
    web = run.web
    if tool.call.function.name == "run_shell":
        run.gateway.truncation_streak = (
            run.gateway.truncation_streak + 1 if tool.result.get("truncated") else 0
        )
        if task.web_task.enabled and tool.result.get("ok"):
            saved = SAVED_JSON_LINE.findall(tool.result.get("stdout", ""))
            if not saved:
                saved = JSON_WRITE_TARGET.findall(tool.arguments.get("command", ""))
            if saved:
                web.recent_web_json = saved[-1]
                tool.result["json_write_target"] = web.recent_web_json
    if tool.call.function.name in WEB_READ_TOOLS and tool.result.get("ok"):
        web.helper = tool.result["helper_dir"]
        cookie_file = tool.result.get("cookie_file", tool.arguments.get("cookie_file"))
        if (
            web.inbox_day
            and tool.call.function.name == "read_web"
            and (timing.deadline - timing.clock() >= 80)
            and (
                scoped_rows := inbox_day_rows(
                    tool.result["pages"], web.inbox_day, attachments=task.web_task.attachment_rows
                )
            )
        ):
            web.prefetched_inbox = await prefetch_inbox_day(
                run.environment,
                tool.result,
                scoped_rows,
                cookie_file,
                index_attachments=timing.deadline - timing.clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
            )
            web.inbox_day = None
        web.tables.update(page["url"] for page in tool.result["pages"] if page.get("tables"))
        web.sources.update(saved_web_sources(tool.result["pages"], cookie_file, web.sources))
        if task.web_task.reconcile_xml:
            remember_script_routes(web.reconciliation_routes, tool.result["pages"])
        if task.web_task.reconcile_xml and isinstance(turn.report_shape, dict):
            if "listing_scope" not in turn.report_shape and (
                scope := pending_report_scope(run.instruction, turn.report_shape, tool.result["pages"])
            ):
                turn.report_shape["listing_scope"] = scope
                outputs.output_check_current = False
                outputs.outputs_changed = True
            web.reconciliation_stock_listing = (
                json_stock_listing(tool.result["pages"]) or web.reconciliation_stock_listing
            )
        if task.web_task.enabled and task.web_task.service_write and not tool.result.get("reused_prefetch"):
            remember_web_batch(web.record_batches, tool.result)
        if (
            task.web_task.enabled
            and (not tool.result.get("reused_prefetch"))
            and ("inbox_batch" not in tool.result)
            and (batch_path := tool.result.get("batch_index", {}).get("path"))
        ):
            web.page_batches[batch_path] = {"arguments": tool.arguments, "result": tool.result}
        if batch := web_pdf_batch(tool.result):
            web.pdf_batches[batch["directory"]] = batch
    if tool.call.function.name == "index_pdfs" and web.pdf_batches:
        if tool.result.get("ok"):
            batch = web.pdf_batches.get(tool.result.get("path", tool.arguments.get("path")))
            if linked := await link_web_pdf_index(
                run.environment,
                batch,
                tool.result,
                recognize_images=timing.deadline - timing.clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 30,
            ):
                tool.result["attachment_index"] = linked
                tool.result["duration_ms"] = round((timing.clock() - turn.started) * 1000)
        elif tool.result.get("error") in {"invalid_arguments", "not_found"}:
            tool.result["downloaded_pdf_batches"] = [
                {"directory": directory, "count": batch["count"]}
                for directory, batch in list(web.pdf_batches.items())[-6:]
            ]
    if tool.call.function.name == "record_web_plan" and tool.result.get("ok"):
        web.plan_path = tool.result["path"]
        run.context.metadata["web_plan_recorded"] = True
    elif (
        task.web_task.mail_plan_day
        and tool.call.function.name == "record_web_plan"
        and not run.context.metadata.get("mail_plan_repair_requested")
        and tool.result.get("error")
        in {"invalid_mail_fields", "mail_scope_incomplete", "outdated_mail_reply"}
    ):
        web.mail_plan_needs_repair = True
    if (
        task.web_task.package_path
        and tool.call.function.name == "read_document"
        and tool.result.get("ok")
        and (catalog := document_package_catalog(tool.result))
    ):
        outputs.package_names.update(catalog.items())
        outputs.output_check_current = False
        outputs.outputs_changed = True
        tool.result["package_catalog"] = catalog
    if tool.call.function.name in {"build_json", "build_reconciliation_report"}:
        if tool.call.function.name == "build_reconciliation_report":
            web.reconciliation_rules_attempts += 1
        run.context.metadata["json_builder_used"] = True
        if task.web_task.reconcile_xml and tool.result.get("ok"):
            web.state_update_requested = False
        outputs.json_builder_succeeded |= tool.result.get("ok", False)
    if (
        task.approval_department
        and tool.call.function.name == "build_json"
        and tool.result.get("ok")
        and desktop.approval_readbacks
        and desktop.approval_attempted == desktop.approval_readbacks.keys()
        and timing.deadline - timing.clock() > 8
    ):
        tool.report = approval_checkpoint_report(desktop.approval_readbacks)
        writer = SimpleNamespace(
            name="build_json",
            arguments=json.dumps(
                {
                    "script": approval_report_cleanup_script(outputs.json_outputs[0], tool.report),
                    "timeout_sec": 5,
                }
            ),
        )
        _, checked = await run.run_tool(
            run.environment,
            writer,
            json_outputs=outputs.json_outputs,
            json_requirements=outputs.output_requirements,
        )
        if checked.get("ok") and "HARNESS_APPROVAL_SCOPE_RESTORED" in checked.get("stdout", ""):
            desktop.saved_approval_report = tool.report
            tool.result["approval_report_readback"] = tool.report
            tool.result["approval_report_notice"] = (
                "Đã ghi lại báo cáo theo các phiếu được xử lý trong phiên này."
            )
    if (
        tool.call.function.name in {"build_json", "update_web_state"}
        and (not tool.result.get("ok"))
        and (script_path := tool.result.get("script_path"))
    ):
        run.gateway.pending_reminder = (
            f"Script vừa chạy được lưu ở {script_path}. Dùng traceback sửa đúng dòng lỗi. "
            "Nếu đã có phản hồi ghi, GET kiểm trạng thái trước khi chạy phần còn thiếu. "
            "Có thể dùng lại Python đã sửa trong cùng công cụ bằng "
            f"exec(compile(open({script_path!r}, encoding='utf-8').read(), {script_path!r}, 'exec'))."
        )
    if tool.call.function.name == "record_rules" and tool.result.get("ok"):
        outputs.rules_recorded = True
        run.context.metadata["rules_recorded"] = True
        desktop.recorded_desktop_documents.update(desktop.observed_desktop_documents)
        desktop.observed_desktop_documents.clear()
