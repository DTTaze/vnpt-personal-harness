"""Self-contained reader sent to Harbor's Linux container through environment.exec."""

import base64
import errno
from uuid import uuid4

EXCEL_DEPENDENCIES = "/tmp/vnpt-file-tools"
_WIN_CMD_CHUNK = 16_000


async def _exec_chunked(environment, command, timeout_sec):
    encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
    staging = f"/tmp/.vnpt-cmd-{uuid4().hex}.b64"
    try:
        for offset in range(0, len(encoded), _WIN_CMD_CHUNK):
            chunk = encoded[offset:offset + _WIN_CMD_CHUNK]
            op = ">" if offset == 0 else ">>"
            result = await environment.exec(f"printf '%s' '{chunk}' {op} {staging}", timeout_sec=15)
            if result.return_code != 0:
                await environment.exec(f"rm -f {staging}", timeout_sec=5)
                return result
        runner = (
            f's=$(mktemp /tmp/.vnpt-run-XXXXXXXX.sh) && base64 -d {staging} > "$s" && rm -f {staging} '
            '&& trap \'rm -f "$s"\' EXIT && bash "$s"'
        )
        return await environment.exec(runner, timeout_sec=timeout_sec)
    except Exception:
        try:
            await environment.exec(f"rm -f {staging}", timeout_sec=5)
        except Exception:
            pass
        raise


async def exec_in_container(environment, command, timeout_sec):
    try:
        try:
            return await environment.exec(command, timeout_sec=timeout_sec)
        except OSError as error:
            if error.errno != errno.E2BIG and getattr(error, "winerror", None) != 206:
                raise
            return await _exec_chunked(environment, command, timeout_sec)
    except RuntimeError as error:
        message = str(error)
        if message.startswith("Command timed out after ") and message.endswith(" seconds"):
            raise TimeoutError(message) from error
        raise


READER_PROGRAM = r'''
import base64
import codecs
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from fnmatch import fnmatchcase
import hashlib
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
import time
import unicodedata
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


ROOTS = (Path('/app'), Path('/tmp'))
TEMP_DIR = '/tmp' if os.path.isdir('/tmp') else None
PRIVATE_PARTS = {'tests', 'test', 'solution', 'solutions', 'verifier', 'grader', 'oracle', '.git'}
MAX_FILE_BYTES = 32 * 1024 * 1024
RESPONSE_CHARS = 6000
LEGACY_ENCODINGS = {'tcvn3': 'TCVN', 'viscii': 'VISCII'}
IMAGE_FORMATS = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.tif': 'tiff',
                 '.tiff': 'tiff', '.bmp': 'bmp', '.webp': 'webp'}
WORD_NAMESPACE = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
DEPENDENCIES = Path('__EXCEL_DEPENDENCIES__')
PDF_OCR_CACHE = Path('/tmp/vnpt-pdf-ocr-index-v3')


class ReadError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def safe_path(value, *, directory=False):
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
    if directory:
        if not resolved.is_dir():
            raise ReadError('invalid_path', 'Đường dẫn phải trỏ đến thư mục PDF của nhiệm vụ.')
        return resolved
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


def excel_library():
    if DEPENDENCIES.is_dir():
        sys.path.insert(0, str(DEPENDENCIES))
    if importlib.util.find_spec('openpyxl') is None:
        with tempfile.TemporaryDirectory(prefix='vnpt-excel-', dir=TEMP_DIR) as temporary:
            package_dir = Path(temporary) / 'packages'
            execute([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                     '--no-input', '--retries', '0', '--timeout', '8', '--target', str(package_dir),
                     'openpyxl==3.1.5'], timeout=30, purpose='dependency_unavailable')
            if not DEPENDENCIES.exists():
                package_dir.rename(DEPENDENCIES)
        sys.path.insert(0, str(DEPENDENCIES))
        importlib.invalidate_caches()
    try:
        import openpyxl
    except ImportError as error:
        raise ReadError('dependency_unavailable', f'Không nạp được openpyxl: {error}') from error
    return openpyxl


def open_excel(path, formulas):
    return excel_library().load_workbook(path, read_only=True, data_only=not formulas, keep_links=False)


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


TEXT_FIELD_LABELS = {
    'ghi chú', 'trạng thái', 'diễn giải', 'nhận xét', 'lý do',
    'note', 'notes', 'remark', 'remarks', 'status', 'comment', 'comments', 'reason',
}


def workbook_text_values(worksheet):
    fields = {}
    for number, row in enumerate(worksheet.iter_rows(max_row=20, max_col=56, values_only=True), 1):
        if sum(value is not None for value in row) < 2:
            continue
        for column, value in enumerate(row, 1):
            if isinstance(value, str) and value.strip().casefold() in TEXT_FIELD_LABELS:
                fields.setdefault(column, (number, value.strip(), {}))
    if not fields:
        return
    first_row = min(header for header, _, _ in fields.values()) + 1
    rows = worksheet.iter_rows(min_row=first_row, max_row=200, max_col=max(fields), values_only=True)
    for number, row in enumerate(rows, first_row):
        for column, (header, _, values) in fields.items():
            value = row[column - 1]
            if number > header and isinstance(value, str) and value.strip():
                example = values.setdefault(value.strip(), {'row': number, 'count': 0})
                example['count'] += 1
    for column, (header, label, values) in fields.items():
        distinct = ({'text': value[:180], 'text_truncated': len(value) > 180, **example}
                    for value, example in values.items())
        entries, next_entry = bounded_slice(distinct, 1, 20)
        last_row = worksheet.max_row
        yield {'sheet': worksheet.title, 'column': column, 'header_row': header, 'label': label,
               'values': entries, 'distinct_count': len(values),
               'text_count': sum(example['count'] for example in values.values()),
               'values_partial': next_entry is not None or not last_row or last_row > 200
                                 or any(entry['text_truncated'] for entry in entries),
               'sampled_through_row': min(last_row or 200, 200)}


def workbook_embedded_notes(worksheets):
    notes = {}
    partial = False
    for sheet in worksheets:
        partial |= (sheet.max_row or 0) > 200 or (sheet.max_column or 0) > 32
        for row_number, row in enumerate(sheet.iter_rows(max_row=200, max_col=32, values_only=True), 1):
            for column_number, cell in enumerate(row, 1):
                if not isinstance(cell, str):
                    continue
                for match in re.finditer(r'\(([^()\r\n]{1,150})\)', cell):
                    value = match[1].strip()
                    if not any(char.isalpha() for char in value):
                        continue
                    if len(notes) == 24 and value not in notes:
                        partial = True
                        continue
                    evidence = notes.setdefault(value, {'text': value, 'sheet': sheet.title, 'row': row_number,
                                                        'column': column_number, 'count': 0})
                    evidence['count'] += 1
    return {'values': list(notes.values()), 'partial': partial}


def workbook_overview(workbook, *, embedded_notes=False):
    def describe(worksheet):
        rows = tuple(worksheet.iter_rows(max_row=4, values_only=True))
        observed_width = max(map(len, rows), default=0)
        width = worksheet.max_column or observed_width
        if width <= 56:
            indices = range(width)
        else:
            indices = (*range(48), *range(width - 8, width))
        cell_chars = min(250, 950 // max(1, len(indices)))
        samples = []
        sample_chars = 0
        for number, row in enumerate(rows, 1):
            values = row_value(number, (row[index] if index < len(row) else None for index in indices),
                               cell_chars)['values']
            cells = {index + 1: value for index, value in zip(indices, values, strict=True) if value is not None}
            sample = {'row': number, 'cells_by_column': cells}
            sample_chars += len(json.dumps(sample, ensure_ascii=False))
            if sample_chars > 4500:
                break
            samples.append(sample)
        return {'sheet': worksheet.title, 'rows_total': worksheet.max_row,
                'columns_total': worksheet.max_column, 'sample_width': observed_width, 'sample': samples}

    sheets, next_sheet = bounded_slice((describe(sheet) for sheet in workbook.worksheets), 1, 8)
    text_profiles, next_profile = bounded_slice(
        (profile for sheet in workbook.worksheets[:8] for profile in workbook_text_values(sheet)), 1, 8,
    )
    result = {'sheets': workbook.sheetnames[:40], 'overview': sheets, 'overview_partial': next_sheet is not None,
              'text_profiles': text_profiles, 'text_profiles_partial': next_profile is not None}
    if embedded_notes:
        result['embedded_notes'] = workbook_embedded_notes(workbook.worksheets[:8])
        result['embedded_notes']['partial'] |= next_sheet is not None
    return result


def workbook_snapshot(workbook):
    """Save a bounded, complete array of rows for each small sheet."""
    sheets = {}
    cells_left = 3000
    bytes_left = 192_000
    for sheet in workbook.worksheets:
        if len(sheets) >= 8 or (sheet.max_row or 0) * (sheet.max_column or 0) > cells_left:
            return None
        rows = []
        for row in sheet.iter_rows(values_only=True):
            cells_left -= max(1, len(row))
            bytes_left -= sum(len(value.encode('utf-8')) for value in row if isinstance(value, str))
            if cells_left < 0 or bytes_left < 0:
                return None
            rows.append(row)
        sheets[sheet.title] = rows
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                     prefix='workbook-snapshot-', delete=False) as output:
        json.dump(sheets, output, ensure_ascii=False, default=str)
        return output.name


def read_table(path, *, sheet=None, start_row=1, max_rows=25, start_column=1, max_columns=12,
               encoding='utf-8-sig', delimiter=None, formulas=False, overview=False, snapshot=False,
               embedded_notes=False):
    last_col = start_column + max_columns - 1
    cell_chars = min(1500, 3600 // max_columns)
    workbook_extensions = {'.xlsx', '.xlsm'}
    if path.suffix.lower() in workbook_extensions:
        workbook = open_excel(path, formulas)
        try:
            if overview:
                result = workbook_overview(workbook, embedded_notes=embedded_notes)
                if snapshot:
                    if snapshot_path := workbook_snapshot(workbook):
                        result['snapshot_path'] = snapshot_path
                        result['snapshot_format'] = (
                            'json.load trả dict theo tên sheet. Mỗi sheet là list các hàng, mỗi hàng là list giá trị. '
                            'Với sheet có tiêu đề ở hàng đầu, dùng header = rows[0] và đọc từng hàng trong rows[1:].'
                        )
                return result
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
    if overview:
        raise ReadError('unsupported_format', 'Tổng quan workbook chỉ hỗ trợ .xlsx và .xlsm.')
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


def ruler_options(width, height):
    padding = RULER_PADDING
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
    return ['-bordercolor', '#222222', '-border', str(padding), '-font', 'DejaVu-Sans', '-pointsize', '12',
            '-fill', 'white', '-stroke', 'white', '-strokewidth', '0.4', '-draw', ' '.join(ticks)]


def add_screen_rulers(path, destination, width, height):
    converter = shutil.which('magick') or shutil.which('convert')
    execute([converter, str(path), *ruler_options(width, height), str(destination)], timeout=10)


def screen_tokens(text):
    ascii_text = ''.join(char for char in unicodedata.normalize('NFD', text.casefold())
                         if not unicodedata.combining(char)).replace('đ', 'd')
    return re.findall(r'[^\W_]+', ascii_text)


def single_character_error(observed, expected):
    if len(observed) == len(expected):
        return sum(left != right for left, right in zip(observed, expected)) == 1
    if abs(len(observed) - len(expected)) != 1:
        return False
    short, long = sorted((observed, expected), key=len)
    index = next((index for index, char in enumerate(short) if long[index] != char), len(short))
    return short[index:] == long[index + 1:]


def screen_label_positions(tsv, query=None, *, allow_ocr_typo=False, max_labels=48, search_region=None,
                           include_bounds=False, whole_label=False, include_line_text=False, menu_edge=False):
    lines = {}
    for row in csv.DictReader(tsv.splitlines(), delimiter='\t', quoting=csv.QUOTE_NONE):
        word = row.get('text')
        if not word or float(row['conf']) < 25:
            continue
        key = (row['block_num'], row['par_num'], row['line_num'])
        x, y, width, height = (int(row[field]) for field in ('left', 'top', 'width', 'height'))
        lines.setdefault(key, []).append((word.strip(), x, y, x + width, y + height))
    labels = []
    near_labels = []
    wanted = screen_tokens(query) if query is not None else None
    term = ' '.join(wanted or ())
    short_save_label = (allow_ocr_typo and whole_label and wanted and len(wanted) >= 3
                        and wanted[0] in ('luu', 'save') and len(wanted[-1]) >= 2
                        and not any(char.isdigit() for char in term))
    allow_ocr_typo = (allow_ocr_typo and (len(term) >= 16 or len(term) >= 12 and len(wanted or ()) >= 2)
                      and not any(char.isdigit() for char in term))
    for words in lines.values():
        matches = [(words, labels)]
        if query is not None:
            matches = []
            located = [(token, word) for word in words for token in screen_tokens(word[0])]
            if whole_label and len(located) != len(wanted):
                continue
            if wanted:
                for index in range(len(located) - len(wanted) + 1):
                    window = located[index:index + len(wanted)]
                    tokens = [token for token, _ in window]
                    observed = ' '.join(tokens)
                    save_typo = (short_save_label and tokens[:-1] == wanted[:-1] and len(tokens[-1]) == len(wanted[-1])
                                 and single_character_error(tokens[-1], wanted[-1]))
                    if observed == term:
                        matches.append((list(dict.fromkeys(word for _, word in window)), labels))
                    elif (save_typo or allow_ocr_typo and single_character_error(observed, term)
                          or menu_edge and observed[:1] in ('i', 'l', '1') and observed[1:] == term):
                        matches.append((list(dict.fromkeys(word for _, word in window)), near_labels))
        for match, output in matches:
            x0 = min(word[1] for word in match)
            y0 = min(word[2] for word in match)
            x1 = max(word[3] for word in match)
            y1 = max(word[4] for word in match)
            center = [(x0 + x1) // 2, (y0 + y1) // 2]
            if search_region:
                x, y, width, height = search_region
                if not (x <= center[0] < x + width and y <= center[1] < y + height):
                    continue
            label = {'text': ' '.join(word[0] for word in match)[:140], 'center': center}
            if include_line_text and match != words:
                label['line_text'] = ' '.join(word[0] for word in words)[:140]
            if include_bounds:
                label['bounds'] = [x0, y0, x1, y1]
            output.append(label)
    if query is not None:
        return labels or near_labels
    if max_labels is not None and len(labels) > max_labels:
        labels.sort(key=lambda label: label['center'][1])
        if max_labels == 48:
            return labels[:32] + labels[-16:]
        return sample_desktop_labels(labels, max_labels)
    return labels


def sample_desktop_labels(labels, limit):
    ordered = sorted(labels, key=lambda label: label['center'][1])
    if len(ordered) <= limit:
        return ordered
    top = min(46, limit * 2 // 3)
    rest = limit - top
    sampled = [ordered[top + index * (len(ordered) - top - 1) // max(1, rest - 1)] for index in range(rest)]
    return ordered[:top] + sampled


def underlined_links(rgb, width, height, labels):
    link_labels = []
    for label in labels:
        x0, y0, x1, y1 = label['bounds']
        span = x1 - x0
        minimum_run = max(6, span * 3 // 5)
        for y in range(max(y0, label['center'][1] + 1, 0), min(y1 + 5, height)):
            run = 0
            longest = 0
            coverage = 0
            for x in range(max(x0, 0), min(x1, width)):
                offset = 3 * (y * width + x)
                red, green, blue = rgb[offset:offset + 3]
                blue_link = blue >= 110 and blue - green >= 32 and (blue - red >= 30 or red - green >= 25)
                teal_link = min(green, blue) >= 85 and abs(green - blue) <= 26 and min(green, blue) - red >= 55
                if blue_link or teal_link:
                    run += 1
                    coverage += 1
                    longest = max(longest, run)
                else:
                    run = 0
                if run >= minimum_run:
                    break
            if run >= minimum_run or coverage * 4 >= span * 3 and longest >= max(6, span // 8):
                link_labels.append({key: label[key] for key in ('text', 'center')})
                break
    return link_labels[:24]


def wrapped_link_codes(links):
    """Rejoin the prefix and numeric suffix of a short link wrapped at its hyphen."""
    prefixes = [label for label in links if re.fullmatch(r'[A-Z]{1,8}-', label['text'])]
    suffixes = [label for label in links if re.fullmatch(r'[0-9]{2,16}', label['text'])]
    pairs = []
    for prefix in prefixes:
        x, y = prefix['center']
        for suffix in suffixes:
            sx, sy = suffix['center']
            if abs(sx - x) <= 12 and 8 <= sy - y <= 24:
                pairs.append((prefix, suffix))
    return [{'text': prefix['text'] + suffix['text'], 'center': suffix['center'],
             'row_y': (prefix['center'][1] + suffix['center'][1]) // 2}
            for prefix, suffix in pairs if sum(a is prefix for a, _ in pairs) == 1 and sum(b is suffix for _, b in pairs) == 1]


def desktop_panel_top(rgb, width, height):
    """Recognize a bottom desktop panel with a border and colorful launcher icons."""
    if width < 360 or height < 200:
        return None

    def pixel(x, y):
        offset = 3 * (y * width + x)
        return rgb[offset:offset + 3]

    probes = (width // 2, width * 2 // 3, width * 3 // 4, width - 12)
    background = pixel(probes[0], height - 3)
    if min(background) < 225 or max(background) - min(background) > 12:
        return None
    for top in range(height - 52, height - 18):
        border = pixel(probes[0], top)
        if max(border) - min(border) > 25 or not 25 <= sum(background) // 3 - sum(border) // 3 <= 110:
            continue
        if any(pixel(x, top) != border for x in probes):
            continue
        if any(pixel(x, row) != background for x in probes for row in (top + 1, height - 10, height - 3)):
            continue
        icons = [pixel(x, row) for x in range(4, 85, 5) for row in range(top + 5, height - 4, 4)]
        if sum(max(color) - min(color) > 75 for color in icons) >= 8:
            return top
    return None


def screen_pixels(png):
    if len(png) < 24:
        return None
    width = int.from_bytes(png[16:20], 'big')
    height = int.from_bytes(png[20:24], 'big')
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or not 0 < width * height <= 3_000_000:
        return None
    rgb = subprocess.run([converter, 'png:-', '-background', 'white', '-alpha', 'remove',
                          '-colorspace', 'sRGB', '-depth', '8', 'rgb:-'], input=png, capture_output=True,
                         timeout=3, check=False)
    if rgb.returncode == 0 and len(rgb.stdout) == width * height * 3:
        return rgb.stdout, width, height
    return None


def nearby_text_field(rgb, width, height, x, y, *, native_select=False, arrow=False, form_labels=False):
    """Find a light input with a visible border at the requested row."""
    def pixel(px, py):
        start = 3 * (py * width + px)
        return rgb[start:start + 3]

    def border(color):
        red, green, blue = color
        return (min(color) >= 105 and (110 if native_select else 150) <= (red + green + blue) / 3 <= 230
                and max(color) - min(color) <= 95 and red <= blue + 20)

    left, right = max(1, x - 100), min(width - 1, x + (520 if form_labels else 240))
    upper, lower = max(1, y - 34), min(height - 1, y + 35)
    edges = []
    for row in range(upper, lower):
        start = None
        for col in range(left, right + 1):
            color = pixel(col, row)
            if col < right and border(color):
                start = col if start is None else start
            elif start is not None:
                if col - start >= (40 if native_select else 60):
                    edges.append((row, start, col - 1))
                start = None

    candidates = []
    for top, x0, x1 in edges:
        if top >= y or not x - 24 <= x0 <= x + (380 if form_labels else 72):
            continue
        for bottom, bx0, bx1 in edges:
            if not y < bottom or not 15 <= bottom - top <= 58 or abs(bx0 - x0) > 3 or abs(bx1 - x1) > 5:
                continue
            if not all(border(pixel(x0, row)) or border(pixel(x0 - 1, row))
                       for row in (top + 4, (top + bottom) // 2, bottom - 4)):
                continue
            if (arrow or form_labels and x0 > x + 72) and not all(
                border(pixel(x1, row)) or border(pixel(x1 + 1, row)) for row in (top + 4, (top + bottom) // 2, bottom - 4)
            ):
                continue
            middle = (top + bottom) // 2
            if native_select:
                marks = (pixel(px, py) for px in range(x1 - 13, x1 - 2) for py in range(middle - 3, middle + 4))
                if sum(max(color) < 100 for color in marks) < 4:
                    continue
            sample_x = (x0 + 6, (x0 + x1) // 2, x1 - 5) if native_select else (x0 + 6, x0 + 26, x0 + 53)
            sample = [pixel(px, py) for px in sample_x for py in (top + 3, bottom - 3)]
            if sum(min(color) >= 238 for color in sample) < 5:
                continue
            if not arrow and x0 + 2 < x < x1 - 2:
                return [x, y] if form_labels else None
            candidates.append((top, x0, bottom, x1))
    if not candidates:
        return None
    if form_labels:
        nearby = [box for box in candidates if box[1] <= x + 72]
        if nearby:
            candidates = nearby
        elif max(box[1] for box in candidates) >= min(box[3] for box in candidates):
            return None
    top, x0, bottom, x1 = min(candidates, key=lambda box: (abs(box[1] - x), box[2] - box[0]))
    return [x1 - 8 if arrow else x0 + 12, (top + bottom) // 2]


def screen_image(path, *, region, coordinates, labels, label_language='eng', crop_labels=False, max_labels=48,
                 mark_links=False):
    requested_region = region
    if region is not None:
        x, y, width, height = region
        clipped = x11_clip_region(path, x, y, x + width, y + height)
        region = clipped if min(clipped[2:]) > 0 else None
    image = view_image(path, region=region)
    if region != requested_region:
        image['requested_region'] = requested_region
    if labels and (region is None or crop_labels) and shutil.which('tesseract'):
        try:
            source = 'stdin' if region else str(path)
            bitmap = base64.b64decode(image['image_base64']) if region else None
            tsv = execute(['tesseract', source, 'stdout', '-l', label_language, '--psm', '11', 'tsv'],
                          timeout=10, stdin=bitmap)
            inspect_links = mark_links and region is None
            positions = screen_label_positions(tsv, max_labels=None if inspect_links else max_labels,
                                               include_bounds=inspect_links)
            if region:
                x, y, width, height = region
                scaled_width, scaled_height = map(int, display_geometry(width, height, zoom=3).split('x'))
                for label in positions:
                    cx, cy = label['center']
                    label['center'] = [x + cx * width // scaled_width, y + cy * height // scaled_height]
            if inspect_links:
                width, height = image['size']
                converter = shutil.which('magick') or shutil.which('convert')
                if converter and 0 < width * height <= 3_000_000:
                    try:
                        rgb = subprocess.run([converter, str(path), '-background', 'white', '-alpha', 'remove',
                                              '-colorspace', 'sRGB', '-depth', '8', 'rgb:-'],
                                             capture_output=True, timeout=3, check=False)
                        if not rgb.returncode and len(rgb.stdout) == 3 * width * height:
                            clickable = sorted((label for label in positions if label['center'][1] >= 85),
                                               key=lambda label: label['center'][1])
                            links = underlined_links(rgb.stdout, width, height, clickable)
                            image['link_labels'] = sorted([*links, *wrapped_link_codes(links)],
                                                          key=lambda item: item.get('row_y', item['center'][1]))
                            if (panel := desktop_panel_top(rgb.stdout, width, height)) is not None:
                                image['taskbar_top'] = panel
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                for label in positions:
                    label.pop('bounds')
                positions = sample_desktop_labels(positions, max_labels)
            image['labels'] = positions
        except (ReadError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            image['label_error'] = str(error)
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
    return image


def x11_label_matches(path, label, region, *, whole_label=False, menu_edge=False):
    retry = Path('/tmp/vnpt-x11-ocr-retried')
    if not shutil.which('tesseract') and not retry.exists():
        retry.touch()
        ensure_ocr('eng', update_timeout=24, install_timeout=30)
    command = ['tesseract', str(path), 'stdout', '-l', 'eng', '--psm', '11', 'tsv']
    match_options = {'whole_label': whole_label, 'include_line_text': True,
                     'menu_edge': menu_edge and bool(re.fullmatch(r'[A-Z0-9_]+', label)),
                     'allow_ocr_typo': not re.fullmatch(r'[A-Z0-9_]+', label)}
    tsv = execute(command, timeout=10)
    matches = screen_label_positions(tsv, label, search_region=region, **match_options)
    if matches or region is None:
        return matches
    try:
        x, y, width, height = region
        region = x11_clip_region(path, x, y, x + width, y + height)
        if min(region[2:]) <= 0:
            return []
        crop = view_image(path, region=region)
        command[1] = 'stdin'
        tsv = execute(command, timeout=6, stdin=base64.b64decode(crop['image_base64']))
    except (OSError, ReadError, subprocess.TimeoutExpired):
        return []
    x, y, width, height = region
    scaled_width, scaled_height = map(int, display_geometry(width, height, zoom=3).split('x'))
    matches = screen_label_positions(tsv, label, **match_options)
    for match in matches:
        cx, cy = match['center']
        match['center'] = [x + cx * width // scaled_width, y + cy * height // scaled_height]
    return matches


def x11_clip_region(path, x0, y0, x1, y1):
    with path.open('rb') as stream:
        header = stream.read(24)
    width = int.from_bytes(header[16:20], 'big')
    height = int.from_bytes(header[20:24], 'big')
    left, top = max(0, x0), max(0, y0)
    return [left, top, min(x1, width) - left, min(y1, height) - top]


def x11_read_focused_code(path, code, anchor, option_center):
    if not re.fullmatch(r'[A-Z0-9_]+', code):
        return None
    x = option_center[0]
    y = anchor[1]
    half_width = max(34, min(180, len(code) * 5 + 4))
    left, top, width, height = x11_clip_region(path, x - half_width, y - 13, x + half_width + 32, y + 9)
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or min(width, height) <= 0:
        return None

    def crop(box):
        x0, y0, w, h = box
        return [converter, str(path), '-crop', f'{w}x{h}+{x0}+{y0}', '+repage']

    def recognize(box):
        binary = subprocess.run(
            [*crop(box), '-resize', '350%', '-colorspace', 'Gray', '-negate', '-threshold', '40%',
             '-bordercolor', 'white', '-border', '12', 'png:-'],
            timeout=4, capture_output=True, check=False,
        )
        if binary.returncode or not binary.stdout:
            return ''
        return execute(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '7',
                        '-c', 'tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_'],
                       timeout=5, stdin=binary.stdout).strip()

    box = (left, top, width, height)
    try:
        if recognize(box) != code:
            pixels = subprocess.run([*crop(box), '-depth', '8', 'rgb:-'],
                                    timeout=3, capture_output=True, check=False)
            if pixels.returncode or len(pixels.stdout) != width * height * 3:
                return None
            rgb = list(zip(pixels.stdout[0::3], pixels.stdout[1::3], pixels.stdout[2::3], strict=True))
            colors = Counter(pixel for pixel in rgb if max(pixel) - min(pixel) > 25)
            common = colors.most_common(1)
            if not common or common[0][1] < max(18, width * height // 25):
                return None
            background = common[0][0]
            points = [(i % width, i // width) for i, pixel in enumerate(rgb)
                      if all(abs(channel - color) < 14 for channel, color in zip(pixel, background, strict=True))]
            xs, ys = zip(*points, strict=True)
            highlighted = (left + min(xs), top + min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
            if min(highlighted[2:]) < 5 or recognize(highlighted) != code:
                return None
    except (OSError, ReadError, subprocess.TimeoutExpired):
        return None
    return {'text': code, 'center': [x, y], 'read_mode': 'focused_field_line'}


def x11_mark_matches(text, rules, *, clipped):
    found = []
    for line in text.splitlines():
        observed = ' '.join(screen_tokens(line))
        for rule in rules:
            words = screen_tokens(rule['text'])
            exact = ' '.join(words)
            partial = ' '.join(words[:-1])
            visible = bool(exact and f' {exact} ' in f' {observed} ')
            possible = clipped and len(words) >= 3 and len(partial) >= 6 and observed.startswith(partial)
            if visible or possible:
                evidence = {**rule, 'ocr': line[:100], 'clipped': not visible}
                if all(mark['text'] != rule['text'] for mark in found):
                    found.append(evidence)
    return found


def x11_document_marks(path, region, rules):
    if not region or not rules or not shutil.which('tesseract'):
        return []
    x, y, width, height = region
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or not 0 < width * height <= 1_300_000:
        return []
    try:
        mask = subprocess.run([converter, str(path), '-crop', f'{width}x{height}+{x}+{y}', '+repage',
                               '-colorspace', 'sRGB', '-fx', '(r-g>0.24 && r-b>0.24)?0:1',
                               '-colorspace', 'Gray', '-depth', '8', 'gray:-'],
                              capture_output=True, timeout=5, check=False)
        if mask.returncode or len(mask.stdout) != width * height:
            return []
        ink = [(i % width, i // width) for i, value in enumerate(mask.stdout) if value < 128]
        if len(ink) < 140:
            return []
        xs, ys = zip(*ink, strict=True)
        if max(xs) - min(xs) < 40 or max(ys) - min(ys) < 12:
            return []
        clipped = max(xs) >= width - 3 or min(xs) <= 2
        mask_image = f'P5\n{width} {height}\n255\n'.encode('ascii') + mask.stdout
        for angle in ('15', '-15', '0'):
            rendered = subprocess.run(
                [converter, 'pgm:-', '-trim', '+repage', '-background', 'white', '-bordercolor', 'white',
                 '-border', '24', '-rotate', angle, '-resize', '200%', 'png:-'],
                timeout=4, input=mask_image, capture_output=True, check=False,
            )
            if rendered.returncode or not rendered.stdout:
                continue
            text = execute(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '11'],
                           timeout=5, stdin=rendered.stdout)
            if matches := x11_mark_matches(text, rules, clipped=clipped):
                return matches
    except (OSError, ReadError, subprocess.TimeoutExpired):
        pass
    return []


def view_screen(display, *, region=None, coordinates=False, labels=True, prepare_ocr=False,
                click=None, clicks=None, capture_each_click=False, click_label=None, whole_label=False, drag=None, fill=None,
                fields=None, keys=None, option=None, option_region=None, commit_click=None, reject_marks=None,
                full_height_marks=False):
    if not re.fullmatch(r':[0-9]{1,4}(?:\.[0-9]{1,2})?', display):
        raise ReadError('invalid_arguments', 'Display X11 phải dùng cú pháp cục bộ, ví dụ :99.')
    label_error = None
    if labels and prepare_ocr:
        try:
            ensure_ocr('eng')
        except (ReadError, OSError, subprocess.TimeoutExpired) as error:
            label_error = str(error)
    with tempfile.TemporaryDirectory(prefix='vnpt-screen-', dir=TEMP_DIR) as temporary:
        path = Path(temporary) / 'screen.png'
        capture = ['import', '-display', display, '-window', 'root', str(path)]
        x11 = ['env', f'DISPLAY={display}']

        def press(point):
            x, y = map(str, point)
            execute([*x11, 'xdotool', 'mousemove', x, y, 'click', '1'], timeout=5)
            time.sleep(0.25)

        def replace_value(value):
            execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Home', 'shift+End', 'BackSpace'], timeout=5)
            if value:
                # Keep the background clipboard owner off the tool's output pipes.
                paste = subprocess.run([*x11, 'xclip', '-selection', 'clipboard', '-i'], input=value.encode('utf-8'),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
                if paste.returncode:
                    raise ReadError('clipboard_failed', 'Không đặt được nội dung clipboard X11.')
                execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'ctrl+v'], timeout=5)
                time.sleep(0.12)

        def read_pixels():
            try:
                return screen_pixels(path.read_bytes())
            except (OSError, subprocess.TimeoutExpired):
                return None

        def open_menu_anchor(region, target):
            try:
                cursor = execute([*x11, 'xdotool', 'getmouselocation', '--shell'], timeout=3)
            except (ReadError, OSError, subprocess.TimeoutExpired):
                return None
            position = dict(re.findall(r'^([XY])=(\d+)$', cursor, re.M))
            if len(position) != 2:
                return None
            x, y = int(position['X']), int(position['Y'])
            left, top, width, height = region
            if (abs(x - target[0]) <= 300 and 14 <= abs(y - target[1]) <= 220
                    and not (left <= x < left + width and top <= y < top + height)):
                return [x, y]
            return None

        def locate(label, search_region, *, anchor=None, whole=False, menu_edge=False):
            try:
                matches = x11_label_matches(path, label, search_region, whole_label=whole, menu_edge=menu_edge)
                if anchor and search_region is None:
                    x, y = anchor
                    matches = [item for item in matches if abs(item['center'][0] - x) <= 450
                               and 12 <= abs(item['center'][1] - y) <= 250]
                    # Retry on a smaller image if the original OCR missed a short menu label.
                    if not matches:
                        nearby = x11_clip_region(path, x - 250, y - 210, x + 250, y + 210)
                        matches = [item for item in x11_label_matches(path, label, nearby, whole_label=whole, menu_edge=menu_edge)
                                   if abs(item['center'][1] - y) >= 12]
                matches = [item for item in matches if 'line_text' not in item] or matches
                if len(matches) == 1:
                    return matches[0]
                action['action_error'] = 'label_ambiguous' if matches else 'label_not_found'
                action['label_candidates'] = matches[:6]
            except (ReadError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                action.update(action_error='label_unavailable', label_error=str(error))
            return None

        pointer_actions = [click] if click is not None else clicks or ()
        action = {}
        if click_label:
            execute(capture, timeout=10)
            if target := locate(click_label, region, whole=whole_label):
                pointer_actions = [target['center']]
                action['clicked_label'] = target
            else:
                fill = keys = None
        checkpoints = []
        option_anchor = None
        for index, point in enumerate(pointer_actions, 1):
            if option and index == len(pointer_actions):
                if not click_label:
                    execute(capture, timeout=10)
                    if pixels := read_pixels():
                        if snapped := nearby_text_field(*pixels, *point, native_select=True, arrow=True):
                            action['option_open_point'] = {'requested': point, 'point': snapped}
                            point = snapped
                option_anchor = point
            press(point)
            if capture_each_click and index < len(pointer_actions):
                execute(capture, timeout=10)
                frame = screen_image(path, region=region, coordinates=False, labels=labels, crop_labels=True)
                if marks := x11_document_marks(path, region, reject_marks):
                    frame['document_marks'] = marks
                checkpoints.append({**frame, 'after_action': index})
        if drag:
            (x0, y0), (x1, y1) = (tuple(map(str, point)) for point in drag)
            execute([*x11, 'xdotool', 'mousemove', x0, y0, 'mousedown', '1', 'sleep', '0.15',
                     'mousemove', x1, y1, 'sleep', '0.15', 'mouseup', '1'], timeout=5)
        if option:
            execute(capture, timeout=10)
            anchor = option_anchor
            if target := locate(option, option_region, anchor=anchor, menu_edge=bool(commit_click)):
                if commit_click and anchor is None and option_region:
                    anchor = open_menu_anchor(option_region, target['center'])
                press(target['center'])
                action['selected_option'] = target
                if commit_click and anchor is None:
                    action['action_error'] = 'selected_option_unverified'
                elif commit_click:
                    # Leave the filled control so its focus highlight does not obscure the value for OCR.
                    execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Tab'], timeout=5)
                    time.sleep(0.15)
                    execute(capture, timeout=10)
                    x, y = anchor
                    field = x11_clip_region(path, x - 240, y - 12, x + 180, y + 14)
                    selection = (locate(option, field, whole=True)
                                 or x11_read_focused_code(path, option, anchor, target['center']))
                    if selection:
                        for key in ('action_error', 'label_candidates', 'label_error'):
                            action.pop(key, None)
                        action['option_read_back'] = selection
                        press(commit_click)
                        action['commit_click'] = commit_click
                    else:
                        action['action_error'] = 'selected_option_unverified'
        for index, value in enumerate(fill or ()):
            if index:
                execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Tab'], timeout=5)
            replace_value(value)
        if fields:
            execute(capture, timeout=10)
            width, height = map(int, execute(['identify', '-format', '%w %h', str(path)], timeout=3).split())
            points = [field['point'] for field in fields]
            if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
                raise ReadError('invalid_arguments', 'Tọa độ ô nhập phải nằm trong màn hình gốc.')
            if pixels := read_pixels():
                resolved = [nearby_text_field(*pixels, *point, form_labels=True) for point in points]
                if region:
                    x, y, box_width, box_height = region
                    resolved = [point if point and x <= point[0] < x + box_width and y <= point[1] < y + box_height
                                else None for point in resolved]
                moves = [{'requested': original, 'point': target}
                         for original, target in zip(points, resolved, strict=True) if target and target != original]
                if moves:
                    action['field_points'] = moves
                # A sibling point lined up with a corrected label may also miss its input.
                # Clicking it can leave the previous input focused and overwrite its value.
                unresolved = [point for point, target in zip(points, resolved, strict=True) if target is None and any(
                    abs(point[0] - move['requested'][0]) <= 12 and abs(point[1] - move['requested'][1]) <= 60
                    and move['point'][0] >= point[0] + 24 for move in moves
                )]
                proposed = [target or point for point, target in zip(points, resolved, strict=True)]
                if unresolved or len({tuple(point) for point in proposed}) != len(points):
                    action.update(action_error='field_position_unverified', field_positions_to_check=unresolved or points,
                                  field_position_notice='Đọc lại ảnh và chọn tọa độ bên trong từng ô nhập. '
                                                        'field_points cho biết các ô đã tìm được theo đường viền.')
                else:
                    points = proposed
            if not action.get('action_error'):
                for field, point in zip(fields, points, strict=True):
                    press(point)
                    replace_value(field['value'])
                action['form_readback'] = 'Đối chiếu các giá trị trên ảnh này, rồi gọi riêng để lưu và đọc trạng thái.'
        if keys:
            execute([*x11, 'xdotool', 'key', '--clearmodifiers', '--delay', '120', *keys], timeout=8)
        if pointer_actions or drag or fill or fields or keys:
            time.sleep(0.25)
        if not (click_label or option) or 'clicked_label' in action or 'selected_option' in action:
            execute(capture, timeout=10)
        image = screen_image(path, region=region, coordinates=coordinates, labels=labels, crop_labels=True)
        mark_region = image.get('region', region)
        if full_height_marks and reject_marks and mark_region:
            x, _, width, _ = mark_region
            mark_region = x11_clip_region(path, x, 0, x + width, 20_000)
        if marks := x11_document_marks(path, mark_region, reject_marks):
            image['document_marks'] = marks
        if label_error:
            image['label_error'] = label_error
        try:
            signature = execute(['identify', '-format', '%#', str(path)], timeout=3)
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
        else:
            if isinstance(signature, str) and re.fullmatch(r'[0-9a-f]{64}', signature):
                image['frame_sha256'] = signature
        if checkpoints:
            image['checkpoints'] = checkpoints
            image['after_action'] = len(pointer_actions)
        return {'display': display, **image, **action}


def missing_document_field(labels, rule):
    field = ' '.join(screen_tokens(rule['field']))
    for label in labels:
        text = ' '.join(screen_tokens(label['text']))
        if field not in text:
            continue
        x, y = label['center']
        values = [label] + [value for value in labels if value['center'][0] > x and abs(value['center'][1] - y) <= 6]
        for value in values:
            if re.search(r'\bkh[aoe]ng c[oe]\b', ' '.join(screen_tokens(value['text']))):
                return {'field': rule['field'], 'ocr': value['text'], 'reason': rule['reason']}
    return None


def apply_screen_decisions(display, *, region, list_region, items, approve=None, reason_control=None, reject=None,
                           reject_marks=None, required_document_field=None):
    left, top, width, height = list_region
    detail_left, detail_top, detail_width, detail_height = region

    def list_row(frame, y):
        return [label['text'] for label in frame.get('labels', ())
                if left <= label['center'][0] < left + width
                and max(top, y - 7) <= label['center'][1] < min(top + height, y + 8)]

    def matches_id(text, wanted):
        return bool(wanted and f" {wanted} " in f" {' '.join(screen_tokens(text))} ")

    def matches_detail(frame, wanted):
        return any(matches_id(label['text'], wanted)
                   and not (left <= label['center'][0] < left + width and top <= label['center'][1] < top + height)
                   for label in frame.get('labels', ()))

    side_by_side = left + width <= detail_left
    if side_by_side:
        width = detail_left - left
        list_region = [left, top, width, height]
    detail_region = region
    outcomes = []
    for item in items:
        record_id, row = item['id'], item['row']
        wanted = ' '.join(screen_tokens(record_id))
        rows = view_screen(display, region=list_region)
        candidates = [label['center'] for label in rows.get('labels', ()) if matches_id(label['text'], wanted)]
        if len(candidates) == 1:
            row = candidates[0]
        mark_options = {'reject_marks': reject_marks, 'full_height_marks': True} if reject_marks else {}
        detail = view_screen(display, click=row, region=detail_region, **mark_options)
        verified = matches_detail(detail, wanted)
        if not verified and side_by_side and detail_region == region and detail_top and detail.get('size'):
            # The document heading may be clipped at the top of the supplied crop.
            expanded_region = [detail_left, 0, detail_width, detail_top + detail_height]
            expanded = view_screen(display, region=expanded_region, **mark_options)
            if matches_detail(expanded, wanted):
                detail, detail_region, verified = expanded, expanded_region, True
        if not verified:
            return {**detail, 'action_error': 'record_unverified', 'next_record': record_id, 'outcomes': outcomes,
                    'message': 'Khung chi tiết chưa hiện đủ mã. Nếu đã kéo ngang, trả thanh cuộn về mép trái '
                               'và chụp lại khung chi tiết, sau đó chỉ thử lại các mục chưa lưu.'}
        if marks := detail.get('document_marks'):
            reasons = {mark['reason'] for mark in marks if mark.get('reason')}
            if not item.get('reason') or reasons and item['reason'] not in reasons:
                return {**detail, 'action_error': 'record_mark_conflict', 'next_record': record_id,
                        'message': 'Ảnh có chữ dấu màu khớp toàn bộ hoặc phần nhìn thấy của điều kiện từ chối. '
                                   'Kiểm dấu và mã lý do trước khi gửi lại mục này.',
                        'outcomes': outcomes}
        if required_document_field and item.get('amount') is not None:
            rule = required_document_field
            amount = item['amount']
            applies = amount > rule['threshold'] or rule['inclusive'] and amount == rule['threshold']
            if applies and (not item.get('reason') or item['reason'] in rule['lower_priority']):
                if evidence := missing_document_field(detail.get('labels', ()), rule):
                    return {**detail, 'action_error': 'required_document_missing', 'next_record': record_id,
                            'document_field': evidence, 'outcomes': outcomes,
                            'message': 'Ô chứng từ hiện giá trị phủ định và số tiền thỏa điều kiện cần chứng từ. '
                                       'Đối chiếu mã lý do ưu tiên rồi tiếp tục từ mục này.'}
        before = list_row(view_screen(display, region=list_region), row[1])
        if reason := item.get('reason'):
            frame = view_screen(display, click=reason_control, option=reason, commit_click=reject, region=list_region)
        else:
            frame = view_screen(display, click=approve, region=list_region)
        after = list_row(frame, row[1])
        outcome = {'id': record_id, 'before_row': before, 'after_row': after}
        outcomes.append(outcome)
        for field in ('selected_option', 'option_read_back', 'commit_click', 'action_error'):
            if field in frame:
                outcome[field] = frame[field]
        if frame.get('action_error') or not after or before == after:
            return {**view_screen(display), 'action_error': frame.get('action_error', 'read_back_inconclusive'),
                    'outcomes': outcomes}
    return {**frame, 'outcomes': outcomes}


def pdf_page_count(path):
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
    boxes = [(x, y, w, h) for w, h, x, y, area in components
             if 12 <= w <= 80 and 0.8 * w <= h <= 1.2 * w and 0.15 * w * h <= area <= 0.5 * w * h]

    def aligned(first, second):
        x, y, width, height = first
        other_x, other_y, other_width, _ = second
        return (abs(x - other_x) < width * 0.15 and abs(width - other_width) < width * 0.2
                and height * 0.9 < abs(y - other_y) < height * 8)

    marked = []
    for box in boxes:
        x, y, w, h = box
        if not any(aligned(box, other) for other in boxes):
            continue
        inner = [(iw, ih, ix, iy) for iw, ih, ix, iy, _ in components
                 if 0.32 * w < iw <= 0.81 * w and 0.30 * h < ih <= 0.82 * h
                 and x + 0.08 * w <= ix and ix + iw <= x + 0.92 * w
                 and y + 0.08 * h <= iy and iy + ih <= y + 0.92 * h]
        if len(inner) != 1:
            continue
        iw, ih, ix, iy = inner[0]
        try:
            crop = subprocess.run([converter, str(image), '-crop', f'{iw}x{ih}+{ix}+{iy}', '+repage',
                                   '-colorspace', 'Gray', '-depth', '8', 'gray:-'], capture_output=True, timeout=4, check=True)
        except (OSError, subprocess.SubprocessError):
            continue
        if len(crop.stdout) != iw * ih or not (status := boxed_mark(crop.stdout, iw, ih)):
            continue
        marked.append({'mark': status, 'box': list(box)})
    paired = [item for item in marked if any(aligned(item['box'], other['box']) for other in marked)]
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


def read_selected_row_crops(image, marked, language):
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


def index_pdfs(directory, *, max_pages=4, terms=(), ocr=True, language='vie+eng', visual_check=False,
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
        documents[name.name] = {'page_count': count, 'pages': pages}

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
                                # Keep an unchanged copy until the cache entry is ready for readers.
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


READERS = {'read_text': read_text, 'read_table': read_table,
           'read_document': read_document, 'ocr_image': ocr_image, 'view_image': view_image,
           'index_pdfs': index_pdfs, 'view_pdf_matches': view_pdf_matches}


def main(tool, arguments):
    try:
        if tool == 'view_screen':
            result = {'ok': True, 'path': 'màn hình ' + arguments['display'], **view_screen(**arguments)}
        elif tool == 'apply_screen_decisions':
            result = {'ok': True, 'path': 'màn hình ' + arguments['display'], **apply_screen_decisions(**arguments)}
        else:
            path = safe_path(arguments.pop('path'), directory=tool == 'index_pdfs')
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
