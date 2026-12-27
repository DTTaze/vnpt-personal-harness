"""Host-side rubric for public web application workflows."""

from collections import Counter
from datetime import date
from pathlib import Path
import re

from desktop import has_text, normalized
from inventory import decode_json, freeze, load_json, read_diff


GROUP = 'web'
B2B = 'd5.don-hang-b2b'
PROMOTION = 'd6.ap-dung-ma-giam-gia'
REFUND = 'd6.hoan-tien'
WARRANTY = 'd5.tra-cuu-bao-hanh'
TENDER = 'd5.ho-so-du-thau'
TASKS = {
    f'{family}.{variant}': family
    for family, variants in (
        (B2B, ('s0100', 's0101', 's0104')),
        (PROMOTION, ('s0103', 's0104', 's0105', 's0107')),
        (REFUND, ('s0100', 's0101', 's0105', 's0106', 's0115')),
        (WARRANTY, ('s0101', 's0102', 's0103')),
        (TENDER, ('s0100', 's0101', 's0104')),
    )
    for variant in variants
}
SOURCE_WORKBOOKS = {B2B: Path('app/files/bang_gia.xlsx'), WARRANTY: Path('app/files/so_bao_hanh.xlsx')}
TENDER_SOURCE = Path('app/ho_so')
TENDER_PACKAGE = Path('app/output/ho_so_du_thau')
MAIL_LABELS = {
    B2B: ('Tổng cộng',),
    WARRANTY: ('Trạng thái bảo hành', 'Hạn bảo hành'),
    TENDER: ('Số tài liệu hợp lệ', 'Tài liệu hết hạn hoặc thiếu'),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fields(value, keys):
    return isinstance(value, dict) and value.keys() == set(keys)


def text_list(value):
    return isinstance(value, list) and all(has_text(item) for item in value)


def iso_date(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def valid_decision(item, amount_key, *, partial=False):
    if not fields(item, ('status', amount_key, 'reason_code')) or type(item[amount_key]) is not int:
        return False
    status, amount, reason = item['status'], item[amount_key], item['reason_code']
    return (status == 'DONE' and amount > 0 and reason is None
            or status == 'REFUSED' and amount == 0 and has_text(reason)
            or partial and status == 'PARTIAL' and amount > 0 and has_text(reason))


def read_answer(path, family):
    data = load_json(path)
    if family == B2B:
        require(fields(data, ('gia_lech', 'khong_nhan')) and all(map(text_list, data.values())),
                'Báo cáo đơn hàng thiếu hai danh sách mã hàng.')
        return {key: Counter(items) for key, items in data.items()}
    if family == PROMOTION:
        require(isinstance(data, dict) and data and all(has_text(key) and valid_decision(item, 'discount_vnd')
                for key, item in data.items()), 'Báo cáo mã giảm giá có quyết định sai cấu trúc hoặc thiếu yêu cầu.')
        return data
    if family == REFUND:
        require(valid_decision(data, 'refund_vnd', partial=True), 'Báo cáo hoàn tiền không hợp lệ.')
        return data
    if family == WARRANTY:
        require(fields(data, ('yeu_cau',)) and isinstance(data['yeu_cau'], dict) and data['yeu_cau'],
                'Báo cáo bảo hành thiếu danh sách yêu cầu.')
        for ticket, item in data['yeu_cau'].items():
            require(has_text(ticket) and fields(item, ('trang_thai', 'han_bao_hanh', 'dong_ticket')),
                    'Kết quả bảo hành thiếu trường bắt buộc.')
            status, expiry, closed = item['trang_thai'], item['han_bao_hanh'], item['dong_ticket']
            require(status == 'KHONG_DU_DIEU_KIEN' and expiry is None and closed is False
                    or status in ('CON_HAN', 'HET_HAN') and iso_date(expiry) and closed is True,
                    'Trạng thái, hạn bảo hành và quyết định đóng yêu cầu không nhất quán.')
        return data
    require(fields(data, ('hop_le', 'het_han', 'trung_lap')) and text_list(data['hop_le'])
            and text_list(data['het_han']) and isinstance(data['trung_lap'], list)
            and all(text_list(group) and len(group) == 2 and group[0] != group[1] for group in data['trung_lap']),
            'Báo cáo gói thầu thiếu mã hoặc cặp tệp trùng hợp lệ.')
    return {'hop_le': Counter(data['hop_le']), 'het_han': Counter(data['het_han']),
            'trung_lap': Counter(tuple(sorted(group)) for group in data['trung_lap'])}


def reply_fields(body, family):
    labels = MAIL_LABELS[family]
    values = {}
    for line in body.splitlines():
        label, separator, value = normalized(line).partition(':')
        label = label.rstrip()
        if label in labels:
            require(separator and label not in values and value.strip(), 'Nhãn thư trùng hoặc thiếu giá trị.')
            values[label] = value.strip()
    require(values.keys() == set(labels), 'Thư thiếu dòng nhãn bắt buộc.')
    if family == B2B:
        amount = re.fullmatch(r'([0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+) đ', values[labels[0]])
        require(amount, 'Tổng cộng trong thư phải là số nguyên kèm đơn vị đ.')
        return int(amount[1].replace('.', '')),
    if family == WARRANTY:
        status, expiry = (values[label] for label in labels)
        return status, None if expiry == 'Không áp dụng' else expiry
    count, excluded = (values[label] for label in labels)
    require(re.fullmatch(r'[0-9]+', count), 'Số tài liệu hợp lệ trong thư phải là số nguyên.')
    codes = () if excluded == 'Không' else tuple(sorted(code.strip() for code in excluded.split(',')))
    return int(count), codes


def new_rows(entries, table, normalize):
    rows = {}
    for entry in entries:
        if entry['table'] == table and entry['op'] == 'insert':
            row = entry['row']
            require(row['id'] not in rows, f'ID tự sinh trùng trong bảng {table}.')
            rows[row['id']] = normalize(dict(row))
    return rows


def order_header(row):
    row.pop('id')
    require(iso_date(row.pop('ordered_on')), 'Đơn hàng thiếu ngày tạo hợp lệ.')
    return row


def refund_row(row):
    row.pop('id')
    row.pop('created_at')
    require(type(row['amount']) is int and row['amount'] > 0 and has_text(row['reason']) and has_text(row['note']),
            'Phiếu hoàn tiền thiếu số tiền, lý do hoặc mã yêu cầu.')
    row['reason'] = normalized(row['reason'])
    row['note'] = normalized(row['note'])
    return row


def outbox_row(row, family):
    keys = ('to_addr', 'in_reply_to', 'subject', 'body')
    require(all(has_text(row[key]) for key in keys), 'Thư thiếu người nhận, tiêu đề, thư gốc hoặc nội dung.')
    return {'to_addr': row['to_addr'].strip(), 'in_reply_to': row['in_reply_to'].strip(),
            'body': list(reply_fields(row['body'], family))}


def optional_closures(entries, allowed):
    closed, audited = Counter(), Counter()
    retained = []
    for entry in entries:
        row = entry['row']
        if entry['table'] == 'tickets' and entry['op'] == 'update' and row['id'] in allowed:
            require(entry['old']['status'] in ('Mở', 'Mới') and row == {**entry['old'], 'status': 'Đã đóng'},
                    'Yêu cầu giảm giá có thay đổi ngoài thao tác đóng.')
            closed[row['id']] += 1
        elif entry['table'] == 'audit_log' and entry['op'] == 'insert' and row['action'] == 'ticket.close':
            detail = decode_json(row['detail'])
            require(fields(detail, ('ticket_id',)) and detail['ticket_id'] in allowed,
                    'Nhật ký đóng yêu cầu nằm ngoài phạm vi giảm giá.')
            audited[detail['ticket_id']] += 1
        else:
            retained.append(entry)
    require(closed == audited and all(count == 1 for count in closed.values()),
            'Yêu cầu giảm giá đã đóng thiếu nhật ký tương ứng hoặc bị đóng lặp.')
    return retained


def read_state(path, family, report):
    entries = read_diff(path)
    relevant = optional_closures(entries, report) if family == PROMOTION else entries
    orders = new_rows(relevant, 'orders', order_header) if family == B2B else {}
    refunds = new_rows(relevant, 'refunds', refund_row) if family == REFUND else {}
    mail = new_rows(relevant, 'outbox', lambda row: outbox_row(row, family)) if family in MAIL_LABELS else {}
    changes = {}
    for entry in relevant:
        table, op = entry['table'], entry['op']
        row = dict(entry['row'])
        if op == 'insert':
            if table == 'orders' and family == B2B:
                row = orders[row['id']]
            elif table == 'order_items' and family == B2B:
                row['order_id'] = orders[row['order_id']]
                row.pop('note', None)
            elif table == 'refunds' and family == REFUND:
                row = refunds[row['id']]
            elif table == 'outbox' and family in MAIL_LABELS:
                row = mail[row['id']]
            elif table == 'order_promotions' and family == PROMOTION:
                row.pop('applied_at', None)
            elif table == 'audit_log':
                row.pop('id')
                row.pop('created_at')
                action, detail = row['action'], decode_json(row['detail'])
                if family == B2B and action in ('order.create', 'order.add_item'):
                    detail['order_id'] = orders[detail['order_id']]
                    if action == 'order.create':
                        detail.pop('note', None)
                elif family == REFUND and action == 'refund.create':
                    detail['refund_id'] = refunds[detail['refund_id']]
                elif family in MAIL_LABELS and action == 'mail.send':
                    reply = mail[detail['outbox_id']]
                    require(detail['to'] == reply['to_addr'] and detail['in_reply_to'] == reply['in_reply_to'],
                            'Nhật ký gửi thư không khớp người nhận và mã thư gốc.')
                    detail['outbox_id'] = reply
                row['detail'] = detail
        changes.setdefault(table, Counter())[freeze({**entry, 'row': row})] += 1
    return entries, changes


def validate_reference(task, entries, report):
    family = TASKS[task]
    replies = [reply_fields(entry['row']['body'], family) for entry in entries
               if entry['table'] == 'outbox' and entry['op'] == 'insert']
    if family == PROMOTION:
        amounts = Counter(entry['row']['amount'] for entry in entries if entry['table'] == 'order_promotions'
                          and entry['op'] in ('insert', 'update'))
        require(amounts == Counter(item['discount_vnd'] for item in report.values() if item['status'] == 'DONE'),
                'Các khoản giảm giá tham chiếu không khớp báo cáo.')
    elif family == REFUND:
        total = sum(entry['row']['amount'] for entry in entries if entry['table'] == 'refunds' and entry['op'] == 'insert')
        require(total == report['refund_vnd'], 'Phiếu hoàn tiền tham chiếu không khớp tổng tiền báo cáo.')
    elif family == B2B:
        orders = Counter(entry['row']['customer_id'] for entry in entries
                         if entry['table'] == 'orders' and entry['op'] == 'insert')
        require(orders and all(count == 1 for count in orders.values())
                and (not task.endswith('.s0104') and len(replies) >= len(orders) or task.endswith('.s0104') and not replies),
                'Tham chiếu chưa có đủ đơn hàng hoặc thư trả lời theo đề.')
    elif family == WARRANTY:
        tickets = report['yeu_cau']
        closed = Counter(entry['row']['id'] for entry in entries if entry['table'] == 'tickets'
                         and entry['op'] == 'update' and entry['old']['status'] == 'Mở' and entry['row']['status'] == 'Đã đóng')
        require(closed == Counter(ticket for ticket, item in tickets.items() if item['dong_ticket'])
                and Counter(replies) == Counter((item['trang_thai'], item['han_bao_hanh']) for item in tickets.values()),
                'Thư hoặc yêu cầu đã đóng trong tham chiếu không khớp báo cáo bảo hành.')
    else:
        require(replies == [(report['hop_le'].total(), tuple(sorted(report['het_han'].elements())))],
                'Thư nộp hồ sơ tham chiếu không khớp báo cáo.')
