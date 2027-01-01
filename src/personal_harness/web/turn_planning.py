"""Plan service writes and reconciliation from the observed task sources."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import (
    MAIL_PLAN_RESERVE_SECONDS,
    SERVICE_OUTPUT_RESERVE_SECONDS,
)

from .evidence.reconciliation import (
    bind_report_invoice_indexes,
    requires_reconciliation_report,
)
from .evidence.reconciliation_sources import ReconciliationSources, invoice_batch_paths

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState

MAX_STOCK_REPORT_ATTEMPTS = 2
MAIL_REPAIR_RESERVE_SECONDS = 90
RECORD_BUILD_RESERVE_SECONDS = 250
RECONCILIATION_REPAIR_STATUSES = {
    "invalid_entries",
    "invalid_lists",
    "unexpected_keys",
    "missing_keys",
    "invalid_ledger_references",
    "invalid_ledger_totals",
    "missing_observed_records",
}


def prepare_web_report_scope(run: RunState) -> None:
    if run.task.web_task.reconcile_xml:
        bind_report_invoice_indexes(run.outputs, invoice_batch_paths(run.web.record_batches))


def plan_stock_reporting(run: RunState, turn: TurnState) -> None:
    stock = run.stock
    writes_recorded = bool(
        run.task.web_task.stock_count_window and run.context.metadata.get("service_write_responses")
    )
    acknowledgements = stock.acknowledged_stock_adjustments
    turn.stock_adjustments_without_ack = (
        {sku: delta for sku, delta in stock.report_adjustments.items() if acknowledgements.get(sku) != delta}
        if acknowledgements
        else {}
    )
    turn.structured_stock_due = bool(
        stock.report_sources and not stock.basis_path and stock.report_attempts < MAX_STOCK_REPORT_ATTEMPTS
    )
    turn.batch_report_due = (
        run.history.batch_write_confirmed or writes_recorded
    ) and not run.history.batch_report_requested
    turn.stock_report_due = writes_recorded and turn.batch_report_due


def plan_web_output_review(run: RunState, turn: TurnState) -> None:
    task = run.task.web_task
    web = run.web
    turn.web_write_review = task.enabled and task.service_write and turn.review_now
    turn.app_state_pending = (
        task.enabled
        and task.service_write
        and turn.verified_outputs
        and (
            not run.context.metadata.get("service_write_responses")
            or task.reconcile_xml
            and not web.state_update_attempted
        )
    )
    turn.web_state_update = (
        turn.app_state_pending
        and run.outputs.has_single_json_report
        and web.helper
        and (not task.verify_plan or web.plan_path)
        and bool(web.record_batches or web.stock_forms_path)
    )


def plan_web_writes(run: RunState, turn: TurnState) -> None:
    _plan_service_reports(run, turn)
    _plan_mail_review(run, turn)
    web = run.web
    sources = ReconciliationSources.from_observations(web.reconciliation, web.record_batches)
    turn.reconciliation_repair = run.task.web_task.reconcile_xml and any(
        issue["status"] in RECONCILIATION_REPAIR_STATUSES for issue in run.outputs.output_issues
    )
    turn.reconciliation_rules_due = _reconciliation_rules_due(run, turn, sources)
    _plan_record_writes(run, turn, sources)


def _plan_service_reports(run: RunState, turn: TurnState) -> None:
    task, outputs, web = run.task.web_task, run.outputs, run.web
    if task.record_batch:
        report_reserve_turns = 6
    else:
        report_reserve_turns = 4 if task.enabled else 2
    turn.service_report_due = (
        task.service_write
        and bool(outputs.output_issues)
        and (
            turn.batch_report_due
            or turn.remaining <= report_reserve_turns
            or turn.planned_seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS
        )
    )
    turn.web_json_due = (
        turn.service_report_due
        and task.enabled
        and (turn.remaining <= 1 or turn.stock_report_due)
        and (not task.record_batch or run.context.metadata.get("service_write_responses"))
        and outputs.has_single_json_report
        and any(issue["path"] in outputs.json_outputs for issue in outputs.output_issues)
    )
    turn.stock_draft_due = bool(
        task.stock_count
        and web.recent_web_json
        and not turn.verified_outputs
        and outputs.has_single_json_report
    )


def _plan_mail_review(run: RunState, turn: TurnState) -> None:
    task = run.task.web_task
    web = run.web
    turn.mail_plan_due = (
        task.verify_plan
        and task.mail_plan_day
        and web.prefetched_inbox
        and not web.plan_path
        and not web.mail_plan_attempted
        and turn.remaining >= 4
        and turn.planned_seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
        and (web.write_blocked_by_plan or turn.planned_seconds_left <= MAIL_PLAN_RESERVE_SECONDS)
    )
    turn.repair_mail_plan = (
        web.mail_plan_needs_repair
        and not web.plan_path
        and turn.remaining >= 2
        and turn.planned_seconds_left > MAIL_REPAIR_RESERVE_SECONDS
    )


def _reconciliation_rules_due(run: RunState, turn: TurnState, sources: ReconciliationSources) -> bool:
    shape = run.outputs.single_json_shape if run.outputs.has_single_json_report else None
    return bool(
        requires_reconciliation_report(run)
        and not turn.verified_outputs
        and run.web.reconciliation.can_attempt_rules
        and shape is not None
        and {"invoice_indexes", "listing_scope"} <= shape.keys()
        and sources.invoice_batches
        and sources.order_index is not None
        and sources.stock_batches
        and sources.has_complete_stock_listing
        and len(shape.get("entry_integers", ())) == len(shape.get("root_lists", ())) == 1
        and turn.planned_seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
    )


def _plan_record_writes(run: RunState, turn: TurnState, sources: ReconciliationSources) -> None:
    task, web = run.task.web_task, run.web
    single_report = run.outputs.has_single_json_report
    turn.web_record_build_due = (
        task.enabled
        and task.service_write
        and not task.verify_plan
        and single_report
        and not turn.verified_outputs
        and not web.record_build_attempted
        and SERVICE_OUTPUT_RESERVE_SECONDS < turn.planned_seconds_left
        and (
            sources.can_build_report
            or turn.planned_seconds_left <= RECORD_BUILD_RESERVE_SECONDS
            and sum(bool(batch.get("fields")) for batch in web.record_batches.values()) >= 2
        )
    )
    turn.planned_web_build = (
        web.plan_path and single_report and not turn.verified_outputs and not web.planned_web_build_attempted
    )
