"""Read observed ticket and mail evidence."""

import json
import re
from datetime import date
from types import SimpleNamespace

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.interaction.tool_schemas import MAX_CHECKPOINTS
from personal_harness.desktop.workflows.correspondence.profile import (
    ADDRESS,
    LIST_HEADINGS,
    MAIL_HEADINGS,
    RECEIVED_AT,
    RECORD,
    TICKET_HEADINGS,
    fold,
)


def correspondence_list(frame):
    if not frame or frame.get("region") or not frame.get("size"):
        return None
    headers = sorted(
        (
            item
            for item in frame.get("labels", ())
            if 120 < item["center"][1] <= 238 and fold(item["text"]) in LIST_HEADINGS
        ),
        key=lambda item: item["center"][1],
        reverse=True,
    )
    if headers and (len(headers) == 1 or headers[0]["center"][1] - headers[1]["center"][1] > 16):
        return headers[0]
    return None


def aligned_rows(frame, heading):
    width, height = frame["size"]
    _, top = heading["center"]
    bottom = min(
        (
            item["center"][1]
            for item in frame.get("labels", ())
            if item["center"][1] > top + 80
            and fold(item["text"]) in {"thu da gui", "sent mail", "gui thu", "soan thu"}
        ),
        default=height - 28,
    )
    observed = [item for item in [*frame.get("labels", ()), *frame.get("controls", ())] if item.get("text")]
    anchors = [
        item
        for item in observed
        if top + 42 <= item["center"][1] < bottom
        and item["center"][0] < min(115, width // 7)
        and re.fullmatch(RECORD, item["text"].strip(" .|"))
    ]
    by_row = {}
    for item in anchors:
        record = item["text"].strip(" .|")
        previous = by_row.get(record)
        if previous is None or item["center"][0] < previous["center"][0]:
            by_row[record] = item
    leftmost = min((item["center"][0] for item in by_row.values()), default=0)
    for record, anchor in sorted(by_row.items(), key=lambda row: row[1]["center"][1]):
        x, y = anchor["center"]
        if x > leftmost + 18:
            continue
        if any(
            other["center"][0] <= x - 12 and abs(other["center"][1] - y) <= 6 for other in by_row.values()
        ):
            continue
        cells = [
            item["text"]
            for item in observed
            if item["center"][0] > x + 12 and abs(item["center"][1] - y) <= 6
        ]
        yield record, cells


def support_status_codes(frame):
    codes = {}
    for item in frame.get("labels", ()):
        text = item["text"]
        for match in re.finditer(r"\b([A-Z0-9]{2,4})(?=\s*(?:Đã\s*đóng|Đã\s*dóng|Đã\s*déng|Closed))", text):
            codes["closed"] = match[1]
        for match in re.finditer(r"\b([A-Z0-9]{2,4})\s+(?:Mở|Open)\b", text):
            codes["open"] = match[1]
    return codes


def support_ticket_detail(frame, records):
    if not frame or frame.get("region"):
        return None
    for item in frame.get("labels", ()):
        title = item["text"].strip("'’‘ .")
        if not 120 < item["center"][1] <= 238 or not (match := re.search(rf"\b({RECORD})$", title)):
            continue
        if match[1] in records and fold(title[: match.start()]) in {
            "yeu cau",
            "phieu yeu cau",
            "support request",
        }:
            return match[1]
    return None


def support_ticket_closed(frame, records, closed_code):
    record = support_ticket_detail(frame, records)
    labels = frame.get("labels", ())
    if record and any(fold(item["text"]) in {"trang thai da dong", "status closed"} for item in labels):
        return {record}
    if (
        not closed_code
        or not (heading := correspondence_list(frame))
        or fold(heading["text"]) not in TICKET_HEADINGS
    ):
        return set()
    code = fold(closed_code).replace("0", "o")
    return {
        record
        for record, cells in aligned_rows(frame, heading)
        if record in records and any(fold(value).replace("0", "o").split()[:1] == [code] for value in cells)
    }


def support_row_saved(frame, record, status_codes):
    heading = correspondence_list(frame)
    if not heading or not frame.get("ok") or not record:
        return False
    if not any(
        re.match(r"^(?:da|ba) luu 1 thay \w+", fold(item["text"])) for item in frame.get("labels", ())
    ):
        return False
    closed = set(support_ticket_closed(frame, {record}, status_codes.get("closed")))
    if record in closed:
        return True
    open_code = status_codes.get("open")
    if not open_code:
        return False
    for identity, cells in aligned_rows(frame, heading):
        if identity == record:
            return bool(cells) and not any(fold(value).split()[:1] == [fold(open_code)] for value in cells)
    return False


def observed_support_rows(frame):
    heading = correspondence_list(frame)
    if not heading or fold(heading["text"]) not in TICKET_HEADINGS:
        return {}
    states = {"mo", "mu", "open"}
    if code := support_status_codes(frame).get("open"):
        states.add(code.casefold())
    tickets = {}
    for record, cells in aligned_rows(frame, heading):
        if not any(fold(value).split()[:1] and fold(value).split()[0] in states for value in cells):
            continue
        customers = {
            match[1]
            for value in cells
            if "ho so hien" in fold(value)
            and (match := re.search(rf"\bcủa\s+({RECORD})\b", value, re.IGNORECASE))
        }
        if len(customers) != 1:
            continue
        ids = {
            match[1]
            for value in cells
            if (match := re.search(r"\bMST\s*[: ]\s*(\d{10}(?:-\d{3})?)\b", value, re.IGNORECASE))
        }
        tickets[record] = {
            "ticket": record,
            "customer": customers.pop(),
            "registration": ids.pop() if len(ids) == 1 else None,
        }
    return tickets


def observed_inbox_rows(frame, customer_ids):
    heading = correspondence_list(frame)
    if not heading or fold(heading["text"]) not in MAIL_HEADINGS or not customer_ids:
        return {}
    inbox = {}
    for record, cells in aligned_rows(frame, heading):
        if not any("cap nhat" in fold(cell) for cell in cells):
            continue
        customers = {
            identity for cell in cells for identity in re.findall(RECORD, cell) if identity in customer_ids
        }
        dates = {match.groups() for value in cells if (match := RECEIVED_AT.search(value))}
        if len(customers) != 1 or len(dates) != 1:
            continue
        stamp, clock = dates.pop()
        try:
            if len(stamp.split("-")[0]) == 4:
                day = date.fromisoformat(stamp)
            else:
                dd, mm, yyyy = map(int, re.split(r"[./-]", stamp))
                day = date(yyyy, mm, dd)
        except ValueError:
            continue
        customer = customers.pop()
        received = f"{day.isoformat()}T{clock}"
        emails = {email for value in cells for email in ADDRESS.findall(value)}
        entry = {
            "record": record,
            "customer": customer,
            "received": received,
            "sender": emails.pop() if len(emails) == 1 else None,
        }
        if customer not in inbox or received > inbox[customer]["received"]:
            inbox[customer] = entry
    return inbox


def visible_sent_replies(frame, inbox):
    if not frame.get("size") or frame.get("region") or not inbox:
        return {}
    labels = frame.get("labels", ())
    headings = [item["center"][1] for item in labels if fold(item["text"]) in {"thu da gui", "sent mail"}]
    if len(headings) != 1:
        return {}
    (y0,) = headings
    end = min(
        (
            item["center"][1]
            for item in labels
            if item["center"][1] > y0
            and fold(item["text"]) in {"gui thu", "soan thu", "compose", "send mail"}
        ),
        default=frame["size"][1] - 27,
    )
    cells = [item for item in labels if y0 + 10 < item["center"][1] < end]
    entries = {item["record"]: item for item in inbox.values()}
    replies = {}
    for cell in cells:
        records = set(re.findall(RECORD, cell["text"])) & entries.keys()
        if len(records) != 1:
            continue
        (record,) = records
        row = " | ".join(item["text"] for item in cells if abs(item["center"][1] - cell["center"][1]) <= 6)
        to = ADDRESS.findall(row)
        expected = entries[record].get("sender")
        if expected and expected.casefold() in {address.casefold() for address in to}:
            to = [expected]
        if len(to) == 1 and (not expected or to[0].casefold() == expected.casefold()):
            replies[record] = {"to": to[0], "readback": row[:280], "path": frame.get("path")}
    return replies


def observed_correspondence_visits(frame, ids):
    if not ids:
        return None
    heading = correspondence_list(frame)
    if heading is None:
        return None
    top = heading["center"][1] + 36
    region = [0, top, min(115, frame["size"][0] // 7), frame["size"][1] - top - 30]
    call = SimpleNamespace(
        name="inspect_visible_links",
        arguments=json.dumps(
            {
                "labels": list(ids)[:MAX_CHECKPOINTS],
                "region": region,
            }
        ),
    )
    return safe_correspondence_reads(call, frame)


def safe_correspondence_reads(call, frame):
    """Turn consecutive requested record reads into visits that return to the same list."""
    heading = correspondence_list(frame)
    if heading is None:
        return None
    try:
        options = json.loads(call.arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict):
        return None
    if call.name == "inspect_visible_links":
        values = options.get("labels")
        if options.get("tab_index") or not isinstance(values, list):
            return None
        search_region = options.get("region")
        scroll = len(values) == 1 and options.get("scroll_detail") is True
    elif call.name == "view_remote_screen" and options.keys() <= {"actions", "delay_ms"}:
        actions = remote_action_list(options.get("actions"))
        if not actions or not all(valid_action(action) for action in actions):
            return None
        if len(actions) == 1 and actions[0]["type"] == "visit_links":
            return None
        reads = [action for action in actions if action["type"] not in ("capture", "wait")]
        if len(reads) < 2 or any(action["type"] != "click_link" or "region" in action for action in reads):
            return None
        values = [action["text"] for action in reads]
        search_region = None
        scroll = False
    else:
        return None
    if (
        not 1 <= len(values) <= MAX_CHECKPOINTS
        or not all(isinstance(value, str) and re.fullmatch(RECORD, value) for value in values)
        or len(values) != len(set(values))
    ):
        return None
    width, height = frame["size"]
    _, y = heading["center"]
    header_region = [0, max(119, y - 18), min(width, 600), min(height - y, 36)]
    visit = {
        "type": "visit_links",
        "text": heading["text"].strip("'’‘ ."),
        "values": values,
        "verify_records": True,
        "return_region": header_region,
    }
    if search_region:
        visit["region"] = search_region
    if scroll:
        visit["scroll_detail"] = True
    return {"actions": [visit], **({"delay_ms": options["delay_ms"]} if "delay_ms" in options else {})}


def remember_correspondence_frames(frames, frame):
    if not frame.get("path") or frame.get("region"):
        return
    titles = [
        match[1]
        for item in frame.get("labels", ())
        if 120 < item["center"][1] <= 238
        and (match := re.search(rf"\b({RECORD})[. ]*$", item["text"], re.IGNORECASE))
        and fold(item["text"][: match.start()]) in {"thu", "yeu cau", "phieu yeu cau", "message", "ticket"}
    ]
    if len(titles) == 1:
        record = titles[0].upper()
        rows = [item for item in frame["labels"] if 120 < item["center"][1] < frame.get("taskbar_top", 690)]
        ordered = sorted(rows, key=lambda item: (item["center"][1] // 7, item["center"][0]))
        text = " | ".join(item["text"] for item in ordered)
        if len(text) > 1080:
            text = text[:365].rsplit(" | ", 1)[0] + " | … | " + text[-680:].split(" | ", 1)[-1]
        certificate_seen = any("giay chung nhan dang ky doanh nghiep" in fold(item["text"]) for item in rows)
        heading_y = min(item["center"][1] for item in rows if record in item["text"].upper())
        addresses = {
            email
            for item in rows
            if heading_y + 24 <= item["center"][1] < heading_y + 105
            for email in ADDRESS.findall(item["text"])
        }
        senders = {
            email
            for item in rows
            if heading_y + 24 <= item["center"][1] < heading_y + 105 and fold(item["text"]).startswith("tu ")
            for email in ADDRESS.findall(
                re.split(r"·|\bĐến\s*:", item["text"], maxsplit=1, flags=re.IGNORECASE)[0]
            )
        }
        previous = frames.get(record)
        if not previous or certificate_seen or not previous.get("certificate_seen"):
            sender = (
                next(iter(senders))
                if len(senders) == 1
                else next(iter(addresses))
                if len(addresses) == 1
                else None
            )
            frames[record] = {
                "record": record,
                "path": frame["path"],
                "ocr": text,
                "certificate_seen": certificate_seen,
                "sender": sender,
            }
            if address := frame.get("certificate_preview", {}).get("address_excerpt"):
                frames[record]["address_excerpt"] = address


def correspondence_ready(tickets, inbox, evidence):
    return bool(tickets) and all(
        (mail := inbox.get(item["customer"]))
        and evidence.get(mail["record"], {}).get("certificate_seen")
        and (item["registration"] or record in evidence)
        for record, item in tickets.items()
    )


def correspondence_report_images(inbox, evidence, previews):
    images = []
    for mail in inbox.values():
        record = mail["record"]
        path = evidence.get(record, {}).get("path")
        if path in previews:
            images.extend([{"type": "text", "text": f"Giấy chứng nhận từ thư {record}"}, previews[path]])
        if len(images) == MAX_CHECKPOINTS * 2:
            break
    return images
