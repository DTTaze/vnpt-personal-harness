"""Read and summarize spreadsheets and delimited tables."""

SOURCE = r'''def excel_library():
    if DEPENDENCIES.is_dir():
        sys.path.insert(0, str(DEPENDENCIES))
    if importlib.util.find_spec('openpyxl') is None:
        with tempfile.TemporaryDirectory(prefix='vnpt-excel-', dir=TEMP_DIR) as temporary:
            package_dir = Path(temporary) / 'packages'
            execute([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                     '--no-input', '--retries', '0', '--timeout', '8', '--target', str(package_dir),
                     'openpyxl==3.1.5'], timeout=30, purpose='dependency_unavailable')
            if not DEPENDENCIES.exists():
                package_dir.rename(DEPENDENCIES)
        sys.path.insert(0, str(DEPENDENCIES))
        importlib.invalidate_caches()
    try:
        import openpyxl
    except ImportError as error:
        raise ReadError('dependency_unavailable', f'Không nạp được openpyxl: {error}') from error
    return openpyxl


def open_excel(path, formulas):
    return excel_library().load_workbook(path, read_only=True, data_only=not formulas, keep_links=False)


def row_value(number, values, cell_chars):
    def cell_value(value):
        if value is None or isinstance(value, (bool, int, float)):
            return value
        text = str(value)
        return text if len(text) <= cell_chars else text[:cell_chars] + ' [ô bị cắt]'

    return {'row': number, 'values': [cell_value(value) for value in values]}


def delimited_rows(text, delimiter, start_row, first_col, last_col, cell_chars):
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter)
    for _ in range(start_row - 1):
        if next(reader, None) is None:
            return
    source_line = reader.line_num + 1
    for number, row in enumerate(reader, start_row):
        yield {**row_value(number, row[first_col - 1:last_col], cell_chars), 'source_line': source_line}
        source_line = reader.line_num + 1


TEXT_FIELD_LABELS = {
    'ghi chú', 'trạng thái', 'diễn giải', 'nhận xét', 'lý do',
    'note', 'notes', 'remark', 'remarks', 'status', 'comment', 'comments', 'reason',
}


def workbook_text_values(worksheet):
    fields = {}
    for number, row in enumerate(worksheet.iter_rows(max_row=20, max_col=56, values_only=True), 1):
        if sum(value is not None for value in row) < 2:
            continue
        for column, value in enumerate(row, 1):
            if isinstance(value, str) and value.strip().casefold() in TEXT_FIELD_LABELS:
                fields.setdefault(column, (number, value.strip(), {}))
    if not fields:
        return
    first_row = min(header for header, _, _ in fields.values()) + 1
    rows = worksheet.iter_rows(min_row=first_row, max_row=200, max_col=max(fields), values_only=True)
    for number, row in enumerate(rows, first_row):
        for column, (header, _, values) in fields.items():
            value = row[column - 1]
            if number > header and isinstance(value, str) and value.strip():
                example = values.setdefault(value.strip(), {'row': number, 'count': 0})
                example['count'] += 1
    for column, (header, label, values) in fields.items():
        distinct = ({'text': value[:180], 'text_truncated': len(value) > 180, **example}
                    for value, example in values.items())
        entries, next_entry = bounded_slice(distinct, 1, 20)
        last_row = worksheet.max_row
        yield {'sheet': worksheet.title, 'column': column, 'header_row': header, 'label': label,
               'values': entries, 'distinct_count': len(values),
               'text_count': sum(example['count'] for example in values.values()),
               'values_partial': next_entry is not None or not last_row or last_row > 200
                                 or any(entry['text_truncated'] for entry in entries),
               'sampled_through_row': min(last_row or 200, 200)}


def workbook_embedded_notes(worksheets):
    notes = {}
    partial = False
    for sheet in worksheets:
        partial |= (sheet.max_row or 0) > 200 or (sheet.max_column or 0) > 32
        for row_number, row in enumerate(sheet.iter_rows(max_row=200, max_col=32, values_only=True), 1):
            for column_number, cell in enumerate(row, 1):
                if not isinstance(cell, str):
                    continue
                for match in re.finditer(r'\(([^()\r\n]{1,150})\)', cell):
                    value = match[1].strip()
                    if not any(char.isalpha() for char in value):
                        continue
                    if len(notes) == 24 and value not in notes:
                        partial = True
                        continue
                    evidence = notes.setdefault(value, {'text': value, 'sheet': sheet.title, 'row': row_number,
                                                        'column': column_number, 'count': 0})
                    evidence['count'] += 1
    return {'values': list(notes.values()), 'partial': partial}


def workbook_overview(workbook, *, embedded_notes=False):
    def describe(worksheet):
        rows = tuple(worksheet.iter_rows(max_row=4, values_only=True))
        observed_width = max(map(len, rows), default=0)
        width = worksheet.max_column or observed_width
        if width <= 56:
            indices = range(width)
        else:
            indices = (*range(48), *range(width - 8, width))
        cell_chars = min(250, 950 // max(1, len(indices)))
        samples = []
        sample_chars = 0
        for number, row in enumerate(rows, 1):
            values = row_value(number, (row[index] if index < len(row) else None for index in indices),
                               cell_chars)['values']
            cells = {index + 1: value for index, value in zip(indices, values, strict=True) if value is not None}
            sample = {'row': number, 'cells_by_column': cells}
            sample_chars += len(json.dumps(sample, ensure_ascii=False))
            if sample_chars > 4500:
                break
            samples.append(sample)
        return {'sheet': worksheet.title, 'rows_total': worksheet.max_row,
                'columns_total': worksheet.max_column, 'sample_width': observed_width, 'sample': samples}

    sheets, next_sheet = bounded_slice((describe(sheet) for sheet in workbook.worksheets), 1, 8)
    text_profiles, next_profile = bounded_slice(
        (profile for sheet in workbook.worksheets[:8] for profile in workbook_text_values(sheet)), 1, 8,
    )
    result = {'sheets': workbook.sheetnames[:40], 'overview': sheets, 'overview_partial': next_sheet is not None,
              'text_profiles': text_profiles, 'text_profiles_partial': next_profile is not None}
    if embedded_notes:
        result['embedded_notes'] = workbook_embedded_notes(workbook.worksheets[:8])
        result['embedded_notes']['partial'] |= next_sheet is not None
    return result


def workbook_snapshot(workbook):
    """Save a bounded, complete array of rows for each small sheet."""
    sheets = {}
    cells_left = 3000
    bytes_left = 192_000
    for sheet in workbook.worksheets:
        if len(sheets) >= 8 or (sheet.max_row or 0) * (sheet.max_column or 0) > cells_left:
            return None
        rows = []
        for row in sheet.iter_rows(values_only=True):
            cells_left -= max(1, len(row))
            bytes_left -= sum(len(value.encode('utf-8')) for value in row if isinstance(value, str))
            if cells_left < 0 or bytes_left < 0:
                return None
            rows.append(row)
        sheets[sheet.title] = rows
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                     prefix='workbook-snapshot-', delete=False) as output:
        json.dump(sheets, output, ensure_ascii=False, default=str)
        return output.name


def read_table(path, *, sheet=None, start_row=1, max_rows=25, start_column=1, max_columns=12,
               encoding='utf-8-sig', delimiter=None, formulas=False, overview=False, snapshot=False,
               embedded_notes=False):
    last_col = start_column + max_columns - 1
    cell_chars = min(1500, 3600 // max_columns)
    workbook_extensions = {'.xlsx', '.xlsm'}
    if path.suffix.lower() in workbook_extensions:
        workbook = open_excel(path, formulas)
        try:
            if overview:
                result = workbook_overview(workbook, embedded_notes=embedded_notes)
                if snapshot:
                    if snapshot_path := workbook_snapshot(workbook):
                        result['snapshot_path'] = snapshot_path
                        result['snapshot_format'] = (
                            'json.load trả dict theo tên sheet. Mỗi sheet là list các hàng, mỗi hàng là list giá trị. '
                            'Với sheet có tiêu đề ở hàng đầu, dùng header = rows[0] và đọc từng hàng trong rows[1:].'
                        )
                return result
            sheets = workbook.sheetnames
            selected_sheet = sheet or sheets[0]
            if selected_sheet not in sheets:
                raise ReadError('sheet_not_found', 'Sheet không tồn tại. Các sheet: ' + ', '.join(sheets[:40]))
            worksheet = workbook[selected_sheet]
            columns = min(last_col, worksheet.max_column or last_col)
            if start_column > columns:
                rows, following = [], None
            else:
                items = worksheet.iter_rows(min_row=start_row, min_col=start_column, max_col=columns, values_only=True)
                records = (row_value(number, values, cell_chars) for number, values in enumerate(items, start_row))
                rows, following = bounded_slice(records, start_row, max_rows)
            return {'sheets': sheets[:40], 'sheet': selected_sheet, 'start_column': start_column,
                    'columns_total': worksheet.max_column, 'rows': rows, 'next_row': following}
        finally:
            workbook.close()
    if overview:
        raise ReadError('unsupported_format', 'Tổng quan workbook chỉ hỗ trợ .xlsx và .xlsm.')
    if path.suffix.lower() not in {'.csv', '.tsv'}:
        raise ReadError('unsupported_format', 'read_table hỗ trợ .csv, .tsv, .xlsx và .xlsm.')
    separator = delimiter or ('\t' if path.suffix.lower() == '.tsv' else ',')
    records = delimited_rows(read_string(path, encoding), separator, start_row, start_column, last_col, cell_chars)
    rows, following = bounded_slice(records, start_row, max_rows)
    return {'start_column': start_column, 'rows': rows, 'next_row': following}


'''
