"""Build a monthly payroll workbook from a recognized, complete written policy."""

import calendar
import re
import shlex
from datetime import date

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
    matches = {field: re.findall(pattern, text) for field, pattern in patterns.items()}
    if any(len(values) != 1 for values in matches.values()):
        return None
    values = {field: match[0] for field, match in matches.items()}
    brackets = []
    lower = 0
    for part in values["brackets"].split("; "):
        band = re.fullmatch(rf"(?:trên (\d+) )?đến (\d+) triệu(?: đồng)? {PERCENT}", part)
        ceiling = re.fullmatch(rf"trên (\d+) triệu {PERCENT}", part)
        if band and (int(band[1] or 0) == lower < int(band[2])):
            lower = int(band[2])
            brackets.append((lower * 1_000_000, band[3]))
        elif ceiling and int(ceiling[1]) == lower and lower:
            brackets.append((None, ceiling[2]))
        else:
            return None
    if not brackets or brackets[-1][0] is not None or any(limit is None for limit, _ in brackets[:-1]):
        return None
    try:
        holidays = [
            date(year, md, day)
            for day, md in (map(int, part.split("/")) for part in values["holidays"].split(","))
        ]
    except ValueError:
        return None
    if len(set(holidays)) != len(holidays) or not int(values["hours_per_day"]):
        return None
    return {**values, "brackets": brackets, "holidays": [day.day for day in holidays if day.month == month]}


def payroll_workbook_command(instruction, prepared, output):
    months = set(re.findall(r"\bbảng lương tháng\s+(\d{1,2})/(\d{4})\b", instruction, re.IGNORECASE))
    headings = r"\s*\|\s*".join(map(re.escape, PAYROLL_HEADERS))
    if (
        len(months) != 1
        or not re.search(rf"(?m)^\s*\|\s*{headings}\s*\|[ \t]*$", instruction)
        or not output.casefold().endswith(".xlsx")
    ):
        return None
    ((month, year),) = months
    month, year = int(month), int(year)
    if not 1 <= month <= 12 or not 1 <= year <= 9999:
        return None
    tables = [entry["result"] for entry in prepared if entry["tool"] == "read_table"]
    documents = [entry["result"] for entry in prepared if entry["tool"] == "read_document"]
    if len(tables) != 1 or len(documents) != 1:
        return None
    (table,) = tables
    (document,) = documents
    if (
        document.get("format") != "pdf"
        or document.get("ocr")
        or document.get("page") != 1
        or document.get("end_page") != document.get("page_count")
        or any(document.get(key) for key in ("next_page", "next_line", "next_column", "truncated_lines"))
    ):
        return None
    days = set(range(1, calendar.monthrange(year, month)[1] + 1))
    metadata = [
        row["cells_by_column"]
        for sheet in table.get("overview", ())
        for row in sheet.get("sample", ())
        if row.get("cells_by_column", {}).get("1") == "Bảng chấm công tháng"
    ]
    if metadata and any(row.get("2") not in {f"{month:02d}/{year}", f"{month}/{year}"} for row in metadata):
        return None
    first_rows = [
        list(sheet["sample"][0]["cells_by_column"].values())
        for sheet in table.get("overview", ())
        if sheet.get("sample") and "cells_by_column" in sheet["sample"][0]
    ]
    attendance = [row for row in first_rows if set(ATTENDANCE_HEADERS) <= set(row) and days <= set(row)]
    overtime = [
        row for row in first_rows if "Mã NV" in row and days <= set(row) and "Lương cơ bản" not in row
    ]
    if (
        len(attendance) != 1
        or len(overtime) != 1
        or not (rules := payroll_rules(document["lines"], year, month))
    ):
        return None
    arguments = (table["path"], output, year, month, rules, PAYROLL_HEADERS, ATTENDANCE_HEADERS)
    return shlex.join(
        ["python3", "-X", "utf8", "-c", PAYROLL_WORKBOOK_PROGRAM + f"\nwrite_payroll(*{arguments!r})"]
    )


PAYROLL_WORKBOOK_PROGRAM = r"""
import calendar
import tempfile
from datetime import date
from fractions import Fraction
from pathlib import Path

from openpyxl import Workbook, load_workbook


def columns_for_days(header, days):
    indices = {value: index for index, value in enumerate(header) if type(value) is int}
    if indices.keys() != days or len(indices) != sum(type(value) is int for value in header):
        raise ValueError('Cột ngày trùng hoặc thiếu ngày trong tháng.')
    return indices


def employee_rows(sheet, width, index, weekday_cells):
    records = {}
    for row in sheet.iter_rows(min_row=2, max_col=width, values_only=True):
        if not any(value is not None for value in row):
            continue
        employee = row[index]
        if employee is None and all(value is None or (i in weekday_cells and value in weekday_cells[i])
                                    for i, value in enumerate(row)):
            continue
        if not isinstance(employee, str) or not employee.strip() or employee in records:
            raise ValueError(f'{sheet.title}: mã nhân viên thiếu hoặc trùng.')
        records[employee] = row
    return records


def int_money(value):
    return int(value.replace('.', ''))


def rate(value):
    return Fraction(value.replace(',', '.')) / 100


def rounded(value):
    return int(Fraction(value) + Fraction(1, 2))


def progressive_tax(income, brackets):
    lower, tax = 0, 0
    for upper, percentage in brackets:
        band = min(income, upper) if upper is not None else income
        tax += max(0, band - lower) * rate(percentage)
        if upper is None or income <= upper:
            return rounded(tax)
        lower = upper
    raise ValueError('Biểu thuế thiếu bậc cuối.')


def write_payroll(source, destination, year, month, rules, headers, attendance_headers):
    days = set(range(1, calendar.monthrange(year, month)[1] + 1))
    weekdays = {day: date(year, month, day).weekday() for day in days}
    standard_days = sum(day < 5 for day in weekdays.values())
    holidays = set(rules['holidays'])
    holiday_pay = sum(weekdays[day] < 5 for day in holidays)
    multipliers = list(map(rate, rules['overtime']))
    probation_salary, probation_overtime = map(rate, rules['probation_pay'])
    lead_amount, qualification = rules['lead']
    probation_tax, probation_threshold = rules['probation_tax']
    individual, dependent = map(int_money, rules['deductions'])
    free_late, late_amount = map(int_money, rules['lateness'])
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError('Tệp nguồn và đích phải khác nhau.')
    with tempfile.TemporaryDirectory(prefix='payroll-') as scratch:
        target = Path(scratch) / destination.name
        loaded = load_workbook(source, read_only=True, data_only=True)
        try:
            first_rows = [(sheet, next(sheet.values, ())) for sheet in loaded]
            attendance, = [(sheet, row) for sheet, row in first_rows if set(attendance_headers) <= set(row)]
            overtime, = [(sheet, row) for sheet, row in first_rows if 'Mã NV' in row and sheet is not attendance[0]
                         and any(type(value) is int for value in row)]
            names = {str(value): index for index, value in enumerate(attendance[1]) if value is not None}
            attendance_days = columns_for_days(attendance[1], days)
            overtime_days = columns_for_days(overtime[1], days)
            weekday_name = ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')
            attendance_rows = employee_rows(attendance[0], len(attendance[1]), names['Mã NV'],
                                            {index: {weekday_name[weekdays[day]]} for day, index in attendance_days.items()})
            overtime_rows = employee_rows(overtime[0], len(overtime[1]), overtime[1].index('Mã NV'),
                                          {index: {weekday_name[weekdays[day]]} for day, index in overtime_days.items()})
            if not attendance_rows or attendance_rows.keys() != overtime_rows.keys():
                raise ValueError('Hai bảng phải có cùng tập mã nhân viên.')
            output = [headers]
            for employee, row in attendance_rows.items():
                role, contract, salary, dependents, late = (row[names[field]] for field in attendance_headers[1:])
                dependents = 0 if dependents is None else dependents
                late = 0 if late is None else late
                if contract not in {'Chính thức', 'Thử việc'} or any(type(value) is not int or value < 0
                                                                    for value in (salary, dependents, late)):
                    raise ValueError(f'{employee}: hợp đồng, lương hoặc số đếm không hợp lệ.')
                attendance_codes = {day: row[index] for day, index in attendance_days.items()}
                if (set(attendance_codes.values()) - {None, '', 'X', 'P', 'L', 'KL'}
                        or any(code == 'L' and day not in holidays for day, code in attendance_codes.items())):
                    raise ValueError(f'{employee}: ký hiệu và ngày nghỉ không khớp quy chế.')
                actual = sum(code == 'X' for code in attendance_codes.values())
                paid_leave = sum(code == 'P' for code in attendance_codes.values())
                hours_row = overtime_rows[employee]
                hours = {day: Fraction(str(hours_row[index] or 0)) for day, index in overtime_days.items()}
                if any(value < 0 for value in hours.values()):
                    raise ValueError(f'{employee}: số giờ làm thêm âm.')
                hourly = Fraction(salary, standard_days * int(rules['hours_per_day']))
                base = Fraction(salary * (actual + paid_leave + holiday_pay), standard_days)
                gross_overtime = hourly * sum(amount * multipliers[2 if day in holidays else int(weekdays[day] >= 5)]
                                              for day, amount in hours.items())
                probation = contract == 'Thử việc'
                base = rounded(base * (probation_salary if probation else 1))
                overtime_pay = rounded(gross_overtime * (probation_overtime if probation else 1))
                lead = (int_money(lead_amount) if not probation and role == 'Trưởng nhóm'
                        and actual + paid_leave >= standard_days * rate(qualification) else 0)
                allowances = actual * int_money(rules['meal']) + lead
                gross = base + overtime_pay + allowances
                insurance = 0 if probation else rounded(salary * rate(rules['insurance']))
                if probation:
                    tax = rounded(gross * rate(probation_tax)) if gross >= int_money(probation_threshold) else 0
                else:
                    taxable = base + hourly * sum(hours.values()) + lead - insurance - individual - dependent * dependents
                    tax = progressive_tax(taxable, rules['brackets'])
                withheld = max(0, late - free_late) * late_amount + insurance + tax
                output.append((employee, base, overtime_pay, allowances, withheld, gross - withheld))
        finally:
            loaded.close()
        book = Workbook()
        book.active.title = 'Bảng lương'
        for row in output:
            book.active.append(row)
        book.save(target)
        book.close()
        check = load_workbook(target, read_only=True, data_only=True)
        try:
            if list(check.worksheets[0].values) != output:
                raise ValueError('Các giá trị đọc lại không khớp bảng tính.')
        finally:
            check.close()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
            staged = Path(staging) / destination.name
            staged.write_bytes(target.read_bytes())
            staged.replace(destination)
        print(f'Đã đọc lại {len(output) - 1} dòng lương tại {destination}.')
"""
