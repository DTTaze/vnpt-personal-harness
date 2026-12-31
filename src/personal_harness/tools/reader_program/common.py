"""Common input checks, file bounds and text reads."""

SOURCE = r"""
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


"""
