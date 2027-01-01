"""Project filtered purchase rows from complete PDF text."""

import re
from dataclasses import dataclass
from datetime import date

PURCHASE_HEADER = re.compile(r"mã\s+tên hàng\s+số lượng\s+ngày mua\s+thành tiền(?:\s*\(đ\))?", re.IGNORECASE)
PURCHASE_ROW = re.compile(
    r"(?P<code>[\w.-]+)\s+(?P<name>\S.*?)\s+(?P<quantity>[0-9]+)\s+"
    r"(?P<day>[0-9]{2})/(?P<month>[0-9]{2})/(?P<year>[0-9]{4})\s+"
    r"(?P<amount>[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)\s*đ?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _PurchaseFilter:
    month: int
    year: int
    minimum_quantity: int


@dataclass(frozen=True, slots=True)
class _PurchaseRow:
    code: str
    name: str
    quantity: int
    purchase_date: date
    amount: int


def filtered_purchase_table(instruction: str, document: dict) -> list[tuple[str, str, int]] | None:
    """Return the projected rows only when the complete table and request are unambiguous."""
    selection = _purchase_filter(instruction)
    if selection is None or not _complete_purchase_document(document):
        return None
    rows = _purchase_rows(document["lines"], document["page_count"])
    if rows is None:
        return None
    return [
        (row.code, row.name, row.amount)
        for row in rows
        if (row.purchase_date.year, row.purchase_date.month) == (selection.year, selection.month)
        and row.quantity >= selection.minimum_quantity
    ]


def _purchase_filter(instruction: str) -> _PurchaseFilter | None:
    request = instruction.casefold()
    selection = re.search(
        r"lọc các dòng thỏa cả hai điều kiện\s*:\s*ngày mua trong tháng\s+(\d{1,2})/(\d{4})"
        r"\s+và số lượng từ\s+(\d+)\s+trở lên(?:\s*\(cột số lượng\))?\s*\.",
        request,
    )
    if not (
        selection
        and re.search(r"\bmỗi dòng một mặt hàng theo khuôn\s+`ma,ten,gia`", request)
        and re.search(r"`ma` là mã hàng,\s*`ten` là tên hàng", request)
        and re.search(r"`gia` là số nguyên ở cột thành tiền", request)
        and re.search(r"\bkhông cần dòng tiêu đề\b", request)
    ):
        return None
    month, year, minimum = map(int, selection.groups())
    if 1 <= month <= 12 and year > 0:
        return _PurchaseFilter(month, year, minimum)
    return None


def _complete_purchase_document(document: dict) -> bool:
    pages = document.get("page_count")
    lines = document.get("lines")
    return (
        document.get("ok") is True
        and document.get("format") == "pdf"
        and not document.get("ocr")
        and document.get("page") == document.get("start_line") == document.get("start_column") == 1
        and type(pages) is int and pages > 0 and document.get("end_page") == pages
        and not any(document.get(key) for key in ("next_line", "next_column", "next_page", "truncated_lines"))
        and isinstance(lines, (list, tuple)) and all(isinstance(line, str) for line in lines)
    )


def _purchase_rows(lines: list[str] | tuple[str, ...], page_count: int) -> list[_PurchaseRow] | None:
    rows, seen_headers = [], 0
    active = False
    title = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if PURCHASE_HEADER.fullmatch(line):
            seen_headers += 1
            active = True
        elif active:
            if line == title:
                active = False
                continue
            if not (record := PURCHASE_ROW.fullmatch(line)):
                return None
            try:
                rows.append(_purchase_row(record))
            except ValueError:
                return None
        elif not seen_headers and title is None:
            title = line
        else:
            return None
    if not active or not rows or seen_headers != page_count:
        return None
    return rows


def _purchase_row(record: re.Match[str]) -> _PurchaseRow:
    return _PurchaseRow(
        record["code"], record["name"], int(record["quantity"]),
        date(int(record["year"]), int(record["month"]), int(record["day"])),
        int(record["amount"].replace(".", "")),
    )
