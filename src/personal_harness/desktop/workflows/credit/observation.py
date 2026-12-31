"""Collect visible credit references and keep their origin on the order."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ...frames import desktop_viewport_connection
from ...interaction.navigation import pending_queue_action
from .evidence import (
    credit_customer_heading,
    customer_reference_batch,
    next_credit_order_link,
    observed_credit_order,
    pending_customer_link,
    visible_credit_sources,
    visible_customer_limit,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

    from ...runtime_state import CreditEvidence

CREDIT_NAVIGATION_RESERVE_SECONDS = 90


@dataclass(slots=True)
class _CreditReferenceRead:
    customer: str
    connection: dict
    evidence: dict
    frame: dict


async def observe_credit_workflow(run: RunState, tool: ToolState) -> None:
    if not tool.remote_call:
        return
    if run.task.credit_review and (frame_hash := tool.result.get("frame_sha256")):
        await _open_pending_queue(run, tool, frame_hash)
        await _open_next_order(run, tool)
    origin = await _open_customer_profile(run, tool)
    if run.task.credit_review:
        await _read_customer_references(run, tool, origin)
        await _continue_policy_read(run, tool)


async def _open_pending_queue(run: RunState, tool: ToolState, frame_hash: str) -> None:
    credit = run.credit
    attempt = (frame_hash, frozenset(credit.order_readbacks))
    if attempt in credit.queue_attempts or not (jump := pending_queue_action(run.instruction, tool.result)):
        return
    credit.queue_attempts.add(attempt)
    connection = desktop_viewport_connection(run.task.remote_desktop, tool.result)
    tool.requested, queue = await _capture(run, json.dumps({"actions": [jump]}), connection)
    origin = {"arguments": tool.requested, "ok": queue.get("ok"), "previous_path": tool.result.get("path")}
    if queue.get("frame_sha256"):
        tool.result = queue
    tool.result["pending_queue_open"] = origin


async def _open_next_order(run: RunState, tool: ToolState) -> None:
    credit = run.credit
    status = run.task.credit_pending_status
    if (
        not status
        or not (run.outputs.rules_recorded or credit.calculated_orders or credit.order_readbacks)
        or not _has_navigation_time(run)
    ):
        return
    next_order = next_credit_order_link(tool.result, status, credit.pending_orders, credit.order_readbacks)
    if not next_order:
        return
    record, action = next_order
    attempt = (tool.result["frame_sha256"], record)
    if attempt in credit.order_open_attempts:
        return

    credit.order_open_attempts.add(attempt)
    connection = desktop_viewport_connection(run.task.remote_desktop, tool.result)
    tool.requested, detail = await _capture(run, json.dumps({"actions": [action]}), connection)
    if detail.get("frame_sha256"):
        detail["credit_pending_order_open"] = {
            "record": record,
            "arguments": tool.requested,
            "queue_path": tool.result.get("path"),
        }
        tool.result = detail


async def _open_customer_profile(run: RunState, tool: ToolState) -> dict | None:
    credit = run.credit
    previous_view = run.desktop.remote_view
    status = run.task.credit_pending_status
    if not status or not run.outputs.rules_recorded or not _has_navigation_time(run):
        return previous_view
    profile_link = pending_customer_link(tool.result, status, credit.pending_orders, credit.order_readbacks)
    if not profile_link:
        return previous_view
    record, customer, action = profile_link
    if (
        customer in credit.profiles_attempted
        or customer in credit.sources_attempted
        or record in credit.calculated_orders
    ):
        return previous_view

    credit.profiles_attempted.add(customer)
    credit.pending_orders[record].setdefault("customer", customer)
    order = tool.result
    connection = desktop_viewport_connection(run.task.remote_desktop, order)
    visited, profile = await _capture(run, json.dumps({"actions": [action]}), connection)
    if not profile.get("frame_sha256"):
        return previous_view
    heading = credit_customer_heading(profile)
    profile["credit_profile_open"] = {
        "record": record,
        "customer": customer,
        "arguments": visited,
        "order_path": order.get("path"),
        "verified": bool(heading and heading["text"].split()[-1] == customer),
    }
    tool.result = profile
    return order


async def _read_customer_references(run: RunState, tool: ToolState, origin: dict | None) -> None:
    credit = run.credit
    related = customer_reference_batch(tool.result)
    if not related or not tool.result.get("credit_profile_open", {}).get("verified", True):
        return
    customer, _ = related
    if customer in credit.sources_attempted:
        return
    credit.sources_attempted.add(customer)

    origin_order = observed_credit_order(origin, customer, observed_orders=credit.pending_orders)
    reference = await _capture_reference_tables(run, tool.result, related)
    if reference.frame.get("frame_sha256"):
        tool.result = reference.frame
        if reference.evidence["ok"] and len(tool.result.get("checkpoints", ())) == 2:
            _record_source_rows(credit, reference, tool.result["checkpoints"])
            tool.result = await _restore_origin_order(run, reference, origin_order)
    if origin and (opened := origin.get("credit_pending_order_open")):
        reference.evidence["pending_order_open"] = opened
    if reference.evidence["visible_base_limit"] is not None:
        credit.profile_limits[customer] = reference.evidence["visible_base_limit"]
    tool.result["customer_reference_read"] = reference.evidence


async def _capture_reference_tables(
    run: RunState, profile: dict, related: tuple[str, dict]
) -> _CreditReferenceRead:
    customer, arguments = related
    connection = {**desktop_viewport_connection(run.task.remote_desktop, profile), "reference_tables": True}
    visited, result = await _capture(run, json.dumps(arguments), connection)
    evidence = {
        "customer": customer,
        "arguments": visited,
        "ok": result.get("ok"),
        "opened_from": profile.get("path"),
        "opening_actions_applied": profile.get("actions_applied"),
        "visible_base_limit": visible_customer_limit(profile),
    }
    if profile_open := profile.get("credit_profile_open"):
        evidence["profile_open"] = profile_open
    if result.get("frame_sha256"):
        _annotate_reference_capture(customer, result, evidence)
    return _CreditReferenceRead(customer, connection, evidence, result)


def _annotate_reference_capture(customer: str, result: dict, evidence: dict) -> None:
    heading = credit_customer_heading(result)
    if (
        heading
        and heading["text"].split()[-1] == customer
        and (limit := visible_customer_limit(result)) is not None
    ):
        evidence["initial_base_limit"] = evidence["visible_base_limit"]
        evidence["visible_base_limit"] = limit
    for frame in result.get("checkpoints", ()):
        if label := frame.get("target_label"):
            frame["target_label"] = f"{customer} · {label}"


def _record_source_rows(
    credit: CreditEvidence, reference: _CreditReferenceRead, checkpoints: list[dict]
) -> None:
    customer = reference.customer
    credit.sources_read.add(customer)
    credit.calculation_for = customer
    if (normalized := visible_credit_sources(customer, *checkpoints)) is not None:
        reference.evidence["ocr_rows"] = normalized
        credit.source_rows[customer] = normalized


async def _restore_origin_order(
    run: RunState, reference: _CreditReferenceRead, origin_order: str | None
) -> dict:
    customer = reference.customer
    orders = run.credit.pending_orders
    current = reference.frame
    if not origin_order or observed_credit_order(current, customer, observed_orders=orders) is not None:
        return current
    reverted, frame = await _capture(run, '{"actions":[{"type":"back"}]}', reference.connection)
    if not frame.get("frame_sha256"):
        return current
    returned_order = observed_credit_order(frame, customer, observed_orders=orders)
    reference.evidence["returned_to_order"] = {
        "arguments": reverted,
        "record": origin_order,
        "matches": returned_order == origin_order,
    }
    frame["checkpoints"] = current["checkpoints"]
    return frame


async def _continue_policy_read(run: RunState, tool: ToolState) -> None:
    credit = run.credit
    result = tool.result
    if (
        credit.policy_scrolled
        or not result.get("document_text")
        or not result.get("document_label")
        or not result.get("size")
        or result.get("region")
    ):
        return
    credit.policy_scrolled = True
    width, height = result["size"]
    scroll = {"type": "scroll", "x": width // 2, "y": height * 2 // 3, "dy": 2}
    arguments = {"actions": [scroll, {"type": "capture"}, scroll]}
    tool.requested, policy_end = await _capture(run, json.dumps(arguments), tool.screen_connection)
    if policy_end.get("frame_sha256") and policy_end.get("document_text"):
        policy_end["checkpoints"] = [result, *policy_end.get("checkpoints", ())]
        policy_end["document_continuation"] = {"arguments": tool.requested, "source": result.get("path")}
        tool.result = policy_end


def _has_navigation_time(run: RunState) -> bool:
    return run.time.deadline - run.time.clock() >= CREDIT_NAVIGATION_RESERVE_SECONDS


async def _capture(run: RunState, arguments: str, connection: dict | None) -> tuple[dict, dict]:
    call = SimpleNamespace(name="view_remote_screen", arguments=arguments)
    return await run.run_tool(run.environment, call, remote_desktop=connection)
