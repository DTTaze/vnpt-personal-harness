"""Build the capabilities and evidence available to one dispatched tool."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from personal_harness.tools.context import (
    OutputToolContext,
    ToolContext,
    VisualToolContext,
    WebToolContext,
    WebWriteContext,
    WebWriteGate,
)
from personal_harness.web.evidence.reconciliation import package_json_requirements

if TYPE_CHECKING:
    from ..run_state import RunState, ToolState, TurnState


def context_for_tool(run: RunState, turn: TurnState, tool: ToolState) -> ToolContext:
    outputs = run.outputs
    web_task = run.task.web_task
    output_context = OutputToolContext(
        expected_paths=outputs.expected_outputs,
        json_paths=outputs.json_outputs,
        requirements=package_json_requirements(outputs.output_requirements, outputs.package_output),
    )
    visual_context = VisualToolContext(
        desktop=tool.screen_connection,
        observed_images=_transcription_sources(run, turn),
    )
    write_context = WebWriteContext(
        gate=WebWriteGate.from_requirements(
            report_required=tool.web_report_required,
            plan_required=turn.web_plan_required,
        ),
        plan_path=run.web.plan_path,
        mail_labels=web_task.mail_labels,
        mail_day=web_task.mail_plan_day,
        reconciliation_sources=turn.reconciliation_sources,
        stock_scope=run.stock.write_scope,
        stock_report_sources=run.stock.report_sources,
        receipt_rejections=_observed_receipt_rejections(run),
    )
    service_has_writes = run.context.metadata.get("service_write_responses")
    receipt_transcriptions = (
        run.documents.image_text_paths[-8:] if web_task.delivery_receipts and not service_has_writes else ()
    )
    web_context = WebToolContext(
        helper=run.web.helper,
        sources=run.web.sources,
        prefetched_batch=run.web.prefetched_inbox,
        observed_batches=run.web.page_batches,
        inherit_listing_fields=web_task.reconcile_xml,
        receipt_transcriptions=receipt_transcriptions,
        writes=write_context,
    )
    return ToolContext(outputs=output_context, visual=visual_context, web=web_context)


def _transcription_sources(run: RunState, turn: TurnState) -> Collection[str] | None:
    if turn.review_image_paths:
        return turn.review_image_paths
    document_task = run.task.document_task
    if document_task.handwritten:
        return run.documents.opened_handwritten_images
    if document_task.retail_receipts:
        return run.documents.read_retail_images
    if run.tree.uses_visual_sources:
        return run.tree.observed_tree_sources
    return None


def _observed_receipt_rejections(run: RunState) -> dict:
    return {
        entry["delivery"]: code
        for entry in run.delivery.rejections.values()
        if (code := run.delivery.refusal_codes.get(entry.get("reason", "invalid_order")))
    }
