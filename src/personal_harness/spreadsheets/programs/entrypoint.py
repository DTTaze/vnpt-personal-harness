"""Validate the supplied plan and dispatch the requested workbook edit."""

SOURCE = r"""output = Path(sys.argv[1])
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
print('\nHARNESS_WORKBOOK_CHECK=' + json.dumps({'path': str(output), **check}, ensure_ascii=False))
"""
