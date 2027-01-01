"""Scope correspondence actions to the verified record and current form."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .compose import (
    check_compose_draft,
    compose_parent_visible,
    compose_submit_action,
    includes_compose_submit,
    preview_correspondence_draft,
    superseded_reply_error,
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
        turn.correspondence_action = None
        if record is not None and record not in (correspondence.plan or {}):
            tool.correspondence_error = superseded_reply_error(record)
            return
        tool.planned_reply = record
        tool.replace_arguments({"actions": [action]})
        turn.step["extra"]["correspondence_planned_action"] = {"record": record, "action": action["type"]}
        if action["type"] == "click":
            correspondence.send_attempts.add(record)
        elif action["type"] == "key":
            correspondence.compose_reveal.add(run.desktop.remote_view.get("frame_sha256"))
    elif turn.close_action:
        record, actions = turn.close_action
        turn.close_action = None
        if record is not None and record not in correspondence.accepted:
            tool.correspondence_error = {
                "ok": False,
                "error": "correspondence_ticket_review_required",
                "ticket": record,
                "message": "Đối chiếu lại thư gốc và kết quả chấp nhận trước khi đóng phiếu này.",
            }
            return
        correspondence.close_visited.add((run.desktop.remote_view.get("frame_sha256"), record))
        tool.replace_arguments({"actions": actions})
        turn.step["extra"]["correspondence_ticket_action"] = record
        if any(action["type"] == "click_control" for action in actions):
            tool.planned_ticket_row_save = record


def prepare_correspondence_form(run: RunState, turn: TurnState, tool: ToolState) -> None:
    if tool.correspondence_error:
        return
    correspondence = run.correspondence
    screen = run.desktop.remote_view
    arguments = tool.call.function.arguments
    tool.correspondence_error = closed_ticket_edit(
        arguments, screen, correspondence.closed
    ) or check_compose_draft(arguments, screen, correspondence)
    if tool.correspondence_error:
        return
    if correspondence.superseded_mail and includes_compose_submit(arguments, screen):
        superseded = next((record for record in correspondence.superseded_mail if compose_parent_visible(screen, record)), None)
        if superseded or not any(compose_parent_visible(screen, mail["record"]) for mail in correspondence.inbox.values()):
            tool.correspondence_error = superseded_reply_error(superseded)
            return
    if draft := preview_correspondence_draft(arguments, screen):
        tool.replace_arguments(draft)
        tool.draft_pending = True
        turn.step["extra"]["correspondence_draft_preview"] = True
    elif submit := compose_submit_action(arguments, screen):
        tool.replace_arguments(submit)
        turn.step["extra"]["correspondence_compose_submit"] = True
        if correspondence.draft and compose_parent_visible(screen, correspondence.draft):
            tool.manual_reply_submit = correspondence.draft
