"""Record ticket and mail evidence after a tool call."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ...frames import desktop_viewport_connection
from ...interaction.actions import remote_action_list
from .evidence import (
    correspondence_list,
    observed_correspondence_visits,
    observed_inbox_rows,
    observed_support_rows,
    support_row_saved,
    support_status_codes,
    support_ticket_closed,
    visible_sent_replies,
)
from .reports import case_reply_plan

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

    from ...runtime_state import CorrespondenceEvidence

FORM_EDIT_ACTIONS = frozenset({"fill", "fill_label", "type", "choose_option"})


async def observe_correspondence(run: RunState, tool: ToolState) -> None:
    correspondence = run.correspondence
    _record_manual_send_attempt(correspondence, tool)
    if not run.task.customer_correspondence:
        return

    if tool.remote_call and tool.result.get("frame_sha256"):
        _record_draft(correspondence, tool)
        unread, superseded = _remember_visible_references(correspondence, tool.result)
        if superseded:
            run.outputs.invalidate_output_check()
        result = await _visit_visible_references(run, tool, unread)
        if superseded:
            result["correspondence_superseded_replies"] = superseded
        _record_sent_replies(correspondence, result)
        _record_closed_tickets(correspondence, result, tool.planned_ticket_row_save)
    _record_reply_plan(run, tool)


def _record_manual_send_attempt(correspondence: CorrespondenceEvidence, tool: ToolState) -> None:
    record = tool.manual_reply_submit
    if record and tool.result.get("actions_applied", 0) > 0:
        correspondence.send_attempts.add(record)
        correspondence.draft = None
        tool.result["correspondence_send_attempted"] = record


def _record_draft(correspondence: CorrespondenceEvidence, tool: ToolState) -> None:
    result = tool.result
    record = tool.planned_reply
    if record and result.get("ok"):
        if record in correspondence.send_attempts:
            correspondence.draft = None
        elif result.get("actions_applied", 0) > 0:
            correspondence.draft = record
    if tool.draft_pending:
        result["correspondence_draft_preview"] = (
            "Mới nhập bản nháp. Đọc lại người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung rồi mới gửi."
        )


def _remember_visible_references(correspondence: CorrespondenceEvidence, result: dict) -> tuple[list[str], list[str]]:
    tickets = _remember_support_rows(correspondence, result)
    customers = {item["customer"] for item in correspondence.tickets.values()}
    inbox = observed_inbox_rows(result, customers)
    if tickets and not correspondence.inbox and correspondence.initial_inbox:
        correspondence.inbox.update(observed_inbox_rows(correspondence.initial_inbox, customers))
    superseded = []
    for customer, entry in inbox.items():
        if old_record := correspondence.remember_inbox_entry(customer, entry):
            superseded.append(old_record)

    source_ids = [record for record, entry in tickets.items() if entry["registration"] is None]
    source_ids.extend(
        item["record"]
        for customer, item in inbox.items()
        if item["record"] == correspondence.inbox[customer]["record"]
    )
    unread = [
        record
        for record in source_ids
        if record not in correspondence.reference_visit_attempts and record not in correspondence.frames
    ]
    return unread, superseded


def _remember_support_rows(correspondence: CorrespondenceEvidence, result: dict) -> dict:
    tickets = observed_support_rows(result)
    if tickets:
        correspondence.status_codes.update(support_status_codes(result))
        heading = correspondence_list(result)
        correspondence.support_label = heading["text"].strip("'’‘ .")
        known_customers = {item["customer"] for item in correspondence.tickets.values()}
        for record, entry in tickets.items():
            if record in correspondence.tickets or entry["customer"] not in known_customers:
                correspondence.tickets[record] = entry
    return tickets


async def _visit_visible_references(run: RunState, tool: ToolState, unread: list[str]) -> dict:
    result = tool.result
    actions = remote_action_list(tool.arguments.get("actions")) or ()
    if any(action["type"] in FORM_EDIT_ACTIONS for action in actions):
        return result
    if not (related := observed_correspondence_visits(result, unread)):
        return result

    run.correspondence.reference_visit_attempts.update(related["actions"][0]["values"])
    call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(related, ensure_ascii=False))
    connection = desktop_viewport_connection(run.task.remote_desktop, result)
    tool.requested, readback = await run.run_tool(run.environment, call, remote_desktop=connection)
    if not readback.get("frame_sha256"):
        return result
    readback["correspondence_reference_read"] = {"arguments": tool.requested, "source": result.get("path")}
    tool.result = readback
    return readback


def _record_sent_replies(correspondence: CorrespondenceEvidence, result: dict) -> None:
    if sent := visible_sent_replies(result, correspondence.sent_readback_sources()):
        correspondence.sent.update(sent)
        result["correspondence_sent_readback"] = sent
        if correspondence.draft in sent:
            correspondence.draft = None


def _record_closed_tickets(
    correspondence: CorrespondenceEvidence, result: dict, planned_record: str | None
) -> None:
    codes = correspondence.status_codes
    if result.get("ok") and (
        closed := support_ticket_closed(result, correspondence.accepted, codes.get("closed"))
    ):
        correspondence.closed.update(closed)
        result["correspondence_closed_readback"] = sorted(closed)
    elif planned_record and support_row_saved(result, planned_record, codes):
        correspondence.closed.add(planned_record)
        result["correspondence_closed_readback"] = [planned_record]


def _record_reply_plan(run: RunState, tool: ToolState) -> None:
    correspondence = run.correspondence
    if tool.call.function.name != "build_json" or tool.result.get("ok") is not True or correspondence.send_attempts:
        return
    output_paths = run.outputs.json_outputs
    if len(output_paths) != 1:
        return

    plan = tool.published_correspondence_plan or case_reply_plan(
        run.instruction,
        output_paths[0],
        tool.result.get("stdout", ""),
        correspondence,
    )
    if plan and correspondence.remember_published_plan(plan):
        tool.result["correspondence_planned_replies"] = sorted(correspondence.plan)
        tool.result["correspondence_accepted_tickets"] = sorted(correspondence.accepted)
