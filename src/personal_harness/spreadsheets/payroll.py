"""Build a monthly payroll workbook from a recognized, complete written policy."""

import calendar
import re
import shlex
from datetime import date

from .programs.payroll import PAYROLL_WORKBOOK_PROGRAM

PAYROLL_HEADERS = ("Mã NV", "Lương theo công", "Làm thêm", "Phụ cấp", "Khấu trừ", "Thực lĩnh")
ATTENDANCE_HEADERS = (
    "Mã NV",
    "Chức danh",
    "Loại hợp đồng",
    "Lương cơ bản",
    "Số người phụ thuộc",
    "Số lần đi muộn",
)
MONEY = r"([0-9]+(?:\.[0-9]{3})*)"
PERCENT = r"([0-9]+(?:[.,][0-9]+)?)%"
MILLION_DONG = 1_000_000


def payroll_rules(lines, year, month):
    text = " ".join(" ".join(lines).casefold().split())
    clauses = (
        "số ngày từ thứ hai đến thứ sáu trong tháng, kể cả ngày nghỉ lễ",
        "lương cơ bản × (ngày công thực tế + ngày nghỉ phép có lương + số ngày nghỉ lễ",
        "phần tiền làm thêm chịu thuế là đơn giá một giờ × tổng số giờ làm thêm",
        "phần trả cao hơn so với giờ làm việc bình thường được miễn thuế",
        "phụ cấp ăn trưa không tính vào thu nhập chịu thuế",
        "tiền bảo hiểm làm tròn riêng",
        "chỉ làm tròn số thuế cuối cùng",
        "từ 0,5 đồng trở lên làm tròn lên",
        "thu nhập tính thuế = lương theo công + phần tiền làm thêm chịu thuế + phụ cấp trách nhiệm − bảo hiểm",
        "thực lĩnh = lương theo công + làm thêm + phụ cấp − khấu trừ",
    )
    if not all(clause in text for clause in clauses):
        return None
    patterns = {
        "hours_per_day": r"đơn giá một giờ = lương cơ bản / ngày công chuẩn / (\d+)\.",
        "probation_pay": rf"thử việc hưởng {PERCENT} lương theo công và {PERCENT} tiền làm thêm[^.]+"
        r"không hưởng phụ cấp trách nhiệm; không phải đóng bảo hiểm",
        "overtime": rf"hệ số: ngày thường {PERCENT}, ngày nghỉ hằng tuần \(thứ bảy, chủ nhật\) {PERCENT}, "
        rf"ngày nghỉ lễ {PERCENT}",
        "meal": rf"phụ cấp ăn trưa {MONEY} đồng cho mỗi ngày công thực tế",
        "lead": rf"trưởng nhóm được phụ cấp trách nhiệm {MONEY} đồng/tháng nếu tổng ngày công thực tế "
        rf"và ngày nghỉ phép có lương trong tháng đạt ít nhất {PERCENT} ngày công chuẩn",
        "lateness": rf"đi muộn: (\d+) lần đầu trong tháng được miễn, từ lần tiếp theo mỗi lần trừ {MONEY} đồng",
        "insurance": rf"bảo hiểm bắt buộc phần người lao động đóng: {PERCENT} lương cơ bản",
        "probation_tax": rf"nhân viên thử việc: khấu trừ {PERCENT} tổng thu nhập trong tháng "
        rf"\(lương theo công \+ làm thêm \+ phụ cấp\) nếu tổng này từ {MONEY} đồng trở lên",
        "deductions": rf"giảm trừ bản thân {MONEY} đồng − {MONEY} đồng cho mỗi người phụ thuộc",
        "brackets": r"biểu lũy tiến từng phần theo tháng: ([^.]+)\.",
        "holidays": rf"ngày nghỉ lễ trong năm {year}: ((?:\d{{1,2}}/\d{{1,2}},\s*)*\d{{1,2}}/\d{{1,2}})\.",
    }
    values = {}
    for field, pattern in patterns.items():
        matches = re.findall(pattern, text)
        if len(matches) != 1:
            return None
        (values[field],) = matches
    brackets = _tax_brackets(values["brackets"])
    holidays = _policy_holidays(values["holidays"], year)
    if brackets is None or holidays is None or not int(values["hours_per_day"]):
        return None
    return {**values, "brackets": brackets, "holidays": [day.day for day in holidays if day.month == month]}


def _tax_brackets(text):
    brackets = []
    lower = 0
    for part in text.split("; "):
        band = re.fullmatch(rf"(?:trên (\d+) )?đến (\d+) triệu(?: đồng)? {PERCENT}", part)
        ceiling = re.fullmatch(rf"trên (\d+) triệu {PERCENT}", part)
        if band and (int(band[1] or 0) == lower < int(band[2])):
            lower = int(band[2])
            brackets.append((lower * MILLION_DONG, band[3]))
        elif ceiling and int(ceiling[1]) == lower and lower:
            brackets.append((None, ceiling[2]))
        else:
            return None
    if not brackets or brackets[-1][0] is not None or any(limit is None for limit, _ in brackets[:-1]):
        return None
    return brackets


def _policy_holidays(text, year):
    try:
        holidays = [
            date(year, md, day) for day, md in (map(int, part.split("/")) for part in text.split(","))
        ]
    except ValueError:
        return None
    return holidays if len(set(holidays)) == len(holidays) else None


def payroll_workbook_command(instruction, prepared, output):
    if not output.casefold().endswith(".xlsx") or (period := _requested_period(instruction)) is None:
        return None
    tables = [entry["result"] for entry in prepared if entry["tool"] == "read_table"]
    documents = [entry["result"] for entry in prepared if entry["tool"] == "read_document"]
    if len(tables) != 1 or len(documents) != 1:
        return None
    (table,) = tables
    (document,) = documents
    if not _complete_policy(document) or not _attendance_workbook_matches(table, period):
        return None
    if (rules := payroll_rules(document["lines"], period.year, period.month)) is None:
        return None
    arguments = (table["path"], output, period.year, period.month, rules, PAYROLL_HEADERS, ATTENDANCE_HEADERS)
    return shlex.join(
        ["python3", "-X", "utf8", "-c", PAYROLL_WORKBOOK_PROGRAM + f"\nwrite_payroll(*{arguments!r})"]
    )


def _requested_period(instruction: str) -> date | None:
    months = set(re.findall(r"\bbảng lương tháng\s+(\d{1,2})/(\d{4})\b", instruction, re.IGNORECASE))
    headings = r"\s*\|\s*".join(map(re.escape, PAYROLL_HEADERS))
    if len(months) != 1 or not re.search(rf"(?m)^\s*\|\s*{headings}\s*\|[ \t]*$", instruction):
        return None
    ((month, year),) = months
    try:
        return date(int(year), int(month), 1)
    except ValueError:
        return None


def _complete_policy(document: dict) -> bool:
    pages = document.get("page_count")
    return (
        document.get("format") == "pdf"
        and not document.get("ocr")
        and document.get("page") == 1
        and type(pages) is int
        and 1 <= pages == document.get("end_page")
        and not any(document.get(key) for key in ("next_page", "next_line", "next_column", "truncated_lines"))
    )


def _attendance_workbook_matches(table: dict, period: date) -> bool:
    days = set(range(1, calendar.monthrange(period.year, period.month)[1] + 1))
    acceptable_months = {f"{period.month:02d}/{period.year}", f"{period.month}/{period.year}"}
    metadata = [
        row["cells_by_column"]
        for sheet in table.get("overview", ())
        for row in sheet.get("sample", ())
        if row.get("cells_by_column", {}).get("1") == "Bảng chấm công tháng"
    ]
    if any(row.get("2") not in acceptable_months for row in metadata):
        return False
    first_rows = [
        list(sheet["sample"][0]["cells_by_column"].values())
        for sheet in table.get("overview", ())
        if sheet.get("sample") and "cells_by_column" in sheet["sample"][0]
    ]
    attendance = [row for row in first_rows if set(ATTENDANCE_HEADERS) <= set(row) and days <= set(row)]
    overtime = [
        row for row in first_rows if "Mã NV" in row and days <= set(row) and "Lương cơ bản" not in row
    ]
    return len(attendance) == len(overtime) == 1
