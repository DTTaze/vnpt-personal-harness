"""Prepare remote and X11 operations against their last observed screens."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.confirmations import (
    repeated_desktop_confirmation,
    stop_before_visible_undo,
)
from personal_harness.desktop.workflows.correspondence.preparation import (
    apply_correspondence_scope,
    prepare_correspondence_form,
)
from personal_harness.desktop.workflows.credit.decisions import prepare_credit_decision
from personal_harness.desktop.workflows.decisions import fill_visible_reason_first

from .actions import remote_action_list
from .guards import return_to_queue_after_save, stop_before_preview_history
from .navigation import wrapped_record_open
from .x11_request import prepare_x11_action

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


def prepare_desktop_action(run: RunState, turn: TurnState, tool: ToolState) -> None:
    apply_correspondence_scope(run, turn, tool)
    task = run.task
    name = tool.call.function.name
    tool.remote_call = name == "view_remote_screen" and task.remote_desktop is not None
    tool.x11_call = name in {"view_screen", "apply_screen_decisions"} and task.local_desktop
    if tool.remote_call:
        _prepare_remote_action(run, turn, tool)
    if tool.x11_call:
        prepare_x11_action(run, turn, tool)
    elif tool.shell_call:
        run.desktop.x11_unchanged_action = None


def _prepare_remote_action(run: RunState, turn: TurnState, tool: ToolState) -> None:
    task = run.task
    desktop = run.desktop
    if task.customer_correspondence:
        prepare_correspondence_form(run, turn, tool)
    if task.remote_json_workflow:
        _stage_decision_fields(turn, tool, desktop.remote_view)
    if task.credit_review:
        prepare_credit_decision(run, turn, tool)
    if desktop.remote_view and task.remote_desktop.get("start_url"):
        _prepare_queue_return(run, turn, tool)
    if task.remote_json_workflow:
        _restrict_remote_navigation(run, turn, tool)

    tool.repeated_confirmation = repeated_desktop_confirmation(
        desktop.confirmed, desktop.remote_view, tool.call.function.arguments
    )
    if desktop.unchanged_remote_actions:
        try:
            tool.arguments = json.loads(tool.call.function.arguments)
        except (ValueError, TypeError):
            return
        tool.replay = (
            isinstance(tool.arguments, dict)
            and remote_action_list(tool.arguments.get("actions")) == desktop.unchanged_remote_actions
        )


def _stage_decision_fields(turn: TurnState, tool: ToolState, screen: dict) -> None:
    if reason_first := fill_visible_reason_first(screen, tool.call.function.arguments):
        tool.replace_arguments(reason_first)
        turn.step["extra"]["reason_field_before_submit"] = True
    if before_undo := stop_before_visible_undo(screen, tool.call.function.arguments):
        tool.replace_arguments(before_undo)
        tool.before_undo = True
        turn.step["extra"]["desktop_undo_deferred"] = True


def _prepare_queue_return(run: RunState, turn: TurnState, tool: ToolState) -> None:
    desktop = run.desktop
    screen = desktop.remote_view
    credit_order = screen.get("confirmed_credit_order")
    saved_record = credit_order or screen.get("confirmed_desktop_record")
    if (
        run.task.department_approval
        and (preview := screen.get("decision_preview"))
        and preview.get("already_saved")
    ):
        saved_record = preview["record"]
    continuing_review = run.task.department_approval and any(
        item != saved_record
        and note.get("to_do")
        and not note.get("read_back")
        and item not in desktop.confirmed
        for item, note in desktop.progress.items()
    )
    return_to_queue = (
        return_to_queue_after_save(
            tool.call.function.arguments,
            observed_links=screen.get("link_labels", ()) if continuing_review else None,
        )
        if saved_record
        else None
    )
    departures = run.credit.queue_departures
    if (departure := turn.credit_queue_departure) and departure not in departures:
        departures.add(departure)
        return_to_queue = {"actions": [{"type": "return_to_start"}]}
        turn.step["extra"]["credit_queue_departure"] = departure
    if return_to_queue:
        tool.replace_function(tool.call.function.name, json.dumps(return_to_queue))
        if saved_record:
            trace_key = "credit_queue_return_after" if credit_order else "desktop_queue_return_after"
            turn.step["extra"][trace_key] = saved_record


def _restrict_remote_navigation(run: RunState, turn: TurnState, tool: ToolState) -> None:
    screen = run.desktop.remote_view
    if safe := stop_before_preview_history(tool.call.function.arguments, screen):
        tool.replace_arguments(safe)
        turn.step["extra"]["preview_history_navigation_deferred"] = True
    if opened := wrapped_record_open(tool.call.function.arguments, screen, run.instruction):
        tool.replace_arguments(opened)
