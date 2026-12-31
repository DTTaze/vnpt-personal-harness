"""Recognize browser and document labels."""

SOURCE = r'''def certificate_address_label(text):
    words = screen_tokens(text)[:5]
    expected = ('dia', 'chi', 'tru', 'so', 'chinh')
    return (len(words) == len(expected) and words[1:4] == list(expected[1:4])
            and all(word == label or single_character_error(word, label) for word, label in zip(words, expected)))


def correspondence_certificate_preview(path, frame):
    titles = [item for item in frame.get('labels', ()) if screen_tokens(item['text'])[:8] ==
              ['giay', 'chung', 'nhan', 'dang', 'ky', 'doanh', 'nghiep']]
    if len(titles) != 1:
        return None
    x, y = titles[0]['center']
    width, height = frame['size']
    top = max(87, y - 25)
    target = [0, top, min(width, 2 * x + 55), min(260, height - 30 - top)]
    if target[2] < 240 or target[3] < 115:
        return None
    try:
        preview = {**view_image(path, region=target), 'path': str(path), 'target_label': 'Giấy chứng nhận'}
    except (ReadError, OSError, subprocess.TimeoutExpired):
        return None
    address_rows = [item['center'][1] for item in frame.get('labels', ()) if y + 24 < item['center'][1] < y + 140
                    and certificate_address_label(item['text'])]
    if len(address_rows) == 1:
        address_y, = address_rows
        region = (0, address_y - 10, target[2], 21)
        try:
            label, separator, value = image_text(path, 'vie', 7, region, timeout=5).strip().partition(':')
            if separator and certificate_address_label(label) and value.strip():
                preview['address_excerpt'] = f'Địa chỉ trụ sở chính: {value.strip()[:260]}'
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
    return preview


def browser_location(frame, *, verify=True, deadline=None):
    width, height = frame['size']
    if height < 170 or width < 360 or not shutil.which('tesseract'):
        return None
    address = re.compile(r'(?<![\w.:-])(?:(https?)://)?([a-z0-9.-]+\.local(?::\d{1,5})?'
                         r'(?:/[A-Za-z0-9/?=&_.%+\-]*)?(?:#/[A-Za-z0-9_/\-]+)?)(?![\w.#-])', re.I)
    guesses = []
    reads = ((7, 230), (6, 230), (11, 116))
    for psm, x in reads if verify else (reads[0], reads[2]):
        left = 3 if deadline is None else min(3, deadline - time.monotonic())
        if left < 0.5:
            break
        region = (x, 49, min(width - x - 15, 460), 28)
        try:
            line = image_text(Path(frame['path']), 'eng', psm, region, timeout=left)
        except (ReadError, OSError, subprocess.TimeoutExpired):
            return None
        matches = list(address.finditer(line))
        if len(matches) != 1:
            continue
        match = matches[0]
        scheme = match[1] or 'http'
        location = scheme + '://' + match[2]
        if not verify or location in guesses:
            return location
        guesses.append(location)
    return None


def visible_task_browser(png, deadline):
    if len(png) < 24:
        return False
    with tempfile.TemporaryDirectory(prefix='vnpt-browser-check-', dir='/tmp' if os.path.isdir('/tmp') else None) as directory:
        path = Path(directory) / 'screen.png'
        path.write_bytes(png)
        frame = {'size': unpack('!II', png[16:24]), 'path': path}
        return bool(browser_location(frame, verify=False, deadline=deadline))


def split_pdf_link(text, links):
    """Match a detached extension when neighboring underlined text corroborates the filename."""
    if not text.casefold().endswith('.pdf'):
        return []
    stem = {word for word in screen_tokens(text[:-4]) if len(word) >= 3 and not word.isdigit()}
    if len(stem) < 2:
        return []
    recovered = []
    for suffix in links:
        if screen_tokens(suffix['text']) != ['pdf']:
            continue
        x, y = suffix['center']
        neighbors = [item for item in links if 8 <= x - item['center'][0] <= 175 and abs(y - item['center'][1]) <= 4]
        if not neighbors:
            continue
        closest = max(neighbors, key=lambda item: item['center'][0])
        overlap = set(screen_tokens(closest['text'])) & stem
        if len(overlap) >= 2 and len(overlap) * 2 >= len(stem):
            recovered.append({**suffix, 'pdf_span': [closest['center'][0], x]})
    return recovered


def near_screen_label(match, x, y):
    center_x, center_y = match['center']
    left, right = match.get('pdf_span', (center_x, center_x))
    return left - 45 <= x <= right + 45 and abs(center_y - y) <= 12


def find_screen_labels(png, text, language, search_region, deadline, *, link_only=False):
    left = max(0.5, deadline - time.monotonic())
    command = ['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '11', 'tsv']
    tsv = execute(command, timeout=min(4, left), stdin=png)
    options = {'allow_ocr_typo': not link_only, 'include_bounds': link_only}
    pixels = screen_pixels(png) if link_only else None
    if link_only and not pixels:
        return []

    def visible_matches(labels):
        if not link_only:
            return labels
        return underlined_links(*pixels, (label for label in labels if label['center'][1] >= 85))

    matches = visible_matches(screen_label_positions(tsv, text, search_region=search_region, **options))
    if link_only and not matches and text.casefold().endswith('.pdf'):
        parts = screen_label_positions(tsv, max_labels=None, include_bounds=True, search_region=search_region)
        matches = split_pdf_link(text, visible_matches(parts))
    if link_only and not matches and re.fullmatch(r'[A-Za-z]{1,8}-[0-9]{2,16}', text):
        parts = screen_label_positions(tsv, max_labels=None, include_bounds=True)
        wrapped = wrapped_link_codes(visible_matches(parts))
        matches = [item for item in wrapped if item['text'].casefold() == text.casefold()]
        if search_region:
            x, y, width, height = search_region
            matches = [item for item in matches if x <= item['center'][0] < x + width
                       and y <= item['center'][1] < y + height]
    left = deadline - time.monotonic()
    if matches or left < 3 or len(png) < 24:
        return matches

    width, height = unpack('!II', png[16:24])
    x, y, clip_width, clip_height = search_region or (0, 0, width, height)
    clip_width, clip_height = min(clip_width, width - x), min(clip_height, height - y)
    if min(clip_width, clip_height) <= 0 or max(clip_width, clip_height) > 2048:
        return []
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter:
        return []

    with tempfile.TemporaryDirectory(prefix='vnpt-label-search-', dir='/tmp' if os.path.isdir('/tmp') else None) as directory:
        crop = Path(directory) / 'labels.png'
        execute([converter, 'png:-', '-crop', f'{clip_width}x{clip_height}+{x}+{y}', '+repage',
                 '-resize', '200%', str(crop)], timeout=2, stdin=png)
        command[1] = str(crop)
        left = max(0.5, deadline - time.monotonic())
        tsv = execute(command, timeout=min(4, left))
    matches = screen_label_positions(tsv, text, **options)
    for match in matches:
        cx, cy = match['center']
        match['center'] = [x + cx // 2, y + cy // 2]
        if link_only:
            x0, y0, x1, y1 = match['bounds']
            match['bounds'] = [x + x0 // 2, y + y0 // 2, x + (x1 + 1) // 2, y + (y1 + 1) // 2]
    return visible_matches(matches)


'''
