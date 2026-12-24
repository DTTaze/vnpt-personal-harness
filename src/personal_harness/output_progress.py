"""Track per-output readiness and apply shell write and verification receipts."""

import base64
import re


MAX_OUTPUT_UPDATES = 8
OUTPUT_RECEIPT_BYTES = 2048
OUTPUT_LABEL = re.compile(r"[A-Za-z0-9_./:-]{1,48}")


def parse_output_receipts(frame):
    try:
        data = base64.b64decode(frame, validate=True)
    except ValueError:
        return {}
    # A preview may end inside a receipt. Only apply complete lines.
    receipts = {}
    for line in data[:OUTPUT_RECEIPT_BYTES].rpartition(b"\n")[0].decode("ascii", errors="replace").splitlines():
        label, _, status = line.partition(" ")
        if OUTPUT_LABEL.fullmatch(label) and status in ("written", "verified"):
            receipts[label] = status
    return receipts


def output_actions(arguments, tool_name):
    entries = arguments.get("outputs")
    if not isinstance(entries, list):
        return {}
    allowed = ("missing", "ready", "write", "check") if tool_name == "run_shell" else ("missing", "ready")
    actions = {}
    for entry in entries[:MAX_OUTPUT_UPDATES]:
        if not isinstance(entry, dict):
            continue
        label, action = entry.get("id"), entry.get("action")
        if isinstance(label, str) and OUTPUT_LABEL.fullmatch(label) and action in allowed:
            actions[label] = action
    return actions


def update_output_progress(states, actions, receipts):
    changes = {}
    for label, action in actions.items():
        status = action
        if action == "write":
            status = receipts.get(label, "needs_check")
        elif action == "check":
            status = "verified" if receipts.get(label) == "verified" else "needs_check"
        if states.get(label) != status:
            states[label] = status
            changes[label] = status
    return changes


def output_progress_message(states, turns_left):
    lines = [f"Tiến độ đầu ra, còn {turns_left} lượt."]
    for status in ("needs_check", "written", "ready", "missing", "verified"):
        labels = [label for label, current in states.items() if current == status]
        if labels:
            lines.append(f"{status} ({len(labels)}) " + ", ".join(labels[:3]))
    return {"role": "user", "content": "\n".join(lines)}
