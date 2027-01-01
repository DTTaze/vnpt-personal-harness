"""Read vouchers, listings and ledger evidence inside the task container."""

JSON_REPORT_EVIDENCE = """
import csv
import json
import re
from datetime import date

INVOICE_LEDGER_KEY = ('mst_ban', 'ky_hieu', 'so_hoa_don')


def require_ledger_headers(headers, rule):
    fields = {rule['date_column'], rule['reference_column']}
    if rule.get('electronic_invoice_keys'):
        fields.update(INVOICE_LEDGER_KEY, ('trang_thai', 'loai', 'so_tien'))
    if not headers or any(headers.count(field) != 1 for field in fields):
        raise ValueError('Sổ đối chiếu thiếu hoặc trùng cột cần kiểm.')


def ledger_rows_through_cutoff(rule):
    cutoff = date.fromisoformat(rule['cutoff'])
    with open(rule['path'], encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream, delimiter=rule['delimiter'])
        require_ledger_headers(rows.fieldnames, rule)
        for row in rows:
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
        if (not isinstance(rows, list) or type(source['total']) is not int
                or source.get('nextOffset') is not None or source['total'] != len(rows)):
            raise ValueError('Danh sách đối chiếu chưa được tải đầy đủ.')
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
    totals = posted_invoice_totals(ledger)
    invoices = indexed_invoices(rule['invoice_indexes'])
    result = {}
    for record, row in observed_record_rows(rule['listing_scope']).items():
        matches = {(invoice_identity(i)[0], i['payment'].get('tgtttbso')) for i in invoice_matches(row, invoices)}
        if len(matches) != 1:
            continue
        key, amount = matches.pop()
        total, refs = totals.get(key, (0, []))
        try:
            result[record] = {'remaining': int(amount) - total, 'references': refs}
        except (TypeError, ValueError):
            continue
    return result


def posted_invoice_totals(ledger):
    totals = {}
    for row in ledger_rows_through_cutoff(ledger):
        if row['trang_thai'] != 'DA_GHI_SO' or row['loai'] not in {'CHI', 'DAO'}:
            continue
        key = tuple(row[column] for column in INVOICE_LEDGER_KEY)
        total, refs = totals.setdefault(key, [0, []])
        try:
            amount = int(row['so_tien'])
        except (TypeError, ValueError) as error:
            raise ValueError('Số tiền của dòng đã ghi sổ phải là số nguyên.') from error
        totals[key][0] = total + (1 if row['loai'] == 'CHI' else -1) * amount
        refs.append(row[ledger['reference_column']])
    return totals


def indexed_invoices(indexes):
    invoices = {}
    for index in indexes:
        with open(index, encoding='utf-8') as stream:
            pages = json.load(stream)
        for page in pages:
            for asset in page.get('attachments', ()):
                if not (invoice := asset.get('invoice')):
                    continue
                key, order = invoice_identity(invoice)
                if all(key) and order:
                    invoices[page['url'], asset['url']] = invoice
    return invoices.values()


def observed_records_issue(records, required):
    if scope := required.get('listing_scope'):
        missing = observed_record_rows(scope).keys() - records.keys()
        if missing:
            return {'status': 'missing_observed_records', 'missing': sorted(missing)[:32]}
    return None


def ledger_references_issue(records, required):
    if rule := required.get('dated_references'):
        if invalid := dated_references(records, rule):
            return {'status': 'invalid_ledger_references', 'field': rule['field'], 'cutoff': rule['cutoff'],
                    'invalid_references': dict(list(invalid.items())[:12])}
    return None


def ledger_totals_issue(records, required):
    integers = required.get('entry_integers', ())
    if len(integers) != 1 or 'dated_references' not in required:
        return None
    amount_field, = integers
    refs_field = required['dated_references']['field']
    invalid = [key for key, values in voucher_settlements(required).items() if key in records
               and (records[key][amount_field] != values['remaining']
                    or sorted(records[key][refs_field]) != sorted(values['references']))]
    if invalid:
        return {'status': 'invalid_ledger_totals', 'invalid_keys': invalid[:32]}
    return None


def report_evidence_issue(records, required):
    for source, check in (('listing_scope', observed_records_issue),
                          ('dated_references', ledger_references_issue),
                          ('ledger_totals', ledger_totals_issue)):
        try:
            if issue := check(records, required):
                return issue
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return {'status': 'check_unavailable', 'evidence': source}
    return None

"""
