"""Collect the visible customer, queue and credit source data."""

import re
from datetime import date

from personal_harness.desktop.workflows.credit.ledger import IDENTIFIER, words

MONEY = r"(?<![\d.-])(?:\d{1,3}(?:\.\d{3})+|\d+)(?![\d.-])"


STATUS_LABEL = re.compile(r"^(?:tinh trang|tr[a-z]{2,7} thai|status)(?:\s*:|$)")


def quoted_pending_status(instruction):
    phrases = re.findall(r'["“]([^"”\r\n]{5,72})["”]', instruction)
    statuses = {words(text) for text in phrases if re.match(r"(?:cho|pending|awaiting) ", words(text))}
    return statuses.pop() if len(statuses) == 1 else None


def credit_customer_heading(frame):
    if not frame.get("ok") or frame.get("region"):
        return None
    labels = frame.get("labels", ())
    headings = [
        item
        for item in labels
        if 100 <= item["center"][1] <= 245
        and re.fullmatch(r"khach hang [a-z][a-z0-9]{0,9}-[0-9]{2,16}", words(item["text"]))
    ]
    if len(headings) == 1 and any("han muc" in words(item["text"]) for item in labels):
        return headings[0]
    return None


def customer_reference_batch(frame):
    if not (heading := credit_customer_heading(frame)):
        return None
    customer = heading["text"].split()[-1]
    actions = {"type": "visit_links", "text": heading["text"]}
    for link in frame.get("link_labels", ()):
        if all(text in words(link["text"]) for text in ("hoa don cua khach", "khoan thu cua khach")):
            actions["values"] = ["Hóa đơn của khách", "Khoản thu của khách"]
            return customer, {"actions": [actions]}

    field_labels = [
        item
        for item in frame.get("controls", ())
        if abs(item["center"][1] - heading["center"][1]) <= 8
        and item["center"][0] > heading["center"][0] + 100
    ]
    invoice = [item for item in field_labels if words(item.get("text", "")) == "hoa don"]
    receipts = [item for item in field_labels if words(item.get("text", "")) == "khoan thu"]
    if len(invoice) != 1 or len(receipts) != 1:
        return None
    left = min(invoice[0]["bounds"][0], receipts[0]["bounds"][0])
    top = min(invoice[0]["bounds"][1], receipts[0]["bounds"][1])
    right = max(invoice[0]["bounds"][2], receipts[0]["bounds"][2])
    bottom = max(invoice[0]["bounds"][3], receipts[0]["bounds"][3])
    actions.update(values=["Hóa đơn", "Khoản thu"], region=[left, top, right - left, bottom - top])
    return customer, {"actions": [actions]}


def _visible_money(text):
    without_dates = re.sub(r"\b\d{2}[-/]\d{2}[-/]\d{4}\b", "", text)
    found = re.findall(MONEY, without_dates)
    return int(found[0].replace(".", "")) if len(found) == 1 else None


def _visible_due_date(text):
    match = re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})\.?", text.strip())
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def pending_credit_orders(frame, status):
    labels = frame.get("labels", ())
    headers = [
        item["center"] for item in labels if words(item["text"]).rstrip(".:") in {"so don", "order number"}
    ]
    if len(headers) != 1:
        return []
    header_x, header_y = headers[0]
    identifiers = {
        link["text"]: link.get("row_y", link["center"][1])
        for link in frame.get("link_labels", ())
        if re.fullmatch(IDENTIFIER, link["text"])
        and abs(link["center"][0] - header_x) <= 58
        and link["center"][1] >= header_y + 13
    }
    visible_status = words(status)
    suffix = visible_status.partition(" ")[2]
    orders = []
    for identity, y in identifiers.items():
        row = [item for item in labels if abs(item["center"][1] - y) <= 6]
        states = {words(item["text"]) for item in row}
        if not any(
            visible_status in state or len(suffix.split()) >= 2 and suffix in state for state in states
        ):
            continue
        moments = [
            (date_text, clock_text, item["center"][0])
            for item in row
            for date_text, clock_text in re.findall(
                r"\b(\d{2}[-/]\d{2}[-/]\d{4})\s+(\d{2}:\d{2})\b", item["text"]
            )
        ]
        if len(moments) != 1 or not (ordered_on := _visible_due_date(moments[0][0])):
            continue
        amounts = {
            value
            for item in row
            if item["center"][0] > moments[0][2]
            and re.search(r"\d\.\d{3}", item["text"])
            and (value := _visible_money(item["text"])) is not None
        }
        if len(amounts) != 1:
            continue
        terms = [value for value in states if "ban chiu" in value or "tra truoc" in value]
        customers = {
            key
            for item in labels
            if abs(item["center"][1] - y) <= 6
            for key in re.findall(r"\((" + IDENTIFIER + r")\)", item["text"])
        }
        entry = {"id": identity, "ordered_at": f"{ordered_on}T{moments[0][1]}", "amount": amounts.pop()}
        if len(customers) == 1:
            entry["customer"] = customers.pop()
        if len(terms) == 1:
            entry["prepaid"] = "tra truoc" in terms[0]
        orders.append(entry)
    return sorted(orders, key=lambda order: order["ordered_at"])


def next_credit_order_link(frame, status, known, saved):
    """Find the first unfinished order on a currently visible, verified pending list."""
    if not frame.get("ok") or frame.get("region"):
        return None
    waiting = {entry["id"] for entry in pending_credit_orders(frame, status) if entry["id"] in known}
    expected = min(
        (entry for record, entry in known.items() if record not in saved),
        key=lambda entry: entry["ordered_at"],
        default=None,
    )
    if expected is None or expected["id"] not in waiting:
        return None
    matches = [link["center"] for link in frame.get("link_labels", ()) if link["text"] == expected["id"]]
    if len(matches) == 1:
        return expected["id"], {"type": "click", "x": matches[0][0], "y": matches[0][1]}
    return None


def observed_order_heading(labels):
    top = [item for item in labels if item["center"][1] <= 235]
    headings = {
        item["text"].split()[-1]
        for item in top
        if re.fullmatch(
            r"(?:don ban(?: chiu)?|sales order|order) [a-z][a-z0-9]{0,9}-\d{2,16}", words(item["text"])
        )
    }
    if not headings:
        for item in top:
            if not re.fullmatch(r"(?:don ban(?: chi\w*)?|sales order|order)", words(item["text"])):
                continue
            x, y = item["center"]
            headings.update(
                cell["text"]
                for cell in top
                if abs(cell["center"][1] - y) <= 5
                and 0 < cell["center"][0] - x <= 300
                and re.fullmatch(IDENTIFIER, cell["text"])
            )
    return headings.pop() if len(headings) == 1 else None


def observed_credit_order(frame, customer, *, observed_orders=None):
    if not frame or frame.get("region") or frame.get("ok") is False:
        return None
    labels = [item for item in frame.get("labels", ()) if 100 <= item["center"][1] <= 450]
    record = observed_order_heading(labels)
    if not record:
        return None
    customer_match = re.compile(r"(?<![\w-])" + re.escape(customer) + r"(?![\w-])")
    if any(customer_match.search(item["text"]) for item in labels):
        return record
    pending = (observed_orders or {}).get(record, {})
    if pending.get("customer") == customer and observed_order_customer(frame) is None:
        return record
    return None


def observed_order_customer(frame):
    if not frame.get("ok") or frame.get("region"):
        return None
    labels = [item for item in frame.get("labels", ()) if 100 <= item["center"][1] <= 450]
    record = observed_order_heading(labels)
    if not record:
        return None
    customers = set()
    for label in labels:
        if not re.match(r"^(?:khach hang|customer)(?:\s*:|$)", words(label["text"])):
            continue
        x, y = label["center"]
        customers.update(
            customer
            for cell in labels
            if abs(cell["center"][1] - y) <= 5 and cell["center"][0] >= x
            for customer in re.findall(r"(?<![\w-])(" + IDENTIFIER + r")(?=\))", cell["text"])
        )
    return (record, customers.pop()) if len(customers) == 1 else None


def pending_customer_link(frame, status, observed_orders, saved):
    identity = observed_order_customer(frame)
    if identity is None:
        return None
    record, customer = identity
    order = observed_orders.get(record)
    if order is None or record in saved or order.get("customer", customer) != customer:
        return None
    statuses = [
        item
        for item in frame.get("labels", ())
        if 160 <= item["center"][1] <= 445 and STATUS_LABEL.match(words(item["text"]))
    ]
    if len(statuses) != 1:
        return None
    (state,) = statuses
    x, y = state["center"]
    labels = [
        state["text"].partition(":")[2],
        *(
            item["text"]
            for item in frame["labels"]
            if 0 < item["center"][0] - x <= 550 and abs(item["center"][1] - y) <= 5
        ),
    ]
    pending = words(status)
    suffix = pending.partition(" ")[2]
    if any(observed_final_status(text) for text in labels) or not any(
        pending in words(text) or len(suffix.split()) >= 2 and suffix in words(text) for text in labels
    ):
        return None
    customer_row = [
        item
        for item in frame["labels"]
        if 100 <= item["center"][1] <= 450
        and re.match(r"^(?:khach hang|customer)(?:\s*:|$)", words(item["text"]))
    ]
    if len(customer_row) != 1:
        return None
    x, y = customer_row[0]["center"]
    pattern = re.compile(r"(?<![\w-])" + re.escape(customer) + r"\)")
    links = [
        item["center"]
        for item in frame.get("link_labels", ())
        if item["center"][0] >= x and abs(item["center"][1] - y) <= 5 and pattern.search(item["text"])
    ]
    if len(links) == 1:
        return record, customer, {"type": "click", "x": links[0][0], "y": links[0][1]}
    return None


def visible_customer_limit(frame):
    labels = frame.get("labels", ())
    for item in labels:
        text = words(item["text"])
        if "han muc cong no" not in text:
            continue
        tail = text.partition("han muc cong no")[2]
        if (amount := _visible_money(tail)) is not None:
            return amount
        x, y = item["center"]
        values = [
            amount
            for cell in labels
            if abs(cell["center"][1] - y) <= 5
            and 20 <= cell["center"][0] - x <= 410
            and (amount := _visible_money(cell["text"])) is not None
        ]
        if len(values) == 1:
            return values[0]
    return None


def _table_rows(frame, customer, header_names):
    labels = [
        label for label in frame.get("labels", ()) if 88 <= label["center"][1] < frame.get("taskbar_top", 692)
    ]
    if not any(
        re.search(r"(?<![\w-])" + re.escape(customer) + r"(?![\w-])", item["text"]) for item in labels
    ):
        return None
    found_count = set()
    for item in labels:
        label = words(item["text"])
        if count := re.search(r"\b(\d+)\s+dong\b.*?trang\s*1\s*/\s*1\b", label):
            found_count.add(int(count[1]))
        if (count := re.search("\\bhien\\s+(\\d+)\\s*/\\s*(\\d+)\\b", label)) and count[1] == count[2]:
            found_count.add(int(count[1]))
    if len(found_count) != 1:
        return None
    headers = []
    for name in header_names:
        matches = [item for item in labels if name.fullmatch(words(item["text"]).rstrip(".:"))]
        if len(matches) != 1:
            return None
        headers.append(matches[0]["center"])
    footer = max(center[1] for center in headers)
    if footer - min(center[1] for center in headers) > 24:
        return None
    columns = [center[0] for center in headers]
    anchors = [
        item
        for item in labels
        if re.fullmatch(IDENTIFIER, item["text"])
        and item["center"][1] > footer + 10
        and abs(item["center"][0] - columns[0]) <= 58
    ]
    if len(anchors) != found_count.pop() or len({item["text"] for item in anchors}) != len(anchors):
        return None
    anchors.sort(key=lambda item: item["center"][1])
    return columns, anchors, labels


def visible_credit_sources(customer, invoice_frame, receipt_frame):
    """Read complete visible invoices and one-to-one receipt allocations when OCR makes them unambiguous."""
    invoice_headers = tuple(map(re.compile, (r"so hoa don", r"han thanh toan")))
    receipt_headers = tuple(map(re.compile, (r"so (?:phieu(?: thu)?|pl)", r"so tien")))
    invoice_table = _table_rows(invoice_frame, customer, invoice_headers)
    receipt_table = _table_rows(receipt_frame, customer, receipt_headers)
    if invoice_table is None or receipt_table is None:
        return None
    invoice_columns, invoice_ids, invoice_labels = invoice_table
    invoices = []
    for item in invoice_ids:
        y = item["center"][1]
        row = [cell for cell in invoice_labels if abs(cell["center"][1] - y) <= 6]
        due = [
            value
            for cell in row
            if abs(cell["center"][0] - invoice_columns[1]) <= 65
            and (value := _visible_due_date(cell["text"]))
        ]
        amounts = [
            value
            for cell in row
            if cell["center"][0] > invoice_columns[1] + 75
            and (value := _visible_money(cell["text"])) is not None
        ]
        if len(due) != 1 or len(amounts) != 1:
            return None
        invoices.append({"id": item["text"], "due": due[0], "amount": amounts[0]})
    all_invoices = {item["id"] for item in invoices}
    receipt_columns, receipt_ids, receipt_labels = receipt_table
    allocations = []
    for index, item in enumerate(receipt_ids):
        y = item["center"][1]
        # Receipt allocation cells may wrap an invoice reference and its amount onto two lines.
        limit = (
            min(y + 34, receipt_ids[index + 1]["center"][1] - 8) if index + 1 < len(receipt_ids) else y + 34
        )
        row = [cell for cell in receipt_labels if y - 15 < cell["center"][1] < limit]
        statuses = [words(cell["text"]) for cell in row if cell["center"][0] > receipt_columns[1] + 150]
        if not any("da ghi nhan" in status for status in statuses):
            return None
        invoice_cells = [
            (cell, invoice)
            for cell in row
            if cell["center"][0] > receipt_columns[1] + 120
            for invoice in re.findall(IDENTIFIER, cell["text"])
            if invoice in all_invoices
        ]
        if len(invoice_cells) != 1:
            return None
        invoice_cell, invoice_id = invoice_cells[0]
        cells = [cell["text"] for cell in row if abs(cell["center"][0] - invoice_cell["center"][0]) <= 60]
        allocation = " ".join(cells)
        amount = _visible_money(re.sub(IDENTIFIER, "", allocation))
        totals = [
            value
            for cell in row
            if abs(cell["center"][0] - receipt_columns[1]) <= 66
            and (value := _visible_money(cell["text"])) is not None
        ]
        if amount is None or totals != [amount]:
            return None
        allocations.append({"receipt": item["text"], "invoice": invoice_id, "amount": amount})
    return {"invoices": invoices, "allocations": allocations}


def observed_final_status(text):
    status = re.sub(r"^(?:[x×✕✓✔]|[.)])\s+", "", words(text))
    if re.match(r"(?:da duyet|ba duyet|approved)\b", status):
        return "approved"
    if re.match(r"(?:(?:da |ba )?(?:tu choi|tir choi|khong duyet)|rejected)\b", status):
        return "rejected"
    return None
