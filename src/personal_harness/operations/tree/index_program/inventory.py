"""Build the observed inventory and document timeline."""

SOURCE = r'''def inventory(roots, deadline, classify=False):
    entries, partial, scans = collect_entries(roots, deadline, classify)
    if partial or not scans:
        return entries, partial, []

    archive_names = {Path(name).name for name in entries if name.lower().endswith(ARCHIVE_SUFFIXES)}
    previews = read_scan_pages(scans, deadline, classify, archive_names)
    return entries, False, make_sheets(previews)


def collect_entries(roots, deadline, classify):
    entries, unique, scans = {}, {}, []
    for root in map(Path, roots):
        if root.name.casefold() in PRIVATE_PARTS or root.is_symlink() or not root.is_dir():
            continue
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d.casefold() not in PRIVATE_PARTS)
            for name in sorted(files):
                if len(entries) >= 250 or time.monotonic() >= deadline:
                    return entries, True, []
                path = Path(folder) / name
                if path.is_symlink() or name.casefold() in PRIVATE_PARTS:
                    continue
                entry = entries[str(path)] = {}
                try:
                    source = safe_path(path)
                    digest = hashlib.sha256(source.read_bytes()).hexdigest()
                except (OSError, ReadError) as error:
                    entry['error'] = error.code if isinstance(error, ReadError) else type(error).__name__
                    continue
                if digest in unique:
                    entries[str(path)] = unique[digest]
                    continue
                unique[digest] = entry
                entry['sha256'] = digest
                try:
                    text = extract(source, attributes=entry if classify else None)
                except SOURCE_READ_ERRORS as error:
                    entry['error'] = error.code if isinstance(error, ReadError) else type(error).__name__
                    continue
                if text is None:
                    entry['error'] = 'binary or unindexed format'
                    continue
                entry['text'] = text[:80000]
                if len(text) > 80000:
                    entry['error'] = 'truncated'
                if source.suffix.lower() in IMAGE_FORMATS or source.suffix.lower() == '.pdf':
                    for number, page in enumerate(entry['text'].split('\f'), 1):
                        if not page.strip():
                            scans.append((source, entry, number))
    return entries, False, scans


def read_scan_pages(scans, deadline, classify, archive_names):
    try:
        ensure_ocr('vie+eng')
    except DOCUMENT_COMMAND_ERRORS:
        for _, entry, _ in scans:
            entry['error'] = 'OCR unavailable'
        return []

    def recognize(item):
        path, entry, number = item
        return recognize_scan(path, entry, number, deadline, classify, archive_names)

    previews = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (path, entry, number), (text, preview) in zip(scans, pool.map(recognize, scans)):
            if preview and len(previews) < 80:
                previews.append((str(path), number, preview))
            pages = entry['text'].split('\f')
            pages[number - 1] = text.replace('\f', '\n')
            entry['text'] = '\f'.join(pages)
            entry.setdefault('ocr_pages', []).append(number)
            if not text:
                entry['error'] = 'unreadable scan'
    return previews


def recognize_scan(path, entry, number, deadline, classify, archive_names):
    if time.monotonic() >= deadline:
        return '', None
    try:
        with tempfile.TemporaryDirectory(dir=TEMP_DIR) as tmp:
            image = prepare_scan_image(path, number, Path(tmp), entry, classify)
            text = execute(['tesseract', str(image), 'stdout', '-l', 'vie+eng'], timeout=8).strip()
            collect_scan_attributes(image, text, number, entry, deadline, classify, archive_names)
            try:
                return text, table_preview(image)
            except DOCUMENT_COMMAND_ERRORS:
                return text, None
    except DOCUMENT_COMMAND_ERRORS:
        return '', None


def prepare_scan_image(path, number, folder, entry, classify):
    if path.suffix.lower() == '.pdf':
        return render_pdf_page(path, number, folder / 'p')
    if not shutil.which('convert'):
        return path
    if not classify:
        try:
            if matrix := read_matrix(path):
                entry['matrix'] = matrix
        except DOCUMENT_COMMAND_ERRORS:
            pass
    enlarged = folder / 'large.png'
    try:
        execute(['convert', str(path), '-resize', '1750x1750<', str(enlarged)], timeout=4)
    except DOCUMENT_COMMAND_ERRORS:
        return path
    return enlarged


def collect_scan_attributes(image, text, number, entry, deadline, classify, archive_names):
    if archive_names and archive_circulation_page(text) and time.monotonic() < deadline:
        try:
            marked = read_marked_rows(image, include_cross_text=True)
            if holds := archive_circulation_holds(text, marked, archive_names):
                entry.setdefault('archive_holds', {})[str(number)] = holds
        except DOCUMENT_COMMAND_ERRORS:
            pass
    if classify and time.monotonic() < deadline:
        try:
            if marks := read_marked_rows(image):
                entry.setdefault('marks', {})[str(number)] = marks
            elif re.search(r'hộ chiếu|xuất nhập cảnh|passport|căn cước|định danh cá nhân', text, re.I):
                line_ocr = execute(['tesseract', str(image), 'stdout', '-l', 'vie+eng', '--psm', '6'],
                                   timeout=4).strip()
                if line_ocr:
                    entry.setdefault('line_ocr', {})[str(number)] = line_ocr
        except DOCUMENT_COMMAND_ERRORS:
            pass


def checksum_discrepancies(data):
    """Compare unambiguous manifest rows with sibling files. Leave policy to the agent."""
    mismatches = []
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')):
            continue
        for line in entry.get('text', '').splitlines():
            fields = [s.strip().strip('"') for s in re.split(r'[,;\t]', line)]
            digests = [s.lower() for s in fields if re.fullmatch('[a-fA-F0-9]{64}', s)]
            if len(digests) != 1:
                continue
            paths = [str(Path(name).parent / field) for field in fields if field]
            hits = [path for path in paths if path != name and data.get(path, {}).get('sha256')]
            if len(hits) == 1 and digests[0] != data[hits[0]]['sha256']:
                mismatches.append(hits[0])
    return sorted(set(mismatches))


def related_tables(data):
    """Show candidate joins across different schemas without assigning business meaning."""
    tables = {}
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')) or not entry.get('text'):
            continue
        text = entry['text']
        sep = max(',;\t', key=text.splitlines()[0].count)
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=sep)
            fields = set(reader.fieldnames or ())
            if 2 <= len(fields) <= 60:
                tables[name] = fields, list(reader)[:2000]
        except csv.Error:
            continue
    matches = []
    for name, (fields, rows) in tables.items():
        for ref, (other, lookup) in tables.items():
            common = sorted(fields & other)
            if len(common) < 2 or fields == other or len(rows) > len(lookup):
                continue
            def key(row):
                return tuple((row.get(field) or '').strip() for field in common)
            by_key = {}
            for row in lookup:
                if all(key(row)):
                    by_key.setdefault(key(row), []).append(row)
            candidates = [{'row': row, 'matches': by_key.get(key(row), [])[:25]} for row in rows[:100]]
            if any(row['matches'] for row in candidates):
                data[name].setdefault('joins', {})[ref] = candidates
                matches.append([name, ref, common])
                if len(matches) >= 40:
                    return matches
    return matches


def document_context(data, named, limit=8000):
    context = {}
    parents = {Path(path).parent for path in named}
    companions = [name for name in data if Path(name).parent in parents and name not in named
                  and Path(name).suffix.lower() in ('.pdf', '.csv', '.txt') and not data[name].get('ocr_pages')]
    if len(companions) <= 5:
        named = [*named, *companions]
    for path in named:
        text = data.get(path, {}).get('text', '')
        if text and limit > 0:
            text = re.sub(r'[ \t]{3,}', '  ', text.strip())
            context[path] = text[:limit] + (' [truncated]' if len(text) > limit else '')
            limit -= len(text)
    return context


'''
