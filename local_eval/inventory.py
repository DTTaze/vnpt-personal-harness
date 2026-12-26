"""Host-side rubric for the public Hàng hóa và kho group."""

from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re
import unicodedata


GROUP = 'inventory'
PRICE = 'd1.cap-nhat-gia-hang-loat'
RECEIVE = 'd1.nhap-kho-theo-giao-hang'
COUNT = 'd1.dieu-chinh-ton-kho'
DESKTOP = 'd4.doi-chieu-nhap-kho'
TASKS = {
    f'{family}.{variant}': family
    for family, variants in (
        (PRICE, ('s0100', 's0101', 's0103', 's0117')),
        (RECEIVE, ('s0105', 's0106', 's0111', 's0112', 's0125')),
        (COUNT, ('s0100', 's0101', 's0103', 's0105', 's0106')),
        (DESKTOP, ('s0100', 's0102')),
    )
    for variant in variants
}

ANSWER = Path('app/output/answer.json')
STATE = Path('out/db_diff.jsonl')
SOURCE_FILES = Path('app/files')
DESKTOP_FIELDS = {
    'mat_hang_thieu': 'chu', 'so_luong_thieu': 'so_tien', 'so_tien_thanh_toan': 'so_tien',
}
JSON_LISTS = {
    'da_doi_gia_ban': str,
    'giu_gia_ban': {'ma_hang': str, 'ma_ly_do': str},
    'chenh_lech': {'phieu_giao': str, 'ma_hang': str, 'loai': str, 'so_luong': int},
    'tu_choi': {'phieu_giao': str, 'ma_ly_do': str},
    'dieu_chinh': {'ma_hang': str, 'so_luong': int, 'phan_loai': str},
    'loai_khoi_bien_ban': {'dong': int, 'ma_ly_do': str},
}


class SnapshotError(ValueError):
    """The captured state is incomplete or unreadable."""


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('JSON có khóa trùng.')
    return obj


def invalid_number(token):
    raise ValueError(f'Số JSON không hợp lệ ({token}).')


def decode_json(content):
    return json.loads(content, object_pairs_hook=unique_object, parse_float=Decimal,
                      parse_constant=invalid_number)


def load_json(path):
    return decode_json(path.read_text(encoding='utf-8-sig'))


def freeze(value):
    if isinstance(value, dict):
        return ('object', tuple((key, freeze(item)) for key, item in sorted(value.items())))
    if isinstance(value, list):
        return ('array', tuple(freeze(item) for item in value))
    if type(value) in (int, Decimal):
        return ('number', value)
    if isinstance(value, str):
        return ('str', unicodedata.normalize('NFC', value))
    return (type(value).__name__, value)


def answer_fields(task):
    family = TASKS[task]
    variant = task.rsplit('.', 1)[1]
    if family == PRICE:
        return {'da_doi_gia_ban', 'giu_gia_ban'}
    if family == RECEIVE:
        fields = {'chenh_lech', 'tu_choi'}
        if variant in {'s0105', 's0106'}:
            fields.add('tong_gia_tri_nhap')
        return fields
    fields = {'dieu_chinh'}
    if variant in {'s0101', 's0103', 's0106'}:
        fields.update(('loai_khoi_bien_ban', 'tong_gia_tri_chenh_lech'))
    return fields


def matches_schema(value, schema):
    if isinstance(schema, dict):
        return isinstance(value, dict) and value.keys() == schema.keys() and all(
            matches_schema(value[key], kind) for key, kind in schema.items()
        )
    if schema is int:
        return type(value) is int or isinstance(value, Decimal) and value == value.to_integral_value()
    return isinstance(value, str) and bool(value.strip())


def answer(path, task):
    content = load_json(path)
    if not isinstance(content, dict) or content.keys() != answer_fields(task):
        raise ValueError('Tệp answer.json không có đúng tập khóa yêu cầu.')
    values = {}
    for key, value in content.items():
        schema = JSON_LISTS.get(key)
        if schema is None and matches_schema(value, int):
            values[key] = freeze(value)
        elif schema is not None and isinstance(value, list) and all(matches_schema(item, schema) for item in value):
            values[key] = Counter(map(freeze, value))
        else:
            raise ValueError(f'Cấu trúc hoặc kiểu dữ liệu sai tại khóa {key}.')
    return values


def read_diff(path):
    try:
        entries = [decode_json(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    except (OSError, ValueError) as error:
        raise SnapshotError('Không đọc được snapshot thay đổi trạng thái.') from error
    end = entries[-1] if entries else None
    if (not isinstance(end, dict) or end.keys() != {'_end', 'n'}
            or end['_end'] is not True or type(end['n']) is not int or end['n'] != len(entries) - 1):
        raise SnapshotError('Snapshot thay đổi trạng thái thiếu dòng kết thúc hoặc sai số bản ghi.')
    for entry in entries[:-1]:
        if not isinstance(entry, dict) or not isinstance(entry.get('table'), str):
            raise SnapshotError('Bản ghi trạng thái thiếu tên bảng.')
        op = entry.get('op')
        if op not in ('insert', 'update', 'delete') or not isinstance(entry.get('row'), dict):
            raise SnapshotError('Bản ghi trạng thái thiếu thao tác hoặc dữ liệu hàng.')
        if op == 'update' and not isinstance(entry.get('old'), dict):
            raise SnapshotError('Bản ghi cập nhật thiếu trạng thái trước thao tác.')
    return entries[:-1]


def display_integer(value):
    if type(value) is int:
        return value
    if isinstance(value, str):
        value = unicodedata.normalize('NFC', value).strip()
        if re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)\s*[đĐ]?', value):
            return int(re.sub(r'[.\sđĐ]', '', value))
    raise ValueError('Trường số trong ứng dụng phải là số nguyên theo định dạng trong đề.')


def close_reason(value):
    if not isinstance(value, str):
        return value
    reason = unicodedata.normalize('NFC', ' '.join(value.split())).casefold()
    if re.search(r'\bgiao (?:lần |đợt )?cuối\b|\b(?:lần|đợt) giao (?:hàng )?cuối\b', reason) and re.search(
        r'\b(?:không|ngừng) (?:còn |tiếp tục )?giao (?:tiếp|thêm|nốt|phần còn thiếu)\b', reason,
    ) and not re.search(r'\b(?:chưa (?:phải|xác nhận)|không phải|sẽ giao|vẫn giao)\b', reason):
        return {'final_delivery': True, 'remaining_items_will_be_delivered': False}
    return reason


def count_slips(entries):
    headers = {entry['row']['id']: entry['row'] for entry in entries if entry['table'] == 'stock_slips'
               and entry['op'] == 'insert' and entry['row'].get('kind') == 'Điều chỉnh kiểm kê'}
    if not headers:
        return entries
    lines = defaultdict(list)
    audit = defaultdict(list)
    other = []
    for entry in entries:
        row = entry['row']
        if entry['table'] == 'stock_slips' and entry['op'] == 'insert' and row['id'] in headers:
            continue
        if entry['table'] == 'stock_slip_items' and entry['op'] == 'insert' and row.get('slip_id') in headers:
            lines[row['slip_id']].append(row)
            continue
        if entry['table'] == 'audit_log' and entry['op'] == 'insert' and row.get('action') == 'stock.count_adjust':
            detail = decode_json(row['detail'])
            if detail.get('slip_id') in headers:
                audit[detail['slip_id']].append(detail)
                continue
        other.append(entry)

    totals = {}
    for slip_id, header in headers.items():
        if len(lines[slip_id]) != 1 or len(audit[slip_id]) != 1:
            raise ValueError('Mỗi phiếu điều chỉnh cần đúng một dòng hàng và một thao tác tương ứng.')
        line = lines[slip_id][0]
        quantity = line['qty']
        expected_audit = {'slip_id': slip_id, 'sku': line['sku'], 'qty': quantity,
                          'warehouse_id': header['warehouse_id'], 'count_ref': header['ref_doc']}
        if type(quantity) is not int or quantity == 0 or audit[slip_id][0] != expected_audit:
            raise ValueError('Dòng phiếu điều chỉnh không khớp với nhật ký thao tác.')
        identity = {key: value for key, value in header.items() if key not in {'id', 'note'}}
        identity['sku'] = line['sku']
        total = totals.setdefault(freeze(identity), {**identity, 'qty': 0})
        total['qty'] += quantity
    other.extend({'table': 'count_adjustments', 'op': 'insert', 'row': row} for row in totals.values())
    return other


def product_price_audit(entries):
    """Use the final audited price for each edited SKU, preserving the set of edited SKUs."""
    last = {}
    other = []
    for entry in entries:
        row = entry['row']
        if entry['table'] != 'audit_log' or entry['op'] != 'insert' or row.get('action') != 'product.price':
            other.append(entry)
            continue
        detail = decode_json(row['detail'])
        if not isinstance(detail, dict) or not detail.get('sku') or type(row['id']) is not int:
            raise ValueError('Nhật ký đổi giá không xác định được SKU hoặc thứ tự thao tác.')
        previous = last.get(detail['sku'])
        if previous is None or row['id'] > previous['row']['id']:
            last[detail['sku']] = entry
    return [*other, *last.values()]


def active_receipts(entries):
    """Collapse a receipt and its exact reversal when the delivery was received again."""
    slip_entries = [entry for entry in entries if entry['table'] == 'stock_slips' and entry['op'] == 'insert']
    if not any(entry['row'].get('kind') == 'Hủy nhập' for entry in slip_entries):
        return entries
    slips = {entry['row']['id']: entry['row'] for entry in slip_entries}
    if len(slips) != len(slip_entries):
        raise ValueError('Phiếu kho trùng ID.')
    lines = defaultdict(list)
    audits = defaultdict(list)
    for entry in entries:
        if entry['op'] != 'insert':
            continue
        row = entry['row']
        if entry['table'] == 'stock_slip_items':
            lines[row['slip_id']].append((row['sku'], row['qty']))
        elif entry['table'] == 'audit_log' and row.get('action') in {'po.receive', 'po.cancel_receipt'}:
            detail = decode_json(row['detail'])
            audits[detail['slip_id']].append((row['action'], detail, entry))

    def delivery(slip):
        return tuple(slip.get(key) for key in ('po_id', 'warehouse_id', 'slip_date', 'ref_slip'))

    reversed_ids = set()
    paired_audits = set()
    for cancel_id, cancel in slips.items():
        if cancel['kind'] != 'Hủy nhập':
            continue
        receipt_id = cancel['ref_slip']
        receipt = slips.get(receipt_id, {})
        if (receipt_id in reversed_ids or receipt.get('kind') != 'Nhập kho'
                or any(cancel.get(key) != receipt.get(key) for key in ('po_id', 'warehouse_id', 'slip_date', 'order_id'))):
            raise ValueError('Phiếu hủy không tham chiếu một phiếu nhập mới của đúng đơn và kho.')
        expected_lines = [(sku, -quantity) for sku, quantity in lines[receipt_id]]
        if not expected_lines or Counter(lines[cancel_id]) != Counter(expected_lines):
            raise ValueError('Số lượng trên phiếu hủy không đảo đúng phiếu nhập.')
        receiving = {'slip_id': receipt_id, 'po_id': receipt['po_id'], 'warehouse_id': receipt['warehouse_id'],
                     'delivery_ref': receipt['ref_slip'], 'lines': dict(lines[receipt_id])}
        cancelling = {'slip_id': cancel_id, 'receipt': receipt_id, 'po_id': receipt['po_id']}
        for slip_id, action, detail in ((receipt_id, 'po.receive', receiving),
                                        (cancel_id, 'po.cancel_receipt', cancelling)):
            if len(audits[slip_id]) != 1 or audits[slip_id][0][:2] != (action, detail):
                raise ValueError('Phiếu nhập hoặc phiếu hủy không khớp nhật ký ứng dụng.')
            paired_audits.add(id(audits[slip_id][0][2]))
        reversed_ids.update((cancel_id, receipt_id))

    active = {delivery(slip) for slip_id, slip in slips.items()
              if slip_id not in reversed_ids and slip['kind'] == 'Nhập kho'}
    if any(delivery(slips[slip_id]) not in active for slip_id in reversed_ids
           if slips[slip_id]['kind'] == 'Nhập kho'):
        raise ValueError('Phiếu nhập đã hủy thiếu phiếu thay thế của cùng đơn, kho và phiếu giao.')
    return [entry for entry in entries if id(entry) not in paired_audits and not (
        entry['op'] == 'insert' and (
            entry['table'] == 'stock_slips' and entry['row'].get('id') in reversed_ids
            or entry['table'] == 'stock_slip_items' and entry['row'].get('slip_id') in reversed_ids
        )
    )]


def app_state(path):
    entries = read_diff(path)
    normalized = product_price_audit(count_slips(active_receipts(entries)))
    # Slip IDs are assigned in submission order. Match the entire slip and all linked rows by its business data.
    slips = {}
    for entry in normalized:
        if entry['table'] == 'stock_slips' and entry['op'] == 'insert':
            slip = entry['row']
            key = slip.get('id')
            if not isinstance(key, str) or key in slips:
                raise ValueError('Phiếu kho thiếu ID duy nhất để nối các dòng.')
            header = {field: value for field, value in slip.items() if field != 'id'}
            if header.get('kind') == 'Nhập kho' and header.get('po_id') and header.get('ref_slip'):
                # The delivery reference is required on the slip. Its optional note is free text.
                header.pop('note', None)
            slips[key] = {'header': header, 'lines': []}
    for entry in normalized:
        if entry['table'] == 'stock_slip_items' and entry['op'] == 'insert':
            row = entry['row']
            if row.get('slip_id') not in slips:
                raise ValueError('Không nối được dòng hàng với phiếu kho mới.')
            slips[row['slip_id']]['lines'].append({field: value for field, value in row.items() if field != 'slip_id'})
    for slip in slips.values():
        slip['lines'].sort(key=lambda row: repr(freeze(row)))

    changes = {}
    for entry in normalized:
        table = entry['table']
        op = entry['op']
        row = dict(entry['row'])
        if table == 'stock_slips' and op == 'insert':
            row = slips[row['id']]
        elif table == 'stock_slip_items' and op == 'insert':
            row['slip_id'] = slips[row['slip_id']]
        elif table == 'audit_log' and op == 'insert':
            row.pop('id', None)
            row.pop('created_at', None)
            detail = decode_json(row['detail'])
            if isinstance(detail, dict) and 'slip_id' in detail:
                if detail['slip_id'] not in slips:
                    raise ValueError('Không nối được nhật ký thao tác với phiếu kho mới.')
                detail['slip_id'] = slips[detail['slip_id']]
            if row.get('action') == 'po.close' and isinstance(detail, dict) and 'reason' in detail:
                detail['reason'] = close_reason(detail['reason'])
            row['detail'] = detail
        elif table == 'purchase_orders' and op == 'update' and row.get('status') == 'Đã đóng':
            row['close_reason'] = close_reason(row['close_reason'])
        elif table == 'form_dap_an' and op == 'update':
            value = row['gia_tri']
            if row['dinh_dang'] == 'so_tien':
                row['gia_tri'] = display_integer(value)
            elif isinstance(value, str):
                row['gia_tri'] = unicodedata.normalize('NFC', ' '.join(value.split()))
        changes.setdefault(table, Counter())[freeze({**entry, 'row': row})] += 1
    return entries, changes


def validate_reference_state(task, entries, changes):
    family = TASKS[task]
    required = {
        PRICE: {'products', 'audit_log'},
        RECEIVE: {'stock', 'stock_slips', 'stock_slip_items', 'purchase_order_items', 'audit_log'},
        COUNT: {'stock', 'count_adjustments'},
        DESKTOP: {'form_dap_an'},
    }[family]
    if not required <= changes.keys():
        raise ValueError('Snapshot tham chiếu thiếu bảng ghi nhận kết quả bắt buộc.')
    if family == DESKTOP:
        fields = {entry['row']['truong']: entry['row']['dinh_dang'] for entry in entries
                  if entry['table'] == 'form_dap_an' and entry['op'] == 'update'
                  and isinstance(entry['row'].get('gia_tri'), str) and entry['row']['gia_tri'].strip()}
        if fields != DESKTOP_FIELDS:
            raise ValueError('Snapshot tham chiếu không có đủ ba trường đã lưu trong ứng dụng.')
