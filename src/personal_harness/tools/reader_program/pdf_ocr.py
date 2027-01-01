"""Run and cache OCR for PDF pages that have no text layer."""

SOURCE = r'''PDF_OCR_CACHE = Path('/tmp/vnpt-pdf-ocr-index-v3')


def enrich_pdf_pages_and_cache_ocr(missing_text, *, language, visual_check, row_layout):
    if not missing_text:
        return None
    try:
        ensure_ocr(language)
    except (ReadError, subprocess.TimeoutExpired) as error:
        return str(error)

    def read_or_cache_page_ocr(item):
        path, page, fingerprint = item
        cache = PDF_OCR_CACHE / f'{fingerprint}-{language}-{page["page"]}-{int(visual_check)}-{int(row_layout)}.json'
        if (saved := _read_pdf_ocr_cache(cache)) is not None:
            return saved
        try:
            lines, marked = _recognize_pdf_page(path, page['page'], language=language,
                                                visual_check=visual_check, row_layout=row_layout)
        except (ReadError, subprocess.TimeoutExpired) as error:
            return {'error': str(error)[:250]}
        if lines:
            _publish_pdf_ocr_cache(cache, lines, marked)
        return _pdf_ocr_page_fields(lines, marked)

    with ThreadPoolExecutor(max_workers=4) as workers:
        for (_, page, _), updates in zip(missing_text, workers.map(read_or_cache_page_ocr, missing_text), strict=True):
            page.update(updates)
    return None


def _read_pdf_ocr_cache(cache):
    try:
        saved = json.loads(cache.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    lines = saved.get('lines') if isinstance(saved, dict) else None
    if not isinstance(lines, list) or not all(
        isinstance(line, dict) and isinstance(line.get('text'), str)
        and type(line.get('top')) is int and type(line.get('bottom')) is int
        for line in lines
    ):
        return None
    return _pdf_ocr_page_fields(lines, saved.get('marked_rows'))


def _pdf_ocr_page_fields(lines, marked):
    page = {'text': '\n'.join(line['text'] for line in lines), 'source': 'ocr' if lines else 'unread', 'lines': lines}
    if marked:
        page['marked_rows'] = marked
    return page


def _recognize_pdf_page(path, page_number, *, language, visual_check, row_layout):
    with tempfile.TemporaryDirectory(prefix='vnpt-pdf-', dir='/tmp') as temporary:
        image = render_pdf_page(path, page_number, Path(temporary) / 'page')
        command = ['env', 'OMP_THREAD_LIMIT=1', 'tesseract', str(image), 'stdout', '-l', language, '--psm']
        segmentation = '6' if row_layout and not visual_check else '3'
        lines = ocr_text_lines(execute([*command, segmentation, 'tsv'], timeout=12))
        marked = pdf_marked_rows(image, lines) if visual_check else []
        enrich_selected_rows_with_crop_ocr(image, marked, language)
        if row_layout and visual_check and not marked:
            try:
                table_lines = ocr_text_lines(execute([*command, '6', 'tsv'], timeout=8))
            except (ReadError, subprocess.TimeoutExpired):
                table_lines = []
            lines = table_lines or lines
    return lines, marked


def _publish_pdf_ocr_cache(cache, lines, marked):
    try:
        cache.parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=cache.parent) as output:
            json.dump({'lines': lines, 'marked_rows': marked}, output, ensure_ascii=False)
            output.flush()
            # A hard link publishes the complete result without replacing a competing entry.
            os.link(output.name, cache)
    except OSError:
        pass


'''
