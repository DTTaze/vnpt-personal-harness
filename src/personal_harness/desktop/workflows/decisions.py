"""Observe decision panels and controls available on the desktop."""

import json
import re
import unicodedata
from itertools import pairwise
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.workflows.confirmations import _fold_confirmation

if TYPE_CHECKING:
    from collections.abc import Collection

    from personal_harness.desktop.runtime_state import DesktopEvidence

MAX_POLICY_REJECT_MARKS = 4


def decision_button(text):
    text = "".join(
        char
        for char in unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
        if not unicodedata.combining(char)
    )
    text = " ".join(re.findall(r"[a-z]+", text))
    if text in {"duyet", "phe duyet", "chap thuan", "dong y", "approve", "accept"}:
        return "approve"
    if text in {"tu choi", "reject", "decline"} or re.fullmatch(r"kh\w* chap thuan", text):
        return "reject"
    return None


def decision_panel(frame, codes):
    labels = frame.get("labels", ())
    codes_on_screen = [
        label["center"] for label in labels if set(re.findall(r"[A-Z0-9_]+", label["text"].upper())) & codes
    ]
    pairs = [
        (label["center"], code)
        for label in labels
        if decision_button(label["text"]) == "approve"
        for code in codes_on_screen
        if abs(code[0] - label["center"][0]) < 100 and 16 <= abs(code[1] - label["center"][1]) <= 125
    ]
    if len(pairs) != 1:
        return None
    approve, reason = pairs[0]
    x0, x1 = sorted((approve[0], reason[0]))
    y0, y1 = sorted((approve[1], reason[1]))
    region = [max(0, x0 - 95), max(0, y0 - 24), x1 + 130, y1 + 62]
    buttons = {"approve": approve, "reason_control": reason}
    rejects = [
        label["center"]
        for label in labels
        if decision_button(label["text"]) == "reject" and panel_contains(region, label["center"])
    ]
    if len(rejects) == 1:
        buttons["reject"] = rejects[0]
    return {"bounds": region, "observed_controls": buttons, "reason_codes": sorted(codes)}


def panel_contains(bounds, point):
    return (
        isinstance(point, list)
        and len(point) == 2
        and all(type(value) is int for value in point)
        and bounds[0] <= point[0] <= bounds[2]
        and bounds[1] <= point[1] <= bounds[3]
    )


def uses_decision_panel(arguments, panel):
    text = arguments.get("click_label")
    if isinstance(text, str) and decision_button(text):
        return True
    points = [arguments.get("click"), arguments.get("commit_click")]
    for key in ("clicks", "drag"):
        if isinstance(value := arguments.get(key), list):
            points.extend(value)
    if isinstance(fields := arguments.get("fields"), list):
        points.extend(field.get("point") for field in fields if isinstance(field, dict))
    keys = arguments.get("keys")
    option = arguments.get("option")
    return (
        any(panel_contains(panel["bounds"], point) for point in points)
        or isinstance(keys, list)
        and any(key in ("Return", "space") for key in keys)
        or isinstance(option, str)
        and option in panel["reason_codes"]
    )


def invalid_decision_control(arguments, panel):
    observed = panel["observed_controls"]
    for key in ("approve", "reason_control", "reject"):
        if key not in arguments:
            continue
        point = arguments[key]
        if not panel_contains(panel["bounds"], point):
            return key
        if key in observed and abs(point[1] - observed[key][1]) > 14:
            return key
    return None


def observed_x11_option_commit(arguments, frame, codes):
    """Recognize a point on an open reason menu when a separate commit was requested."""
    if (
        not frame
        or frame.get("display") != arguments.get("display")
        or not {"click", "commit_click"} <= arguments.keys()
        or arguments.keys() - {"display", "click", "commit_click", "region", "labels", "coordinates"}
    ):
        return None
    point, commit = arguments["click"], arguments["commit_click"]
    width, height = frame.get("size", (0, 0))
    if not all(panel_contains([0, 0, width - 1, height - 1], item) for item in (point, commit)):
        return None
    options = [
        (code, label["center"])
        for label in frame.get("labels", ())
        if (code := label["text"].strip(" [|(.,")) in codes
        and abs(point[0] - label["center"][0]) <= 105
        and abs(point[1] - label["center"][1]) <= 145
    ]
    matches = [
        (code, (x, y)) for code, (x, y) in options if abs(point[0] - x) <= 12 and abs(point[1] - y) <= 6
    ]
    if len(matches) != 1 or len({code for code, _ in options}) < 2:
        return None
    code, (x, y) = matches[0]
    left, top = max(0, x - 160), max(0, y - 8)
    right, bottom = min(width, x + 161), min(height, y + 9)
    if panel_contains([left, top, right - 1, bottom - 1], commit):
        return None
    return {
        **{key: value for key, value in arguments.items() if key != "click"},
        "option": code,
        "option_region": [left, top, right - left, bottom - top],
    }


def observed_x11_table_maximum(frame, instruction):
    text = _fold_confirmation(instruction)
    if "cao nhat" not in text:
        return None
    labels = frame.get("labels", ())
    headers = [
        label
        for label in labels
        if len((title := _fold_confirmation(label["text"]).strip(" :")).split()) >= 2
        and re.search(r"(?<!\w)" + re.escape(title) + r"\s+cao nhat\b", text)
    ]
    if len(headers) != 1:
        return None
    (header,) = headers
    header_x, header_y = header["center"]
    rows = []
    for label in labels:
        x, y = label["center"]
        if abs(x - header_x) > 85 or not 14 <= y - header_y <= 320:
            continue
        match = re.fullmatch(
            r"\s*[\[(|]?(\d+|\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*)"
            r"(?:\s*(?:đ|d|vnd|4))?\s*",
            label["text"],
            re.IGNORECASE,
        )
        if not match:
            continue
        names = [item for item in labels if item["center"][0] < x - 85 and abs(item["center"][1] - y) <= 7]
        rows.append((y, int(re.sub(r"\D", "", match[1])), label["text"], names))
    rows.sort(key=lambda row: row[0])
    if not 2 <= len(rows) <= 12 or any(not 12 <= row[0] - prior[0] <= 65 for prior, row in pairwise(rows)):
        return None
    maximum = max(row[1] for row in rows)
    largest = [row for row in rows if row[1] == maximum]
    name_points = [item["center"][0] for row in rows for item in row[3]]
    if len(largest) != 1 or not name_points:
        return None
    y = largest[0][0]
    width, height = frame.get("size", (0, 0))
    left, top = max(0, min(name_points) - 115), max(0, y - 13)
    right, bottom = min(width, header_x + 165), min(height, y + 14)
    if right <= left or bottom <= top:
        return None
    return {
        "column": header["text"],
        "rows": [
            {
                "label": " ".join(item["text"] for item in sorted(names, key=lambda item: item["center"][0])),
                "amount_ocr": amount,
                "y": row_y,
            }
            for row_y, _, amount, names in rows
        ],
        "candidate_region": [left, top, right - left, bottom - top],
        "candidate_y": y,
    }


def remember_decision_policy(desktop: "DesktopEvidence", policy: str, reason_codes: "Collection[str]") -> None:
    normalized_policy = policy.casefold()
    desktop.x11_running_balance |= all(term in normalized_policy for term in ("số dư", "theo thứ tự", "còn lại"))
    desktop.x11_reject_marks.extend(
        mark for mark in rejected_document_marks(policy, reason_codes) if mark not in desktop.x11_reject_marks
    )
    desktop.x11_reject_marks = desktop.x11_reject_marks[:MAX_POLICY_REJECT_MARKS]
    if desktop.x11_document_field is None:
        desktop.x11_document_field = required_document_field(policy, reason_codes)


def rejected_document_marks(policy, codes):
    def tokens(text):
        plain = "".join(
            char
            for char in unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
            if not unicodedata.combining(char)
        )
        return re.findall(r"[a-z0-9]+", plain)

    marks = []
    for phrase in re.findall(
        r'dấu\s*["“]([^"”]{5,100})["”][^.!?]{0,120}\btừ chối\b', policy, flags=re.IGNORECASE
    ):
        words = tokens(phrase)
        if len(words) < 2:
            continue
        reasons = [code for code in codes if words[-len(tokens(code)) :] == tokens(code)]
        mark = {"text": phrase, **({"reason": reasons[0]} if len(reasons) == 1 else {})}
        if mark not in marks:
            marks.append(mark)
    return marks[:MAX_POLICY_REJECT_MARKS]


def required_document_field(policy, codes):
    condition = re.search(
        r"\b(?:số tiền|giá trị)\s+(trên|lớn hơn|từ)\s+([0-9][0-9.,]*)\s*(?:đồng|đ)?\s+"
        r'phải\s+(?:có|kèm)[^.!?]{0,100}?\bô\s*["“]([^"”]{5,100})["”]',
        policy,
        flags=re.IGNORECASE,
    )
    if not condition:
        return None
    comparison, amount, field = condition.groups()
    if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:[.,][0-9]{3})+", amount):
        return None
    plain = "".join(
        char
        for char in unicodedata.normalize("NFD", field.upper().replace("Đ", "D"))
        if not unicodedata.combining(char)
    )
    field_key = "_".join(re.findall(r"[A-Z0-9]+", plain))
    reasons = [
        code
        for code in codes
        if code.startswith("THIEU_") and (field_key == code[6:] or field_key.startswith(code[6:] + "_"))
    ]
    if len(reasons) != 1:
        return None
    reason = reasons[0]
    priority_clause = re.search(r"thứ tự ưu tiên\s*([^.!?]{1,250})", policy, flags=re.IGNORECASE)
    priority = (
        list(dict.fromkeys(code for code in re.findall(r"[A-Z0-9_]+", priority_clause[1]) if code in codes))
        if priority_clause
        else []
    )
    return {
        "field": field,
        "threshold": int(re.sub(r"[.,]", "", amount)),
        "inclusive": comparison.casefold() == "từ",
        "reason": reason,
        "lower_priority": priority[priority.index(reason) + 1 :] if reason in priority else [],
    }


def fill_visible_reason_first(frame, arguments):
    """Skip a premature submit when a batch fills an already visible reason and submits again."""
    if not frame or not frame.get("ok") or frame.get("region"):
        return None
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(parsed.get("actions")) if isinstance(parsed, dict) else None
    if not actions or len(actions) < 3 or not all(valid_action(action) for action in actions):
        return None
    first, fill, submit, *readback = actions
    if (
        first != submit
        or first["type"] not in {"click_control", "click_label"}
        or not re.fullmatch(
            r"(?:khong duyet|tu choi|reject|decline)(?: (?:phieu|don|record))?",
            _fold_confirmation(first["text"]),
        )
        or fill["type"] not in {"fill", "fill_label"}
        or len(fill["values"]) != 1
        or not fill["values"][0].strip()
        or any(action["type"] not in {"wait", "capture"} for action in readback)
    ):
        return None
    labels = [
        item
        for item in frame.get("labels", ())
        if _fold_confirmation(item["text"]).rstrip(":") in {"ma ly do", "reason code"}
    ]
    if len(labels) != 1:
        return None
    (label,) = labels
    x, y = label["center"]
    fields = [
        field
        for field in frame.get("controls", ())
        if field["kind"] == "field"
        and (
            abs(field["center"][1] - y) <= 10
            and 0 < field["center"][0] - x <= 520
            or field["bounds"][0] <= x < field["bounds"][2]
            and 4 <= field["bounds"][1] - y <= 32
        )
    ]
    if len(fields) != 1:
        return None
    if fill["type"] == "fill":
        left, top, right, bottom = fields[0]["bounds"]
        if not (left <= fill["x"] < right and top <= fill["y"] < bottom):
            return None
    elif _fold_confirmation(fill["text"]).rstrip(":") != _fold_confirmation(label["text"]).rstrip(":"):
        return None
    return {**parsed, "actions": actions[1:]}
