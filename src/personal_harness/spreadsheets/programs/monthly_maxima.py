"""Aggregate selected monthly maxima and adjustments."""

SOURCE = r"""def monthly_group_maxima(rows, transfers=()):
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
    elif match := re.fullmatch(r'[^0-9]*([0-9]{1,2})\s*[-/.]\s*([0-9]{4})', text):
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


"""
