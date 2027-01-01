"""Index PDF evidence for later document review."""

SOURCE = r'''def index_pdfs(directory, *, max_pages=4, terms=(), ocr=True, language='vie+eng', visual_check=False,
               file_pattern='*', row_layout=False):
    """Index original page text and OCR only pages that need it."""
    if not file_pattern or '/' in file_pattern or '\\' in file_pattern:
        raise ReadError('invalid_arguments', 'file_pattern chỉ nhận mẫu tên tệp trong thư mục đã chọn.')
    files = sorted(path for path in directory.iterdir()
                   if path.is_file() and path.suffix.casefold() == '.pdf' and fnmatchcase(path.name, file_pattern))
    if not 1 <= len(files) <= 32:
        raise ReadError('invalid_arguments', 'Cần từ 1 đến 32 PDF trong thư mục. Chia lô nếu có nhiều hơn.')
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

    ocr_error = None
    if ocr and missing_text:
        try:
            ensure_ocr(language)
        except (ReadError, subprocess.TimeoutExpired) as error:
            ocr_error = str(error)
        else:
            def ocr_page(item):
                path, page, fingerprint = item
                cache = PDF_OCR_CACHE / f'{fingerprint}-{language}-{page["page"]}-{int(visual_check)}-{int(row_layout)}.json'
                try:
                    saved = json.loads(cache.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    saved = {}
                lines = saved.get('lines') if isinstance(saved, dict) else None
                if isinstance(lines, list) and all(isinstance(line, dict) and isinstance(line.get('text'), str)
                                                   and type(line.get('top')) is int and type(line.get('bottom')) is int
                                                   for line in lines):
                    page.update(text='\n'.join(line['text'] for line in lines),
                                source='ocr' if lines else 'unread', lines=lines)
                    if marked := saved.get('marked_rows'):
                        page['marked_rows'] = marked
                    return
                try:
                    with tempfile.TemporaryDirectory(prefix='vnpt-pdf-', dir='/tmp') as temporary:
                        image = render_pdf_page(path, page['page'], Path(temporary) / 'page')
                        command = ['env', 'OMP_THREAD_LIMIT=1', 'tesseract', str(image), 'stdout', '-l', language, '--psm']
                        segmentation = '6' if row_layout and not visual_check else '3'
                        tsv = execute([*command, segmentation, 'tsv'], timeout=12)
                        lines = ocr_text_lines(tsv)
                        marked = pdf_marked_rows(image, lines) if visual_check else []
                        read_selected_row_crops(image, marked, language)
                        if row_layout and visual_check and not marked:
                            try:
                                table_lines = ocr_text_lines(execute([*command, '6', 'tsv'], timeout=8))
                            except (ReadError, subprocess.TimeoutExpired):
                                table_lines = []
                            lines = table_lines or lines
                except (ReadError, subprocess.TimeoutExpired) as error:
                    page['error'] = str(error)[:250]
                else:
                    page.update(text='\n'.join(line['text'] for line in lines),
                                source='ocr' if lines else 'unread', lines=lines)
                    if marked:
                        page['marked_rows'] = marked
                    if lines:
                        try:
                            cache.parent.mkdir(mode=0o700, exist_ok=True)
                            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=cache.parent) as output:
                                json.dump({'lines': lines, 'marked_rows': marked}, output, ensure_ascii=False)
                                output.flush()
                                # Publish the complete OCR entry atomically and preserve any competing entry.
                                os.link(output.name, cache)
                        except OSError:
                            pass

            with ThreadPoolExecutor(max_workers=4) as workers:
                list(workers.map(ocr_page, missing_text))

    if visual_check and ocr_error and missing_text:
        def locate_marks(item):
            path, page, _ = item
            try:
                with tempfile.TemporaryDirectory(prefix='vnpt-pdf-marks-', dir='/tmp') as temporary:
                    image = render_pdf_page(path, page['page'], Path(temporary) / 'page')
                    marks = pdf_mark_boxes(image)
            except (OSError, ReadError, subprocess.TimeoutExpired):
                return
            if marks:
                page['visual_marks'] = marks

        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(locate_marks, missing_text))

    summary = []
    needles = tuple(normalized_search_text(term) for term in terms)
    for name, document in documents.items():
        hits = []
        for page in document['pages']:
            lines = [line.strip() for line in page['text'].splitlines() if line.strip()]
            matches = [line for line in lines if any(term in normalized_search_text(line) for term in needles)]
            if matches:
                hits.append({'page': page['page'], 'lines': [line[:140] for line in matches[:2]]})
        first = document['pages'][0]['text'].splitlines()
        first = [line.strip() for line in first if sum(char.isalpha() for char in line) >= 6]
        document.update(hits=hits, sample=' '.join(first[:2])[:150],
                        unread=[page['page'] for page in document['pages'] if page['source'] == 'unread'])
        if marked := [{'page': page['page'], 'rows': page['marked_rows']} for page in document['pages']
                      if page.get('marked_rows')]:
            document['marked_pages'] = marked
        entry = {'file': name, **{key: document[key] for key in ('page_count', 'hits', 'sample', 'unread', 'marked_pages')
                                  if key in document}}
        if row_layout and len(documents) <= 8 and document['page_count'] == 1 and not entry.get('marked_pages'):
            entry['row_preview'] = document['pages'][0]['text'][:1100]
        summary.append(entry)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                     prefix='pdf-index-', delete=False) as output:
        json.dump({'directory': str(directory), 'documents': documents, 'duplicates': duplicates}, output,
                  ensure_ascii=False)
    result = {'index_path': output.name, 'total_files': len(files), 'max_pages': max_pages,
              'documents': summary, 'duplicates': duplicates, 'ocr_error': ocr_error,
              'source_hashes_recorded': True,
              'index_format': (
                  'Trong tệp index_path, dùng index["documents"].items() để lấy tên và dữ liệu PDF. '
                  'Trong cả phản hồi và tệp, marked_pages lưu số trang và các dòng đã ghép dấu. '
                  'Trong tệp, pages lưu toàn văn, mỗi trang có page, text và có thể có marked_rows. '
                  'Chọn các dòng có mark=selected cho điều kiện dấu tích. '
                  'Nếu có row_ocr, dùng lần đọc phóng riêng dòng để đối chiếu các ô nhỏ bị sót.'
              )}
    if any(document['page_count'] > max_pages for document in documents.values()):
        total_pages = max(document['page_count'] for document in documents.values())
        result['unindexed_files'] = [name for name, document in documents.items() if document['page_count'] > max_pages]
        if max_pages < 6:
            result['next_max_pages'] = min(total_pages, 6)
    marked_files = sum('marked_pages' in entry for entry in summary)
    if marked_files:
        result['marked_files'] = marked_files
    if visual_check and terms and not ocr_error and marked_files < len(documents):
        contact_sheets = pdf_index_contact_sheets(Path(output.name), documents, terms)
        if contact_sheets:
            result['matches_term'], result['checkpoints'] = contact_sheets
    if visual_check and ocr_error:
        candidates = [name for name, document in documents.items()
                      if sum(bool(page.get('visual_marks')) for page in document['pages']) == 1]
        if candidates:
            result['visual_match_files'] = len(candidates)
            result['index_format'] += (
                ' Nếu OCR lỗi nhưng có visual_match_files, dùng view_pdf_matches với term="*" và đi tiếp bằng next_start. '
                'Các khung có dấu được định vị theo hình và cần đọc trực tiếp từ ảnh.'
            )
            try:
                sheet = view_pdf_matches(Path(output.name), term='*')
            except (OSError, ReadError, subprocess.TimeoutExpired):
                pass
            else:
                if sheet.get('image_base64'):
                    result['checkpoints'] = [sheet]
                    result['next_visual_start'] = sheet.get('next_start')
    return result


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
