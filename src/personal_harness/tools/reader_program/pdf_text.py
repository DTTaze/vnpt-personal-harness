"""Read PDF pages and recognize selected rows."""

SOURCE = r'''def pdf_page_count(path):
    info = execute(['pdfinfo', str(path)])
    match = re.search(r'^Pages:\s+(\d+)', info, re.MULTILINE)
    if match is None:
        raise ReadError('read_failed', 'Không xác định được số trang PDF.')
    return int(match.group(1))


def pdf_text(path, first, last):
    return execute(['pdftotext', '-f', str(first), '-l', str(last), '-layout', '-enc', 'UTF-8', str(path), '-'])


def normalized_search_text(text):
    return ''.join(char for char in unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
                   if not unicodedata.combining(char))


def ocr_text_lines(tsv):
    lines = {}
    for word in csv.DictReader(io.StringIO(tsv), delimiter='\t', quoting=csv.QUOTE_NONE):
        if word['level'] != '5' or not (word['text'] or '').strip():
            continue
        block = tuple(word[key] for key in ('block_num', 'par_num', 'line_num'))
        top, height = int(word['top']), int(word['height'])
        line = lines.setdefault(block, {'words': [], 'top': top, 'bottom': top + height})
        line['words'].append(word['text'])
        line['top'] = min(line['top'], top)
        line['bottom'] = max(line['bottom'], top + height)
    return [{'text': ' '.join(line['words']), 'top': line['top'], 'bottom': line['bottom']}
            for line in lines.values()]


def boxed_mark(grayscale, width, height):
    """Classify a mark cropped to its ink bounds by the corners it reaches."""
    edge_x = max(2, round(width * 0.30))
    edge_y = max(2, round(height * 0.30))

    def density(x, y, w, h):
        return sum(grayscale[row * width + col] < 140 for row in range(y, y + h)
                   for col in range(x, x + w)) / (w * h)

    left_top = density(0, 0, edge_x, edge_y)
    right_top = density(width - edge_x, 0, edge_x, edge_y)
    left_bottom = density(0, height - edge_y, edge_x, edge_y)
    right_bottom = density(width - edge_x, height - edge_y, edge_x, edge_y)
    if min(left_top, right_top, left_bottom, right_bottom) >= 0.18:
        return 'crossed'
    center_x = width // 3
    low_center = density(center_x, height - edge_y, max(1, width - 2 * center_x), edge_y)
    if right_top >= 0.25 and max(left_top, right_bottom) <= 0.08 and low_center >= 0.25:
        return 'selected'
    return None


def pdf_mark_boxes(image):
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter:
        return []
    try:
        objects = execute([converter, str(image), '-colorspace', 'Gray', '-threshold', '55%',
                           '-define', 'connected-components:verbose=true', '-connected-components', '8', 'null:'], timeout=6)
    except (ReadError, OSError, subprocess.TimeoutExpired):
        return []
    components = [tuple(map(int, match.groups())) for match in re.finditer(
        r'(\d+)x(\d+)\+(\d+)\+(\d+)\s+[\d.]+,[\d.]+\s+(\d+)\s+gray\(0\)', objects)]
    checkbox_frames = [(left, top, width, height) for width, height, left, top, area in components
                       if 12 <= width <= 80 and 0.8 * width <= height <= 1.2 * width
                       and 0.15 * width * height <= area <= 0.5 * width * height]

    def in_same_mark_column(frame, neighbor):
        left, top, width, height = frame
        neighbor_left, neighbor_top, neighbor_width, _ = neighbor
        return (abs(left - neighbor_left) < width * 0.15 and abs(width - neighbor_width) < width * 0.2
                and height * 0.9 < abs(top - neighbor_top) < height * 8)

    marked = []
    for frame in checkbox_frames:
        if not any(in_same_mark_column(frame, neighbor) for neighbor in checkbox_frames):
            continue
        frame_left, frame_top, frame_width, frame_height = frame
        inner_components = [(width, height, left, top) for width, height, left, top, _ in components
                            if 0.32 * frame_width < width <= 0.81 * frame_width
                            and 0.30 * frame_height < height <= 0.82 * frame_height
                            and frame_left + 0.08 * frame_width <= left
                            and left + width <= frame_left + 0.92 * frame_width
                            and frame_top + 0.08 * frame_height <= top
                            and top + height <= frame_top + 0.92 * frame_height]
        if len(inner_components) != 1:
            continue
        ink_width, ink_height, ink_left, ink_top = inner_components[0]
        crop_geometry = f'{ink_width}x{ink_height}+{ink_left}+{ink_top}'
        try:
            crop = subprocess.run([converter, str(image), '-crop', crop_geometry, '+repage',
                                   '-colorspace', 'Gray', '-depth', '8', 'gray:-'], capture_output=True, timeout=4, check=True)
        except (OSError, subprocess.SubprocessError):
            continue
        if len(crop.stdout) != ink_width * ink_height or not (status := boxed_mark(crop.stdout, ink_width, ink_height)):
            continue
        marked.append({'mark': status, 'box': list(frame)})
    paired = [item for item in marked if any(in_same_mark_column(item['box'], other['box']) for other in marked)]
    return sorted(paired, key=lambda item: (item['box'][1], item['box'][0]))


def pdf_marked_rows(image, lines):
    marked = []
    if lines:
        for item in pdf_mark_boxes(image):
            _, top, _, height = item['box']
            text = ' '.join(dict.fromkeys(line['text'] for line in lines
                                         if abs((line['top'] + line['bottom']) / 2 - top - height / 2) < height * 0.47))
            if text:
                marked.append({**item, 'text': text})
    return marked


def enrich_selected_rows_with_crop_ocr(image, marked, language):
    if not marked:
        return
    first_x, _, first_width, _ = marked[0]['box']
    if all(abs(row['box'][0] - first_x) < first_width * 0.2 for row in marked):
        return
    # Whole-page OCR can omit short cells in a ruled table. Read the selected row as one line.
    selected = [row for row in marked if row['mark'] == 'selected'][:8]
    for row in selected:
        x, y, _, height = row['box']
        top = max(0, y - height // 4)
        if x < height or any(other is not row and abs(other['box'][1] - y) < height for other in marked):
            continue
        try:
            text = image_text(image, language, 7, [0, top, x, height + height // 2], timeout=5)
        except (OSError, ReadError, subprocess.TimeoutExpired):
            continue
        if text.strip():
            row['row_ocr'] = text.strip()


def read_document(path, *, page=1, max_pages=1, start_line=1, max_lines=100, ocr=False, language='vie+eng'):
    if path.suffix.lower() == '.docx':
        return {'format': 'docx', **text_result(read_docx(path), start_line, max_lines)}
    if path.suffix.lower() != '.pdf':
        raise ReadError('unsupported_format', 'read_document hỗ trợ PDF và DOCX.')
    pages = pdf_page_count(path)
    if page > pages:
        raise ReadError('page_out_of_range', f'PDF có {pages} trang.')
    end_page = page if ocr else min(pages, page + max_pages - 1)
    if ocr:
        with tempfile.TemporaryDirectory(prefix='vnpt-pdf-', dir=TEMP_DIR) as temporary:
            image = render_pdf_page(path, page, Path(temporary) / 'page')
            text = image_text(image, language, 3)
    else:
        text = pdf_text(path, page, end_page)
    result = {'format': 'pdf', 'page': page, 'end_page': end_page, 'page_count': pages, 'ocr': ocr,
              'next_page': end_page + 1 if end_page < pages else None,
              **text_result(text.splitlines(), start_line, max_lines)}
    if result['next_line'] is not None:
        result['next_args'] = {'page': page, 'max_pages': max_pages, 'start_line': result['next_line'],
                               'max_lines': max_lines, 'ocr': ocr, 'language': language}
    elif result['next_page'] is not None:
        result['next_args'] = {'page': result['next_page'], 'max_pages': max_pages,
                               'max_lines': max_lines, 'ocr': ocr, 'language': language}
    if not ocr and not text.strip():
        result['hint'] = 'Trang không có lớp chữ đọc được. Dùng OCR để lấy văn bản hoặc view_image để xem trang.'
    return result


'''
