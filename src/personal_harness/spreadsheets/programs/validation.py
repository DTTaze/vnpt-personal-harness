"""Workbook validation code executed in the task container."""

from personal_harness.tools.container import EXCEL_DEPENDENCIES

WORKBOOK_OUTPUT_SHAPE = """
import sys
from copy import copy
from pathlib import Path
from xml.etree.ElementTree import ParseError, fromstring
from zipfile import BadZipFile, ZipFile

def workbook_sheets(path):
    with ZipFile(path) as archive:
        root = fromstring(archive.read('xl/workbook.xml'))
    return [sheet.attrib['name'] for sheet in root.findall('./{*}sheets/{*}sheet')]

def same_workbook_cell(left, right):
    if left is None or right is None:
        cell = left if right is None else right
        return cell is None or (cell.value is None and not cell.has_style
                                and cell.comment is None and cell.hyperlink is None)
    return (left.value == right.value and left.data_type == right.data_type
            and left.number_format == right.number_format and left.comment == right.comment
            and left.hyperlink == right.hyperlink
            and all(copy(getattr(left, attr)) == copy(getattr(right, attr))
                    for attr in ('font', 'fill', 'border', 'alignment', 'protection')))

def same_sheet(original, result):
    if (original.sheet_state != result.sheet_state
            or original.max_row != result.max_row or original.max_column != result.max_column
            or set(original.merged_cells.ranges) != set(result.merged_cells.ranges)):
        return False
    return all(same_workbook_cell(original._cells.get(key), result._cells.get(key))
               for key in original._cells.keys() | result._cells.keys())

def workbook_range_changes(original, result, edits):
    from openpyxl.utils.cell import get_column_letter, range_boundaries

    permitted = {}
    for edit in edits:
        sheet, cells = edit['sheet'], edit['cells'].upper()
        if sheet not in original.sheetnames or sheet not in result.sheetnames:
            return {'status': 'workbook_edit_sheet_missing', 'sheet': sheet}
        left, top, right, bottom = range_boundaries(cells)
        if not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576):
            return {'status': 'workbook_invalid_edit_range', 'sheet': sheet, 'cells': cells}
        permitted.setdefault(sheet, []).append((left, top, right, bottom))

    changes = []
    for before in original.worksheets:
        after = result[before.title]
        ranges = permitted.get(before.title, ())
        if before.sheet_state != after.sheet_state:
            return {'status': 'workbook_sheet_visibility_changed', 'sheet': before.title}
        for merged in set(before.merged_cells.ranges) ^ set(after.merged_cells.ranges):
            if not any(left <= merged.min_col <= merged.max_col <= right
                       and top <= merged.min_row <= merged.max_row <= bottom for left, top, right, bottom in ranges):
                return {'status': 'workbook_merges_outside_edit_ranges', 'sheet': before.title, 'cells': str(merged)}
        # Normal-mode openpyxl sheets store populated or styled cells sparsely.
        for row, column in sorted(before._cells.keys() | after._cells.keys()):
            if any(left <= column <= right and top <= row <= bottom for left, top, right, bottom in ranges):
                continue
            if not same_workbook_cell(before._cells.get((row, column)), after._cells.get((row, column))):
                changes.append({'sheet': before.title, 'cell': f'{get_column_letter(column)}{row}'})
                if len(changes) == 12:
                    return {'status': 'workbook_cells_outside_edit_ranges', 'cells': changes}
    return {'status': 'workbook_cells_outside_edit_ranges', 'cells': changes} if changes else {}

def workbook_shape(path, shape):
    source = Path(shape['workbook_source'])
    try:
        names = workbook_sheets(path)
        source_names = workbook_sheets(source)
    except (OSError, BadZipFile, KeyError, ParseError):
        return {'status': 'invalid_workbook'}
    if shape['same_sheets'] and names != source_names:
        return {'status': 'workbook_sheet_order_changed', 'source_sheets': source_names, 'output_sheets': names}
    protected = [name for name in shape['protected_sheets'] if name in source_names]
    if missing := [name for name in protected if name not in names]:
        return {'status': 'workbook_protected_sheets_missing', 'sheets': missing}
    if protected or shape.get('workbook_edit_ranges'):
        sys.path.append('__EXCEL_DEPENDENCIES__')
        try:
            from openpyxl import load_workbook
        except ImportError:
            return {'status': 'check_unavailable'}
        try:
            original = load_workbook(source)
            result = load_workbook(path)
            changed = [name for name in protected if not same_sheet(original[name], result[name])]
            if not changed and shape.get('workbook_edit_ranges'):
                if differences := workbook_range_changes(original, result, shape['workbook_edit_ranges']):
                    return differences
        except (OSError, BadZipFile, KeyError, ParseError, ValueError):
            return {'status': 'invalid_workbook'}
        if changed:
            return {'status': 'workbook_protected_sheets_changed', 'sheets': changed}
    return {'status': 'ok', 'sheets': names, 'preserved_sheets': protected,
            **({'edit_ranges_checked': shape['workbook_edit_ranges']} if shape.get('workbook_edit_ranges') else {})}
""".replace("__EXCEL_DEPENDENCIES__", EXCEL_DEPENDENCIES)
