"""Read DOCX text and render or transcribe images."""

SOURCE = r'''def read_docx(path):
    with ZipFile(path) as document:
        member = document.getinfo('word/document.xml')
        if member.file_size > MAX_FILE_BYTES:
            raise ReadError('file_too_large', 'Nội dung XML của DOCX vượt 32 MiB.')
        root = ElementTree.fromstring(document.read(member))
    lines = []
    for paragraph in root.iter(WORD_NAMESPACE + 'p'):
        parts = []
        for node in paragraph.iter():
            if node.tag == WORD_NAMESPACE + 't':
                parts.append(node.text or '')
            elif node.tag == WORD_NAMESPACE + 'tab':
                parts.append('\t')
            elif node.tag in {WORD_NAMESPACE + 'br', WORD_NAMESPACE + 'cr'}:
                parts.append('\n')
        lines.extend(''.join(parts).split('\n'))
    return lines


def ensure_ocr(language, *, update_timeout=28, install_timeout=34, skip_metadata=False):
    if shutil.which('tesseract'):
        installed = set(execute(['tesseract', '--list-langs']).splitlines())
        if set(language.split('+')) <= installed:
            return
    if not hasattr(os, 'geteuid') or os.geteuid() != 0:
        raise ReadError('dependency_unavailable', f'Cần Tesseract và dữ liệu ngôn ngữ {language} trong container.')
    apt = ['apt-get', '-o', 'Acquire::Retries=0', '-o', 'Acquire::http::Timeout=8',
           '-o', 'Acquire::https::Timeout=8', '-o', 'DPkg::Lock::Timeout=5']
    metadata = (['-o', 'Acquire::Languages=none', '-o', 'Acquire::IndexTargets::deb::DEP-11::DefaultEnabled=false']
                if skip_metadata else [])
    refresh = [*apt, *metadata, 'update', '-qq']
    has_package_lists = any(Path('/var/lib/apt/lists').glob('*Packages*'))
    if not has_package_lists:
        execute(refresh, timeout=update_timeout, purpose='dependency_unavailable')
    packages = ['tesseract-ocr', *(f'tesseract-ocr-{lang}' for lang in language.split('+'))]
    install = [*apt, 'install', '-y', '--no-install-recommends', *packages]
    try:
        execute(install, timeout=install_timeout, purpose='dependency_unavailable')
    except ReadError as error:
        if not has_package_lists or not re.search(
            r'unable to locate package|has no installation candidate', str(error), re.I,
        ):
            raise
        execute(refresh, timeout=update_timeout, purpose='dependency_unavailable')
        execute(install, timeout=install_timeout, purpose='dependency_unavailable')


def image_text(path, language, psm, region=None, *, adaptive=False, characters=None, timeout=25):
    image_format = IMAGE_FORMATS.get(path.suffix.lower())
    if image_format is None:
        raise ReadError('unsupported_format', 'ocr_image hỗ trợ PNG, JPEG, TIFF, BMP và WebP.')
    ensure_ocr(language)
    command = ['tesseract', str(path), 'stdout', '-l', language, '--psm', str(psm)]
    if characters:
        command.extend(['-c', f'tessedit_char_whitelist={characters}'])
    if region is None and not adaptive:
        return execute(command, timeout=timeout)
    with tempfile.TemporaryDirectory(prefix='vnpt-ocr-', dir=TEMP_DIR) as temporary:
        crop = Path(temporary) / 'crop.png'
        render = ['convert', f'{image_format}:-[0]']
        if region:
            x, y, width, height = region
            render.extend(['-crop', f'{width}x{height}+{x}+{y}', '+repage',
                           '-resize', display_geometry(width, height, zoom=3)])
        if adaptive:
            render.extend(['-colorspace', 'Gray', '-lat', '31x31+3%'])
        execute([*render, str(crop)], timeout=10, stdin=path.read_bytes())
        command[1] = str(crop)
        return execute(command, timeout=timeout)


def ocr_image(path, *, page=1, language='vie+eng', psm=3, region=None, adaptive=False, characters=None,
              start_line=1, max_lines=50, visual_check=False):
    if visual_check and (region is not None or adaptive or characters):
        raise ReadError('invalid_arguments', 'Đọc toàn ảnh khi cần ghép chữ với dấu chọn.')
    if path.suffix.lower() == '.pdf':
        with tempfile.TemporaryDirectory(prefix='vnpt-pdf-ocr-', dir='/tmp') as temporary:
            image = render_pdf_page(path, page, Path(temporary) / 'page')
            result = ocr_image(image, language=language, psm=psm, region=region, adaptive=adaptive,
                               characters=characters, start_line=start_line, max_lines=max_lines, visual_check=visual_check)
        return {'page': page, **result}
    if page != 1:
        raise ReadError('invalid_arguments', 'Chỉ định số trang khi đọc PDF.')
    if visual_check:
        if path.suffix.lower() not in IMAGE_FORMATS:
            raise ReadError('unsupported_format', 'Cần tệp ảnh để đọc các dòng có dấu chọn.')
        ensure_ocr(language)
        with tempfile.TemporaryDirectory(prefix='vnpt-ocr-marks-', dir='/tmp') as temporary:
            image = Path(temporary) / 'page.png'
            execute(['convert', str(path), '-resize', '2000x2000', str(image)], timeout=7)
            tsv = execute(['env', 'OMP_THREAD_LIMIT=1', 'tesseract', str(image), 'stdout',
                           '-l', language, '--psm', str(psm), 'tsv'], timeout=10)
            lines = ocr_text_lines(tsv)
            result = {'language': language, **text_result([line['text'] for line in lines], start_line, max_lines)}
            if marked := pdf_marked_rows(image, lines):
                result['marked_rows'] = marked[:24]
            return result
    text = image_text(path, language, psm, region, adaptive=adaptive, characters=characters)
    return {'language': language, **text_result(text.splitlines(), start_line, max_lines)}


RULER_PADDING = 36


def display_geometry(width, height, *, zoom):
    scale = min(zoom, 2000 / max(width, height))
    return f'{max(1, round(width * scale))}x{max(1, round(height * scale))}'


def render_pdf_page(path, page, prefix):
    execute(['pdftoppm', '-f', str(page), '-l', str(page), '-singlefile', '-r', '180', '-png',
             str(path), str(prefix)])
    result = prefix.with_suffix('.png')
    if not result.is_file():
        raise ReadError('page_out_of_range', 'Không có ảnh cho trang PDF được yêu cầu.')
    return result


def document_end_region(command, source, width, height):
    """Find a review window around the end of the printed content on the page."""
    margin_x, margin_y = width // 20, height // 30
    sketch_width, sketch_height = 180, 240
    preview = subprocess.run(
        [*command, '-background', 'white', '-alpha', 'remove',
         '-crop', f'{width - 2 * margin_x}x{height - 2 * margin_y}+{margin_x}+{margin_y}', '+repage',
         '-resize', f'{sketch_width}x{sketch_height}!', '-colorspace', 'Gray', '-depth', '8', 'gray:-'],
        input=source, capture_output=True, timeout=6, check=False,
    )
    if preview.returncode or len(preview.stdout) != sketch_width * sketch_height:
        return None
    ink = []
    for start in range(0, len(preview.stdout), sketch_width):
        row = preview.stdout[start:start + sketch_width]
        ink.append(3 <= sum(pixel < 185 for pixel in row) <= sketch_width * 3 // 5)
    occupied = [row for row, present in enumerate(ink)
                if present and sum(ink[max(0, row - 3):row + 4]) >= 3]
    if not occupied:
        return None
    scale = (height - 2 * margin_y) / sketch_height
    first = margin_y + int(occupied[0] * scale)
    last = margin_y + int((occupied[-1] + 1) * scale)
    bottom = min(height, last + height // 32)
    top = max(0, last - max((last - first) * 2 // 3, height // 4))
    return [0, top, width, bottom - top]


def view_image(path, *, region=None, enhance=False, adaptive=False, page=1, coordinates=False, section=None):
    if path.suffix.lower() == '.pdf':
        with tempfile.TemporaryDirectory(prefix='vnpt-render-', dir=TEMP_DIR) as temporary:
            image = render_pdf_page(path, page, Path(temporary) / 'page')
            return {'page': page, **view_image(image, region=region, enhance=enhance, adaptive=adaptive,
                                               coordinates=coordinates, **({'section': section} if section else {}))}
    if page != 1:
        raise ReadError('invalid_arguments', 'Chỉ định số trang khi xem PDF.')
    image_format = IMAGE_FORMATS.get(path.suffix.lower())
    if image_format is None:
        raise ReadError('unsupported_format', 'view_image hỗ trợ PDF, PNG, JPEG, TIFF, BMP và WebP.')
    converter = shutil.which('magick') or shutil.which('convert')
    if converter is None:
        raise ReadError('dependency_unavailable', 'Cần ImageMagick để chuẩn bị ảnh.')
    source = path.read_bytes()
    command = [converter, '-limit', 'memory', '128MiB', '-limit', 'disk', '256MiB',
               f'{image_format}:-[0]', '-auto-orient']
    dimensions = execute([*command, '-format', '%w %h', 'info:'], stdin=source)
    width, height = map(int, dimensions.split())
    if section == 'content_end':
        try:
            region = document_end_region(command, source, width, height)
        except subprocess.TimeoutExpired:
            region = None
        if region is None:
            section = 'lower'
    if section in ('upper', 'lower'):
        section_height = (2 * height + 2) // 3
        region = [0, 0 if section == 'upper' else height - section_height, width, section_height]
    if region:
        x, y, crop_width, crop_height = region
        if x + crop_width > width or y + crop_height > height:
            raise ReadError('region_out_of_range', f'Vùng phải nằm trong ảnh {width} x {height}.')
        command.extend(['-crop', f'{crop_width}x{crop_height}+{x}+{y}', '+repage'])
    else:
        crop_width, crop_height = width, height
    coordinates = coordinates and region is None
    if coordinates:
        command.extend(ruler_options(width, height))
        crop_width += 2 * RULER_PADDING
        crop_height += 2 * RULER_PADDING
    command.extend(['-resize', display_geometry(crop_width, crop_height, zoom=3 if region else 1),
                    '-background', 'white', '-alpha', 'remove'])
    if enhance:
        command.extend(['-colorspace', 'Gray', '-contrast-stretch', '0.5%x0.5%'])
    if adaptive:
        command.extend(['-colorspace', 'Gray', '-lat', '31x31+3%'])

    result = subprocess.run(
        [*command, 'png:-'],
        input=source, capture_output=True, timeout=20, check=False,
    )
    media_type = 'image/png'
    if not result.returncode and len(result.stdout) > 2_000_000:
        result = subprocess.run(
            [*command, '-sampling-factor', '4:4:4', '-quality', '95', 'jpeg:-'],
            input=source, capture_output=True, timeout=20, check=False,
        )
        media_type = 'image/jpeg'
    if result.returncode or not result.stdout:
        raise ReadError('read_failed', result.stderr.decode('utf-8', 'replace')[-400:] or 'Không chuyển được ảnh.')
    if len(result.stdout) > 2_000_000:
        raise ReadError('image_too_large', 'Ảnh vượt 2 MB. Chọn một vùng nhỏ hơn.')
    return {'size': [width, height], 'region': region, 'enhanced': enhance, 'adaptive': adaptive, 'media_type': media_type,
            'image_base64': base64.b64encode(result.stdout).decode('ascii'),
            **({'coordinates': True} if coordinates else {})}


'''
