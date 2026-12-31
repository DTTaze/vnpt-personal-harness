"""Collect label patterns and exclusions from the supplied rules."""

SOURCE = r'''def prefix_ranges(data, named):
    """Find explicit numeric prefix intervals in labelled rule descriptions."""
    pattern = (r'^[ \t*-]*\x60([\w.-]+)\x60\s*:[^\n]{0,180}?\b(\d{1,2})\s+(?:chữ số|digits)\b'
               r'[^\n]{0,180}?(?:bắt đầu|đầu số|tiền tố|prefix|starting)[^\n]{0,60}?'
               r'\x60?(\d+)\x60?\s+(?:đến|to|through)\s+\x60?(\d+)\b')
    return [(label, int(size), lo, hi) for path in named
            for label, size, lo, hi in re.findall(pattern, data.get(path, {}).get('text',''), re.M | re.I)
            if len(lo) == len(hi) and len(lo) <= int(size) and lo <= hi]


def exemption_values(data, named):
    """Only use separate exemption lists, not examples in a general rule document."""
    refs = {Path(path).parent for path in named}
    values = set()
    for name, row in data.items():
        path = Path(name)
        if path.parent not in refs or not re.search(
            r'(?:list|table|b[aả]ng|danh[ _-]s[aá]ch)[ _-].*(?:exempt|exclu|lo[aạ]i[ _-]tr[uừ]|mi[eễ]n[ _-]tr[uừ])',
            path.stem, re.I
        ):
            continue
        for token in re.findall(r'(?<!\w)(?:[A-Za-z]|\+)?\d(?:[ .-]?\d){6,17}(?!\w)', row.get('text', '')):
            values.add(re.sub(r'[ .-]', '', token))
    return values


def telephone_formats(data, named):
    """Read explicit domestic and international alternatives from a labelled rule."""
    label_rule = re.compile(r'^[ \t*-]*\x60([\w.-]+)\x60\s*:\s*([^\n]+)', re.M)
    prefix_list = r'\x60\d+\x60(?:(?:\s*,\s*|\s+(?:hoặc|và|or|and)\s+)\x60\d+\x60)*'
    format_rule = re.compile(
        r'\b(\d{1,2})\s+(?:chữ số|digits)\b[^;]{0,100}?'
        rf'(?:bắt đầu bằng|starts? with)\s+({prefix_list})(?=\s*(?:[.;(]|$))', re.I,
    )
    formats = {}
    for path in named:
        for label, description in label_rule.findall(data.get(path, {}).get('text', '')):
            if not re.search(r'\b(?:điện thoại|telephone|phone)\b', description, re.I):
                continue
            domestic, *international = re.split(r'\(\s*(?:hoặc|or)\s+(?:đầu quốc tế|international prefix)\s+',
                                                 description, maxsplit=1, flags=re.I)
            clauses = [('', domestic.strip())]
            if international:
                country = re.match(r'\x60(\+\d+)\x60\s+(?:theo sau|followed by)\s+', international[0], re.I)
                if not country:
                    continue
                clauses.append((country[1], international[0][country.end():]))
            elif re.search(r'quốc tế|international', description, re.I):
                continue
            alternatives = []
            for country, clause in clauses:
                parsed = format_rule.search(clause.strip())
                if not parsed:
                    break
                size = int(parsed[1])
                prefixes = tuple(re.findall(r'\x60(\d+)\x60', parsed[2]))
                if not all(len(prefix) <= size for prefix in prefixes):
                    break
                alternatives.append((country, size, prefixes))
            if len(alternatives) == len(clauses):
                formats[label] = alternatives
    return formats


def telephone_matches(value, formats):
    return any(value.startswith(country) and len(value) == len(country) + size
               and value[len(country):].isdigit() and value[len(country):].startswith(prefixes)
               for country, size, prefixes in formats)


def identity_number_labels(value, ranges):
    return {label for label, size, lo, hi in ranges
            if value.isdigit() and len(value) == size and lo <= value[:len(lo)] <= hi}


def passport_formats(data, named):
    pattern = (r'^[ \t*-]*\x60([\w.-]+)\x60\s*:\s*[^\n]*?\b(?:hộ chiếu|passport)\b[^\n]*?'
               r'\b(?:1|một|one)\s+(?:chữ cái|letter)\b[^\n]{0,45}?'
               r'(?:theo sau bởi|followed by)\s+(\d{1,2})\s+(?:chữ số|digits)\b')
    return {label: int(size) for path in named for label, size in re.findall(
        pattern, data.get(path, {}).get('text', ''), re.M | re.I,
    ) if 1 <= int(size) <= 16}


def passport_labels(value, passports):
    return {label for label, size in passports.items()
            if re.fullmatch(rf'[A-Za-z]\d{{{size}}}', value)}


def tax_exemption_fields(data, named):
    fields = {}
    pattern = re.compile(
        r'\b(?:mã số thuế|tax identification number|tax id)\b[^\n]{0,90}?'
        r'\b(\d{1,2})\s+(?:chữ số|digits)\b[^\n]{0,130}?\b(?:dưới nhãn|under)\s+'
        r'(\x60[^\x60\n]+\x60(?:\s*/\s*\x60[^\x60\n]+\x60)*)', re.I,
    )
    for path in named:
        for size, labels in pattern.findall(data.get(path, {}).get('text', '')):
            for label in re.findall(r'\x60([^\x60]+)\x60', labels):
                fields[label.strip().casefold()] = int(size)
    return fields


def excluded_table_number_labels(path, entry, phones, exemptions, tax_fields, ranges=()):
    """Check all indexed cells against declared telephone and identity number formats."""
    suffix = Path(path).suffix.casefold()
    required_labels = phones.keys() | {label for label, *_ in ranges}
    if suffix not in {'.csv', '.tsv', '.xlsx', '.xlsm'} or entry.get('error') or not required_labels:
        return []
    text = entry['text']
    if suffix in {'.xlsx', '.xlsm'}:
        if not entry.get('rectangular_workbook'):
            return []
        sheets = re.split(r'(?m)^\[[^\r\n]+\]\n', text)
        if len(sheets) == 1 or sheets.pop(0).strip():
            return []
        tables = [[line.split('\t') for line in sheet.splitlines() if line.strip()] for sheet in sheets]
    else:
        first_line = text.split('\n', 1)[0]
        delimiter = max(',;\t', key=first_line.count)
        try:
            tables = [[row for row in csv.reader(io.StringIO(text), delimiter=delimiter, strict=True) if row]]
        except csv.Error:
            return []
    possible = set()
    max_length = max([len(country) + size for formats in phones.values() for country, size, _ in formats]
                     + [size for _, size, _, _ in ranges])
    for rows in tables:
        if not rows:
            continue
        headings, *records = rows
        headings = [value.strip().casefold() for value in headings]
        if not all(headings) or len(headings) != len(set(headings)) or any(not any(c.isalpha() for c in n) for n in headings):
            return []
        for row in records:
            if len(row) != len(headings):
                return []
            for heading, cell in zip(headings, row):
                cell = cell.strip()
                for literal in re.findall(r'(?<![\w+])(?:[A-Za-z]|\+)?\d(?:[ .-]?\d)*(?!\w)', cell):
                    value = re.sub(r'[ .-]', '', literal)
                    tax_cell = (literal == cell and value.isdigit() and tax_fields.get(heading) == len(value))
                    if value not in exemptions:
                        if len(value) > max_length and re.search(r'\d[ .-]+\d', literal):
                            return []
                        possible.update(identity_number_labels(value, ranges))
                        if not tax_cell:
                            possible.update(label for label, formats in phones.items() if telephone_matches(value, formats))
    return sorted(required_labels - possible) if any(tables) else []


def number_evidence(text, ranges=(), exemptions=(), phones=None, passports=None):
    def expand(match):
        digits = re.sub(r'\D', '', match.group())
        normalized = re.sub(r'[ .-]', '', match.group())
        hits = [f'{label}? {lo}<={digits[:len(lo)]}<={hi}' for label, size, lo, hi in ranges
                if normalized.isdigit() and len(digits) == size and lo <= digits[:len(lo)] <= hi]
        hits.extend(f'{label}? khớp mẫu một chữ cái và số đã nêu'
                    for label in sorted(passport_labels(match.group(), passports or {})))
        if normalized in exemptions:
            hits.append('trùng bảng miễn trừ')
        if phones:
            start = text.rfind('\n', 0, match.start()) + 1
            end = text.find('\n', match.end())
            row = text[start:] if end == -1 else text[start:end]
            if re.search(r'\b(?:điện thoại|tổng đài|telephone|phone|hotline)\b', row, re.I):
                for label, formats in phones.items():
                    matches = telephone_matches(normalized, formats)
                    hits.append(f'{label}? khớp mẫu số đã nêu' if matches else f'{label}: ngoài mẫu số đã nêu')
        note = ', ' + ', '.join(hits) if hits else ''
        return match.group() + ' [' + str(len(digits)) + ' digits: ' + digits + note + ']'
    return re.sub(r'(?<!\w)(?:[A-Za-z]|\+)?\d(?:[ .-]?\d){6,17}(?!\w)', expand, text)


def observed_visual_labels(entry, ranges, phones, passports, exemptions):
    if not entry.get('ocr_pages') or entry.get('error'):
        return []
    if entry.get('marks'):
        lines = [text for rows in entry['marks'].values() for flag, text in rows if flag == 'tick']
    else:
        text = entry['text']
        if re.search(r'đã\s+(?:hủy|huỷ|xóa)\s+bỏ|mẫu thử|chỉ lấy dòng|[✓✗]', text, re.I):
            return []
        lines = [*text.splitlines(), *(line for page in entry.get('line_ocr', {}).values()
                                      for line in page.splitlines())]
    labels = set()
    for row in lines:
        if re.search(r'hết hiệu lực|\bhủy\b|\bhuỷ\b|mẫu thử', row, re.I):
            continue
        for match in re.finditer(r'(?<![\w+])(?:[A-Za-z]|\+)?\d(?:[ .-]?\d){6,17}(?!\w)', row):
            token = match.group()
            value = re.sub(r'[ .-]', '', token)
            if value in exemptions:
                continue
            if re.search(r'hộ chiếu|giấy tờ xuất nhập cảnh|passport', row, re.I):
                labels.update(passport_labels(token, passports))
            if re.search(r'CCCD|căn cước|số định danh cá nhân', row, re.I):
                labels.update(identity_number_labels(value, ranges))
            if re.search(r'liên hệ trực tiếp|di động|điện thoại cá nhân', row, re.I):
                labels.update(label for label, formats in phones.items() if telephone_matches(value, formats))
    return sorted(labels)


def compact_numbers(text):
    # Normalize inside fields only. A tab/newline can separate unrelated values.
    return re.sub(r'(?<!\w)\+?\d(?:[ .-]?\d){6,17}(?!\w)',
                  lambda m: re.sub(r'[ .-]', '', m.group()), text)


def classification_evidence(data, named, limit=16000):
    # Preserve table headers and alignment while keeping repeated dictionary keys out of the prompt.
    refs = {Path(path).parent for path in named}
    ranges = prefix_ranges(data, named)
    exemptions = exemption_values(data, named)
    phones = telephone_formats(data, named)
    passports = passport_formats(data, named)
    tax_fields = tax_exemption_fields(data, named)
    result = {}
    for path, entry in data.items():
        labels = observed_visual_labels(entry, ranges, phones, passports, exemptions)
        if labels:
            entry['visual_identifier_labels'] = labels
        if entry.get('marks'):
            text = json.dumps({
                page: [[flag, number_evidence(value, ranges, exemptions, phones, passports)] for flag, value in rows]
                for page, rows in entry['marks'].items()
            }, ensure_ascii=False)
            if limit > 0:
                result[path] = text[:limit]
                limit -= len(text)
            continue
        if Path(path).parent in refs or not entry.get('text'):
            continue
        text = entry['text'][:900]
        if not entry.get('joins') and not entry.get('ocr_pages'):
            entry['compact_text'] = compact_numbers(entry['text'])
            excluded = excluded_table_number_labels(path, entry, phones, exemptions, tax_fields, ranges)
            if excluded:
                entry['excluded_number_labels'] = excluded
                text = 'Đã kiểm toàn bộ ô, không có số phù hợp sau miễn trừ: ' + ', '.join(excluded) + '\n' + text
        if entry.get('ocr_pages'):
            text = '\n'.join(line for line in entry['text'].splitlines()
                             if sum(c.isdigit() for c in line) >= 5)[:450]
        if not entry.get('joins'):
            text = number_evidence(text, ranges, exemptions, phones, passports)
        for table, rows in entry.get('joins', {}).items():
            candidates = list({tuple(m.items()): m for r in rows for m in r['matches']}.values())
            if candidates:
                text += '\n' + Path(table).name + ':\n' + '|'.join(candidates[0])
                text += ''.join('\n' + '|'.join(str(v) for v in m.values()) for m in candidates)
        if limit <= 0:
            break
        result[path] = text[:limit]
        limit -= len(text)
    return result


'''
