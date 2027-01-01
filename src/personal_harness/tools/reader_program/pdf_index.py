"""Index PDF evidence for later document review."""

SOURCE = r'''def build_and_save_pdf_index(directory, *, max_pages=4, terms=(), ocr=True, language='vie+eng',
                             visual_check=False, file_pattern='*', row_layout=False):
    """Save a page index and return its path, document summaries and visual previews."""
    files = _pdf_index_files(directory, file_pattern)
    documents, duplicates, missing_text = _read_pdf_text_layers(files, max_pages)
    ocr_error = None
    if ocr:
        ocr_error = enrich_pdf_pages_and_cache_ocr(missing_text, language=language,
                                                   visual_check=visual_check, row_layout=row_layout)
    if visual_check and ocr_error:
        _add_visual_marks_to_unread_pages(missing_text)
    needles = tuple(normalized_search_text(term) for term in terms)
    documents = {name: _pdf_document_with_matches(document, needles) for name, document in documents.items()}
    summaries = _pdf_index_summaries(documents, row_layout=row_layout)
    index_path = _save_pdf_index(directory, documents, duplicates)
    result = {'index_path': str(index_path), 'total_files': len(files), 'max_pages': max_pages,
              'documents': summaries, 'duplicates': duplicates, 'ocr_error': ocr_error,
              'source_hashes_recorded': True,
              'index_format': (
                  'Trong tệp index_path, dùng index["documents"].items() để lấy tên và dữ liệu PDF. '
                  'Trong cả phản hồi và tệp, marked_pages lưu số trang và các dòng đã ghép dấu. '
                  'Trong tệp, pages lưu toàn văn, mỗi trang có page, text và có thể có marked_rows. '
                  'Chọn các dòng có mark=selected cho điều kiện dấu tích. '
                  'Nếu có row_ocr, dùng lần đọc phóng riêng dòng để đối chiếu các ô nhỏ bị sót.'
              )}
    result.update(_pdf_index_page_limits(documents, max_pages))
    marked_files = sum('marked_pages' in entry for entry in summaries)
    if marked_files:
        result['marked_files'] = marked_files
    if visual_check:
        _attach_pdf_index_previews(result, documents, terms)
    return result


def _pdf_index_files(directory, file_pattern):
    if not file_pattern or '/' in file_pattern or '\\' in file_pattern:
        raise ReadError('invalid_arguments', 'file_pattern chỉ nhận mẫu tên tệp trong thư mục đã chọn.')
    files = sorted(path for path in directory.iterdir()
                   if path.is_file() and path.suffix.casefold() == '.pdf' and fnmatchcase(path.name, file_pattern))
    if not 1 <= len(files) <= 32:
        raise ReadError('invalid_arguments', 'Cần từ 1 đến 32 PDF trong thư mục. Chia lô nếu có nhiều hơn.')
    return files


def _read_pdf_text_layers(files, max_pages):
    documents = {}
    duplicates = {}
    owners = {}
    missing_text = []
    for name in files:
        path = safe_path(str(name))
        with path.open('rb') as source:
            fingerprint = hashlib.file_digest(source, 'sha256').hexdigest()
        if fingerprint in owners:
            duplicates.setdefault(owners[fingerprint], []).append(name.name)
            continue
        owners[fingerprint] = name.name
        count = pdf_page_count(path)
        pages = []
        for number in range(1, min(count, max_pages) + 1):
            text = pdf_text(path, number, number).strip()
            page = {'page': number, 'text': text, 'source': 'text' if text else 'unread'}
            pages.append(page)
            if not text:
                missing_text.append((path, page, fingerprint))
        documents[name.name] = {'page_count': count, 'pages': pages, 'sha256': fingerprint}
    return documents, duplicates, missing_text


def _add_visual_marks_to_unread_pages(missing_text):
    def locate_marks(item):
        path, page, _ = item
        try:
            with tempfile.TemporaryDirectory(prefix='vnpt-pdf-marks-', dir='/tmp') as temporary:
                image = render_pdf_page(path, page['page'], Path(temporary) / 'page')
                return pdf_mark_boxes(image)
        except (OSError, ReadError, subprocess.TimeoutExpired):
            return []

    with ThreadPoolExecutor(max_workers=4) as workers:
        for (_, page, _), marks in zip(missing_text, workers.map(locate_marks, missing_text), strict=True):
            if marks:
                page['visual_marks'] = marks


def _pdf_document_with_matches(document, needles):
    pages = document['pages']
    hits = []
    for page in pages:
        lines = [line.strip() for line in page['text'].splitlines() if line.strip()]
        matches = [line for line in lines if any(term in normalized_search_text(line) for term in needles)]
        if matches:
            hits.append({'page': page['page'], 'lines': [line[:140] for line in matches[:2]]})
    first_lines = [line.strip() for line in pages[0]['text'].splitlines() if sum(char.isalpha() for char in line) >= 6]
    indexed = {**document, 'hits': hits, 'sample': ' '.join(first_lines[:2])[:150],
               'unread': [page['page'] for page in pages if page['source'] == 'unread']}
    if marked := [{'page': page['page'], 'rows': page['marked_rows']} for page in pages if page.get('marked_rows')]:
        indexed['marked_pages'] = marked
    return indexed


def _pdf_index_summaries(documents, *, row_layout):
    summary = []
    for name, document in documents.items():
        entry = {'file': name, **{key: document[key] for key in ('page_count', 'hits', 'sample', 'unread', 'marked_pages')
                                  if key in document}}
        if row_layout and len(documents) <= 8 and document['page_count'] == 1 and not entry.get('marked_pages'):
            entry['row_preview'] = document['pages'][0]['text'][:1100]
        summary.append(entry)
    return summary


def _save_pdf_index(directory, documents, duplicates):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                     prefix='pdf-index-', delete=False) as output:
        json.dump({'directory': str(directory), 'documents': documents, 'duplicates': duplicates}, output,
                  ensure_ascii=False)
    return Path(output.name)


def _pdf_index_page_limits(documents, max_pages):
    remaining = [name for name, document in documents.items() if document['page_count'] > max_pages]
    if not remaining:
        return {}
    limits = {'unindexed_files': remaining}
    if max_pages < 6:
        limits['next_max_pages'] = min(max(documents[name]['page_count'] for name in remaining), 6)
    return limits


def _attach_pdf_index_previews(result, documents, terms):
    index_path = Path(result['index_path'])
    if not result['ocr_error']:
        if terms and result.get('marked_files', 0) < len(documents):
            contact_sheets = pdf_index_contact_sheets(index_path, documents, terms)
            if contact_sheets:
                result['matches_term'], result['checkpoints'] = contact_sheets
        return

    candidates = sum(sum(bool(page.get('visual_marks')) for page in document['pages']) == 1
                     for document in documents.values())
    if not candidates:
        return
    result['visual_match_files'] = candidates
    result['index_format'] += (
        ' Nếu OCR lỗi nhưng có visual_match_files, dùng view_pdf_matches với term="*" và đi tiếp bằng next_start. '
        'Các khung có dấu được định vị theo hình và cần đọc trực tiếp từ ảnh.'
    )
    try:
        sheet = view_pdf_matches(index_path, term='*')
    except (OSError, ReadError, subprocess.TimeoutExpired):
        return
    if sheet.get('image_base64'):
        result['checkpoints'] = [sheet]
        result['next_visual_start'] = sheet.get('next_start')


def view_pdf_matches(path, *, term, files=None, start=0):
    if path.parent != Path('/tmp') or not path.name.startswith('pdf-index-'):
        raise ReadError('invalid_path', 'Dùng index_path trả từ index_pdfs.')
    index = json.loads(path.read_text(encoding='utf-8'))
    next_start = None
    if files is None:
        names = list(index['documents'])
        if term == '*':
            names = [name for name in names if sum(bool(page.get('visual_marks'))
                                                  for page in index['documents'][name]['pages']) == 1]
        files = names[start:start + 8]
        if not files:
            raise ReadError('invalid_arguments', 'Không còn PDF tại vị trí start.')
        if start + len(files) < len(names):
            next_start = start + len(files)
    target = normalized_search_text(term)
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter:
        raise ReadError('dependency_unavailable', 'Cần ImageMagick để ghép ảnh.')
    panels = []
    skipped = []
    with tempfile.TemporaryDirectory(prefix='vnpt-pdf-matches-', dir='/tmp') as temporary:
        folder = Path(temporary)
        tiles = []
        for name in dict.fromkeys(files):
            document = index['documents'].get(name, {})
            if term == '*':
                matches = [(page['page'], [{'top': mark['box'][1], 'bottom': mark['box'][1] + mark['box'][3]}
                                          for mark in page.get('visual_marks', ())])
                           for page in document.get('pages', ())]
            else:
                matches = [(page['page'], [line for line in page.get('lines', ())
                                           if target in normalized_search_text(line['text'])])
                           for page in document.get('pages', ())]
            matches = [(number, lines) for number, lines in matches if lines]
            if len(matches) != 1:
                skipped.append({'file': name, 'candidate_pages': [number for number, _ in matches]})
                continue
            number, lines = matches[0]
            source = safe_path(str(Path(index['directory']) / name))
            label = len(tiles) + 1
            image = render_pdf_page(source, number, folder / f'page-{label}')
            width, height = map(int, execute(['identify', '-format', '%w %h', str(image)]).split())
            top = max(0, min(line['top'] for line in lines) - 16)
            bottom = min(height, max(line['bottom'] for line in lines) + 16)
            tile = folder / f'tile-{label}.png'
            execute([converter, str(image), '-crop', f'{width}x{bottom - top}+0+{top}', '+repage',
                     '-resize', '1300x', '-background', 'white', '-alpha', 'remove', '-splice', '0x28',
                     '-font', 'DejaVu-Sans', '-pointsize', '19', '-fill', 'black',
                     '-annotate', '+10+20', str(label), str(tile)], timeout=10)
            tiles.append(str(tile))
            panels.append({'label': label, 'file': name, 'page': number})
        if not tiles:
            return {'panels': panels, 'skipped': skipped, 'next_start': next_start}
        sheet = folder / 'matches.png'
        execute([converter, *tiles, '-append', str(sheet)], timeout=15)
        return {'path': str(path), 'panels': panels, 'skipped': skipped, 'next_start': next_start, **view_image(sheet)}


def pdf_index_contact_sheets(path, documents, terms):
    by_term = {}
    for term in terms:
        needle = normalized_search_text(term)
        by_term[term] = [name for name, document in documents.items() if sum(
            any(needle in normalized_search_text(line['text']) for line in page.get('lines', ()))
            for page in document['pages']
        ) == 1]
    term, files = max(by_term.items(), key=lambda item: len(item[1]))
    if len(files) < 2 or len(files) * 2 < len(documents):
        return None
    sheets = []
    for offset in range(0, len(files), 8):
        try:
            sheet = view_pdf_matches(path, term=term, files=files[offset:offset + 8])
        except (OSError, ReadError, subprocess.TimeoutExpired):
            continue
        if sheet.get('image_base64'):
            sheets.append({'path': str(path), **sheet})
    if sheets:
        return term, sheets
    return None


'''
