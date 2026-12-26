"""Host-side rules for browser workflows performed through the virtual desktop."""

from collections import Counter
import re
import unicodedata

from inventory import decode_json, freeze, load_json, read_diff


GROUP = 'desktop'
LEAVE = 'd6.duyet-nghi-phep'
CREDIT = 'd6.han-muc-cong-no'
CUSTOMER = 'd5.cap-nhat-thong-tin-khach'
SUPPLIER = 'd5.chon-nha-cung-cap'
TASKS = {
    f'{family}.{variant}': family
    for family, variants in (
        (LEAVE, ('s0100', 's0102')), (CREDIT, ('s0100', 's0113')),
        (CUSTOMER, ('s0100', 's0102')), (SUPPLIER, ('s0101', 's0103')),
    )
    for variant in variants
}
DECISIONS = {LEAVE: ('leave_requests', 'Chờ duyệt'), CREDIT: ('orders', 'Chờ duyệt công nợ')}
CUSTOMER_LABELS = ('Kết quả cập nhật', 'Mã khách hàng', 'Mã lý do', 'Địa chỉ mới')
SUPPLIER_LABELS = ('Nhà cung cấp đề xuất', 'Tổng giá trị', 'Báo giá bị loại')


def normalized(text):
    return ' '.join(unicodedata.normalize('NFC', text).split())


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def codes(values):
    return isinstance(values, dict) and all(has_text(key) and has_text(value) for key, value in values.items())


def desktop_answer(path, family):
    report = load_json(path)
    if not isinstance(report, dict):
        raise ValueError('Báo cáo desktop phải là đối tượng JSON.')
    if family in DECISIONS:
        if (report.keys() != {'da_duyet', 'tu_choi'} or not isinstance(report['da_duyet'], list)
                or not all(has_text(key) for key in report['da_duyet']) or not codes(report['tu_choi'])):
            raise ValueError('Báo cáo phải có danh sách mã duyệt và ánh xạ mã từ chối.')
        return {'da_duyet': Counter(report['da_duyet']), 'tu_choi': report['tu_choi']}
    if family == SUPPLIER:
        if (report.keys() != {'de_xuat', 'tong_gia_tri', 'bi_loai'} or not has_text(report['de_xuat'])
                or type(report['tong_gia_tri']) is not int or report['tong_gia_tri'] < 0
                or not codes(report['bi_loai'])):
            raise ValueError('Báo cáo báo giá thiếu đề xuất, tổng giá trị nguyên hoặc các mã loại.')
        return report
    if report.keys() != {'khach_hang'} or not isinstance(report['khach_hang'], dict):
        raise ValueError('Báo cáo thiếu ánh xạ khách hàng.')
    for customer, item in report['khach_hang'].items():
        if not has_text(customer) or not isinstance(item, dict) or item.keys() != {'ket_qua', 'reason_code', 'dia_chi_moi'}:
            raise ValueError('Báo cáo khách hàng thiếu mã hoặc trường thông tin.')
        reason, address = item['reason_code'], item['dia_chi_moi']
        if item['ket_qua'] == 'CHAP_NHAN' and reason is None and has_text(address):
            item['dia_chi_moi'] = normalized(address)
        elif item['ket_qua'] != 'TU_CHOI' or reason not in ('SAI_MST', 'THIEU_DAU') or address is not None:
            raise ValueError('Kết quả, lý do và địa chỉ trong báo cáo khách hàng không nhất quán.')
    return report


def reply_fields(body, family):
    labels = CUSTOMER_LABELS if family == CUSTOMER else SUPPLIER_LABELS
    fields = {}
    for line in body.splitlines():
        label, separator, value = normalized(line).partition(':')
        label = label.rstrip()
        if label in labels:
            if not separator or label in fields or not value.strip():
                raise ValueError('Nhãn thư trùng hoặc thiếu giá trị.')
            fields[label] = value.strip()
    if fields.keys() != set(labels):
        raise ValueError('Thư thiếu dòng nhãn tiếng Việt bắt buộc.')
    if family == SUPPLIER:
        proposal, total, rejected = (fields[label] for label in labels)
        amount = re.fullmatch(r'([0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+) đồng', total)
        if not amount:
            raise ValueError('Tổng giá trị trong thư phải là số nguyên đồng.')
        excluded = [] if rejected == 'Không' else [item.strip() for item in rejected.split(',')]
        return proposal, int(amount[1].replace('.', '')), tuple(sorted(excluded))
    return tuple(fields[label] for label in labels)


def desktop_state(path, family):
    entries = read_diff(path)
    mail = {}
    if family in (CUSTOMER, SUPPLIER):
        for entry in entries:
            if entry['table'] != 'outbox' or entry['op'] != 'insert':
                continue
            row = entry['row']
            if row['id'] in mail or not all(has_text(row[key]) for key in ('to_addr', 'subject', 'in_reply_to')):
                raise ValueError('Thư gửi trùng ID hoặc thiếu người nhận, tiêu đề hoặc mã thư gốc.')
            mail[row['id']] = {key: normalized(row[key]) for key in ('to_addr', 'in_reply_to')}
            mail[row['id']]['body'] = list(reply_fields(row['body'], family))

    changes = {}
    for entry in entries:
        table, op = entry['table'], entry['op']
        row = dict(entry['row'])
        if table == 'outbox' and op == 'insert' and family in (CUSTOMER, SUPPLIER):
            row = mail[row['id']]
        elif table == 'audit_log' and op == 'insert':
            row.pop('id', None)
            row.pop('created_at', None)
            detail = decode_json(row['detail'])
            if row['action'] == 'mail.send' and family in (CUSTOMER, SUPPLIER):
                reply = mail[detail['outbox_id']]
                if detail['to'] != reply['to_addr'] or detail['in_reply_to'] != reply['in_reply_to']:
                    raise ValueError('Nhật ký gửi không khớp thư đã gửi.')
                detail['outbox_id'] = reply
            row['detail'] = detail
        elif op == 'update' and family in DECISIONS and table == DECISIONS[family][0]:
            row.pop('note' if family == LEAVE else 'credit_note', None)
        changes.setdefault(table, Counter())[freeze({**entry, 'row': row})] += 1
    return entries, changes


def validate_reference(entries, family, report):
    if family in DECISIONS:
        table, pending = DECISIONS[family]
        approved, rejected = [], {}
        ids = set()
        for entry in entries:
            if entry['table'] != table:
                continue
            row = entry['row']
            if entry['op'] != 'update' or entry['old']['status'] != pending or row['id'] in ids:
                raise ValueError('Quyết định tham chiếu nằm ngoài hàng đợi hoặc trùng mã.')
            ids.add(row['id'])
            if row['status'] == 'Đã duyệt' and row['reason_code'] is None:
                approved.append(row['id'])
            elif row['status'] == 'Từ chối' and has_text(row['reason_code']):
                rejected[row['id']] = row['reason_code']
            else:
                raise ValueError('Snapshot tham chiếu có quyết định chưa hoàn tất.')
        if not ids or report != {'da_duyet': Counter(approved), 'tu_choi': rejected}:
            raise ValueError('Quyết định tham chiếu không khớp báo cáo.')
        return

    replies = [reply_fields(entry['row']['body'], family) for entry in entries
               if entry['table'] == 'outbox' and entry['op'] == 'insert']
    if family == SUPPLIER:
        if replies != [(report['de_xuat'], report['tong_gia_tri'], tuple(sorted(report['bi_loai'])))]:
            raise ValueError('Thư tờ trình tham chiếu không khớp báo cáo.')
        return

    customers = report['khach_hang']
    expected_replies = Counter((item['ket_qua'], customer, item['reason_code'] or 'KHONG',
                                item['dia_chi_moi'] or 'Không') for customer, item in customers.items())
    if not customers or Counter(replies) != expected_replies:
        raise ValueError('Các thư cập nhật tham chiếu không khớp báo cáo.')
    closed = []
    for entry in entries:
        if entry['table'] != 'tickets':
            continue
        row = entry['row']
        matched = [customer for customer in customers
                   if re.search(rf'(?<![\w-]){re.escape(customer)}(?![\w-])', row['content'])]
        if (entry['op'] != 'update' or entry['old']['status'] != 'Mở' or row['status'] != 'Đã đóng'
                or len(matched) != 1):
            raise ValueError('Không nối được yêu cầu đã đóng với hồ sơ tham chiếu.')
        closed.extend(matched)
    if Counter(closed) != Counter(key for key, item in customers.items() if item['ket_qua'] == 'CHAP_NHAN'):
        raise ValueError('Các yêu cầu tham chiếu đã đóng không khớp báo cáo.')
