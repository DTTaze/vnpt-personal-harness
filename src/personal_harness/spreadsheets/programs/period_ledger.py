"""Write the selected accounting period and reviewed statuses."""

SOURCE = r"""def ledger_amount(value, grouping, decimal, suffixes):
    if value is None:
        return Decimal(0)
    text = re.sub(r'\s+', '', str(value))
    if isinstance(value, str):
        normalized_suffixes = {re.sub(r'\s+', '', suffix) for suffix in suffixes} - {''}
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
            if (re.fullmatch(r'(?:chi|trả|thanh toán) hộ(?: [^\W\d_]+){1,8}', note)
                    and not re.search(r'\b(?:không|chưa|đã|hoàn|quyết toán|tất toán|hủy|huỷ|trước đây|sau khi)\b', note)):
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


"""
