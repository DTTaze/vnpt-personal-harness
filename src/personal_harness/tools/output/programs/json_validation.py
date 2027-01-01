"""Validate the requested JSON shape inside the task container."""

from .json_report_evidence import JSON_REPORT_EVIDENCE

JSON_OUTPUT_CHECK = JSON_REPORT_EVIDENCE + """
import math

RECORD_SHAPE_FIELDS = {
    'key_prefix', 'container_key', 'entry_fields', 'entry_enums', 'entry_dates',
    'entry_integers', 'entry_lists', 'root_lists', 'listing_scope', 'dated_references', 'invoice_indexes',
}


def read_report_json(data):
    def unique_members(pairs):
        members = {}
        for key, value in pairs:
            if key in members:
                raise ValueError(f'Phát hiện trùng khóa JSON {key!r}.')
            members[key] = value
        return members

    def finite_number(raw):
        number = float(raw)
        if not math.isfinite(number):
            raise ValueError(f'Số JSON phải hữu hạn. Đã nhận {raw}.')
        return number

    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique_members,
                      parse_constant=finite_number, parse_float=finite_number)


def valid_iso_date(value, nullable):
    if value is None:
        return nullable
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def output_shape(content, required):
    if isinstance(required, dict):
        if required.keys() & RECORD_SHAPE_FIELDS:
            return record_report_shape(content, required)
        if required and 'root_keys' not in required:
            return invalid_report_requirements('root_keys')
        return object_key_issue(content, required.get('root_keys', ())) or catalog_shape(content, required)
    return object_key_issue(content, required) or {'status': 'ok'}


def field_names(value):
    return isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value)


def invalid_report_requirements(*fields):
    return {'status': 'invalid_requirements', 'fields': list(fields)}


def object_key_issue(content, keys):
    if not field_names(keys):
        return invalid_report_requirements('root_keys')
    missing = [key for key in keys if not isinstance(content, dict) or key not in content]
    if missing:
        return {'status': 'missing_keys', 'missing_keys': missing}
    if keys and (unexpected := sorted(set(content) - set(keys), key=str)):
        return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
    return None


def catalog_shape(content, required):
    fields = required.get('catalog_fields', ())
    if not field_names(fields):
        return invalid_report_requirements('catalog_fields')
    if not fields:
        return {'status': 'ok'}
    codes = required.get('catalog_codes', ())
    if not field_names(codes):
        return invalid_report_requirements('catalog_codes')
    allowed_codes = set(codes)
    invalid = [key for key in fields if not isinstance(content, dict) or not isinstance(content.get(key), list)
               or any(not valid_catalog_code(code, allowed_codes) for code in content[key])]
    if invalid:
        return {'status': 'invalid_catalog_codes', 'fields': invalid, 'catalog_codes': sorted(allowed_codes)}
    return {'status': 'ok'}


def valid_catalog_code(code, allowed_codes):
    if not isinstance(code, str) or not code.strip():
        return False
    if allowed_codes:
        return code in allowed_codes
    return (code.strip().casefold() not in {'không', 'none'}
            and not code.casefold().endswith(('.pdf', '.docx', '.xlsx', '.csv', '.png', '.jpg', '.jpeg', '.zip')))


def record_report_shape(content, required):
    if issue := record_requirements_issue(required):
        return issue
    container = required.get('container_key')
    records = content
    if container is not None:
        if issue := record_root_issue(content, container, required):
            return issue
        records = content[container]
    if issue := record_entries_issue(records, required):
        return issue
    if issue := report_evidence_issue(records, required):
        return issue
    return {'status': 'ok', 'entry_count': len(records)} if container else {'status': 'ok'}


def record_requirements_issue(required):
    prefix, names = required.get('key_prefix'), required.get('entry_fields')
    if not isinstance(prefix, str) or not prefix:
        return invalid_report_requirements('key_prefix')
    if not field_names(names):
        return invalid_report_requirements('entry_fields')
    fields = set(names)
    for name in ('entry_integers', 'entry_lists'):
        typed_fields = required.get(name, ())
        if not field_names(typed_fields) or not set(typed_fields) <= fields:
            return invalid_report_requirements(name)
    enums = required.get('entry_enums', {})
    if (not isinstance(enums, dict) or not enums.keys() <= fields
            or any(not isinstance(options, (list, tuple)) for options in enums.values())):
        return invalid_report_requirements('entry_enums')
    dates = required.get('entry_dates', {})
    if (not isinstance(dates, dict) or not dates.keys() <= fields
            or any(type(nullable) is not bool for nullable in dates.values())):
        return invalid_report_requirements('entry_dates')
    return None


def record_root_issue(content, container, required):
    if not isinstance(container, str):
        return invalid_report_requirements('container_key')
    root_keys = required.get('root_keys', (container,))
    if not field_names(root_keys) or container not in root_keys:
        return invalid_report_requirements('root_keys')
    root_lists = required.get('root_lists', ())
    if not field_names(root_lists) or not set(root_lists) <= set(root_keys) - {container}:
        return invalid_report_requirements('root_lists')
    if issue := object_key_issue(content, sorted(set(root_keys))):
        return issue
    if invalid_lists := [name for name in root_lists if not isinstance(content[name], list)]:
        return {'status': 'invalid_lists', 'fields': invalid_lists}
    return None


def record_entries_issue(records, required):
    prefix, fields = required['key_prefix'], set(required['entry_fields'])
    details = {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields)}
    if not isinstance(records, dict):
        return details

    enums = required.get('entry_enums', {})
    dates = required.get('entry_dates', {})
    integers = required.get('entry_integers', ())
    arrays = required.get('entry_lists', ())

    def valid_entry(key, entry):
        return (isinstance(key, str) and key.startswith(prefix) and key not in (prefix, prefix + '...')
                and isinstance(entry, dict) and entry.keys() == fields
                and all(any(type(entry[field]) is type(option) and entry[field] == option for option in options)
                        for field, options in enums.items())
                and all(valid_iso_date(entry[field], nullable) for field, nullable in dates.items())
                and all(type(entry[field]) is int for field in integers)
                and all(isinstance(entry[field], list) for field in arrays))

    invalid = [str(key) for key, entry in records.items() if not valid_entry(key, entry)]
    if invalid:
        return {**details, 'invalid_keys': invalid[:12]}
    return None
"""
