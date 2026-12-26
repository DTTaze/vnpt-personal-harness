"""Self-contained reader sent to Harbor's Linux container through environment.exec."""

EXCEL_DEPENDENCIES = "/tmp/vnpt-file-tools"


async def exec_in_container(environment, command, timeout_sec):
    try:
        return await environment.exec(command, timeout_sec=timeout_sec)
    except RuntimeError as error:
        message = str(error)
        if message.startswith("Command timed out after ") and message.endswith(" seconds"):
            raise TimeoutError(message) from error
        raise


READER_PROGRAM = r'''
import base64
import codecs
import csv
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


ROOTS = (Path('/app'), Path('/tmp'))
PRIVATE_PARTS = {'tests', 'test', 'solution', 'solutions', 'verifier', 'grader', 'oracle', '.git'}
MAX_FILE_BYTES = 32 * 1024 * 1024
RESPONSE_CHARS = 6000
LEGACY_ENCODINGS = {'tcvn3': 'TCVN', 'viscii': 'VISCII'}
IMAGE_FORMATS = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.tif': 'tiff',
                 '.tiff': 'tiff', '.bmp': 'bmp', '.webp': 'webp'}
WORD_NAMESPACE = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
DEPENDENCIES = Path('__EXCEL_DEPENDENCIES__')


class ReadError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def safe_path(value):
    requested = Path(value)
    if not requested.is_absolute():
        raise ReadError('invalid_path', 'Hãy truyền đường dẫn tuyệt đối trong container.')
    if not any(requested.is_relative_to(root) for root in ROOTS):
        raise ReadError('invalid_path', 'Tệp phải nằm trong /app hoặc /tmp.')
    resolved = requested.resolve(strict=True)
    if not any(resolved.is_relative_to(root) for root in ROOTS):
        raise ReadError('invalid_path', 'Đường dẫn thực của tệp phải nằm trong /app hoặc /tmp.')
    if any(part.casefold() in PRIVATE_PARTS for part in (*requested.parts, *resolved.parts)):
        raise ReadError('invalid_path', 'Không đọc tệp trong thư mục bộ chấm hoặc lời giải.')
    if not resolved.is_file():
        raise ReadError('invalid_path', 'Đường dẫn không trỏ đến một tệp thường.')
    if resolved.stat().st_size > MAX_FILE_BYTES:
        raise ReadError('file_too_large', 'Tệp vượt giới hạn 32 MiB của công cụ đọc.')
    return resolved


def execute(command, *, timeout=15, stdin=None, purpose='read_failed'):
    if shutil.which(command[0]) is None:
        raise ReadError('dependency_unavailable', f'Thiếu {command[0]} trong container.')
    result = subprocess.run(command, input=stdin, capture_output=True, timeout=timeout,
                            env={**os.environ, 'LC_ALL': 'C.UTF-8'}, check=False)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode('utf-8', 'replace').strip()
        raise ReadError(purpose, f'{command[0]} trả mã {result.returncode}. {detail[-400:]}')
    return result.stdout.decode('utf-8', 'replace')


def read_string(path, encoding):
    raw = path.read_bytes()
    iconv_encoding = LEGACY_ENCODINGS.get(encoding.casefold())
    if iconv_encoding:
        return unicodedata.normalize('NFC', execute(['iconv', '-f', iconv_encoding, '-t', 'UTF-8'], stdin=raw))
    try:
        codec = codecs.lookup(encoding)
        text = raw.decode(codec.name)
    except (LookupError, UnicodeError) as error:
        raise ReadError('decode_failed', f'Không đọc được theo {encoding}. Chọn đúng encoding hoặc dùng hex trong read_text.') from error
    if '\x00' in text:
        raise ReadError('decode_failed', 'Văn bản có byte NUL. Kiểm tra định dạng hoặc encoding, hoặc dùng hex trong read_text.')
    return unicodedata.normalize('NFC', text) if codec.name == 'cp1258' else text


def bounded_slice(items, start, limit):
    # Keep a lookahead item so next_line/next_row is only set when there is more data.
    selected = []
    used = 0
    for item in items:
        cost = len(json.dumps(item, ensure_ascii=False, default=str)) + 2
        if not selected and cost > RESPONSE_CHARS:
            raise ReadError('response_too_large', 'Một dòng hoặc hàng vượt giới hạn phản hồi. Hãy đọc ít cột hơn.')
        if len(selected) == limit or (selected and used + cost > RESPONSE_CHARS):
            return selected, start + len(selected)
        selected.append(item)
        used += cost
    return selected, None


def text_result(lines, start_line, max_lines, start_column=1):
    first = start_column - 1
    end = first + 1000
    window = lines[start_line - 1:start_line - 1 + max_lines + 1]
    selected, following = bounded_slice((line[first:end] for line in window), start_line, max_lines)
    truncated = [start_line + index for index, line in enumerate(window[:len(selected)]) if len(line) > end]
    return {'start_line': start_line, 'start_column': start_column, 'lines': selected,
            'next_line': following, 'truncated_lines': truncated,
            'next_column': end + 1 if truncated else None}


def read_text(path, *, start_line=1, start_column=1, max_lines=50, encoding='utf-8-sig', encodings=None):
    if encodings:
        candidates = []
        for candidate in dict.fromkeys(encodings):
            try:
                sample = read_text(path, start_line=start_line, start_column=start_column,
                                   max_lines=min(max_lines, 4), encoding=candidate)
                candidates.append({'encoding': candidate, 'lines': [line[:250] for line in sample['lines']]})
            except ReadError as error:
                candidates.append({'encoding': candidate, 'error': error.code, 'message': str(error)})
        return {'start_line': start_line, 'start_column': start_column, 'candidates': candidates}
    if encoding.casefold() == 'hex':
        lines = [line.hex(' ') for line in path.read_bytes().split(b'\n')]
    else:
        lines = read_string(path, encoding).splitlines()
    return text_result(lines, start_line, max_lines, start_column)


def open_excel(path, formulas):
    if DEPENDENCIES.is_dir():
        sys.path.insert(0, str(DEPENDENCIES))
    if importlib.util.find_spec('openpyxl') is None:
        with tempfile.TemporaryDirectory(prefix='vnpt-excel-', dir='/tmp') as temporary:
            package_dir = Path(temporary) / 'packages'
            execute([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                     '--no-input', '--retries', '0', '--timeout', '8', '--target', str(package_dir),
                     'openpyxl==3.1.5'], timeout=30, purpose='dependency_unavailable')
            if not DEPENDENCIES.exists():
                package_dir.rename(DEPENDENCIES)
        sys.path.insert(0, str(DEPENDENCIES))
        importlib.invalidate_caches()
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise ReadError('dependency_unavailable', f'Không nạp được openpyxl: {error}') from error
    return load_workbook(path, read_only=True, data_only=not formulas, keep_links=False)


def row_value(number, values, cell_chars):
    def cell_value(value):
        if value is None or isinstance(value, (bool, int, float)):
            return value
        text = str(value)
        return text if len(text) <= cell_chars else text[:cell_chars] + ' [ô bị cắt]'

    return {'row': number, 'values': [cell_value(value) for value in values]}


def delimited_rows(text, delimiter, start_row, first_col, last_col, cell_chars):
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter)
    for _ in range(start_row - 1):
        if next(reader, None) is None:
            return
    source_line = reader.line_num + 1
    for number, row in enumerate(reader, start_row):
        yield {**row_value(number, row[first_col - 1:last_col], cell_chars), 'source_line': source_line}
        source_line = reader.line_num + 1


def read_table(path, *, sheet=None, start_row=1, max_rows=25, start_column=1, max_columns=12,
               encoding='utf-8-sig', delimiter=None, formulas=False):
    last_col = start_column + max_columns - 1
    cell_chars = min(1500, 3600 // max_columns)
    workbook_extensions = {'.xlsx', '.xlsm'}
    if path.suffix.lower() in workbook_extensions:
        workbook = open_excel(path, formulas)
        try:
            sheets = workbook.sheetnames
            selected_sheet = sheet or sheets[0]
            if selected_sheet not in sheets:
                raise ReadError('sheet_not_found', 'Sheet không tồn tại. Các sheet: ' + ', '.join(sheets[:40]))
            worksheet = workbook[selected_sheet]
            columns = min(last_col, worksheet.max_column or last_col)
            if start_column > columns:
                rows, following = [], None
            else:
                items = worksheet.iter_rows(min_row=start_row, min_col=start_column, max_col=columns, values_only=True)
                records = (row_value(number, values, cell_chars) for number, values in enumerate(items, start_row))
                rows, following = bounded_slice(records, start_row, max_rows)
            return {'sheets': sheets[:40], 'sheet': selected_sheet, 'start_column': start_column,
                    'columns_total': worksheet.max_column, 'rows': rows, 'next_row': following}
        finally:
            workbook.close()
    if path.suffix.lower() not in {'.csv', '.tsv'}:
        raise ReadError('unsupported_format', 'read_table hỗ trợ .csv, .tsv, .xlsx và .xlsm.')
    separator = delimiter or ('\t' if path.suffix.lower() == '.tsv' else ',')
    records = delimited_rows(read_string(path, encoding), separator, start_row, start_column, last_col, cell_chars)
    rows, following = bounded_slice(records, start_row, max_rows)
    return {'start_column': start_column, 'rows': rows, 'next_row': following}


def read_docx(path):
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


def ensure_ocr(language):
    if shutil.which('tesseract'):
        installed = set(execute(['tesseract', '--list-langs']).splitlines())
        if set(language.split('+')) <= installed:
            return
    if not hasattr(os, 'geteuid') or os.geteuid() != 0:
        raise ReadError('dependency_unavailable', f'Cần Tesseract và dữ liệu ngôn ngữ {language} trong container.')
    apt = ['apt-get', '-o', 'Acquire::Retries=0', '-o', 'Acquire::http::Timeout=8',
           '-o', 'Acquire::https::Timeout=8', '-o', 'DPkg::Lock::Timeout=5']
    if not any(Path('/var/lib/apt/lists').glob('*Packages*')):
        execute([*apt, 'update', '-qq'], timeout=28, purpose='dependency_unavailable')
    packages = ['tesseract-ocr', *(f'tesseract-ocr-{lang}' for lang in language.split('+'))]
    execute([*apt, 'install', '-y', '--no-install-recommends', *packages], timeout=34, purpose='dependency_unavailable')


def image_text(path, language, psm, region=None, *, adaptive=False, characters=None):
    image_format = IMAGE_FORMATS.get(path.suffix.lower())
    if image_format is None:
        raise ReadError('unsupported_format', 'ocr_image hỗ trợ PNG, JPEG, TIFF, BMP và WebP.')
    ensure_ocr(language)
    command = ['tesseract', str(path), 'stdout', '-l', language, '--psm', str(psm)]
    if characters:
        command.extend(['-c', f'tessedit_char_whitelist={characters}'])
    if region is None and not adaptive:
        return execute(command, timeout=25)
    with tempfile.TemporaryDirectory(prefix='vnpt-ocr-', dir='/tmp') as temporary:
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
        return execute(command, timeout=25)


def ocr_image(path, *, language='vie+eng', psm=3, region=None, adaptive=False, characters=None,
              start_line=1, max_lines=50):
    text = image_text(path, language, psm, region, adaptive=adaptive, characters=characters)
    return {'language': language, **text_result(text.splitlines(), start_line, max_lines)}


def display_geometry(width, height, *, zoom):
    scale = min(zoom, 2000 / max(width, height))
    return f'{max(1, round(width * scale))}x{max(1, round(height * scale))}'


def view_image(path, *, region=None, enhance=False, adaptive=False):
    image_format = IMAGE_FORMATS.get(path.suffix.lower())
    if image_format is None:
        raise ReadError('unsupported_format', 'view_image hỗ trợ PNG, JPEG, TIFF, BMP và WebP.')
    converter = shutil.which('magick') or shutil.which('convert')
    if converter is None:
        raise ReadError('dependency_unavailable', 'Cần ImageMagick để chuẩn bị ảnh.')
    source = path.read_bytes()
    command = [converter, '-limit', 'memory', '128MiB', '-limit', 'disk', '256MiB',
               f'{image_format}:-[0]', '-auto-orient']
    dimensions = execute([*command, '-format', '%w %h', 'info:'], stdin=source)
    width, height = map(int, dimensions.split())
    if region:
        x, y, crop_width, crop_height = region
        if x + crop_width > width or y + crop_height > height:
            raise ReadError('region_out_of_range', f'Vùng phải nằm trong ảnh {width} x {height}.')
        command.extend(['-crop', f'{crop_width}x{crop_height}+{x}+{y}', '+repage'])
    else:
        crop_width, crop_height = width, height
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
            'image_base64': base64.b64encode(result.stdout).decode('ascii')}


def add_screen_rulers(path, destination, width, height):
    padding = 36
    ticks = []
    for x in range(0, width, 100):
        label_x = x + padding
        for y in (16, height + padding + 18):
            ticks.append(f'text {label_x - 5},{y} "{x}"')
        ticks.extend((f'line {label_x},27 {label_x},{padding - 1}',
                      f'line {label_x},{height + padding} {label_x},{height + padding + 8}'))
    for y in range(0, height, 50):
        label_y = y + padding
        ticks.extend((f'text 2,{label_y + 5} "{y}"',
                      f'line 29,{label_y} {padding - 1},{label_y}',
                      f'line {width + padding},{label_y} {width + padding + 8},{label_y}'))
    converter = shutil.which('magick') or shutil.which('convert')
    execute([converter, str(path), '-bordercolor', '#222222', '-border', str(padding),
             '-font', 'DejaVu-Sans', '-pointsize', '12', '-fill', 'white', '-stroke', 'white',
             '-strokewidth', '0.4', '-draw', ' '.join(ticks), str(destination)], timeout=10)


def screen_label_positions(tsv):
    lines = {}
    for row in csv.DictReader(tsv.splitlines(), delimiter='\t'):
        word = row.get('text')
        if not word or float(row['conf']) < 25:
            continue
        key = (row['block_num'], row['par_num'], row['line_num'])
        x, y, width, height = (int(row[field]) for field in ('left', 'top', 'width', 'height'))
        lines.setdefault(key, []).append((word.strip(), x, y, x + width, y + height))
    labels = []
    for words in lines.values():
        x0 = min(word[1] for word in words)
        y0 = min(word[2] for word in words)
        x1 = max(word[3] for word in words)
        y1 = max(word[4] for word in words)
        labels.append({'text': ' '.join(word[0] for word in words)[:140],
                       'center': [(x0 + x1) // 2, (y0 + y1) // 2]})
    if len(labels) > 48:
        labels.sort(key=lambda label: label['center'][1])
        return labels[:32] + labels[-16:]
    return labels


def view_screen(display, *, region=None, coordinates=True, labels=True, prepare_ocr=False):
    if not re.fullmatch(r':[0-9]{1,4}(?:\.[0-9]{1,2})?', display):
        raise ReadError('invalid_arguments', 'Display X11 phải dùng cú pháp cục bộ, ví dụ :99.')
    label_error = None
    if labels and prepare_ocr:
        try:
            ensure_ocr('eng')
        except (ReadError, OSError, subprocess.TimeoutExpired) as error:
            label_error = str(error)
    with tempfile.TemporaryDirectory(prefix='vnpt-screen-', dir='/tmp') as temporary:
        path = Path(temporary) / 'screen.png'
        execute(['import', '-display', display, '-window', 'root', str(path)], timeout=10)
        image = view_image(path, region=region)
        if labels and region is None and shutil.which('tesseract'):
            try:
                tsv = execute(['tesseract', str(path), 'stdout', '-l', 'eng', '--psm', '11', 'tsv'], timeout=10)
                image['labels'] = screen_label_positions(tsv)
            except (ReadError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
                label_error = str(error)
        if label_error:
            image['label_error'] = label_error
        if coordinates and region is None:
            ruler_path = path.with_name('coordinate-guide.png')
            try:
                add_screen_rulers(path, ruler_path, *image['size'])
                guide = view_image(ruler_path)
            except (ReadError, OSError, ValueError, subprocess.TimeoutExpired):
                pass
            else:
                image.update({key: guide[key] for key in ('image_base64', 'media_type')})
                image['coordinates'] = True
        return {'display': display, **image}


def read_document(path, *, page=1, max_pages=1, start_line=1, max_lines=100, ocr=False, language='vie+eng'):
    if path.suffix.lower() == '.docx':
        return {'format': 'docx', **text_result(read_docx(path), start_line, max_lines)}
    if path.suffix.lower() != '.pdf':
        raise ReadError('unsupported_format', 'read_document hỗ trợ PDF và DOCX.')
    info = execute(['pdfinfo', str(path)])
    match = re.search(r'^Pages:\s+(\d+)', info, re.MULTILINE)
    if match is None:
        raise ReadError('read_failed', 'Không xác định được số trang PDF.')
    pages = int(match.group(1))
    if page > pages:
        raise ReadError('page_out_of_range', f'PDF có {pages} trang.')
    end_page = page if ocr else min(pages, page + max_pages - 1)
    range_args = ['-f', str(page), '-l', str(end_page)]
    if ocr:
        with tempfile.TemporaryDirectory(prefix='vnpt-pdf-', dir='/tmp') as temporary:
            prefix = Path(temporary) / 'page'
            execute(['pdftoppm', *range_args, '-singlefile', '-r', '180', '-png', str(path), str(prefix)])
            text = image_text(prefix.with_suffix('.png'), language, 3)
    else:
        text = execute(['pdftotext', *range_args, '-layout', '-enc', 'UTF-8', str(path), '-'])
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
        result['hint'] = 'Trang không có lớp chữ đọc được. Thử ocr=true cho trang này.'
    return result


READERS = {'read_text': read_text, 'read_table': read_table,
           'read_document': read_document, 'ocr_image': ocr_image, 'view_image': view_image}


def main(tool, arguments):
    try:
        if tool == 'view_screen':
            result = {'ok': True, 'path': 'màn hình ' + arguments['display'], **view_screen(**arguments)}
        else:
            path = safe_path(arguments.pop('path'))
            result = {'ok': True, 'path': str(path), **READERS[tool](path, **arguments)}
    except ReadError as error:
        result = {'ok': False, 'error': error.code, 'message': str(error)}
    except FileNotFoundError:
        result = {'ok': False, 'error': 'not_found', 'message': 'Không tìm thấy tệp trong container.'}
    except subprocess.TimeoutExpired as error:
        result = {'ok': False, 'error': 'timeout', 'message': f'{error.cmd[0]} vượt thời gian chờ.'}
    except (OSError, ValueError, csv.Error, BadZipFile, KeyError, ElementTree.ParseError) as error:
        result = {'ok': False, 'error': 'read_failed', 'message': str(error)[:500]}
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main(sys.argv[1], json.loads(sys.argv[2]))
'''.replace('__EXCEL_DEPENDENCIES__', EXCEL_DEPENDENCIES)
