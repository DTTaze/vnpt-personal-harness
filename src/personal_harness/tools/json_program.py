"""Container scripts for JSON output and service reconciliation."""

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


JSON_OUTPUT_CHECK = """
import csv
import json
import re
from datetime import date

def valid_iso_date(value, nullable):
    if value is None:
        return nullable
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False

def ledger_rows_through_cutoff(rule):
    cutoff = date.fromisoformat(rule['cutoff'])
    with open(rule['path'], encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream, delimiter=rule['delimiter']):
            try:
                posted = date.fromisoformat(row[rule['date_column']])
            except (TypeError, ValueError):
                continue
            if posted <= cutoff:
                yield row

def dated_references(records, rule):
    eligible = {row[rule['reference_column']] for row in ledger_rows_through_cutoff(rule)}
    invalid = {}
    for key, entry in records.items():
        values = entry[rule['field']]
        unknown = [value for value in values if not isinstance(value, str) or value not in eligible]
        if unknown or len(set(value for value in values if isinstance(value, str))) != len(values):
            invalid[key] = unknown[:8]
    return invalid

def observed_record_rows(rule, *, named=False):
    with open(rule['path'], encoding='utf-8') as stream:
        source = json.load(stream)
    if rule.get('format') == 'json_items':
        rows = source['items']
        if source.get('nextOffset') is not None or source['total'] != len(rows):
            return {}
        records = {}
        for row in rows:
            identifier = row['id']
            if (isinstance(identifier, str) and identifier.startswith(rule['key_prefix'])
                    and row['department'].strip().casefold() == rule['scope_value']
                    and row['status'].strip().casefold() == rule['state']):
                fields = {'nội dung': row['purpose'], 'số tiền': str(row['amount'])}
                records[identifier] = fields if named else list(fields.values())
        return records
    tables = source['tables']
    table = tables[rule['table_index']]
    headers = [header.strip().casefold() for header in table['headers']]
    scope_col = headers.index(rule['scope_column'])
    state_col = headers.index(rule['state_column'])
    records = {}
    for row in table['rows']:
        if len(row) != len(headers):
            continue
        if row[scope_col].strip().casefold() != rule['scope_value'] or row[state_col].strip().casefold() != rule['state']:
            continue
        matches = [cell.strip() for cell in row if cell.strip().startswith(rule['key_prefix'])
                   and len(cell.split()) == 1]
        if len(matches) == 1:
            records[matches[0]] = dict(zip(headers, row)) if named else row
    return records

def invoice_identity(invoice):
    header = invoice['header']
    return (invoice['seller'].get('mst'), header.get('khhdon'), header.get('shdon')), header.get('sopo')

def row_tokens(cells):
    return set(re.findall(r'[\\w-]+', ' '.join(cells)))

def invoice_matches(cells, invoices):
    tokens = row_tokens(cells)
    for invoice in invoices:
        key, order = invoice_identity(invoice)
        if all(key) and order in tokens and key[-1] in tokens:
            yield invoice

def voucher_settlements(rule):
    if not {'listing_scope', 'dated_references', 'invoice_indexes'} <= rule.keys():
        return {}
    ledger = rule['dated_references']
    if not ledger.get('electronic_invoice_keys'):
        return {}
    columns = ('mst_ban', 'ky_hieu', 'so_hoa_don')
    required = {*columns, 'trang_thai', 'loai', 'so_tien'}
    totals = {}
    for row in ledger_rows_through_cutoff(ledger):
        if not required <= row.keys():
            return {}
        if row['trang_thai'] != 'DA_GHI_SO' or row['loai'] not in {'CHI', 'DAO'}:
            continue
        key = tuple(row[column] for column in columns)
        total, refs = totals.setdefault(key, [0, []])
        try:
            totals[key][0] = total + (1 if row['loai'] == 'CHI' else -1) * int(row['so_tien'])
        except (TypeError, ValueError):
            return {}
        refs.append(row[ledger['reference_column']])
    invoices = {}
    for index in rule['invoice_indexes']:
        with open(index, encoding='utf-8') as stream:
            pages = json.load(stream)
        for page in pages:
            for asset in page.get('attachments', ()):
                if not (invoice := asset.get('invoice')):
                    continue
                header = invoice['header']
                key = (invoice['seller'].get('mst'), header.get('khhdon'), header.get('shdon'))
                order = header.get('sopo')
                if all(key) and order:
                    invoices[page['url'], asset['url']] = invoice
    result = {}
    for record, row in observed_record_rows(rule['listing_scope']).items():
        matches = {(invoice_identity(i)[0], i['payment'].get('tgtttbso')) for i in invoice_matches(row, invoices.values())}
        if len(matches) != 1:
            continue
        key, amount = matches.pop()
        total, refs = totals.get(key, (0, []))
        try:
            result[record] = {'remaining': int(amount) - total, 'references': refs}
        except (TypeError, ValueError):
            continue
    return result

def output_shape(content, required):
    if isinstance(required, dict) and 'key_prefix' in required:
        container = required.get('container_key')
        if container is not None:
            root_keys = set(required.get('root_keys', [container]))
            missing = sorted(root_keys - (content.keys() if isinstance(content, dict) else set()))
            if missing:
                return {'status': 'missing_keys', 'missing_keys': missing}
            if unexpected := sorted(content.keys() - root_keys, key=str):
                return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
            if invalid_lists := [key for key in required.get('root_lists', ()) if not isinstance(content[key], list)]:
                return {'status': 'invalid_lists', 'fields': invalid_lists}
            content = content[container]
        prefix, fields = required['key_prefix'], set(required['entry_fields'])
        if not isinstance(content, dict):
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields)}
        enums = required.get('entry_enums', {})
        dates = required.get('entry_dates', {})
        integers = required.get('entry_integers', ())
        arrays = required.get('entry_lists', ())
        invalid = [str(key) for key, value in content.items()
                   if not isinstance(key, str) or not key.startswith(prefix) or len(key) == len(prefix)
                   or key == prefix + '...' or not isinstance(value, dict) or value.keys() != fields
                   or any(not any(type(value[field]) is type(option) and value[field] == option for option in options)
                          for field, options in enums.items())
                   or any(not valid_iso_date(value[field], nullable) for field, nullable in dates.items())
                   or any(type(value[field]) is not int for field in integers)
                   or any(not isinstance(value[field], list) for field in arrays)]
        if invalid:
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields),
                    'invalid_keys': invalid[:12]}
        if (scope := required.get('listing_scope')) and (missing := observed_record_rows(scope).keys() - content.keys()):
            return {'status': 'missing_observed_records', 'missing': sorted(missing)[:32]}
        if (rule := required.get('dated_references')) and (invalid_references := dated_references(content, rule)):
            return {'status': 'invalid_ledger_references', 'field': rule['field'], 'cutoff': rule['cutoff'],
                    'invalid_references': dict(list(invalid_references.items())[:12])}
        if len(integers) == 1 and 'dated_references' in required:
            amount_field, = integers
            refs_field = required['dated_references']['field']
            invalid = [key for key, values in voucher_settlements(required).items() if key in content
                       and (content[key][amount_field] != values['remaining']
                            or sorted(content[key][refs_field]) != sorted(values['references']))]
            if invalid:
                return {'status': 'invalid_ledger_totals', 'invalid_keys': invalid[:32]}
        return {'status': 'ok', 'entry_count': len(content)} if container else {'status': 'ok'}
    keys = required['root_keys'] if isinstance(required, dict) else required
    missing = [key for key in keys if not isinstance(content, dict) or key not in content]
    if missing:
        return {'status': 'missing_keys', 'missing_keys': missing}
    if keys and (unexpected := sorted(set(content) - set(keys), key=str)):
        return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
    if isinstance(required, dict):
        codes = set(required.get('catalog_codes', ()))
        def valid_code(code):
            if not isinstance(code, str) or not code.strip():
                return False
            if codes:
                return code in codes
            return (code.strip().casefold() not in {'không', 'none'}
                    and not code.casefold().endswith(('.pdf', '.docx', '.xlsx', '.csv', '.png', '.jpg', '.jpeg', '.zip')))

        invalid = [key for key in required['catalog_fields'] if not isinstance(content.get(key), list)
                   or any(not valid_code(code) for code in content[key])]
        if invalid:
            return {'status': 'invalid_catalog_codes', 'fields': invalid, 'catalog_codes': sorted(codes)}
    return {'status': 'ok'}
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


BUILD_JSON = (
    JSON_OUTPUT_CHECK
    + WEB_SCRIPT_SETUP
    + RECONCILIATION_FACTS
    + """
requirements = json.loads(sys.argv[5])
if isinstance(requirements, dict) and 'listing_scope' in requirements and 'source_data' in namespace:
    source_data = namespace['source_data']
    if {'invoices', 'purchase_orders', 'settlements', 'stock_totals'} <= source_data.keys():
        try:
            source_data['facts'] = reconciliation_facts(source_data, requirements)
        except (KeyError, TypeError, ValueError) as error:
            source_data['facts_error'] = str(error)
            print(f'Không thể ghép đầy đủ nguồn đối chiếu. {error}')
        else:
            namespace['apply_reconciliation_rules'] = lambda rules: apply_reconciliation_rules(
                source_data['facts'], rules, requirements,
            )
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
if 'result' not in namespace:
    raise ValueError('Script phải gán toàn bộ kết quả vào biến result.')
result = namespace['result']
shape = output_shape(result, requirements)
if shape['status'] != 'ok':
    raise ValueError(f'Kết quả sai cấu trúc JSON của đề: {shape}')
content = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
path.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=path.parent) as directory:
    temporary = Path(directory) / path.name
    temporary.write_text(content + '\\n', encoding='utf-8')
    temporary.replace(path)
print(f'Đã ghi {path}: {content[:2000]}')
"""
)


UPDATE_WEB_STATE = (
    JSON_OUTPUT_CHECK
    + WEB_SCRIPT_SETUP
    + """
original = path.read_text(encoding='utf-8')
report = json.loads(original)
requirements = json.loads(sys.argv[5])
shape = output_shape(report, requirements)
if shape['status'] != 'ok':
    raise ValueError(f'Báo cáo sai cấu trúc JSON của đề: {shape}')
namespace['report'] = report
if sys.argv[2] and len(sys.argv) > 7:
    from task_web import AUTO_CONFIRM_POSTS
    for source_url, source in sources.items():
        for form in source.get('forms', ()):
            if form['method'] == 'POST' and origin(form['url']) == origin(source_url):
                fields = {field['name'] for field in form['fields']
                          if field.get('type', '').lower() not in {'button', 'submit'}}
                if fields:
                    AUTO_CONFIRM_POSTS.setdefault(form['url'], []).append(fields)
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
verified = namespace.get('verified_records')
if isinstance(verified, dict) and isinstance(requirements, dict) and (container := requirements.get('container_key')):
    entries = report[container]
    fields = set(requirements.get('entry_enums', ()))
    fields.update(field for field in requirements['entry_fields'] if field in {'reason_code', 'ma_ly_do'})
    if (entries and fields and verified.keys() == entries.keys() and all(
        isinstance(saved, dict) and saved == {field: entries[key][field] for field in fields}
        for key, saved in verified.items()
    ) and path.read_text(encoding='utf-8') == original):
        print(f'HARNESS_VERIFIED_RECORDS={len(verified)}', flush=True)
"""
)
