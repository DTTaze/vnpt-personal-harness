"""Container program that calculates and verifies a payroll workbook."""

PAYROLL_WORKBOOK_PROGRAM = r"""
import calendar
import tempfile
from contextlib import closing
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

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


class EmployeeWork(NamedTuple):
    employee: str
    terms: tuple
    attendance: dict
    overtime: dict


def read_employee_work(source, weekdays, attendance_headers):
    with closing(load_workbook(source, read_only=True, data_only=True)) as loaded:
        first_rows = [(sheet, next(sheet.values, ())) for sheet in loaded]
        attendance, = [(sheet, row) for sheet, row in first_rows if set(attendance_headers) <= set(row)]
        overtime, = [
            (sheet, row) for sheet, row in first_rows
            if 'Mã NV' in row and sheet is not attendance[0] and any(type(value) is int for value in row)
        ]
        attendance_sheet, header = attendance
        overtime_sheet, overtime_header = overtime
        names = {str(value): index for index, value in enumerate(header) if value is not None}
        days = weekdays.keys()
        attendance_days = columns_for_days(header, days)
        overtime_days = columns_for_days(overtime_header, days)
        weekday_names = ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')
        attendance_rows = employee_rows(
            attendance_sheet, len(header), names['Mã NV'],
            {index: {weekday_names[weekdays[day]]} for day, index in attendance_days.items()},
        )
        overtime_rows = employee_rows(
            overtime_sheet, len(overtime_header), overtime_header.index('Mã NV'),
            {index: {weekday_names[weekdays[day]]} for day, index in overtime_days.items()},
        )
    if not attendance_rows or attendance_rows.keys() != overtime_rows.keys():
        raise ValueError('Hai bảng phải có cùng tập mã nhân viên.')
    return [
        EmployeeWork(
            employee=employee,
            terms=tuple(row[names[field]] for field in attendance_headers[1:]),
            attendance={day: row[index] for day, index in attendance_days.items()},
            overtime={day: overtime_rows[employee][index] for day, index in overtime_days.items()},
        )
        for employee, row in attendance_rows.items()
    ]


def recorded_activity(work, holidays):
    codes = work.attendance
    if (
        set(codes.values()) - {None, '', 'X', 'P', 'L', 'KL'}
        or any(code == 'L' and day not in holidays for day, code in codes.items())
    ):
        raise ValueError(f'{work.employee}: ký hiệu và ngày nghỉ không khớp quy chế.')
    actual = sum(code == 'X' for code in codes.values())
    paid_leave = sum(code == 'P' for code in codes.values())
    hours = {day: Fraction(str(value or 0)) for day, value in work.overtime.items()}
    if any(value < 0 for value in hours.values()):
        raise ValueError(f'{work.employee}: số giờ làm thêm âm.')
    return actual, paid_leave, hours


def payroll_rows(work_records, weekdays, rules):
    standard_days = sum(day < 5 for day in weekdays.values())
    holidays = set(rules['holidays'])
    holiday_pay = sum(weekdays[day] < 5 for day in holidays)
    multipliers = list(map(rate, rules['overtime']))
    probation_salary, probation_overtime = map(rate, rules['probation_pay'])
    lead_amount, qualification = rules['lead']
    probation_tax, probation_threshold = rules['probation_tax']
    individual, dependent = map(int_money, rules['deductions'])
    free_late, late_amount = map(int_money, rules['lateness'])

    rows = []
    for work in work_records:
        role, contract, salary, dependents, late = work.terms
        dependents = 0 if dependents is None else dependents
        late = 0 if late is None else late
        if contract not in {'Chính thức', 'Thử việc'} or any(
            type(value) is not int or value < 0 for value in (salary, dependents, late)
        ):
            raise ValueError(f'{work.employee}: hợp đồng, lương hoặc số đếm không hợp lệ.')
        actual, paid_leave, hours = recorded_activity(work, holidays)
        hourly = Fraction(salary, standard_days * int(rules['hours_per_day']))
        base = Fraction(salary * (actual + paid_leave + holiday_pay), standard_days)
        gross_overtime = hourly * sum(
            amount * multipliers[2 if day in holidays else int(weekdays[day] >= 5)]
            for day, amount in hours.items()
        )
        probation = contract == 'Thử việc'
        base = rounded(base * (probation_salary if probation else 1))
        overtime_pay = rounded(gross_overtime * (probation_overtime if probation else 1))
        lead = (
            int_money(lead_amount)
            if not probation and role == 'Trưởng nhóm' and actual + paid_leave >= standard_days * rate(qualification)
            else 0
        )
        allowances = actual * int_money(rules['meal']) + lead
        gross = base + overtime_pay + allowances
        insurance = 0 if probation else rounded(salary * rate(rules['insurance']))
        if probation:
            tax = rounded(gross * rate(probation_tax)) if gross >= int_money(probation_threshold) else 0
        else:
            taxable = base + hourly * sum(hours.values()) + lead - insurance - individual - dependent * dependents
            tax = progressive_tax(taxable, rules['brackets'])
        withheld = max(0, late - free_late) * late_amount + insurance + tax
        rows.append((work.employee, base, overtime_pay, allowances, withheld, gross - withheld))
    return rows


def publish_verified_payroll(destination, headers, rows):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='payroll-') as directory:
        staged = Path(directory) / destination.name
        with closing(Workbook()) as book:
            sheet = book.active
            sheet.title = 'Bảng lương'
            sheet.append(headers)
            for index, row in enumerate(rows, start=2):
                sheet.append(row)
                sheet.cell(row=index, column=1).data_type = 's'
            book.save(staged)
        with closing(load_workbook(staged, read_only=True, data_only=True)) as check:
            if list(check.worksheets[0].values) != [headers, *rows]:
                raise ValueError('Các giá trị đọc lại không khớp bảng tính.')
        staged.replace(destination)


def write_payroll(source, destination, year, month, rules, headers, attendance_headers):
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError('Tệp nguồn và đích phải khác nhau.')
    days = range(1, calendar.monthrange(year, month)[1] + 1)
    weekdays = {day: date(year, month, day).weekday() for day in days}
    work_records = read_employee_work(source, weekdays, attendance_headers)
    rows = payroll_rows(work_records, weekdays, rules)
    publish_verified_payroll(destination, headers, rows)
    print(f'Đã đọc lại {len(rows)} dòng lương tại {destination}.')
"""
