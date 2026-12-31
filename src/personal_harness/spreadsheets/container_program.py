"""Container scripts for scoped workbook writes and workbook validation."""

from ..tools.container_reader import EXCEL_DEPENDENCIES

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


WRITE_SCOPED_WORKBOOK = (
    WORKBOOK_OUTPUT_SHAPE
    + """
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from tempfile import TemporaryDirectory
import openpyxl
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import range_boundaries


def workbook_note_key(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


def workbook_note_decisions(classifications):
    decisions = {}
    for text, classification in classifications.items():
        normalized = workbook_note_key(text)
        if normalized in decisions and decisions[normalized] != classification:
            raise ValueError(f'Ghi chú {text!r} có hai cách phân loại.')
        decisions[normalized] = classification
    return decisions


def workbook_note_groups(groups):
    decisions = {}
    for category, notes in groups.items():
        for text in notes:
            if decisions.setdefault(text, category) != category:
                raise ValueError(f'Ghi chú {text!r} có hai cách phân loại.')
    return decisions


def classify_workbook_notes(sheet, classifications, *, column, first_row, last_row):
    decisions = workbook_note_decisions(classifications)
    result, unknown = {}, {}
    for row_number, (value,) in enumerate(sheet.iter_rows(
        min_row=first_row, max_row=last_row, min_col=column, max_col=column, values_only=True
    ), first_row):
        normalized = workbook_note_key(str(value)) if value is not None else ''
        if not normalized:
            continue
        if normalized not in decisions:
            unknown.setdefault(normalized, (row_number, str(value)))
        else:
            result[row_number] = decisions[normalized]
    if unknown:
        sample = [(row, text[:160]) for row, text in list(unknown.values())[:12]]
        raise ValueError(f'Còn {len(unknown)} ghi chú chưa phân loại, gồm các cặp dòng và ghi chú: {sample!r}.')
    return result


def workbook_record_key(value):
    if value is None:
        return ''
    text = unicodedata.normalize('NFKC', str(value)).casefold()
    return re.sub(r'[\\s\\-‐‑‒–—]+', '', text)


def workbook_cancelled_ids(identifiers, cancellation_notes):
    '''Resolve each already classified cancellation note against the source identifiers.'''
    known = sorted({key for value in identifiers if (key := workbook_record_key(value))},
                   key=lambda key: (-len(key), key))
    if not cancellation_notes:
        return set()
    patterns = []
    for key in known:
        parts = filter(None, re.split(r'(\\d+)', key))
        patterns.append(r'[ \\t\\-‐‑‒–—]*'.join(map(re.escape, parts)))
    matcher = re.compile(r'(?<!\\w)(?:' + '|'.join(patterns) + r')(?!\\w)') if patterns else None
    cancelled, unresolved = set(), []
    for row, note in cancellation_notes.items():
        text = workbook_note_key(unicodedata.normalize('NFKC', str(note)))
        matches = {workbook_record_key(match.group()) for match in matcher.finditer(text)} if matcher else set()
        if len(matches) == 1:
            cancelled.update(matches)
        else:
            unresolved.append((row, sorted(matches)))
    if unresolved:
        raise ValueError(f'Cần đối chiếu mã chứng từ trong các dòng hủy: {unresolved[:12]!r}.')
    return cancelled


def ledger_date(value, order):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parts = re.fullmatch(r'([0-9]{1,4})[-/.]([0-9]{1,2})[-/.]([0-9]{1,4})', str(value).strip())
    if not parts:
        raise ValueError(f'Ngày không hợp lệ: {value!r}.')
    fields = dict(zip('ymd' if len(parts[1]) == 4 else order, map(int, parts.groups())))
    try:
        return date(fields['y'], fields['m'], fields['d'])
    except ValueError:
        raise ValueError(f'Không đọc được ngày {value!r} theo thứ tự {order}.') from None


def reviewed_date_order(source, plan):
    order = plan['date_order']
    if order != 'ymd':
        return order
    trailing_year = []
    for (value,) in source.iter_rows(min_row=plan['source_first_row'], min_col=plan['source_date_column'],
                                     max_col=plan['source_date_column'], values_only=True):
        if isinstance(value, str) and (match := re.fullmatch(r'(\\d{1,2})[-/.](\\d{1,2})[-/.]\\d{4}', value.strip())):
            trailing_year.append(tuple(map(int, match.groups())))
    if not trailing_year:
        return order
    candidates = {'dmy' for day, _ in trailing_year if day > 12} | {'mdy' for _, day in trailing_year if day > 12}
    if len(candidates) != 1:
        raise ValueError('Cột ngày phiếu có năm ở cuối. Cần chỉ rõ date_order là dmy hoặc mdy theo dữ liệu.')
    return candidates.pop()


def workbook_cell_value(cell):
    value = cell.value
    if value == '':
        return None
    if cell.data_type == 'f' and not isinstance(value, str):
        return type(value).__name__, vars(value)
    if isinstance(value, datetime) and value == datetime.combine(value.date(), datetime.min.time()):
        return value.date()
    return value


def workbook_values(book):
    return {(sheet.title, cell.coordinate): value for sheet in book.worksheets for cell in sheet._cells.values()
            if (value := workbook_cell_value(cell)) is not None}


def workbook_merged_column(sheet, column):
    labels = {}
    for region in sheet.merged_cells.ranges:
        if region.min_col <= column <= region.max_col:
            value = sheet.cell(region.min_row, region.min_col).value
            labels.update(dict.fromkeys(range(region.min_row, region.max_row + 1), value))
    return labels


def write_reviewed_updates(plan):
    source = workbook[plan['source_sheet']]
    target = workbook[plan['target_sheet']]
    status = classify_workbook_notes(source, workbook_note_groups(plan['status_groups']),
                                     column=plan['status_column'], first_row=plan['source_first_row'],
                                     last_row=source.max_row)
    date_order = reviewed_date_order(source, plan)
    reviews = defaultdict(list)
    for row, classification in status.items():
        if classification != 'apply':
            continue
        identifier = source.cell(row, plan['source_id_column']).value
        key = workbook_note_key(str(identifier)) if identifier is not None else ''
        value = source.cell(row, plan['source_value_column']).value
        if not key or value is None:
            raise ValueError(f'Phiếu được áp dụng ở dòng {row} thiếu mã hoặc giá trị.')
        when = ledger_date(source.cell(row, plan['source_date_column']).value, date_order)
        reviews[key].append((when, row, value))
    target_rows = defaultdict(list)
    for row in range(plan['target_first_row'], target.max_row + 1):
        identifier = target.cell(row, plan['target_id_column']).value
        key = workbook_note_key(str(identifier)) if identifier is not None else ''
        if key in reviews:
            target_rows[key].append(row)
    updates = []
    for key, entries in reviews.items():
        if len(target_rows[key]) != 1:
            raise ValueError(f'Cần đúng một dòng đích cho mã {key!r}.')
        latest = max(when for when, _, _ in entries)
        choices = [(row, value) for when, row, value in entries if when == latest]
        row, value = choices[0]
        if any(other != value for _, other in choices[1:]):
            raise ValueError(f'Nhiều phiếu cùng ngày với kết quả khác nhau tại các dòng {[r for r, _ in choices]!r}.')
        cell = target.cell(target_rows[key][0], plan['target_value_column'])
        updates.append((cell, value, row))
    for cell, value, _ in updates:
        cell.value = value
    print(json.dumps({'review_rows_applied': [row for _, _, row in updates],
                      'cells_updated': [cell.coordinate for cell, _, _ in updates]}))
    return target.title, {cell.coordinate: value for cell, value, _ in updates}


def ledger_amount(value, grouping, decimal, suffixes):
    if value is None:
        return Decimal(0)
    text = re.sub(r'\\s+', '', str(value))
    if isinstance(value, str):
        normalized_suffixes = {re.sub(r'\\s+', '', suffix) for suffix in suffixes} - {''}
        for suffix in sorted(normalized_suffixes, key=len, reverse=True):
            if text.casefold().endswith(suffix.casefold()):
                text = text[:-len(suffix)]
                break
        if text in ('', '-'):
            return Decimal(0)
        if grouping:
            text = text.replace(grouping, '')
        if decimal and decimal != '.':
            text = text.replace(decimal, '.')
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f'Số tiền không hợp lệ: {value!r}.') from None
    if not amount.is_finite():
        raise ValueError(f'Số tiền không hữu hạn: {value!r}.')
    return amount


def write_period_ledger(ledger, edit):
    sheet = workbook[edit['sheet']]
    left, top, right, bottom = range_boundaries(edit['cells'])
    first, last = requirements.get('workbook_journal_rows', ledger['journal_rows'])
    date_col, id_col, note_col, end_col = (ledger[key] for key in
                                          ('date_column', 'id_column', 'note_column', 'period_end_column'))
    amount_columns = ledger['amount_columns']
    grouping, decimal = ledger['group_separator'], ledger['decimal_separator']
    input_columns = {date_col, id_col, note_col, *amount_columns}
    if (first > last or last > sheet.max_row or last - first >= 50000
            or first <= bottom and last >= top and any(left <= column <= right for column in input_columns)
            or len(amount_columns) != right - left + 1
            or len(input_columns) != 3 + len(amount_columns)
            or max(date_col, id_col, note_col, end_col, *amount_columns) > sheet.max_column
            or left <= end_col <= right or grouping and grouping == decimal):
        raise ValueError('Kiểm lại phạm vi nhật ký, cột nguồn, cột chốt kỳ và định dạng số.')

    note_actions = classify_workbook_notes(sheet, workbook_note_groups(ledger['note_groups']),
                                           column=note_col, first_row=first, last_row=last)
    if requirements.get('workbook_excludes_proxy_payments'):
        for row, action in note_actions.items():
            if action != 'keep':
                continue
            note = workbook_note_key(str(sheet.cell(row, note_col).value))
            if (re.fullmatch(r'(?:chi|trả|thanh toán) hộ(?: [^\\W\\d_]+){1,8}', note)
                    and not re.search(r'\\b(?:không|chưa|đã|hoàn|quyết toán|tất toán|hủy|huỷ|trước đây|sau khi)\\b', note)):
                note_actions[row] = 'exclude'
    ids = {row: workbook_record_key(sheet.cell(row, id_col).value) for row in range(first, last + 1)}
    cancelled = workbook_cancelled_ids(ids.values(), {
        row: sheet.cell(row, note_col).value for row, action in note_actions.items() if action == 'cancel'
    })
    excluded = cancelled | {ids[row] for row, action in note_actions.items() if action == 'exclude' and ids[row]}

    order = ledger['date_order']
    closing_day = requirements.get('workbook_monthly_closing_day')
    starts = None if closing_day else date.fromisoformat(ledger['first_period_start'])
    periods = []
    for row in range(top, bottom + 1):
        ends = ledger_date(sheet.cell(row, end_col).value, order)
        if closing_day:
            if ends.day != closing_day:
                raise ValueError(f'Ngày chốt tại dòng {row} khác ngày {closing_day} đã nêu trong đề.')
            previous_month_end = ends.replace(day=1) - timedelta(days=1)
            starts = previous_month_end.replace(day=closing_day) + timedelta(days=1)
        if ends < starts or periods and starts <= periods[-1][1]:
            raise ValueError(f'Kiểm ngày chốt và thứ tự các kỳ tại dòng {row}.')
        periods.append((starts, ends))
        starts = ends + timedelta(days=1)

    totals = [[Decimal(0) for _ in amount_columns] for _ in periods]
    seen = {}
    for row, identifier in ids.items():
        if not identifier or identifier in excluded or note_actions.get(row) == 'cancel':
            continue
        day = ledger_date(sheet.cell(row, date_col).value, order)
        period = next((index for index, (start, end) in enumerate(periods) if start <= day <= end), None)
        amounts = tuple(ledger_amount(sheet.cell(row, column).value, grouping, decimal, ledger['currency_suffixes'])
                        for column in amount_columns) if period is not None else ()
        record = period, amounts
        if identifier in seen:
            if record != seen[identifier]:
                raise ValueError(f'Các bản ghi trùng {identifier!r} có kỳ hoặc số tiền khác nhau, gồm dòng {row}.')
            continue
        seen[identifier] = record
        if period is not None:
            totals[period] = [total + amount for total, amount in zip(totals[period], amounts)]

    rows = [[int(value) if value == value.to_integral_value() else float(value) for value in period] for period in totals]
    for row, values in enumerate(rows, top):
        for column, value in enumerate(values, left):
            sheet.cell(row, column).value = value
    print(json.dumps({'cancelled_ids': sorted(cancelled), 'excluded_ids': sorted(excluded - cancelled),
                      'counted_ids': sum(period is not None for period, _ in seen.values()),
                      'totals': rows}, ensure_ascii=False))
    return rows


def split_workbook_items(text, separators):
    start = depth = 0
    for index, char in enumerate(text):
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth < 0:
                raise ValueError(f'Dấu ngoặc không khớp trong ô {text[:160]!r}.')
        elif char in separators and depth == 0:
            yield text[start:index].strip()
            start = index + 1
    if depth:
        raise ValueError(f'Dấu ngoặc không khớp trong ô {text[:160]!r}.')
    yield text[start:].strip()


def expand_workbook_items(rows, parse_item, include_notes, *, separators=',;\\n', note_examples=None):
    decisions = workbook_note_decisions(include_notes)
    if any(type(decision) is not bool for decision in decisions.values()):
        raise ValueError('Mỗi ghi chú cần giá trị True để giữ hoặc False để bỏ.')
    groups, unknown = {}, {}
    for group, cell in rows:
        items = groups.setdefault(group, {})
        if cell is None:
            continue
        for item in split_workbook_items(str(cell), separators):
            if not item:
                continue
            label, marker, note = item.partition('(')
            if marker and not note.endswith(')'):
                raise ValueError(f'Ghi chú phải nằm sau giá trị trong mục {item[:160]!r}.')
            raw_note = note[:-1].strip()
            if note := workbook_note_key(raw_note):
                if note_examples is not None and len(note_examples) <= 24:
                    note_examples.setdefault(note, raw_note)
                if note not in decisions:
                    unknown.setdefault(note, (group, item[:160]))
                    continue
                if not decisions[note]:
                    continue
            identifier = parse_item(label.strip())
            if identifier is None:
                raise ValueError(f'Chưa đọc được giá trị trong mục {label.strip()[:160]!r}.')
            items.setdefault(identifier, None)
    if unknown:
        raise ValueError(f'Còn ghi chú chưa phân loại trong các mục: {list(unknown.values())[:12]!r}.')
    return [(group, item) for group, items in groups.items() for item in (items or (None,))]


def write_numeric_expansion(plan):
    source = workbook[plan['source_sheet']]
    target = workbook[plan['target_sheet']]
    first, last = plan['source_rows']
    group_col, item_col = plan['group_column'], plan['item_column']
    if (source is target or first > last or last > source.max_row or last - first >= 50000
            or group_col == item_col or max(group_col, item_col) > source.max_column
            or target.merged_cells.ranges):
        raise ValueError('Kiểm lại sheet, cột, phạm vi nguồn và vùng gộp trên sheet đích.')
    prefixes = sorted({unicodedata.normalize('NFKC', item).casefold() for item in plan['prefixes']}, key=len, reverse=True)
    optional_prefix = '(?:(?:' + '|'.join(map(re.escape, prefixes)) + r')\\s*)?' if prefixes else ''
    item_pattern = re.compile(optional_prefix + r'-?\\s*([0-9]+)')

    def parse_item(text):
        match = item_pattern.fullmatch(unicodedata.normalize('NFKC', text).casefold())
        return int(match[1]) if match else None

    decisions = workbook_note_decisions({note: True for note in plan['keep_notes']})
    for note in plan['exclude_notes']:
        normalized = workbook_note_key(note)
        if decisions.get(normalized) is True:
            raise ValueError(f'Ghi chú {note!r} có hai cách phân loại.')
        decisions[normalized] = False
    sources = []
    for row in range(first, last + 1):
        group, items = source.cell(row, group_col).value, source.cell(row, item_col).value
        if group is None or isinstance(group, str) and not group.strip():
            if items is not None:
                raise ValueError(f'Mục ở dòng {row} thiếu khóa nhóm.')
            continue
        sources.append((group, items))
    notes = {}
    rows = [plan['headers'], *(list(row) for row in expand_workbook_items(
        sources, parse_item, decisions, note_examples=notes))]
    for cell in target._cells.values():
        cell.value = None
    for number, row in enumerate(rows, 1):
        for column, value in enumerate(row, 1):
            target.cell(number, column).value = value
    review_notes = list(notes.values()) if len(notes) <= 24 and all(len(note) <= 150 for note in notes.values()) else []
    print(json.dumps({'groups': len(dict.fromkeys(group for group, _ in sources)),
                      'result_rows': len(rows) - 1, 'note_examples': review_notes}, ensure_ascii=False))
    return {'sheet': target.title, 'cells': f'A1:B{len(rows)}'}, rows


def monthly_group_maxima(rows, transfers=()):
    '''Sum monthly adjustments, apply dated transfers, and pick the first maximum per group.'''
    base = {}
    totals = defaultdict(int)
    for row, group, period, kind, amount in rows:
        if kind == 'skip':
            continue
        key = (group, period)
        if kind == 'base':
            if key in base:
                raise ValueError(f'Có nhiều dòng gốc cho nhóm và kỳ {key!r}.')
            base[key] = row
        elif kind != 'adjustment':
            raise ValueError(f'Loại dòng không hợp lệ tại dòng {row}: {kind!r}.')
        totals[key] += amount
    if missing := totals.keys() - base.keys():
        raise ValueError(f'Không thấy dòng gốc cho nhóm và kỳ: {sorted(missing)!r}.')
    migrations = defaultdict(dict)
    for source, target, start in transfers:
        if start in migrations[source] and migrations[source][start] != target:
            raise ValueError(f'Có nhiều nhóm nhận cho {source!r} từ kỳ {start!r}.')
        migrations[source][start] = target

    combined = defaultdict(int)
    for (group, period), amount in totals.items():
        target = group
        seen = set()
        while target in migrations:
            active = [start for start in migrations[target] if start <= period]
            if not active:
                break
            if target in seen:
                raise ValueError(f'Chuyển nhóm thành vòng lặp tại {group!r}, kỳ {period!r}.')
            seen.add(target)
            target = migrations[target][max(active)]
        if (target, period) not in base:
            raise ValueError(f'Không thấy dòng gốc của nhóm nhận {target!r} tại kỳ {period!r}.')
        combined[target, period] += amount

    maxima = {}
    for key, amount in combined.items():
        group, _ = key
        row = base[key]
        previous = maxima.get(group)
        if previous is None or (-amount, row) < (-previous['total'], previous['row']):
            maxima[group] = {'row': row, 'total': amount}
    return maxima


def workbook_month(value):
    if isinstance(value, date):
        return value.year, value.month
    text = str(value).strip()
    if match := re.fullmatch(r'([0-9]{4})[-/.]([0-9]{1,2})', text):
        year, month = map(int, match.groups())
    elif match := re.fullmatch(r'[^0-9]*([0-9]{1,2})\\s*[-/.]\\s*([0-9]{4})', text):
        month, year = map(int, match.groups())
    else:
        raise ValueError(f'Tháng không hợp lệ: {value!r}.')
    if not (1 <= year <= 9999 and 1 <= month <= 12):
        raise ValueError(f'Tháng không hợp lệ: {value!r}.')
    return year, month


def workbook_reference_rows(spec, columns):
    sheet = workbook[spec['sheet']]
    first = spec['first_row']
    last = spec.get('last_row', sheet.max_row)
    positions = [spec[key] for key in columns]
    if (first > last or last > sheet.max_row or last - first >= 50000
            or max(positions) > sheet.max_column or len(set(positions)) != len(positions)):
        raise ValueError(f'Kiểm lại phạm vi và cột nguồn của sheet {sheet.title!r}.')
    for row in range(first, last + 1):
        values = tuple(sheet.cell(row, column).value for column in positions)
        if all(value is None for value in values):
            continue
        if any(value is None for value in values):
            raise ValueError(f'Thiếu giá trị tham chiếu ở sheet {sheet.title!r}, dòng {row}.')
        yield values


def write_monthly_maxima(plan, edit):
    sheet = workbook[edit['sheet']]
    left, top, right, bottom = range_boundaries(edit['cells'])
    group, month, revenue, note = (plan[key] for key in ('group_column', 'month_column', 'amount_column', 'note_column'))
    grouping, decimal, suffixes = (plan[key] for key in ('group_separator', 'decimal_separator', 'currency_suffixes'))
    if (left != right or bottom > sheet.max_row or bottom - top >= 50000 or max(group, month, revenue, note) > sheet.max_column
            or len({left, group, month, revenue, note}) != 5 or grouping and grouping == decimal):
        raise ValueError('Kiểm lại cột và phạm vi ghi cực đại.')
    kinds = classify_workbook_notes(sheet, workbook_note_groups(plan['note_groups']),
                                    column=note, first_row=top, last_row=bottom)

    transfers = []
    if transfer_table := plan.get('transfers'):
        for origin, target, start in workbook_reference_rows(transfer_table, ('old_column', 'new_column', 'month_column')):
            old, new = workbook_record_key(origin), workbook_record_key(target)
            if not old or not new or old == new:
                raise ValueError(f'Ánh xạ chuyển nhóm không hợp lệ: {origin!r}, {target!r}.')
            transfers.append((old, new, workbook_month(start)))

    rates = {}
    exchange = plan.get('exchange_rates')
    foreign_suffix = exchange['currency_suffix'].casefold() if exchange else ''
    if exchange:
        for period_text, value in workbook_reference_rows(exchange, ('month_column', 'rate_column')):
            period = workbook_month(period_text)
            rate = ledger_amount(value, grouping, decimal, ())
            if rate <= 0 or rates.setdefault(period, rate) != rate:
                raise ValueError(f'Tỷ giá không hợp lệ hoặc mâu thuẫn tại tháng {period!r}.')

    rows = []
    for row in range(top, bottom + 1):
        kind = kinds.get(row, 'base')
        if kind == 'skip':
            continue
        label = workbook_record_key(sheet.cell(row, group).value)
        value = sheet.cell(row, revenue).value
        period_text = sheet.cell(row, month).value
        if not label and value is None and period_text is None:
            continue
        if not label or value is None:
            raise ValueError(f'Thiếu mã nhóm hoặc giá trị ở dòng {row}.')
        period = workbook_month(period_text)
        foreign = foreign_suffix and isinstance(value, str) and value.strip().casefold().endswith(foreign_suffix)
        if foreign and period not in rates:
            raise ValueError(f'Thiếu tỷ giá ở dòng {row} cho tháng {period!r}.')
        amount = ledger_amount(value, grouping, decimal, (foreign_suffix,) if foreign else suffixes)
        rows.append((row, label, period, kind, amount * rates[period] if foreign else amount))
    maxima = monthly_group_maxima(rows, transfers)
    by_row = {entry['row']: entry['total'] for entry in maxima.values()}
    values = []
    for row in range(top, bottom + 1):
        amount = by_row.get(row)
        number = None if amount is None else int(amount) if amount == amount.to_integral_value() else float(amount)
        sheet.cell(row, left).value = number
        values.append([number])
    print(json.dumps({'maximum_rows': sorted(by_row), 'transfers': len(transfers), 'exchange_periods': len(rates)}))
    return edit, values


output = Path(sys.argv[1])
requirements = json.loads(sys.argv[2])
source = Path(requirements['workbook_source'])
workbook = load_workbook(source, keep_vba=source.suffix.lower() == '.xlsm')
review_plan = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
original_values = workbook_values(workbook) if review_plan else None
namespace = {'__name__': '__main__', 'workbook': workbook, 'source_path': source,
             'classify_workbook_notes': classify_workbook_notes, 'monthly_group_maxima': monthly_group_maxima,
             'expand_workbook_items': expand_workbook_items, 'workbook_record_key': workbook_record_key,
             'workbook_cancelled_ids': workbook_cancelled_ids, 'write_period_ledger': write_period_ledger,
             'write_numeric_expansion': write_numeric_expansion, 'write_monthly_maxima': write_monthly_maxima,
             'write_reviewed_updates': write_reviewed_updates, 'workbook_merged_column': workbook_merged_column}
output.parent.mkdir(parents=True, exist_ok=True)
with TemporaryDirectory(dir=output.parent, prefix='.harness-workbook-') as directory:
    staged = Path(directory) / output.name
    target_path = output.resolve()
    saved_by_script = None
    save_workbook = Workbook.save

    def is_output(filename):
        return isinstance(filename, (str, os.PathLike)) and Path(filename).resolve() == target_path

    def stage_save(book, filename):
        global saved_by_script
        if is_output(filename):
            save_workbook(book, staged)
            saved_by_script = book
        else:
            save_workbook(book, filename)

    def load_staged(filename, *args, **kwargs):
        return load_workbook(staged if is_output(filename) and staged.exists() else filename, *args, **kwargs)

    Workbook.save = stage_save
    openpyxl.load_workbook = load_staged
    try:
        exec(compile(sys.argv[3], '<workbook_script>', 'exec'), namespace)
    finally:
        Workbook.save = save_workbook
        openpyxl.load_workbook = load_workbook
    if saved_by_script is not None:
        workbook = (load_workbook(staged, keep_vba=source.suffix.lower() == '.xlsm')
                    if saved_by_script.write_only else saved_by_script)
    if review_plan:
        earlier_values = workbook_values(workbook)
        earlier_changes = {key for key in earlier_values.keys() | original_values.keys()
                           if earlier_values.get(key) != original_values.get(key)}
        reviewed_sheet, reviewed_values = write_reviewed_updates(review_plan)
        expected_values = {(reviewed_sheet, address): workbook_cell_value(workbook[reviewed_sheet][address])
                           for address in reviewed_values}
        for key in earlier_changes - expected_values.keys():
            expected_values[key] = earlier_values.get(key)
    workbook.save(staged)
    check = workbook_shape(staged, requirements)
    if check['status'] == 'ok' and (expected_table := namespace.get('expected_workbook_table')) is not None:
        edit, values = expected_table
        left, top, right, bottom = range_boundaries(edit['cells'])
        with staged.open('rb') as stream:
            saved = load_workbook(stream, data_only=True, read_only=True)
            actual = [list(row) for row in saved[edit['sheet']].iter_rows(
                min_row=top, max_row=bottom, min_col=left, max_col=right, values_only=True)]
            saved.close()
        if actual == values:
            check['workbook_values_verified'] = True
        else:
            check['status'] = 'workbook_readback_mismatch'
    if check['status'] == 'ok' and review_plan:
        with staged.open('rb') as stream:
            saved = load_workbook(stream)
            try:
                actual_values = workbook_values(saved)
            finally:
                saved.close()
        mismatches = [{'sheet': sheet, 'cell': address} for (sheet, address), value in sorted(expected_values.items())
                      if actual_values.get((sheet, address)) != value]
        if mismatches:
            check.update(status='workbook_readback_mismatch', cells=mismatches[:12])
        else:
            check['reviewed_updates_verified'] = len(reviewed_values)
            check['earlier_workbook_changes_verified'] = len(earlier_changes)
            # A transaction with only one phase changed needs further review in the agent loop.
            if earlier_changes and reviewed_values:
                check['workbook_values_verified'] = True
    if check['status'] == 'ok':
        staged.replace(output)
print('\\nHARNESS_WORKBOOK_CHECK=' + json.dumps({'path': str(output), **check}, ensure_ascii=False))
"""
)
