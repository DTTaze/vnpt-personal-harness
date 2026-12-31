"""Reconstruct approval reports from confirmed desktop records."""

import re

from personal_harness.desktop.workflows.confirmations import (
    _decision_state,
    _fold_confirmation,
    confirmation_preview_summary,
)

APPROVAL_REPORT_EXISTS_MARKER = "HARNESS_APPROVAL_REPORT_EXISTS"
APPROVAL_REPORT_RESTORED_MARKER = "HARNESS_APPROVAL_SCOPE_RESTORED"


def approval_report_department(instruction):
    names = {
        _fold_confirmation(text)
        for text in re.findall(r"\*\*([^*\n]+)\*\*", instruction)
        if re.fullmatch(r"(?:phong|ban|bo phan|department) .+", _fold_confirmation(text))
    }
    return names.pop() if len(names) == 1 else None


def _voucher_title(labels):
    titles = [
        (found[1].upper(), item["center"][1])
        for item in labels
        if 100 <= item["center"][1] <= 225
        and (
            found := re.fullmatch(
                r"phieu chi ([a-z][a-z0-9]{0,9}-[0-9]{2,16})", _fold_confirmation(item["text"])
            )
        )
    ]
    return titles[0] if len(titles) == 1 else None


def _voucher_amount(labels, top):
    captions = [
        (item, found[1])
        for item in labels
        if top < item["center"][1] < 690
        and (found := re.match(r"^so tie(?:n)?\b\s*:?[ \t]*(.*)", _fold_confirmation(item["text"])))
    ]
    totals, later = set(), set()
    for label, rest in captions:
        x, y = label["center"]
        adjacent = [
            item["text"]
            for item in labels
            if 0 < item["center"][0] - x <= 420 and abs(item["center"][1] - y) <= 5
        ]
        for text in (rest, *adjacent):
            if amount := re.match(
                r"^([0-9]{1,3}(?P<sep>[.,])[0-9]{3}(?:(?P=sep)[0-9]{3})*|[0-9]+)"
                r"(?![0-9.,][0-9]|\d)(?=\s|[.]?$)",
                text.strip(),
            ):
                (totals if y <= top + 165 else later).add(int(re.sub(r"[^0-9]", "", amount[1])))
    candidates = totals or later
    return candidates.pop() if len(candidates) == 1 else None


def remember_approval_detail(details, frame, department):
    if frame.get("region") or not frame.get("ok"):
        return None
    labels = frame.get("labels", ())
    if not (title := _voucher_title(labels)):
        return None
    record, y = title
    if not any(
        y < item["center"][1] <= y + 260
        and re.match(
            r"(?:ph[oa]ng ban:\s*)?" + re.escape(department) + r"(?:\s*-|\s*$)",
            _fold_confirmation(item["text"]).rstrip("."),
        )
        for item in labels
    ):
        return None
    if (amount := _voucher_amount(labels, y)) is not None:
        details[record] = amount
    return record


def _active_voucher_records(details, frame):
    address = " ".join(
        item["text"] for item in (frame or {}).get("labels", ()) if 48 <= item["center"][1] <= 78
    )
    return {
        record
        for record in details
        if re.search(r"(?<![\w-])" + re.escape(record) + r"(?![\w-])", address, re.IGNORECASE)
    }


def attempted_approval_records(details, before, after, actions):
    """Return the voucher edited by a batch, or None when its scope cannot be verified."""
    read_only = {"capture", "wait", "scroll", "switch_tab", "find_text", "return_to_start"}
    navigation_keys = {
        ("end",),
        ("home",),
        ("pageup",),
        ("pagedown",),
        ("alt", "left"),
        ("ctrl", "-"),
        ("ctrl", "+"),
        ("ctrl", "0"),
    }
    navigation_links = {"phieu chi", "danh sach", "quy che duyet", "quy che duyet phieu chi"}
    edits = []
    navigated = False
    for action in actions:
        kind = action["type"]
        if (
            kind in read_only
            or kind == "key"
            and tuple(key.lower() for key in action["keys"]) in navigation_keys
        ):
            navigated |= (
                kind in {"switch_tab", "return_to_start"}
                or kind == "key"
                and action["keys"][0].lower() == "alt"
            )
            continue
        if kind == "click_link":
            text = _fold_confirmation(action["text"]).strip(" [|.")
            if text in navigation_links or re.fullmatch(r"[a-z][a-z0-9]{0,9}-\d{2,16}", text):
                navigated = True
                continue
        edits.append(kind)
    if not edits:
        return set()
    active = _active_voucher_records(details, before)
    if (
        not navigated
        and len(active) == 1
        and active == _active_voucher_records(details, after)
        and all(
            kind in {"click", "click_label", "click_control", "fill", "fill_label", "choose_option"}
            for kind in edits
        )
        and sum(kind.startswith("click") for kind in edits) <= 1
    ):
        return active
    return None


def final_approval_confirmation(frame, actions, details, confirmed):
    if not frame.get("ok") or any(not isinstance(action, dict) or "type" not in action for action in actions):
        return None
    preview = confirmation_preview_summary(frame, confirmed)
    if (
        not preview
        or preview["already_saved"]
        or preview["decision"] != "approved"
        or preview["record"] not in details
    ):
        return None
    meaningful = [action for action in actions if action["type"] not in {"wait", "capture"}]
    if len(meaningful) != 1 or meaningful[0]["type"] not in {"click", "click_control", "click_label"}:
        return None
    labels = [_fold_confirmation(click.get("text", "")) for click in frame.get("resolved_clicks", ())]
    if len(labels) != 1 or labels[0] not in {"duyet", "duyet phieu", "approve", "approve voucher"}:
        return None
    x, y = preview["confirm_center"]
    return {"type": "click", "x": x, "y": y}


def _table_approval_readback(details, saved, before, after, actions):
    before_labels = before.get("labels", ())
    labels = after.get("labels", ())
    legend = " ".join(_fold_confirmation(item["text"]) for item in (*before_labels, *labels))
    if before.get("approval_table_legend") or re.search(r"\bd{1,2}\s*(?:da|ba) duyet\b", legend):
        after["approval_table_legend"] = True

    clicks = [_fold_confirmation(item.get("text", "")) for item in after.get("resolved_clicks", ())]
    saves = [index for index, text in enumerate(clicks) if re.fullmatch(r"luu(?:\s*\(\d+[)}])?", text)]
    title = _voucher_title(labels)
    if not saves:
        if title is None and (pending := before.get("approval_table_rejection")):
            record, reason = pending
            if _rejected_voucher_row(after, record) == reason:
                saved[record] = ("rejected", reason)
        return
    if len(saves) != 1:
        return
    active = _active_voucher_records(details, before)
    if len(active) != 1:
        return
    (record,) = active
    if title is None:
        if reason := _rejected_voucher_row(after, record):
            saved[record] = ("rejected", reason)
        return
    if title[0] != record or not any(
        title[1] < item["center"][1] <= title[1] + 110
        and re.search(r"\b(?:da|ba) luu 1 thay doi\b", _fold_confirmation(item["text"]))
        for item in labels
    ):
        return
    choices = {text for text in clicks[: saves[0]] if text in {"dd", "tc"}}
    chosen = {
        _fold_confirmation(action.get("text", "")) for action in actions if action["type"] == "choose_option"
    }
    if choices == {"dd"} and chosen == choices and after.get("approval_table_legend"):
        saved[record] = ("approved", details[record])
    elif choices == {"tc"} and chosen == choices:
        reasons = {
            value
            for action in actions
            if action["type"] in {"fill", "fill_label"}
            for value in action["values"]
            if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", value)
        }
        if len(reasons) == 1:
            after["approval_table_rejection"] = [record, reasons.pop()]


def _rejected_voucher_row(frame, record):
    reasons = set()
    for match in frame.get("task_label_matches", ()):
        cells = match.get("same_row") or ()
        if not cells or cells[0]["text"].strip(" [|.") != record:
            continue
        values = [cell["text"].strip(" [|.,") for cell in cells]
        if any(_fold_confirmation(value).removesuffix(" v") == "tc" for value in values):
            reasons.update(value for value in values if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", value))
    return reasons.pop() if len(reasons) == 1 else None


def approval_report_readback(details, saved, before, after, actions, confirmed):
    """Use persisted UI readback for voucher status, reason and approved total."""
    if after.get("region") or not after.get("ok"):
        return
    if record := after.get("confirmed_desktop_record"):
        if record not in details or record not in confirmed:
            return
        status = _decision_state(confirmed[record][1].partition(":")[2])
        reasons = {
            reason[1].upper()
            for item in after.get("labels", ())
            if 100 <= item["center"][1] <= 425
            if (
                reason := re.search(
                    r"\bma ly do:\s*([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b", _fold_confirmation(item["text"])
                )
            )
        }
        if status == "approved":
            saved[record] = (status, details[record])
        elif status == "rejected" and len(reasons) == 1:
            saved[record] = (status, reasons.pop())
        return
    if before and (title := _voucher_title(after.get("labels", ()))) and title[0] in details:
        record, y = title
        address = " ".join(
            label["text"] for label in before.get("labels", ()) if 48 <= label["center"][1] <= 78
        )
        decisions = {
            "duyet phieu": "approved",
            "tu choi phieu": "rejected",
            "tw choi phieu": "rejected",
            "khong duyet": "rejected",
        }
        previous_pending = any(
            _fold_confirmation(label["text"]).startswith("trang thai hien tai: cho duyet")
            for label in before.get("labels", ())
        )
        if previous_pending and re.search(
            r"(?<![\w-])" + re.escape(record) + r"(?![\w-])", address, re.IGNORECASE
        ):
            state = [
                label["text"].partition(":")[2].strip()
                for label in after.get("labels", ())
                if y < label["center"][1] <= y + 180
                and _fold_confirmation(label["text"]).startswith("trang thai hien tai:")
            ]
            choices = {
                decisions[text]
                for item in after.get("resolved_clicks", ())
                if (text := _fold_confirmation(item.get("text", ""))) in decisions
            }
            for action in actions:
                if action["type"] == "click":
                    choices.update(
                        decisions[text]
                        for label in before.get("labels", ())
                        if abs(label["center"][0] - action["x"]) <= 22
                        and abs(label["center"][1] - action["y"]) <= 8
                        and (text := _fold_confirmation(label["text"])) in decisions
                    )
            if len(state) == 1:
                status = _decision_state(state[0])
                if choices == {status} and status == "approved":
                    saved[record] = (status, details[record])
                elif status == "rejected" and (
                    reason := re.search(
                        r"\bma ly do:\s*([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b", _fold_confirmation(state[0])
                    )
                ):
                    interactions = [action for action in actions if action["type"] not in {"capture", "wait"}]
                    filled_then_clicked = (
                        len(interactions) == 2
                        and interactions[0]["type"] in {"fill", "fill_label"}
                        and interactions[0]["values"] == [reason[1].upper()]
                        and interactions[1]["type"] == "click"
                        and after.get("actions_applied") == len(actions)
                    )
                    if choices == {status} or not choices and filled_then_clicked:
                        saved[record] = (status, reason[1].upper())
    _table_approval_readback(details, saved, before or {}, after, actions)


def approval_checkpoint_report(saved):
    amounts = {record: value for record, (status, value) in saved.items() if status == "approved"}
    return {
        "da_duyet": list(amounts),
        "tu_choi": {record: value for record, (status, value) in saved.items() if status == "rejected"},
        "tong_tien_duyet": sum(amounts.values()),
    }


def approval_checkpoint_script(path, report, previous):
    return (
        "import json\nfrom pathlib import Path\n"
        f"path = Path({path!r})\n"
        "if path.is_file():\n"
        "    try:\n"
        '        current = json.loads(path.read_text(encoding="utf-8-sig"))\n'
        "    except (OSError, ValueError):\n"
        "        current = None\n"
        f"    if current is not None and current != {previous!r}:\n"
        f'        print("{APPROVAL_REPORT_EXISTS_MARKER}")\n'
        "        raise SystemExit(0)\n"
        f"result = {report!r}"
    )


def approval_report_cleanup_script(path, report):
    return (
        "import json\nfrom pathlib import Path\n"
        f'current = json.loads(Path({path!r}).read_text(encoding="utf-8-sig"))\n'
        f"checkpoint = {report!r}\n"
        "if (not isinstance(current, dict) or current.keys() != checkpoint.keys()\n"
        '        or not isinstance(current["da_duyet"], list) or not isinstance(current["tu_choi"], dict)\n'
        '        or not all(isinstance(code, str) for code in current["da_duyet"])\n'
        '        or not all(isinstance(reason, str) for reason in current["tu_choi"].values())\n'
        '        or not set(checkpoint["da_duyet"]) <= set(current["da_duyet"])\n'
        '        or not checkpoint["tu_choi"].items() <= current["tu_choi"].items()\n'
        '        or set(current["da_duyet"]) & checkpoint["tu_choi"].keys()\n'
        '        or set(checkpoint["da_duyet"]) & current["tu_choi"].keys()\n'
        '        or (set(current["da_duyet"]) == set(checkpoint["da_duyet"])\n'
        '            and current["tu_choi"].keys() == checkpoint["tu_choi"].keys())):\n'
        "    raise SystemExit(0)\n"
        "result = checkpoint\n"
        f'print("{APPROVAL_REPORT_RESTORED_MARKER}")'
    )
