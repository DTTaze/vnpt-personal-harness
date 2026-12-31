"""Resolve observed credit controls and persisted decisions."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.workflows.credit.evidence import (
    STATUS_LABEL,
    observed_final_status,
    observed_order_heading,
)
from personal_harness.desktop.workflows.credit.ledger import words

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

CREDIT_DECISIONS = {
    "duyet": True,
    "approve": True,
    "khong duyet": False,
    "khung duyet": False,
    "tu choi": False,
    "reject": False,
    "decline": False,
}


def prepare_credit_decision(run: RunState, turn: TurnState, tool: ToolState) -> None:
    credit = run.credit
    if not credit.pending_orders:
        return
    try:
        tool.credit_arguments = json.loads(tool.call.function.arguments)
    except (TypeError, ValueError):
        return
    screen = run.desktop.remote_view
    decision = credit_decision_request(screen, tool.credit_arguments, credit.pending_orders)
    if decision is None:
        return

    record, approve = decision
    order = credit.pending_orders[record]
    customer = order.get("customer")
    calculation = credit.calculated_orders.get(record)
    if calculation is None and customer in credit.sources_read:
        credit.calculation_for = customer
        tool.credit_check = {
            "ok": False,
            "customer": customer,
            "order": order,
            "message": "Tính theo hóa đơn và phân bổ đã ghi nhận trước khi lưu đơn.",
        }
    elif calculation and approve == (calculation["overdue"] or calculation["above_limit"]):
        tool.credit_check = {
            "ok": False,
            "calculation": calculation,
            "message": "Thao tác không khớp kết quả đối chiếu vừa tính. Kiểm lại quy chế và ảnh.",
        }
    elif (
        calculation
        and record not in credit.order_readbacks
        and (positioned := positioned_credit_decision(screen, tool.credit_arguments, approve))
    ):
        tool.replace_arguments(positioned)
        turn.step["extra"]["credit_decision_positioned"] = record


def credit_decision_request(frame, arguments, observed_orders):
    if not frame or frame.get("region") or not isinstance(arguments, dict):
        return None
    record = observed_order_heading(
        item for item in frame.get("labels", ()) if 100 <= item["center"][1] <= 235
    )
    if record not in observed_orders:
        return None
    for action in remote_action_list(arguments.get("actions")) or ():
        if not isinstance(action, dict):
            return None
        if action.get("type") in ("click_label", "click_control") and isinstance(action.get("text"), str):
            label = words(action["text"])
            if label in CREDIT_DECISIONS:
                return record, CREDIT_DECISIONS[label]
        elif action.get("type") == "click" and type(action.get("x")) is int and type(action.get("y")) is int:
            hits = []
            for button in frame.get("controls", ()):
                label = words(button.get("text", ""))
                if label not in CREDIT_DECISIONS:
                    continue
                left, top, right, bottom = button["bounds"]
                if left <= action["x"] < right and top <= action["y"] < bottom:
                    hits.append(label)
            if not hits:
                hits = [
                    words(item["text"])
                    for item in frame.get("labels", ())
                    if abs(item["center"][0] - action["x"]) <= 28
                    and abs(item["center"][1] - action["y"]) <= 9
                    and words(item["text"]) in CREDIT_DECISIONS
                ]
            if len(hits) == 1:
                return record, CREDIT_DECISIONS[hits[0]]
        if action.get("type") not in {"capture", "wait", "fill", "fill_label"}:
            break
    return None


def positioned_credit_decision(frame, arguments, approve):
    if not frame.get("ok") or not frame.get("size") or credit_modal_button(frame):
        return None
    actions = remote_action_list(arguments.get("actions")) or ()
    if any(
        not valid_action(action)
        or action["type"] not in {"click_control", "fill", "fill_label", "wait", "capture"}
        for action in actions
    ):
        return None
    clicks = [action for action in actions if action["type"] == "click_control"]
    if len(clicks) != 1:
        return None
    (click,) = clicks
    if set(click) != {"type", "text", "x", "y"} or CREDIT_DECISIONS.get(words(click["text"])) is not approve:
        return None
    point = [click["x"], click["y"]]
    width, height = frame["size"]
    height = min(height, frame.get("taskbar_top", height))
    buttons = {
        tuple(item["center"])
        for item in frame.get("controls", ())
        if item["kind"] == "button" and CREDIT_DECISIONS.get(words(item.get("text", ""))) is approve
    }
    if len(buttons) == 1:
        (button,) = buttons
        if tuple(point) != button and point[1] < height:
            return None
        point = button
    elif not buttons and not approve:
        matched = [
            item
            for item in frame.get("labels", ())
            if item["center"] == point and CREDIT_DECISIONS.get(words(item["text"])) is False
        ]
        approve_controls = [
            item
            for item in frame.get("controls", ())
            if item["kind"] == "button"
            and CREDIT_DECISIONS.get(words(item.get("text", ""))) is True
            and 25 <= point[0] - item["center"][0] <= 170
            and abs(point[1] - item["center"][1]) <= 6
        ]
        if len(matched) != 1 or len(approve_controls) != 1:
            return None
    else:
        return None
    x, y = point
    if not (0 <= x < width and 90 <= y < height):
        return None
    updated = [{"type": "click", "x": x, "y": y} if action is click else action for action in actions]
    return {**arguments, "actions": updated}


def confirmed_credit_order(checkpoint, observed_orders):
    record = checkpoint.get("link_label")
    if record in observed_orders and observed_final_status(
        checkpoint.get("read_back_ocr", "").partition(":")[2]
    ):
        return record
    return None


def observed_credit_readback(frame, observed_orders):
    if not frame.get("ok") or frame.get("region"):
        return None
    labels = [item for item in frame.get("labels", ()) if 100 <= item["center"][1] <= 445]
    record = observed_order_heading(labels)
    if record not in observed_orders:
        return None
    statuses = [item for item in labels if STATUS_LABEL.match(words(item["text"]))]
    if len(statuses) != 1:
        return None
    (label,) = statuses
    x, y = label["center"]
    inline = label["text"].partition(":")[2]
    if observed_final_status(inline):
        return record, inline.strip()
    matched = [
        item["text"]
        for item in labels
        if 0 < item["center"][0] - x <= 550
        and abs(item["center"][1] - y) <= 5
        and observed_final_status(item["text"])
    ]
    return (record, matched[0]) if len(matched) == 1 else None


def credit_report_decision(frame, status, policy):
    if observed_final_status(status) == "approved":
        return "approved", None
    if observed_final_status(status) != "rejected":
        return None
    labels = [item for item in frame.get("labels", ()) if 105 <= item["center"][1] <= 485]
    reasons = [
        item for item in labels if re.match(r"^(?:ma ly do|reason code)(?:\s*:|$)", words(item["text"]))
    ]
    if len(reasons) != 1:
        return None
    (label,) = reasons
    x, y = label["center"]
    candidates = [
        label["text"].partition(":")[2],
        *(
            item["text"]
            for item in labels
            if 0 < item["center"][0] - x <= 510 and abs(item["center"][1] - y) <= 5
        ),
    ]
    codes = set(re.findall(r"\b[A-Z0-9]+(?:_[A-Z0-9]+)+\b", policy))
    visible = set(re.findall(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b", words(" ".join(candidates))))
    matches = {code for code in codes if code.casefold() in visible}
    if len(matches) == 1:
        return "rejected", matches.pop()
    return None


CREDIT_REPORT_REVIEW_MARKER = "HARNESS_PENDING_CREDIT_REPORT_REVIEW"


def credit_readback_report_script(path, pending, saved):
    if not pending or saved.keys() != pending.keys():
        return None
    ordered = sorted(pending, key=lambda record: pending[record]["ordered_at"])
    report = {
        "da_duyet": [record for record in ordered if saved[record][0] == "approved"],
        "tu_choi": {record: saved[record][1] for record in ordered if saved[record][0] == "rejected"},
    }
    return (
        "import json\nfrom pathlib import Path\n"
        f"path = Path({path!r})\n"
        f"known = {ordered!r}\n"
        "if path.is_file():\n"
        "    try:\n"
        '        current = json.loads(path.read_text(encoding="utf-8-sig"))\n'
        "    except (OSError, ValueError):\n"
        "        current = None\n"
        "    if isinstance(current, dict):\n"
        '        approved, rejected = current.get("da_duyet"), current.get("tu_choi")\n'
        "        if (isinstance(approved, list) and any(row not in known for row in approved)\n"
        "                or isinstance(rejected, dict) and rejected.keys() - set(known)):\n"
        f'            print("{CREDIT_REPORT_REVIEW_MARKER}")\n'
        "            raise SystemExit(0)\n"
        f"result = {report!r}"
    )


def credit_modal_button(frame):
    if not frame or not frame.get("ok") or frame.get("region") or not frame.get("size"):
        return None
    width, height = frame["size"]
    titles = [
        (item, match[1])
        for item in frame.get("labels", ())
        if width // 4 < item["center"][0] < width * 3 // 4
        and 130 < item["center"][1] < height // 2
        and (match := re.match(r"^(duyet|tu choi|khong duyet) don\b", words(item["text"])))
    ]
    if len(titles) != 1:
        return None
    ((title, decision),) = titles
    x, y = title["center"]
    names = {decision} if decision == "duyet" else {"tu choi", "khong duyet"}
    buttons = [
        item
        for item in frame.get("controls", ())
        if item["kind"] == "button"
        and x < item["center"][0] < width * 7 // 8
        and y + 40 < item["center"][1] < frame.get("taskbar_top", height)
    ]
    matches = [item for item in buttons if words(item.get("text", "")) in names]
    if len(matches) == 1:
        return matches[0]
    if not matches and len(buttons) == 1:
        (button,) = buttons
        bx, by = button["center"]
        if any(
            words(item["text"]).startswith("huy ")
            and 25 < bx - item["center"][0] <= 180
            and abs(by - item["center"][1]) <= 5
            for item in frame.get("labels", ())
        ):
            return {
                **button,
                "text": title["text"].split(" đơn", 1)[0] if " đơn" in title["text"] else "Xác nhận",
            }
    return None


def modal_reason_field(frame, submit):
    bounds = submit["bounds"]
    labels = frame.get("labels", ())
    matches = [
        item
        for item in labels
        if words(item["text"]).rstrip(":") in {"ma ly do", "reason code"}
        and item["center"][1] < bounds[1] - 20
    ]
    if len(matches) != 1:
        return None
    x, y = matches[0]["center"]
    fields = [
        item
        for item in frame.get("controls", ())
        if item["kind"] == "field"
        and item["bounds"][0] <= x < item["bounds"][2]
        and 4 <= item["bounds"][1] - y <= 28
        and item["bounds"][2] - item["bounds"][0] >= 200
    ]
    return fields[0]["center"] if len(fields) == 1 else None
