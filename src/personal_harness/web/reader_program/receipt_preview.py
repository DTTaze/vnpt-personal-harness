"""Validate the same receipt preview in the harness and the standalone reader."""

from urllib.parse import urljoin

SOURCE = '''def receipt_confirmation_form(confirmation):
    if not isinstance(confirmation, dict):
        return None
    required = ('page_url', 'form_url', 'captured_page')
    if not all(isinstance(confirmation.get(key), str) and confirmation[key] for key in required):
        return None
    fields = confirmation.get('fields')
    if not isinstance(fields, dict) or not all(
        isinstance(name, str) and isinstance(value, str) for name, value in fields.items()
    ):
        return None
    return {**{key: confirmation[key] for key in required}, 'fields': fields}


def receipt_preview_tables(confirmation):
    tables = confirmation.get('preview')
    if not isinstance(tables, list):
        return ()
    if not all(
        isinstance(table, list) and all(
            isinstance(row, list) and all(isinstance(cell, str) for cell in row) for row in table
        ) for table in tables
    ):
        return ()
    return tables


def receipt_form_warehouse(fields):
    warehouses = [fields.get(name) for name in ('kho_nhap', 'warehouse_id', 'MOI[KHO]') if name in fields]
    if len(warehouses) == 1 and isinstance(warehouses[0], str) and warehouses[0]:
        return warehouses[0]
    return None


def verified_receipt_confirmation(confirmation, submitted, plans):
    arguments = receipt_confirmation_form(confirmation)
    if arguments is None or confirmation.get('preview_truncated', False) is not False:
        return None
    tables = receipt_preview_tables(confirmation)
    if len(tables) != 1 or any(len(row) != 2 for row in tables[0]):
        return None
    rows = tables[0]
    preview = dict(rows)
    if len(preview) != len(rows):
        return None
    order, delivery = preview.get('Số chứng từ'), preview.get('Số phiếu giao hàng')
    if not (plan := plans.get((order, delivery))) or not (reviewed_form := plan.get('form_arguments')):
        return None
    if not _receipt_confirmation_matches_action(arguments, submitted, reviewed_form['form_url']):
        return None
    expected = _expected_receipt_preview(plan, (order, delivery))
    if expected is None:
        return None
    submitted_fields = submitted['fields']
    note = submitted_fields.get('ghi_chu', submitted_fields.get('note', ''))
    if 'Ghi chú' in preview:
        if not isinstance(note, str):
            return None
        expected['Ghi chú'] = ' '.join(note.split())
    return arguments if preview == expected else None


def _receipt_confirmation_matches_action(arguments, submitted, action):
    if arguments['page_url'] != action or arguments['form_url'] != action:
        return False
    if not isinstance(submitted.get('fields'), dict) or not all(
        isinstance(submitted.get(key), str) for key in ('page_url', 'form_url')
    ):
        return False
    try:
        return urljoin(submitted['page_url'], submitted['form_url']) == action
    except ValueError:
        return False


def _expected_receipt_preview(plan, receipt):
    warehouse = receipt_form_warehouse(plan['form_arguments']['fields'])
    if not warehouse:
        return None
    quantities = {f'Số lượng nhập {sku}': str(line['to_receive']) for sku, line in plan['lines'].items()
                  if line['to_receive'] > 0}
    if not quantities:
        return None
    order, delivery = receipt
    return {'Số chứng từ': order, 'Số phiếu giao hàng': delivery, 'Kho nhập': warehouse, **quantities}


'''

# Compile the same validator locally because the container receives this source without the package.
_preview = {"urljoin": urljoin}
exec(compile(SOURCE, "<receipt_preview>", "exec"), _preview)
receipt_confirmation_form = _preview["receipt_confirmation_form"]
receipt_preview_tables = _preview["receipt_preview_tables"]
verified_receipt_confirmation = _preview["verified_receipt_confirmation"]
