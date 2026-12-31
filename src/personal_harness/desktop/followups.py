"""Plan follow-up actions from desktop observations."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .workflows.correspondence.compose import compose_guide, correspondence_next_action
from .workflows.correspondence.support import support_close_action

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def plan_desktop_followups(run: RunState, turn: TurnState) -> None:
    turn.correspondence_action = _next_correspondence_action(run, turn.remaining)
    turn.close_action = _next_support_action(run, turn.remaining, turn.correspondence_action)
    turn.x11_batch_due = _x11_batch_due(run)


def _next_correspondence_action(run: RunState, remaining: int) -> tuple[str | None, dict] | None:
    correspondence = run.correspondence
    view = run.desktop.remote_view
    if not correspondence.plan or remaining < 2:
        return None
    action = correspondence_next_action(
        view,
        correspondence.plan,
        correspondence.sent,
        correspondence.draft,
        correspondence.send_attempts,
    )
    if action and action[0] is None and view.get("frame_sha256") in correspondence.compose_reveal:
        return None
    return action


def _next_support_action(
    run: RunState, remaining: int, correspondence_action: tuple[str | None, dict] | None
) -> tuple[str | None, list[dict]] | None:
    correspondence = run.correspondence
    view = run.desktop.remote_view
    action = (
        support_close_action(
            view, correspondence.accepted, correspondence.closed, correspondence.status_codes
        )
        if correspondence.accepted and remaining >= 2
        else None
    )
    if (
        not action
        and not correspondence_action
        and correspondence.support_label
        and (correspondence.accepted - correspondence.closed)
        and correspondence.plan
        and correspondence.plan.keys() <= (correspondence.sent.keys() | correspondence.send_attempts)
        and view
        and compose_guide(view)
    ):
        action = (
            None,
            [{"type": "click_label", "text": correspondence.support_label, "region": [0, 87, 550, 85]}],
        )
    if action and (view.get("frame_sha256"), action[0]) in correspondence.close_visited:
        return None
    return action


def _x11_batch_due(run: RunState) -> bool:
    desktop = run.desktop
    planned_records = [
        note
        for note in desktop.progress.values()
        if note.get("observed") and note.get("to_do") and not note.get("read_back")
    ]
    return (
        desktop.x11_decision_panel
        and not desktop.x11_plan_batch_requested
        and len(planned_records) >= 2
        and any(
            set(re.findall(r"\b[A-Z0-9_]+\b", note["to_do"])) & run.task.x11_reason_codes
            for note in planned_records
        )
    )
