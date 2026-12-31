"""Build tabular outputs from observed document records."""

import json
import re
import shlex
import unicodedata
from collections import Counter
from datetime import date

from personal_harness.tools.reader_program.runner import READER_PROGRAM

PURCHASE_HEADER = re.compile(r"mã\s+tên hàng\s+số lượng\s+ngày mua\s+thành tiền(?:\s*\(đ\))?", re.IGNORECASE)
PURCHASE_ROW = re.compile(
    r"(?P<code>[\w.-]+)\s+(?P<name>\S.*?)\s+(?P<quantity>[0-9]+)\s+"
    r"(?P<day>[0-9]{2})/(?P<month>[0-9]{2})/(?P<year>[0-9]{4})\s+"
    r"(?P<amount>[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)\s*đ?",
    re.IGNORECASE,
)
RECEIPT_ADDRESS_SUFFIX = re.compile(
    r"\s+\((?:địa chỉ\s*:\s*[^()]+|(?:số\s+)?[0-9]+[A-Z]?(?:[/\-][0-9]+[A-Z]?)*\s+[^(),]+,\s*[^()]+)\)\s*$",
    re.IGNORECASE,
)


def filtered_purchase_table(instruction, document):
    """Return the projected rows only when the complete table and request are unambiguous."""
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
        and document.get("ok")
        and document.get("format") == "pdf"
        and not document.get("ocr")
        and document.get("page") == document.get("start_line") == document.get("start_column") == 1
        and document.get("end_page") == document.get("page_count")
        and not any(document.get(key) for key in ("next_line", "next_column", "next_page", "truncated_lines"))
    ):
        return None
    month, year, minimum = map(int, selection.groups())
    if not 1 <= month <= 12 or year == 0:
        return None

    rows, seen_headers = [], 0
    active = False
    title = None
    for raw in document.get("lines", ()):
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
            fields = record.groupdict()
            try:
                day = date(int(fields["year"]), int(fields["month"]), int(fields["day"]))
            except ValueError:
                return None
            rows.append((fields, day))
        elif not seen_headers and title is None:
            title = line
        else:
            return None
    if not active or not rows or seen_headers != document["page_count"]:
        return None
    return [
        (row["code"], row["name"], int(row["amount"].replace(".", "")))
        for row, day in rows
        if (day.year, day.month) == (year, month) and int(row["quantity"]) >= minimum
    ]


def receipt_workbook_scope(instruction):
    if not re.search(r"mỗi\s+cửa hàng\s+(?:đúng\s+)?một dòng", instruction, re.IGNORECASE):
        return None
    sheets = re.findall(r"\bsheet\s+tên\s+`([^`\r\n]+)`", instruction, re.IGNORECASE)
    headers = re.findall(r"\bhai cột\s*:\s*`([^`\r\n]+)`\s+và\s+`([^`\r\n]+)`", instruction, re.IGNORECASE)
    missing = re.findall(
        r"\bghi\s+(?:đúng\s+)?(?:cụm\s+)?`([^`\r\n]+)`\s+vào ô tổng tiền", instruction, re.IGNORECASE
    )
    if len(sheets) == len(headers) == len(missing) == 1 and "hóa đơn" in instruction.casefold():
        count = re.search(r"\b(\d+)\s+cửa hàng khác nhau\b", instruction, re.IGNORECASE)
        image_count = re.search(r"\b(\d+)\s+ảnh hóa đơn\b", instruction, re.IGNORECASE)
        return {
            "sheet": sheets[0],
            "headers": list(headers[0]),
            "unreadable": missing[0],
            "store_count": int(count[1]) if count else None,
            "image_count": int(image_count[1]) if image_count else None,
        }
    return None


def receipt_entry(text, unreadable):
    fields = [
        unicodedata.normalize("NFC", part.strip()) for part in re.split(r"[\r\n|]+", text) if part.strip()
    ]
    if not fields:
        return None
    name = re.sub(r"^(?:tên\s+)?cửa hàng\s*:\s*", "", fields[0], flags=re.IGNORECASE).strip()
    name = RECEIPT_ADDRESS_SUFFIX.sub("", name).strip()
    if (
        not 2 <= len(name) <= 140
        or len(name.split()) < 2
        or re.match(r"^(?:hóa đơn|phiếu|địa chỉ|tổng tiền)\b", name, re.IGNORECASE)
    ):
        return None
    amounts = set()
    for field in fields[1:]:
        match = re.fullmatch(
            r"(?:tổng tiền(?: thanh toán)?|tổng cộng|số tiền phải trả)\s*:\s*(.+)",
            field,
            flags=re.IGNORECASE,
        )
        if not match:
            continue
        value = re.sub(r"\s+\([^()]*\)\s*$", "", match[1]).strip()
        if value.casefold() == unreadable.casefold():
            amounts.add(unreadable)
            continue
        value = re.sub(r"\s*(?:vnd|vnđ|đ|₫)\s*$", "", value, flags=re.IGNORECASE)
        if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:[.,\s][0-9]{3})+", value):
            return None
        amounts.add(int(re.sub(r"[.,\s]", "", value)))
    return (name, amounts.pop()) if len(amounts) == 1 else None


def receipt_workbook_rows(scope, images, transcriptions):
    if not images or scope["image_count"] not in (None, len(images)) or images != transcriptions.keys():
        return None
    totals = {}
    unknown = scope["unreadable"]
    for path in sorted(images):
        if not (record := receipt_entry(transcriptions[path], unknown)):
            return None
        name, amount = record
        previous = totals.get(name, 0)
        totals[name] = unknown if unknown in (previous, amount) else previous + amount
    if scope["store_count"] not in (None, len(totals)):
        return None
    return [scope["headers"], *[[name, value] for name, value in totals.items()]]


RECEIPT_WORKBOOK_WRITER = (
    READER_PROGRAM.rsplit("if __name__ == '__main__':", 1)[0]
    + """
output = Path(sys.argv[1])
sheet_name = sys.argv[2]
rows = json.loads(sys.argv[3])
excel = excel_library()
book = excel.Workbook()
sheet = book.active
sheet.title = sheet_name
for row, values in enumerate(rows, 1):
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row=row, column=column, value=value)
        if isinstance(value, str):
            cell.data_type = 's'
output.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=output.parent, prefix='.harness-receipts-') as directory:
    staged = Path(directory) / output.name
    book.save(staged)
    readback = open_excel(staged, formulas=False)
    try:
        if readback.sheetnames != [sheet_name] or list(readback[sheet_name].values) != list(map(tuple, rows)):
            raise ValueError('Đọc lại bảng tổng hợp không khớp các dòng đã tính.')
    finally:
        readback.close()
    staged.replace(output)
"""
)


def receipt_workbook_command(output, scope, rows):
    return shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            RECEIPT_WORKBOOK_WRITER,
            output,
            scope["sheet"],
            json.dumps(rows, ensure_ascii=False, allow_nan=False),
        ]
    )


def receipt_payer_observation(text):
    match = re.search(
        r"(?im)^\s*(?:[-*]\s*)?(?:Họ (?:và )?tên người nộp tiền|nguoi_nop)\s*:\s*([^\n|]+)",
        text,
    )
    if not match:
        return None
    name = unicodedata.normalize("NFC", match[1].strip().strip("\"' ."))
    if not 2 <= len(name.split()) <= 12 or not all(char.isalpha() or char in " -’'" for char in name):
        return None
    signature = re.search(r"(?im)(?:^\s*|\|\s*)người nộp tiền(?: ký|\s*\(ký)?\s*:\s*([\wÀ-ỹ]+)", text)
    return {
        "name": name,
        "receipt": receipt_number_observation(text),
        "signature": signature[1] if signature else None,
    }


def receipt_number_observation(text):
    identifiers = _observed_receipt_numbers(text)
    return identifiers.pop() if len(identifiers) == 1 else None


def receipt_number_matches(text: str, expected: str) -> bool:
    identifiers = _observed_receipt_numbers(text)
    return not identifiers or identifiers == {expected}


def _observed_receipt_numbers(text: str) -> set[str]:
    return set(re.findall(r"\b(?:số phiếu|so_phieu|(?<!quyển )số)\s*:\s*(\d{2,16})\b", text, re.IGNORECASE))


def receipt_reason_observation(text):
    readings = {
        unicodedata.normalize("NFC", value.strip().strip('"'))
        for value in re.findall(
            r"(?im)^[ \t]*(?:[-*][ \t]*)?(?:lý do(?: nộp)?|ly_do)[ \t]*:[ \t]*([^\r\n|]+)",
            text,
        )
    }
    if len(readings) != 1:
        return None
    (reason,) = readings
    if (
        not any(char.isalpha() for char in reason)
        or len(reason) > 350
        or "?" in reason
        or re.match(r"^\s*[\[(]?\s*(?:không đọc|chưa rõ|không rõ)\b", reason, re.IGNORECASE)
    ):
        return None
    return reason


RECEIPT_FIELD_WRITER = """
import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

path = Path(sys.argv[1])
field = sys.argv[2]
values = json.loads(sys.argv[3])
encoding = 'utf-8-sig' if path.read_bytes().startswith(bytes.fromhex('efbbbf')) else 'utf-8'
with path.open(encoding=encoding, newline='') as source:
    reader = csv.DictReader(source, strict=True)
    fields = reader.fieldnames
    rows = list(reader)
if (field not in {'nguoi_nop', 'ly_do'} or not fields or len(set(fields)) != len(fields)
        or not {'so_phieu', field} <= set(fields)):
    raise ValueError('Thiếu cột số phiếu hoặc cột cần đối chiếu trong CSV.')
if any(set(row) != set(fields) or None in row.values() for row in rows):
    raise ValueError('CSV có dòng thiếu hoặc thừa ô.')
matches = {number: [row for row in rows if row['so_phieu'] == number] for number in values}
if any(len(items) != 1 for items in matches.values()):
    raise ValueError('Cần đúng một dòng CSV cho mỗi số phiếu được đọc lại.')
for number, value in values.items():
    matches[number][0][field] = value
with TemporaryDirectory(dir=path.parent, prefix='.harness-payer-') as directory:
    staged = Path(directory) / path.name
    with staged.open('w', encoding=encoding, newline='') as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with staged.open(encoding=encoding, newline='') as source:
        reader = csv.DictReader(source, strict=True)
        if reader.fieldnames != fields or list(reader) != rows:
            raise ValueError('Đọc lại CSV không khớp.')
    staged.replace(path)
"""


def receipt_payer_update_command(output, names):
    return receipt_field_update_command(output, "nguoi_nop", names)


def unambiguous_receipt_reasons(
    source_numbers: dict[str, str], observed_reasons: dict[str, set[str]]
) -> dict[str, str]:
    number_counts = Counter(source_numbers.values())
    corrections = {}
    for source, reasons in observed_reasons.items():
        if len(reasons) == 1 and number_counts[number := source_numbers[source]] == 1:
            (reason,) = reasons
            corrections[number] = reason
    return corrections


def receipt_field_update_command(output, field, values):
    return shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            RECEIPT_FIELD_WRITER,
            output,
            field,
            json.dumps(values, ensure_ascii=False),
        ]
    )
