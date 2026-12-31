"""Scope correspondence actions to the verified record and current form."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .compose import (
    check_compose_draft,
    compose_parent_visible,
    compose_submit_action,
    preview_correspondence_draft,
)
from .evidence import safe_correspondence_reads
from .support import closed_ticket_edit

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


def apply_correspondence_scope(run: RunState, turn: TurnState, tool: ToolState) -> None:
    if tool.call.function.name == "view_remote_screen":
        _apply_planned_correspondence(run, turn, tool)
    if run.task.customer_correspondence and (
        reads := safe_correspondence_reads(tool.call.function, run.desktop.remote_view)
    ):
        tool.replace_function("view_remote_screen", json.dumps(reads, ensure_ascii=False))
        turn.step["extra"]["correspondence_checked_visits"] = True


def _apply_planned_correspondence(run: RunState, turn: TurnState, tool: ToolState) -> None:
    correspondence = run.correspondence
    if turn.correspondence_action:
        record, action = turn.correspondence_action
        tool.planned_reply = record
        turn.correspondence_action = None
        tool.replace_arguments({"actions": [action]})
        turn.step["extra"]["correspondence_planned_action"] = {"record": record, "action": action["type"]}
        if action["type"] == "click":
            correspondence.send_attempts.add(record)
        elif action["type"] == "key":
            correspondence.compose_reveal.add(run.desktop.remote_view.get("frame_sha256"))
    elif turn.close_action:
        record, actions = turn.close_action
        correspondence.close_visited.add((run.desktop.remote_view.get("frame_sha256"), record))
        turn.close_action = None
        tool.replace_arguments({"actions": actions})
        turn.step["extra"]["correspondence_ticket_action"] = record
        if any(action["type"] == "click_control" for action in actions):
            tool.planned_ticket_row_save = record


def prepare_correspondence_form(run: RunState, turn: TurnState, tool: ToolState) -> None:
    correspondence = run.correspondence
    screen = run.desktop.remote_view
    arguments = tool.call.function.arguments
    tool.correspondence_error = closed_ticket_edit(
        arguments, screen, correspondence.closed
    ) or check_compose_draft(
        arguments, screen, correspondence.inbox, correspondence.frames, correspondence.sent
    )
    if draft := preview_correspondence_draft(arguments, screen):
        tool.replace_arguments(draft)
        tool.draft_pending = True
        turn.step["extra"]["correspondence_draft_preview"] = True
    elif submit := compose_submit_action(arguments, screen):
        tool.replace_arguments(submit)
        turn.step["extra"]["correspondence_compose_submit"] = True
        if correspondence.draft and compose_parent_visible(screen, correspondence.draft):
            tool.manual_reply_submit = correspondence.draft
