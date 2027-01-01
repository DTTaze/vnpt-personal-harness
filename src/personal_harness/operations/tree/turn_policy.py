"""Decide when tree outputs are due and which writer can produce them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import (
    OUTPUT_AUDIT_TURN,
    SERVICE_OUTPUT_RESERVE_SECONDS,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState
    from personal_harness.operations.runtime_state import TreeEvidence

GENERIC_TREE_WRITERS = frozenset({"run_shell", "write_outputs"})
INITIAL_TREE_WRITE_WINDOW = 5


def required_tree_writer(tree: TreeEvidence, turn: TurnState) -> str | None:
    if tree.protected_plan:
        return tree.protected_plan.writer
    if tree.plan_writer == "summarize_logs" and tree.plan_saved and turn.verified_outputs:
        return "summarize_logs"
    opening_review = turn.index <= INITIAL_TREE_WRITE_WINDOW
    initial_label_review = opening_review and tree.direct_labels and not tree.plan_saved
    if tree.partial_labels or initial_label_review:
        return "classify_tree"
    if tree.archive_manifest and (opening_review or tree.plan_saved):
        return "restore_layers"
    if opening_review and tree.version_groups:
        return "select_versions"
    return None


def tree_write_due(run: RunState, turn: TurnState, *, remaining_seconds: float) -> bool:
    tree = run.tree
    writer = tree.plan_writer
    if not tree.plan_saved and _scheduled_first_write(tree, turn):
        return True
    if (
        writer == "classify_tree"
        and tree.contact_sheets
        and (turn.index == 1 or (run.gateway.recovering_length and turn.index <= 3))
    ):
        return True
    if not run.task.tree_workflow or not run.outputs.output_issues or turn.repeated_root:
        return False
    return (
        turn.index == OUTPUT_AUDIT_TURN
        or (writer in {"select_versions", "classify_tree"} and turn.index == INITIAL_TREE_WRITE_WINDOW)
        or (bool(tree.copy_index) and turn.index in (14, 18))
        or turn.remaining <= 2
        or remaining_seconds <= SERVICE_OUTPUT_RESERVE_SECONDS
    )


def _scheduled_first_write(tree: TreeEvidence, turn: TurnState) -> bool:
    writer = tree.plan_writer
    indexed_selection = tree.archive_manifest is not None or bool(tree.version_groups)
    return (
        (writer == "restore_layers" and turn.review_now)
        or (indexed_selection and turn.index in (3, INITIAL_TREE_WRITE_WINDOW))
        or (writer == "summarize_logs" and turn.index in (2, 4))
    )
