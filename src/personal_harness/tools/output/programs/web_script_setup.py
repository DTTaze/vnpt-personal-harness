"""Prepare a task-container script with the sources supplied by the host."""

WEB_SCRIPT_SETUP = """
import json
import sys
import tempfile
from pathlib import Path


def observed_session_paths(sources, origin):
    candidates = {}
    for url, source in sources.items():
        if cookie_file := source.get('cookie_file'):
            candidates.setdefault(origin(url), set()).add(cookie_file)
    return {site: paths.pop() for site, paths in candidates.items() if len(paths) == 1}


def register_observed_confirmations(sources, confirmations, origin):
    for source_url, source in sources.items():
        site = origin(source_url)
        for form in source.get('forms', ()):
            if form['method'] != 'POST':
                continue
            try:
                target_site = origin(form['url'])
            except ValueError:
                continue
            if target_site != site:
                continue
            fields = {field['name'] for field in form['fields']
                      if field.get('type', '').lower() not in {'button', 'submit'}}
            if fields:
                confirmations.setdefault(form['url'], []).append(fields)


requirements = json.loads(sys.argv[5])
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
    cookies = observed_session_paths(sources, origin)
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
            options = {}
            if 'visual_order_rows' in reconciliation_sources:
                options['visual_rows'] = reconciliation_sources['visual_order_rows']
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
        if isinstance(requirements, dict) and (ledger := requirements.get('dated_references')):
            source_data['ledger_rows'] = list(ledger_rows_through_cutoff(ledger))
            source_data['settlements'] = voucher_settlements(requirements)
        namespace['source_data'] = source_data
"""
