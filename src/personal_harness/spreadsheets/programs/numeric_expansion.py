"""Expand parenthetical numeric items within the requested scope."""

SOURCE = r"""def split_workbook_items(text, separators):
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


def expand_workbook_items(rows, parse_item, include_notes, *, separators=',;\n', note_examples=None):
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
    optional_prefix = '(?:(?:' + '|'.join(map(re.escape, prefixes)) + r')\s*)?' if prefixes else ''
    item_pattern = re.compile(optional_prefix + r'-?\s*([0-9]+)')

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


"""
