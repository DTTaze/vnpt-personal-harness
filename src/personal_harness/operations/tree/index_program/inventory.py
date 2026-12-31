"""Build the observed inventory and document timeline."""

SOURCE = r'''def inventory(roots, deadline, classify=False):
    entries, unique, scans, previews = {}, {}, [], []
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
                    path = safe_path(path)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    if digest in unique:
                        entries[str(path)] = unique[digest]
                        continue
                    unique[digest] = entry
                    entry['sha256'] = digest
                    text = extract(path, attributes=entry if classify else None)
                    if text is None:
                        entry['error'] = 'binary or unindexed format'
                        continue
                    entry['text'] = text[:80000]
                    if len(text) > 80000:
                        entry['error'] = 'truncated'
                    if path.suffix.lower() in IMAGE_FORMATS or path.suffix.lower() == '.pdf':
                        for number, page in enumerate(entry['text'].split('\f'), 1):
                            if not page.strip():
                                scans.append((path, entry, number))
                except Exception as exc:
                    entry['error'] = type(exc).__name__

    archive_names = {Path(name).name for name in entries if name.lower().endswith(('.tar.gz', '.tgz', '.tar'))}
    if scans:
        try:
            ensure_ocr('vie+eng')
        except Exception:
            for _, entry, _ in scans:
                entry['error'] = 'OCR unavailable'
            return entries, False, []

        def recognize(item):
            path, record, number = item
            if time.monotonic() >= deadline:
                return '', None
            try:
                with tempfile.TemporaryDirectory(dir=TEMP_DIR) as tmp:
                    if not classify and path.suffix.lower() in IMAGE_FORMATS and shutil.which('convert'):
                        try:
                            matrix = read_matrix(path)
                            if matrix:
                                record['matrix'] = matrix
                        except (OSError, ValueError, subprocess.SubprocessError):
                            pass
                    if path.suffix.lower() == '.pdf':
                        path = render_pdf_page(path, number, Path(tmp) / 'p')
                    elif shutil.which('convert'):
                        enlarged = Path(tmp) / 'large.png'
                        try:
                            execute(['convert', str(path), '-resize', '1750x1750<', str(enlarged)], timeout=4)
                            path = enlarged
                        except (OSError, ReadError, subprocess.TimeoutExpired):
                            pass
                    text = execute(['tesseract', str(path), 'stdout', '-l', 'vie+eng'], timeout=8).strip()
                    if archive_names and archive_circulation_page(text) and time.monotonic() < deadline:
                        try:
                            marked = read_marked_rows(path, include_cross_text=True)
                            holds = archive_circulation_holds(text, marked, archive_names)
                            if holds:
                                record.setdefault('archive_holds', {})[str(number)] = holds
                        except (OSError, ReadError, ValueError, subprocess.SubprocessError):
                            pass
                    if classify and time.monotonic() < deadline:
                        try:
                            marks = read_marked_rows(path)
                            if marks:
                                record.setdefault('marks', {})[str(number)] = marks
                            elif re.search(r'hộ chiếu|xuất nhập cảnh|passport|căn cước|định danh cá nhân',
                                           text, re.I):
                                line_ocr = execute(['tesseract', str(path), 'stdout', '-l', 'vie+eng', '--psm', '6'],
                                                   timeout=4).strip()
                                if line_ocr:
                                    record.setdefault('line_ocr', {})[str(number)] = line_ocr
                        except (OSError, ReadError, ValueError, subprocess.SubprocessError):
                            pass
                    try:
                        return text, table_preview(path)
                    except Exception:
                        return text, None
            except Exception:
                return '', None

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
    try:
        sheets = make_sheets(previews)
    except Exception:
        sheets = []
    return entries, False, sheets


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


def archive_timeline(data):
    """Infer a self-referencing ID column from manifest values, without assuming column names."""
    from datetime import datetime
    tables = {}
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')) or not entry.get('text'):
            continue
        text = entry['text']
        sep = max(',;\t', key=text.splitlines()[0].count)
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=sep)
            rows = list(reader)
        except csv.Error:
            continue
        if not 2 <= len(rows) <= 250 or len(reader.fieldnames or []) > 32:
            continue
        columns = {key: [(r.get(key) or '').strip() for r in rows] for key in reader.fieldnames}
        filenames = [k for k, vals in columns.items()
                     if all(f.endswith(('.tar.gz','.tgz','.tar')) and str(Path(name).parent/f) in data for f in vals)]
        if len(filenames) != 1:
            continue
        relations = [(key,parent) for key, ids in columns.items() if all(ids) and len(set(ids)) == len(rows)
                     for parent, refs in columns.items() if '' in refs and set(ids).intersection(refs)]
        if len(relations) != 1:
            continue
        dates = []
        for vals in columns.values():
            for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
                try:
                    dates.append([datetime.strptime(v, fmt).date().isoformat() for v in vals])
                except ValueError:
                    continue
        if len(dates) != 1:
            continue
        key, parent = relations[0]
        files = columns[filenames[0]]
        by_id = dict(zip(columns[key], files))
        tables[name] = sorted([[day, file, by_id.get(ref, '?') if ref else None]
                               for day, file, ref in zip(dates[0], files, columns[parent])], reverse=True)
    return tables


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
