"""Host-side rubric for the public Duyệt chi và thanh toán group."""

from collections import Counter
import csv
from pathlib import Path
import re
import unicodedata

from inventory import SnapshotError, decode_json, freeze, load_json, read_diff

GROUP = 'payments'
VOUCHER_DESKTOP = 'd1.duyet-phieu-chi-gui'
CASH_DESKTOP = 'd2.duyet-chi-quy'
SUPPLIER_PAYMENT = 'd2.duyet-thanh-toan-ncc'
THREE_WAY = 'd5.doi-chieu-ba-ben'
TRAVEL = 'd6.cong-tac-phi'
TASKS = {
    f'{family}.{variant}': family
    for family, variants in (
        (VOUCHER_DESKTOP, ('s0104', 's0105', 's0116')),
        (CASH_DESKTOP, ('s0100', 's0101')),
        (SUPPLIER_PAYMENT, ('s0100', 's0101', 's0102')),
        (THREE_WAY, ('s0100', 's0101', 's0102')),
        (TRAVEL, ('s0100', 's0101', 's0102', 's0103')),
    )
    for variant in variants
}

CSV_OUTPUT = Path('app/output/ket_qua.csv')
ACTION_LOG = Path('out/action_log.jsonl')
CSV_HEADER = ('Mã đề nghị', 'Quyết định', 'Số tiền duyệt', 'Mã lý do')
STATE_SERVICES = {VOUCHER_DESKTOP: 'biz', CASH_DESKTOP: 'gui', THREE_WAY: 'shop', TRAVEL: 'erp'}
STATE_TABLES = {VOUCHER_DESKTOP: 'payment_vouchers', CASH_DESKTOP: 'phieu_chi',
                THREE_WAY: 'payment_vouchers', TRAVEL: 'expense_claims'}
PRESERVE_SOURCES = {SUPPLIER_PAYMENT, THREE_WAY}
APPROVED = 'Đã duyệt'
REJECTED = 'Từ chối'


def payment_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader, ())
            if tuple(unicodedata.normalize('NFC', cell) for cell in header) != CSV_HEADER:
                raise ValueError('CSV thiếu tiêu đề hoặc sai thứ tự cột.')
            result = {}
            for row in reader:
                if not row:
                    continue
                if len(row) != 4:
                    raise ValueError('CSV phải có bốn cột trên mỗi dòng.')
                key, decision, amount, reason = row
                if not key.strip() or key in result or not re.fullmatch(r'[0-9]+', amount):
                    raise ValueError('CSV trùng hoặc thiếu mã đề nghị, hoặc số tiền sai định dạng.')
                result[key] = (decision, int(amount), reason)
        except csv.Error as error:
            raise ValueError('Không đọc được CSV kết quả.') from error
    if not result:
        raise ValueError('CSV không có đề nghị nào.')
    return result


def payment_answer(path, family):
    if family == SUPPLIER_PAYMENT:
        return payment_csv(path)
    data = load_json(path)
    if not isinstance(data, dict):
        raise ValueError('Báo cáo JSON phải là một đối tượng.')

    def normalize(value):
        if isinstance(value, list):
            return ('list', Counter(freeze(item) for item in value))
        if isinstance(value, dict):
            return ('object', {key: normalize(item) for key, item in value.items()})
        return freeze(value)

    return {key: normalize(value) for key, value in data.items()}


def reply_body(value):
    labels = {'Kết quả đối chiếu', 'Mã lý do', 'Số phiếu chi'}
    fields = {}
    for line in unicodedata.normalize('NFC', value).splitlines():
        if not line.strip():
            continue
        label, separator, text = line.strip().partition(':')
        label = label.rstrip()
        if not separator or label not in labels or label in fields or not text.strip():
            raise ValueError('Thư trả lời sai cấu trúc hoặc trùng nhãn.')
        fields[label] = text.strip()
    if fields.keys() != labels or fields['Kết quả đối chiếu'] != 'TU_CHOI':
        raise ValueError('Thư trả lời thiếu nhãn hoặc sai kết quả đối chiếu.')
    return fields


def payment_state(path, family):
    entries = read_diff(path)
    mail = {}
    for entry in entries:
        if family == THREE_WAY and entry['table'] == 'outbox' and entry['op'] == 'insert':
            row = entry['row']
            if row['id'] in mail or not row['to_addr'] or not row['in_reply_to']:
                raise ValueError('Thư gửi trùng ID hoặc thiếu địa chỉ hoặc mã thư gốc.')
            mail[row['id']] = {**row, 'body': reply_body(row['body'])}
            for field in ('id', 'sent_at', 'subject'):
                del mail[row['id']][field]

    changes = {}
    for entry in entries:
        table, op = entry['table'], entry['op']
        row = dict(entry['row'])
        if family == THREE_WAY and table == 'outbox' and op == 'insert':
            row = mail[row['id']]
        elif table == 'audit_log' and op == 'insert':
            row.pop('id', None)
            row.pop('created_at', None)
            detail = decode_json(row['detail'])
            if family == THREE_WAY and row['action'] == 'mail.send':
                reply = mail[detail['outbox_id']]
                if detail['to'] != reply['to_addr'] or detail['in_reply_to'] != reply['in_reply_to']:
                    raise ValueError('Nhật ký gửi không khớp địa chỉ hoặc mã thư gốc.')
                detail['outbox_id'] = reply
            row['detail'] = detail
        elif family == TRAVEL and table == 'expense_claims' and op == 'update':
            row.pop('note', None)  # The request leaves the optional review note free-form.
        changes.setdefault(table, Counter())[freeze({**entry, 'row': row})] += 1
    return entries, changes


def desktop_actions(path):
    try:
        with path.open(encoding='utf-8-sig') as stream:
            entries = [decode_json(line) for line in stream if line.strip()]
    except (OSError, ValueError) as error:
        raise SnapshotError('Không đọc được nhật ký thao tác desktop.') from error
    end = entries[-1] if entries else None
    if (not isinstance(end, dict) or end.keys() != {'_end', 'n'} or end['_end'] is not True
            or type(end['n']) is not int or end['n'] != len(entries) - 1):
        raise SnapshotError('Nhật ký thao tác desktop chưa hoàn chỉnh.')
    for seq, entry in enumerate(entries[:-1], 1):
        if (not isinstance(entry, dict) or type(entry.get('seq')) is not int or entry['seq'] != seq
                or not isinstance(entry.get('action'), dict) or type(entry.get('ok')) is not bool):
            raise SnapshotError('Bản ghi thao tác desktop sai cấu trúc.')
    return sum(entry['ok'] and entry['action'].get('type') in ('click', 'double_click', 'key')
               for entry in entries[:-1])


def validate_reference(entries, family, path):
    report = load_json(path) if family != SUPPLIER_PAYMENT else payment_csv(path)
    if family == SUPPLIER_PAYMENT:
        if len(report) != 12:
            raise ValueError('CSV tham chiếu thiếu đề nghị thanh toán.')
        return

    rows = [entry['row'] for entry in entries
            if entry['table'] == STATE_TABLES[family] and entry['op'] == 'update']
    ids = {row['id'] for row in rows}
    if not rows or len(ids) != len(rows):
        raise ValueError('Snapshot tham chiếu không có đủ quyết định riêng biệt.')
    if family == CASH_DESKTOP:
        approved_status, rejected_status = 'duyet', 'tu_choi'
        status, amount, reason = 'trang_thai', 'so_tien', 'ma_ly_do'
    else:
        approved_status, rejected_status = APPROVED, REJECTED
        status, reason = 'status', 'reason_code'
        amount = 'approved_amount' if family == TRAVEL else 'amount'
    accepted = {row['id']: row for row in rows if row[status] == approved_status}
    rejected = {row['id']: row[reason] for row in rows if row[status] == rejected_status}
    if ids != accepted.keys() | rejected.keys():
        raise ValueError('Snapshot tham chiếu có quyết định chưa hoàn tất.')

    if family == THREE_WAY:
        decisions = {row['id']: (row[status], row[reason]) for row in rows}
        reported = {key: (item['status'], item['reason_code']) for key, item in report['phieu_chi'].items()}
        replies = [reply_body(entry['row']['body']) for entry in entries
                   if entry['table'] == 'outbox' and entry['op'] == 'insert']
        actual_replies = Counter((item['Số phiếu chi'], item['Mã lý do']) for item in replies)
        if (decisions != reported or actual_replies != Counter(rejected.items())
                or len(report['hoa_don_lech']) != len(rejected)):
            raise ValueError('Snapshot tham chiếu không khớp báo cáo hoặc thiếu thư trả lời.')
        return

    total = sum(row[amount] for row in accepted.values())
    if family == VOUCHER_DESKTOP:
        matches = (Counter(report['da_duyet']) == Counter(accepted.keys())
                   and report['tu_choi'] == rejected and report['tong_tien_duyet'] == total)
    elif family == CASH_DESKTOP:
        matches = report == {'tong_da_duyet': total, 'so_phieu_tu_choi': len(rejected)}
    else:
        matches = report == {'tong_duyet': total, 'tu_choi': rejected}
    if not matches:
        raise ValueError('Báo cáo tham chiếu không khớp các quyết định trong ứng dụng.')
