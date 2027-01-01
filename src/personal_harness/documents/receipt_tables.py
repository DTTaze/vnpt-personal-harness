"""Build tabular outputs from observed document records."""

import json
import re
import shlex
import unicodedata
from collections import Counter

from personal_harness.tools.reader_program.runner import READER_PROGRAM

RECEIPT_ADDRESS_SUFFIX = re.compile(
    r"\s+\((?:địa chỉ\s*:\s*[^()]+|(?:số\s+)?[0-9]+[A-Z]?(?:[/\-][0-9]+[A-Z]?)*\s+[^(),]+,\s*[^()]+)\)\s*$",
    re.IGNORECASE,
)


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
