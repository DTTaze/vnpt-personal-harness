"""Apply reviewed row updates."""

SOURCE = r"""def write_reviewed_updates(plan):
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
        if any(not same_saved_value(other, value) for _, other in choices[1:]):
            raise ValueError(f'Nhiều phiếu cùng ngày với kết quả khác nhau tại các dòng {[r for r, _ in choices]!r}.')
        cell = target.cell(target_rows[key][0], plan['target_value_column'])
        updates.append((cell, value, row))
    for cell, value, _ in updates:
        cell.value = value
    print(json.dumps({'review_rows_applied': [row for _, _, row in updates],
                      'cells_updated': [cell.coordinate for cell, _, _ in updates]}))
    return target.title, {cell.coordinate: value for cell, value, _ in updates}


"""
