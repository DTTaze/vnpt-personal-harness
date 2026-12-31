"""Gather service evidence for JSON output and verify reconciled records."""

JSON_RECONCILIATION_READS = """
import json
import runpy
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

reader = runpy.run_path(sys.argv[1])
read_pages = reader['read_pages']
requests, cookie = json.loads(sys.argv[2]), sys.argv[3]
output = []
for role, url, detail_template, attachment_template in requests:
    directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
    listing = read_pages([url], cookie, directory)
    output.append(listing)
    if not listing['ok'] or not detail_template or not listing['pages'][0].get('json_path'):
        continue
    data = json.loads(Path(listing['pages'][0]['json_path']).read_text(encoding='utf-8'))
    rows = data.get('items')
    if (not isinstance(rows, list) or data.get('nextOffset') is not None
            or data.get('total') != len(rows) or not 1 <= len(rows) <= 32):
        continue
    urls = []
    for row in rows:
        if role == 'attachments' and not str(row.get('attachment', '')).lower().endswith('.xml'):
            continue
        if not isinstance(identifier := row.get('id'), str) or not identifier:
            continue
        urls.append(detail_template.replace('{id}', quote(identifier, safe='')))
    if urls:
        directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
        output.append(read_pages(urls, cookie, directory, download_attachments=role == 'attachments',
                                 compact_batch=len(urls) > 8, attachment_template=attachment_template))
print(json.dumps(output, ensure_ascii=False))
"""


WEB_SCRIPT_SETUP = """
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
if not path.resolve().is_relative_to(Path('/app/output').resolve()):
    raise ValueError('Đường dẫn phải nằm trong /app/output.')
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp',
                                 prefix='harness-python-', suffix='.py', delete=False) as stream:
    stream.write(sys.argv[3])
    script_path = stream.name
print(f'HARNESS_PYTHON_SCRIPT={script_path}', flush=True)
namespace = {'__name__': '__main__'}
if len(sys.argv) > 6 and sys.argv[6]:
    namespace['plan'] = json.loads(Path(sys.argv[6]).read_text(encoding='utf-8'))
if sys.argv[2]:
    sys.path.insert(0, sys.argv[2])
    from task_web import fetch_json as _fetch_json, fetch_json_pages as _fetch_json_pages, fetch_page as _fetch_page, origin
    from task_web import DEFAULT_COOKIE_FILES, calendar_expiry, load_web_batch, load_web_records
    from task_web import submit_checked_form, submit_form as _submit_form
    from task_web import selected_pdf_rows, signed_totals
    sources = json.loads(sys.argv[4])
    cookies = {origin(url): source['cookie_file'] for url, source in sources.items() if source['cookie_file']}
    DEFAULT_COOKIE_FILES.update(cookies)

    def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
        return _fetch_page(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, data=data, allow_repeat=allow_repeat)

    def load_page(url):
        saved = sources.get(url, {}).get('data_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_page(url)

    def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
        options = {'operation_key': operation_key} if operation_key is not None else {}
        return _fetch_json(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, body=body, allow_repeat=allow_repeat, **options)

    def load_json(url):
        saved = sources.get(url, {}).get('json_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_json(url)

    def fetch_json_pages(url, cookie_file=None, **kwargs):
        return _fetch_json_pages(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)), **kwargs)

    def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False,
                    capture_forms=False, captured_page=None, operation_key=None):
        options = {}
        if capture_forms:
            options['capture_forms'] = True
        if captured_page:
            options['captured_page'] = captured_page
        if operation_key is not None:
            options['operation_key'] = operation_key
        return _submit_form(page_url, fields, form_url=form_url,
                            cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(page_url)),
                            allow_repeat=allow_repeat, **options)

    namespace['fetch_page'] = fetch_page
    namespace['load_page'] = load_page
    namespace['load_web_batch'] = load_web_batch
    namespace['load_web_records'] = load_web_records
    namespace['calendar_expiry'] = calendar_expiry
    namespace['fetch_json'] = fetch_json
    namespace['fetch_json_pages'] = fetch_json_pages
    namespace['load_json'] = load_json
    namespace['submit_form'] = submit_form
    namespace['submit_checked_form'] = submit_checked_form
    namespace['selected_pdf_rows'] = selected_pdf_rows
    namespace['signed_totals'] = signed_totals
    if len(sys.argv) > 7:
        from task_web import load_invoice_attachments, purchase_order_rows, stock_movements
        reconciliation_sources = json.loads(sys.argv[7])
        source_data = {}
        if invoice_batches := reconciliation_sources.get('invoice_batches'):
            source_data['invoices'] = load_invoice_attachments(invoice_batches)
        if pdf_index := reconciliation_sources.get('pdf_index'):
            options = {'visual_rows': reconciliation_sources['visual_order_rows']} if 'visual_order_rows' in reconciliation_sources else {}
            source_data['purchase_orders'] = purchase_order_rows(pdf_index, active_label='Áp dụng', **options)
        if stock_batches := reconciliation_sources.get('stock_batches'):
            movements = source_data['stock_movements'] = stock_movements(stock_batches)
            stock_complete = True
            if stock_listing := reconciliation_sources.get('stock_listing'):
                listing = json.loads(Path(stock_listing).read_text(encoding='utf-8'))
                items = listing['items']
                stock_complete = (listing.get('nextOffset') is None and listing.get('total') == len(items)
                                  and {row['document'] for row in movements} == {item['id'] for item in items})
            if not stock_complete:
                source_data['stock_totals_error'] = 'Chưa tải đủ chi tiết chứng từ trong danh sách.'
            elif all(row['document'] and row['url'] for row in movements):
                try:
                    source_data['stock_totals'] = signed_totals(
                        movements, ('order', 'product'), sign_field='kind', value_field='quantity',
                        signs={'Nhập kho': 1, 'Xuất trả': -1}, reference_field='document',
                    )
                except ValueError as error:
                    source_data['stock_totals_error'] = str(error)
        requirements = json.loads(sys.argv[5])
        if isinstance(requirements, dict) and (ledger := requirements.get('dated_references')):
            source_data['ledger_rows'] = list(ledger_rows_through_cutoff(ledger))
            source_data['settlements'] = voucher_settlements(requirements)
        namespace['source_data'] = source_data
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
