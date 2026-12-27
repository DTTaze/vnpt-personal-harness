"""Host rubric for leave decisions and document forms saved through X11."""

from collections import Counter
from datetime import datetime
from pathlib import Path
import re
import unicodedata

from inventory import STATE, display_integer, freeze, load_json, read_diff


GROUP = 'x11'
LEAVE = 'd2.duyet-don-nghi-phep'
RECEIPT = 'd4.xem-tim-hoa-don'
REPORT = 'd4.xem-bao-cao'
CONTRACT = 'd4.xem-hop-dong'
TASKS = {
    f'{family}.{variant}': family
    for family, variants in (
        (LEAVE, ('s0100', 's0106')),
        (RECEIPT, ('s0100', 's0103')),
        (REPORT, ('s0100', 's0101')),
        (CONTRACT, ('s0100', 's0101')),
    )
    for variant in variants
}
GUI_DIFF = Path('out/gui_diff.jsonl')
FORM_SCHEMAS = {
    RECEIPT: {'ten_cua_hang': 'chu', 'dia_chi': 'chu', 'thoi_gian': 'ngay_gio', 'tong_tien': 'so'},
    REPORT: {'ty_suat': 'ty_suat', 'ma_bao_cao': 'chu', 'chi_nhanh_cao_nhat': 'chu'},
    f'{CONTRACT}.s0100': {'luong_chinh_thuc': 'so_tien', 'phu_cap_trach_nhiem': 'so_tien',
                          'tong_thu_nhap': 'so_tien'},
    f'{CONTRACT}.s0101': {'luong_thu_viec': 'so_tien', 'tong_luong_12_thang': 'so_tien'},
}
LEAVE_FIELDS = {'so_don_duyet': 'duyet', 'so_don_tu_choi': 'tu_choi'}
REJECTION_CODES = {'HET_NGAY_PHEP', 'THU_VIEC_CHUA_DUYET', 'NOI_KY_LE', 'TRUNG_CA_TRUC'}


def state_path(task):
    return GUI_DIFF if TASKS[task] == RECEIPT else STATE


def answer(path):
    report = load_json(path)
    if (not isinstance(report, dict) or report.keys() != LEAVE_FIELDS.keys()
            or any(type(count) is not int or count < 0 for count in report.values())):
        raise ValueError('Báo cáo nghỉ phép cần đúng hai trường đếm kiểu số nguyên không âm.')
    return report


def form_value(value, field, kind, family):
    if isinstance(value, str):
        value = unicodedata.normalize('NFC', ' '.join(value.split()))
    if family == RECEIPT and value == 'không đọc được':
        return value
    if kind == 'so_tien':
        return display_integer(value)
    if not isinstance(value, str) or not value:
        raise ValueError(f'Thiếu giá trị văn bản đã lưu cho {field}.')
    if kind == 'ty_suat':
        if not re.fullmatch(r'-?[0-9]+[.,][0-9]{2}', value):
            raise ValueError('Tỷ suất cần hai chữ số thập phân.')
        whole, fraction = value.replace(',', '.').split('.')
        return (-1 if whole.startswith('-') else 1) * (100 * abs(int(whole)) + int(fraction))
    if kind == 'ngay_gio':
        if not re.fullmatch(r'[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{2}:[0-9]{2}', value):
            raise ValueError('Thời gian bán cần dạng dd/mm/yyyy hh:mm.')
        datetime.strptime(value, '%d/%m/%Y %H:%M')
    if kind == 'so':
        if not re.fullmatch(r'[0-9]+', value):
            raise ValueError('Tổng tiền hóa đơn cần số nguyên đồng viết liền.')
        return int(value)
    return value.casefold() if family == RECEIPT and field == 'ten_cua_hang' else value


def read_state(path, task):
    entries = read_diff(path)
    family = TASKS[task]
    schema = FORM_SCHEMAS.get(task, FORM_SCHEMAS.get(family, {}))
    changes = {}
    for entry in entries:
        table = entry['table']
        normalized = entry
        row = entry['row']
        field = row.get('truong')
        if table == 'form_dap_an' and entry['op'] == 'update' and field in schema:
            value = form_value(row['gia_tri'], field, schema[field], family)
            normalized = {**entry, 'row': {**row, 'gia_tri': value}}
        changes.setdefault(table, Counter())[freeze(normalized)] += 1
    return entries, changes


def validate_reference(task, entries, report):
    family = TASKS[task]
    if family == LEAVE:
        decisions = Counter()
        ids = set()
        departments = set()
        for entry in entries:
            if entry['table'] != 'don_nghi_phep' or entry['op'] != 'update':
                raise ValueError('Tham chiếu nghỉ phép có thay đổi ngoài danh sách đơn.')
            old, row = entry['old'], entry['row']
            status, reason = row['trang_thai'], row['ma_ly_do']
            if (old['id'] in ids or old['trang_thai'] != 'cho_xu_ly' or old['ma_ly_do'] is not None
                    or row != {**old, 'trang_thai': status, 'ma_ly_do': reason}
                    or not ((status == 'duyet' and reason is None)
                            or (status == 'tu_choi' and reason in REJECTION_CODES))):
                raise ValueError('Tham chiếu nghỉ phép cần một quyết định hợp lệ cho mỗi đơn.')
            ids.add(old['id'])
            departments.add(old['phong'])
            decisions[status] += 1
        if len(departments) != 1 or any(report[key] != decisions[status] for key, status in LEAVE_FIELDS.items()):
            raise ValueError('Tham chiếu nghỉ phép không khớp phạm vi hoặc số quyết định trong báo cáo.')
        return

    schema = FORM_SCHEMAS.get(task) or FORM_SCHEMAS[family]
    fields = set()
    for entry in entries:
        if entry['table'] != 'form_dap_an' or entry['op'] != 'update':
            raise ValueError('Tham chiếu form có thay đổi ngoài ô đáp án.')
        old, row = entry['old'], entry['row']
        field = row['truong']
        if (field in fields or row['dinh_dang'] != schema.get(field)
                or row != {**old, 'gia_tri': row['gia_tri']} or old['gia_tri'] not in (None, '')):
            raise ValueError('Tham chiếu form có trường trùng, sai định dạng hoặc sai dữ liệu ban đầu.')
        fields.add(field)
    if fields != schema.keys():
        raise ValueError('Tham chiếu form thiếu trường bắt buộc.')
