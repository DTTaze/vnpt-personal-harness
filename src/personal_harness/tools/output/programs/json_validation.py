"""Validate the requested JSON shape."""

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
