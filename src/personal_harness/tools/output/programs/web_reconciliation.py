"""Gather service evidence for JSON output and verify reconciled records."""

JSON_RECONCILIATION_READS = """
import json
import runpy
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

MAX_DETAIL_ROWS = 32


def read_batch(read_pages, urls, cookie, **options):
    try:
        directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
        return read_pages(urls, cookie, directory, **options)
    except (OSError, ValueError, LookupError) as error:
        return {'ok': False, 'error': 'read_failed', 'message': str(error)[:500]}


def detail_rows(listing):
    if not listing['ok'] or not listing['pages'] or not (path := listing['pages'][0].get('json_path')):
        return []
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    rows = data.get('items')
    total = data.get('total')
    if (not isinstance(rows, list) or data.get('nextOffset') is not None
            or type(total) is not int or total != len(rows) or not 1 <= len(rows) <= MAX_DETAIL_ROWS):
        return []
    return rows


def detail_urls(rows, template, *, attachments):
    urls = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if attachments and not str(row.get('attachment', '')).casefold().endswith('.xml'):
            continue
        if not isinstance(identifier := row.get('id'), str) or not identifier:
            continue
        urls.append(template.replace('{id}', quote(identifier, safe='')))
    return urls


def collect_batches(read_pages, requests, cookie):
    batches = []
    for role, url, detail_template, attachment_template in requests:
        listing = read_batch(read_pages, [url], cookie)
        batches.append(listing)
        if not detail_template:
            continue
        attachments = role == 'attachments'
        urls = detail_urls(detail_rows(listing), detail_template, attachments=attachments)
        if urls:
            batches.append(read_batch(read_pages, urls, cookie, download_attachments=attachments,
                                      compact_batch=len(urls) > 8, attachment_template=attachment_template))
    return batches


reader = runpy.run_path(sys.argv[1])
requests, cookie = json.loads(sys.argv[2]), sys.argv[3]
print(json.dumps(collect_batches(reader['read_pages'], requests, cookie), ensure_ascii=False))
"""


RECONCILIATION_FACTS = """
def reconciliation_facts(sources, requirements):
    scope = requirements['listing_scope']
    records = observed_record_rows(scope, named=True)
    if not records:
        raise ValueError('Chưa xác minh được các phiếu đang chờ trong phạm vi.')
    facts = {}
    for record, row in records.items():
        matches = list(invoice_matches(row.values(), sources['invoices']))
        if len(matches) != 1 or record not in sources['settlements']:
            raise ValueError(f'{record}: cần một hóa đơn ghép duy nhất và số dư đã đối chiếu.')
        invoice, = matches
        key, order = invoice_identity(invoice)
        selected = sources['purchase_orders'].get(order + '.pdf')
        if (not selected or selected['unparsed_rows'] or len(selected['sellers']) != 1
                or not selected['items'] or not invoice['lines']):
            raise ValueError(f'{record}: cần đủ các dòng hiệu lực của đơn {order}.')
        invoice_items = {}
        for line in invoice['lines']:
            code = line['mhhdvu']
            if not code or code in invoice_items:
                raise ValueError(f'{record}: mã hàng hóa đơn thiếu hoặc trùng.')
            invoice_items[code] = (int(line['sluong']), int(line['dgia']))
        stock = {sku: data['total'] for (parent, sku), data in sources['stock_totals'].items() if parent == order}
        order_items = {}
        for line in selected['items']:
            codes = set(line['codes'])
            corroborated = codes & (invoice_items.keys() | stock.keys())
            if len(corroborated) > 1 or len(codes) > 1 and not corroborated:
                raise ValueError(f'{record}: mã hàng OCR còn mơ hồ.')
            code = next(iter(corroborated or codes))
            if code in order_items:
                raise ValueError(f'{record}: mã hàng đơn mua trùng.')
            order_items[code] = (line['quantity'], line['unit_price'])
        settlement = sources['settlements'][record]
        proposed = row.get('số tiền', '')
        if not re.fullmatch(r'[0-9]+(?:[.][0-9]{3})* *(?:đ|VND)?', proposed, re.I):
            raise ValueError(f'{record}: không đọc được số tiền phiếu.')
        voucher_amount = int(re.match(r'[0-9.]+', proposed)[0].replace('.', ''))
        order_quantity = {code: value[0] for code, value in order_items.items()}
        invoice_quantity = {code: value[0] for code, value in invoice_items.items()}
        stock_quantity = {code: qty for code, qty in stock.items() if qty}
        facts[record] = {**settlement, 'invoice_number': key[-1],
            'seller_mismatch': key[0] != selected['sellers'][0]['tax_id'],
            'zero_remaining': settlement['remaining'] == 0,
            'quantity_mismatch': stock_quantity != order_quantity or stock_quantity != invoice_quantity,
            'amount_mismatch': (
                any(invoice_items[code][1] != item[1] for code, item in order_items.items() if code in invoice_items)
                or sum(line['line_total'] for line in selected['items']) != int(invoice['payment']['tgtttbso'])
                or voucher_amount != settlement['remaining']
            )}
    return facts

def apply_reconciliation_rules(facts, rules, requirements):
    conditions = {'seller_mismatch', 'zero_remaining', 'quantity_mismatch', 'amount_mismatch'}
    if {rule['condition'] for rule in rules} != conditions or len(rules) != len(conditions):
        raise ValueError('Cần đủ bốn điều kiện và đúng thứ tự ưu tiên trong quy chế.')
    if any(not re.fullmatch('[A-Z][A-Z0-9_]+', rule['code']) for rule in rules):
        raise ValueError('Mã lý do phải lấy nguyên văn từ quy chế.')
    if len({rule['code'] for rule in rules}) != len(rules):
        raise ValueError('Các điều kiện phải có mã lý do phân biệt.')
    amount_field, = requirements['entry_integers']
    rejected_field, = requirements['root_lists']
    references_field = requirements['dated_references']['field']
    if set(requirements['entry_fields']) != {'status', 'reason_code', amount_field, references_field}:
        raise ValueError('Lược đồ báo cáo cần trạng thái, lý do, số dư và bút toán.')
    entries, rejected = {}, []
    for record, fact in facts.items():
        reason = next((rule['code'] for rule in rules if fact[rule['condition']]), None)
        if reason:
            rejected.append(fact['invoice_number'])
        elif fact['remaining'] <= 0:
            raise ValueError(f'{record}: quy chế không cho duyệt số dư không dương.')
        entries[record] = {'status': 'Từ chối' if reason else 'Đã duyệt', 'reason_code': reason,
                           amount_field: fact['remaining'], references_field: fact['references']}
    return {requirements['container_key']: entries, rejected_field: rejected}
"""
