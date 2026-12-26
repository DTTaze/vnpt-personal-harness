"""Host rubric for CSV, XLSX and text extracted from image and PDF inputs."""

from collections import Counter
import csv
from pathlib import Path
import re
from unicodedata import normalize

import spreadsheets


GROUP = 'documents'
INVOICE = 'tim-hoa-don'
TOTALS = 'tong-theo-cua-hang'
RECEIPTS = 'hoa-don-viet-tay'
PRODUCTS = 'tra-danh-sach'
LETTER = 'trich-cong-van'
TASKS = {f'd4.{family}.s{variant}': family for family, variants in (
    (INVOICE, ('0100',)), (TOTALS, ('0104',)), (RECEIPTS, ('0100', '0102', '0104')),
    (PRODUCTS, ('0102',)), (LETTER, ('0100', '0101')),
) for variant in variants}
OUTPUT = Path('app/output')
FILENAMES = {
    INVOICE: 'ket_qua.csv', TOTALS: 'bang_ke.xlsx', RECEIPTS: 'phieu_thu.csv',
    PRODUCTS: 'ket_qua.csv', LETTER: 'tra_loi.txt',
}
INVOICE_HEADER = ('ten_cua_hang', 'dia_chi', 'thoi_gian', 'tong_tien', 'tong_ca_ba_hoa_don')
RECEIPT_HEADER = ('so_phieu', 'ngay', 'nguoi_nop', 'so_tien', 'ly_do')
TOTALS_HEADER = ('Cửa hàng', 'Tổng tiền')
UNREADABLE = 'không đọc được'
IGNORED_PAYER = {
    'd4.hoa-don-viet-tay.s0102': '0319',
    'd4.hoa-don-viet-tay.s0104': '0570',
}


def output_path(task):
    return OUTPUT / FILENAMES[TASKS[task]]


def source_path(task):
    filename = {PRODUCTS: 'danh_sach.pdf', LETTER: 'cong_van.pdf'}.get(TASKS[task])
    return Path('app/files') / filename if filename else None


def text(value):
    return normalize('NFC', value).strip()


def amount(value, *, allow_unreadable=False):
    if allow_unreadable and value == UNREADABLE:
        return value
    if type(value) is int or type(value) is float and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r'[0-9]+', value):
        return int(value)
    raise ValueError('Số tiền phải là số nguyên đồng.')


def csv_rows(path, columns, header=None):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        try:
            reader = csv.reader(stream, strict=True)
            if header is not None and tuple(next(reader, ())) != header:
                raise ValueError('Sai tiêu đề hoặc thứ tự cột CSV.')
            rows = [tuple(text(field) for field in row) for row in reader if row]
        except csv.Error as error:
            raise ValueError('Tệp CSV không hợp lệ.') from error
    if not rows or any(len(row) != columns for row in rows):
        raise ValueError('Thiếu dòng dữ liệu hoặc sai số cột CSV.')
    return rows


def invoice(path):
    rows = csv_rows(path, 5, INVOICE_HEADER)
    if len(rows) != 1:
        raise ValueError('CSV hóa đơn phải có đúng một dòng dữ liệu.')
    name, address, when, total, group_total = rows[0]
    return dict(zip(INVOICE_HEADER, (
        name.casefold(), address, when, amount(total, allow_unreadable=True),
        amount(group_total, allow_unreadable=True),
    )))


def receipts(path, task):
    result = {}
    for code, date, payer, total, reason in csv_rows(path, 5, RECEIPT_HEADER):
        if code in result or not re.fullmatch(r'[0-9]+', code):
            raise ValueError('Số phiếu phải là dãy chữ số duy nhất và giữ nguyên số 0 đầu.')
        values = {'ngay': date, 'so_tien': amount(total), 'ly_do': reason.casefold()}
        if code != IGNORED_PAYER.get(task):
            values['nguoi_nop'] = payer.casefold()
        result[code] = values
    return result


def workbook_totals(path):
    sheets = spreadsheets.read_workbook(path)
    if tuple(sheets) != ('Tong hop',):
        raise ValueError('Workbook phải có đúng một sheet Tong hop.')
    sheet = sheets['Tong hop']
    if sheet.merges:
        raise ValueError('Bảng tổng hợp phải có tên và số tiền riêng trên từng dòng.')
    cells = sheet.cells
    positions = {(row, column) for row in range(1, 5) for column in (1, 2)}
    if cells.keys() != positions:
        raise ValueError('Bảng tổng hợp cần có hai cột, một dòng tiêu đề và ba dòng cửa hàng.')
    if tuple(cells[1, column] for column in (1, 2)) != tuple(('s', label) for label in TOTALS_HEADER):
        raise ValueError('Sai tiêu đề bảng tổng hợp.')
    if any(kind == 'f' for kind, _ in cells.values()):
        cells = spreadsheets.recalculate(path)['Tong hop'].cells
    result = {}
    for row in range(2, 5):
        name_kind, name = cells[row, 1]
        value_kind, value = cells[row, 2]
        if name_kind != 's' or not text(name):
            raise ValueError('Tên cửa hàng phải là văn bản.')
        key = text(name)
        if key in result:
            raise ValueError('Bảng tổng hợp có tên cửa hàng trùng.')
        if value_kind != 'n' and (value_kind != 's' or text(value) != UNREADABLE):
            raise ValueError('Tổng tiền phải là ô số nguyên hoặc đúng cụm không đọc được.')
        result[key] = amount(text(value) if value_kind == 's' else value, allow_unreadable=True)
    return result


def letter(path, task):
    keys = {'so_cv', 'nguoi_ky', 'noi_nhan' if task.endswith('s0100') else 'chuc_danh'}
    result = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition('=')
        if not separator or key not in keys or key in result or not text(value):
            raise ValueError('Mỗi dòng TXT phải có một khóa theo đề và một giá trị.')
        result[key] = text(value)
    if result.keys() != keys:
        raise ValueError('Thiếu mục cần trích từ công văn.')
    return result


def read_output(path, task):
    family = TASKS[task]
    if family == INVOICE:
        return invoice(path)
    if family == TOTALS:
        return workbook_totals(path)
    if family == RECEIPTS:
        return receipts(path, task)
    if family == PRODUCTS:
        return Counter((code, name, amount(total)) for code, name, total in csv_rows(path, 3))
    return letter(path, task)


def compare(path, task, expected):
    actual = read_output(path, task)
    if isinstance(expected, Counter):
        missing, extra = expected - actual, actual - expected
        return {'missing_rows': missing.total(), 'extra_rows': extra.total()} if missing or extra else {}
    changed = sorted(key for key in actual.keys() | expected.keys() if actual.get(key) != expected.get(key))
    if changed and TASKS[task] == RECEIPTS:
        fields = {key: sorted(field for field, value in expected[key].items() if actual[key].get(field) != value)
                  for key in changed if key in expected and key in actual}
        return {'missing_receipts': sorted(expected.keys() - actual.keys()),
                'extra_receipts': sorted(actual.keys() - expected.keys()), 'receipt_fields': fields}
    return {'fields': changed} if changed else {}
