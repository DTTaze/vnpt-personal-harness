"""Self-contained reader sent to Harbor's Linux container through environment.exec."""


READER_PROGRAM = r'''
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
DEPENDENCIES = Path('/tmp/vnpt-file-tools')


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


def read_text(path, *, start_line=1, start_column=1, max_lines=50, encoding='utf-8-sig'):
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


def image_text(path, language, psm, region=None):
    image_format = IMAGE_FORMATS.get(path.suffix.lower())
    if image_format is None:
        raise ReadError('unsupported_format', 'ocr_image hỗ trợ PNG, JPEG, TIFF, BMP và WebP.')
    ensure_ocr(language)
    command = ['tesseract', str(path), 'stdout', '-l', language, '--psm', str(psm)]
    if region is None:
        return execute(command, timeout=25)
    x, y, width, height = region
    with tempfile.TemporaryDirectory(prefix='vnpt-ocr-', dir='/tmp') as temporary:
        crop = Path(temporary) / 'crop.png'
        execute(['convert', f'{image_format}:-[0]', '-crop', f'{width}x{height}+{x}+{y}', '+repage', str(crop)],
                timeout=10, stdin=path.read_bytes())
        command[1] = str(crop)
        return execute(command, timeout=25)


def ocr_image(path, *, language='vie+eng', psm=3, region=None, start_line=1, max_lines=50):
    text = image_text(path, language, psm, region)
    return {'language': language, **text_result(text.splitlines(), start_line, max_lines)}


def read_document(path, *, page=1, max_pages=1, start_line=1, max_lines=50, ocr=False, language='vie+eng'):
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
    if not ocr and not text.strip():
        result['hint'] = 'Trang không có lớp chữ đọc được. Thử ocr=true cho trang này.'
    return result


READERS = {'read_text': read_text, 'read_table': read_table,
           'read_document': read_document, 'ocr_image': ocr_image}


def main(tool, arguments):
    try:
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
'''
