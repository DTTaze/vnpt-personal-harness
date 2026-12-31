"""Decide what work fits in the remaining model turns and wall time."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction

from ..deadline import align_wall_deadline
from ..output_review import inspect_outputs
from ..settings import MAIL_PLAN_RESERVE_SECONDS, SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import write_trajectory

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


async def plan_turn(run: RunState, turn: TurnState) -> LoopAction | None:
    history = run.history
    outputs = run.outputs
    stock = run.stock
    task = run.task
    timing = run.time
    tree = run.tree
    web = run.web
    timing.deadline = align_wall_deadline(timing.timeout, timing.wall_deadline)
    turn.remaining = run.agent.max_turns - turn.index
    turn.reviewing_expansion = outputs.expansion_review is not None
    turn.invoice_batches = tuple(path for path, batch in web.record_batches.items() if batch.get("invoices"))
    turn.report_shape = (
        outputs.json_requirements.get(outputs.json_outputs[0])
        if len(outputs.expected_outputs) == len(outputs.json_outputs) == 1
        else None
    )
    if (
        task.web_task.reconcile_xml
        and turn.invoice_batches
        and isinstance(turn.report_shape, dict)
        and {"listing_scope", "dated_references"} <= turn.report_shape.keys()
        and turn.report_shape.get("invoice_indexes") != turn.invoice_batches
    ):
        turn.report_shape["invoice_indexes"] = turn.invoice_batches
        outputs.output_check_current = False
        outputs.outputs_changed = True
    write_reserve_started = (
        task.web_task.service_write or task.document_task.enabled or task.tree_workflow
    ) and (timing.deadline - timing.clock() <= SERVICE_OUTPUT_RESERVE_SECONDS)
    turn.config_written = tree.config_note and outputs.outputs_changed
    stock_write_recorded = bool(
        task.web_task.stock_count_window and run.context.metadata.get("service_write_responses")
    )
    turn.stock_adjustments_without_ack = (
        {
            sku: delta
            for sku, delta in stock.report_adjustments.items()
            if stock.acknowledged_stock_adjustments.get(sku) != delta
        }
        if stock.acknowledged_stock_adjustments
        else {}
    )
    turn.structured_stock_due = bool(
        stock.report_sources and not stock.basis_path and stock.report_attempts < 2
    )
    turn.batch_report_due = (
        history.batch_write_confirmed or stock_write_recorded
    ) and not history.batch_report_requested
    turn.stock_report_due = stock_write_recorded and turn.batch_report_due
    if (
        turn.remaining <= 4
        or outputs.outputs_changed
        or turn.index == 10
        or write_reserve_started
        or turn.stock_report_due
    ) and (outputs.expected_outputs and not outputs.output_check_current):
        outputs.output_issues = await inspect_outputs(
            run.environment,
            outputs.expected_outputs,
            outputs.output_requirements,
            run.context,
            history.trajectory,
            package=outputs.package_output,
        )
        outputs.output_check_current = True
        outputs.outputs_changed = False
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
    turn.verified_outputs = outputs.output_check_current and all(
        entry["status"] == "ok" for entry in run.context.metadata["output_checks"]
    )
    if run.quotations.reply_verified and turn.verified_outputs:
        run.context.metadata["stop_reason"] = "quotation_reply_verified"
        return LoopAction.BREAK
    turn.verify_web_report = (
        task.web_task.reconcile_xml
        and task.web_task.service_write
        and isinstance(turn.report_shape, dict)
        and bool(turn.report_shape.keys() & {"dated_references", "listing_scope"})
    )
    turn.review_now = turn.verified_outputs and not outputs.output_review_used
    turn.web_write_review = task.web_task.enabled and task.web_task.service_write and turn.review_now
    turn.app_state_pending = (
        task.web_task.enabled
        and task.web_task.service_write
        and turn.verified_outputs
        and (
            not run.context.metadata.get("service_write_responses")
            or task.web_task.reconcile_xml
            and not web.state_update_requested
        )
    )
    turn.web_state_update = (
        turn.app_state_pending
        and len(outputs.expected_outputs) == len(outputs.json_outputs) == 1
        and web.helper
        and (not task.web_task.verify_plan or web.plan_path)
        and bool(web.record_batches or web.stock_forms_path)
    )
    turn.repeated_root = any(
        item["status"] == "possible_repeated_directory" for item in outputs.output_issues
    )
    restore_due = turn.review_now and tree.plan_writer == "restore_layers" and not tree.plan_saved
    turn.seconds_left = max(0, int(timing.deadline - timing.clock()))
    if turn.seconds_left <= 15 and turn.verified_outputs:
        run.context.metadata["stop_reason"] = "time_budget"
        return LoopAction.BREAK
    turn.reminders = []
    ready_to_build = (
        len(outputs.expected_outputs) == len(outputs.json_outputs) == 1
        and len(web.tables) >= 2
        and turn.index >= min(5, max(2, run.agent.max_turns - 2))
        and not outputs.json_builder_succeeded
        and not turn.verified_outputs
        and not task.web_task.service_write
    )
    turn.plan_now = (
        ready_to_build and bool(task.planned_keys) and not outputs.rules_recorded and turn.remaining >= 3
    )
    turn.build_now = ready_to_build and not turn.plan_now
    turn.local_build = (
        bool(outputs.expected_outputs)
        and not turn.verified_outputs
        and not web.sources
        and not run.documents.image_observed
        and not task.web_task.service_write
        and not task.desktop
    )
    report_reserve_turns = 4 if task.web_task.enabled else 2
    if task.web_task.record_batch:
        report_reserve_turns = 6
    turn.service_report_due = (
        task.web_task.service_write
        and bool(outputs.output_issues)
        and (
            turn.batch_report_due
            or turn.remaining <= report_reserve_turns
            or turn.seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS
        )
    )
    turn.web_json_due = (
        turn.service_report_due
        and task.web_task.enabled
        and (turn.remaining <= 1 or turn.stock_report_due)
        and (not task.web_task.record_batch or run.context.metadata.get("service_write_responses"))
        and len(outputs.json_outputs) == len(outputs.expected_outputs) == 1
        and any(issue["path"] in outputs.json_outputs for issue in outputs.output_issues)
    )
    turn.stock_draft_due = bool(
        task.web_task.stock_count
        and web.recent_web_json
        and not turn.verified_outputs
        and len(outputs.json_outputs) == len(outputs.expected_outputs) == 1
    )
    turn.mail_plan_due = (
        task.web_task.verify_plan
        and task.web_task.mail_plan_day
        and web.prefetched_inbox
        and not web.plan_path
        and not web.mail_plan_requested
        and turn.remaining >= 4
        and turn.seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
        and (web.write_blocked_by_plan or turn.seconds_left <= MAIL_PLAN_RESERVE_SECONDS)
    )
    turn.repair_mail_plan = (
        web.mail_plan_needs_repair and not web.plan_path and turn.remaining >= 2 and turn.seconds_left > 90
    )
    turn.reconciliation_sources = {}
    if task.web_task.reconcile_xml:
        if turn.invoice_batches:
            turn.reconciliation_sources["invoice_batches"] = turn.invoice_batches
        if web.reconciliation_pdf_index:
            turn.reconciliation_sources["pdf_index"] = web.reconciliation_pdf_index
            turn.reconciliation_sources["indexed_order_files"] = web.reconciliation_indexed_orders
            if web.reconciliation_visual_orders:
                turn.reconciliation_sources["visual_order_files"] = web.reconciliation_visual_orders
        stock_batches = [
            path
            for path, batch in web.record_batches.items()
            if batch.get("json_stock")
            or any({"Mã hàng", "Số lượng"} <= set(headers) for headers in batch["table_headers"])
        ]
        if stock_batches:
            turn.reconciliation_sources["stock_batches"] = stock_batches
        if web.reconciliation_stock_listing:
            turn.reconciliation_sources["stock_listing"] = web.reconciliation_stock_listing
    turn.reconciliation_ready = (
        web.reconciliation_pdf_index
        and any(batch.get("xml_attachments") for batch in web.record_batches.values())
        and any(
            batch["fields"] and batch["table_headers"] or batch.get("json_records")
            for batch in web.record_batches.values()
        )
    )
    turn.reconciliation_repair = task.web_task.reconcile_xml and any(
        issue["status"]
        in {
            "invalid_entries",
            "invalid_lists",
            "unexpected_keys",
            "missing_keys",
            "invalid_ledger_references",
            "invalid_ledger_totals",
            "missing_observed_records",
        }
        for issue in outputs.output_issues
    )
    turn.reconciliation_rules_due = (
        turn.verify_web_report
        and not turn.verified_outputs
        and web.reconciliation_rules_attempts < 2
        and isinstance(turn.report_shape, dict)
        and {"invoice_indexes", "listing_scope"} <= turn.report_shape.keys()
        and {"invoice_batches", "pdf_index", "stock_batches"} <= turn.reconciliation_sources.keys()
        and (
            web.reconciliation_stock_listing
            or any(
                web.record_batches[path].get("full_listing") and web.record_batches[path]["complete"]
                for path in turn.reconciliation_sources["stock_batches"]
            )
        )
        and len(turn.report_shape.get("entry_integers", ()))
        == len(turn.report_shape.get("root_lists", ()))
        == 1
        and turn.seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
    )
    turn.web_record_build_due = (
        task.web_task.enabled
        and task.web_task.service_write
        and not task.web_task.verify_plan
        and len(outputs.expected_outputs) == len(outputs.json_outputs) == 1
        and not turn.verified_outputs
        and not web.record_build_requested
        and SERVICE_OUTPUT_RESERVE_SECONDS < turn.seconds_left
        and (
            turn.reconciliation_ready
            or turn.seconds_left <= 250
            and sum(bool(batch["fields"]) for batch in web.record_batches.values()) >= 2
        )
    )
    turn.planned_web_build = (
        web.plan_path
        and len(outputs.expected_outputs) == len(outputs.json_outputs) == 1
        and not turn.verified_outputs
        and not web.planned_web_build_requested
    )
    turn.write_due = (
        turn.service_report_due
        or restore_due
        or (
            (tree.archive_manifest is not None or tree.version_groups)
            and not tree.plan_saved
            and turn.index in (3, 5)
        )
        or (tree.plan_writer == "summarize_logs" and not tree.plan_saved and turn.index in (2, 4))
        or (
            tree.plan_writer == "classify_tree"
            and (turn.index == 1 or run.gateway.recovering_length and turn.index <= 3)
            and bool(tree.contact_sheets)
        )
        or (
            task.tree_workflow
            and bool(outputs.output_issues)
            and not turn.repeated_root
            and (
                turn.index == 10
                or (tree.plan_writer in ("select_versions", "classify_tree") and turn.index == 5)
                or (tree.copy_index and turn.index in (14, 18))
                or turn.remaining <= 2
                or write_reserve_started
            )
        )
        or (
            turn.local_build
            and not task.tree_workflow
            and bool(outputs.output_issues)
            and (history.repeat_blocked or turn.index >= 10)
        )
        or (
            task.document_task.enabled
            and bool(outputs.output_issues)
            and (turn.remaining <= 2 or turn.seconds_left <= 90)
        )
    )


def plan_visual_review(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    task = run.task
    turn.document_visual_review = (
        turn.verified_outputs
        and bool(documents.document_review_frames)
        and not documents.document_review_used
        and turn.remaining >= 1
        and turn.seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
    )
    turn.pending_payers = tuple(
        source for source in documents.disputed_payers if source not in documents.receipt_review_attempted
    )[:2]
    can_review_payers = (
        task.document_task.review_receipt_names
        and not turn.document_visual_review
        and turn.remaining >= 1
        and turn.seconds_left > 45
    )
    turn.refine_payers = (
        tuple(
            source for source in turn.pending_payers if source not in documents.receipt_refinement_attempted
        )
        if can_review_payers and turn.remaining >= 2 and turn.seconds_left > 80
        else ()
    )
    turn.resolve_payers = bool(can_review_payers and turn.pending_payers and not turn.refine_payers)
    turn.pending_reasons = tuple(
        source
        for source in documents.receipt_source_numbers
        if source not in documents.receipt_reason_attempted
    )[:4]
    can_review_reasons = (
        task.document_task.review_receipt_reasons
        and turn.verified_outputs
        and documents.document_review_used
        and not (turn.document_visual_review or turn.refine_payers or turn.resolve_payers)
        and turn.remaining >= 1
        and turn.seconds_left > 45
    )
    turn.refine_reasons = (
        tuple(
            source for source in turn.pending_reasons if source not in documents.receipt_reason_crop_attempted
        )
        if can_review_reasons and turn.remaining >= 2 and turn.seconds_left > 80
        else ()
    )
    turn.read_reasons = bool(can_review_reasons and turn.pending_reasons and not turn.refine_reasons)
    turn.pages_with_crops = (
        {key[:2] for key in documents.document_review_frames if key[2]}
        if turn.document_visual_review
        else set()
    )
    turn.crop_candidates = []
    if (
        turn.document_visual_review
        and task.document_task.handwritten
        and turn.remaining >= 3
        and turn.seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS + 30
    ):
        if task.document_task.handwritten_names:
            if (
                documents.document_crop_rounds == 0
                or documents.document_crop_rounds < 4
                and len(documents.document_name_crops) > documents.document_name_crops_before_request
            ):
                turn.crop_candidates = [
                    key
                    for key in documents.document_review_frames
                    if not key[2] and key[:2] not in documents.document_name_crops
                ][-4:]
        elif documents.document_crop_rounds == 0:
            turn.crop_candidates = [
                key for key in documents.document_review_frames if key[:2] not in turn.pages_with_crops
            ][-4:]
    turn.transcribe_now = (
        task.image_transcription
        and not run.sources.single_pdf
        and documents.image_observed
        and not documents.transcription_requested
        and not turn.write_due
        and not turn.document_visual_review
        and (not turn.verified_outputs or task.document_task.handwritten)
        and turn.remaining >= 3
        and turn.seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
        and run.gateway.consecutive_gateway_errors < 2
    )
    turn.unread_handwritten = sorted(
        documents.listed_handwritten_images - documents.opened_handwritten_images
    )
    turn.phase = "work"
    turn.review_image_paths = ()
    if (
        turn.document_visual_review
        or turn.refine_payers
        or turn.resolve_payers
        or turn.refine_reasons
        or turn.read_reasons
    ):
        turn.phase = "review"
    elif turn.transcribe_now:
        turn.phase = "transcribe"
    elif turn.plan_now:
        turn.phase = "plan"
    elif turn.build_now:
        turn.phase = "build"
    elif turn.write_due:
        turn.phase = "write"
    elif turn.review_now:
        turn.phase = "review"
