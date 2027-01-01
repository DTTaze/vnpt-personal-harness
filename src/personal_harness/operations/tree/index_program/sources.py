"""Extract evidence from documents, tables and directories."""

SOURCE = r'''
import gzip
import tarfile
import zlib
from contextlib import suppress
from datetime import date


DOCUMENT_COMMAND_ERRORS = (OSError, ReadError, subprocess.SubprocessError)
SOURCE_READ_ERRORS = DOCUMENT_COMMAND_ERRORS + (
    UnicodeError, BadZipFile, ElementTree.ParseError, tarfile.TarError, EOFError, zlib.error
)


def labelled_dates(text):
    # Preserve the local context of each date, without choosing a business rule.
    flat = ' '.join(unicodedata.normalize('NFC', text).split())
    pattern = r'(?<!\d)(\d{1,2})(?:\s*[/.-]\s*|\s+th[aá]ng\s+)(\d{1,2})(?:\s*[/.-]\s*|\s+n[aă]m\s+)(\d{4})(?!\d)'
    values = []
    for match in re.finditer(pattern, flat, re.I):
        day, month, year = map(int, match.groups())
        try:
            value = date(year, month, day).isoformat()
        except ValueError:
            continue
        values.append({'before': flat[max(0, match.start()-55):match.start()].strip(), 'iso': value})
        if len(values) >= 32:
            break
    return values


def extract(path, *, attributes=None):
    suffix = path.suffix.lower()
    if suffix == '.docx':
        try:
            return '\n'.join(read_docx(path))
        except KeyError as error:
            raise ReadError('invalid_document', 'DOCX thiếu word/document.xml.') from error
    if suffix in ('.xlsx', '.xlsm'):
        try:
            return extract_workbook(path, attributes)
        except (KeyError, ValueError) as error:
            raise ReadError('invalid_document', 'Không đọc được cấu trúc bảng tính.') from error
    if path.name.lower().endswith(ARCHIVE_SUFFIXES):
        with tarfile.open(path, 'r:*') as archive:
            return '\n'.join(member.name for member in archive if member.isfile())
    if suffix == '.gz' or is_log_path(path):
        with (gzip.open(path, 'rb') if suffix == '.gz' else path.open('rb')) as stream:
            return stream.read(80001).decode('utf-8-sig')
    if suffix == '.pdf':
        text = execute(['pdftotext', '-layout', str(path), '-'])
        return text.removesuffix('\f')
    if suffix in IMAGE_FORMATS:
        return ''
    if suffix in ('.txt', '.csv', '.tsv', '.md', '.ini', '.conf', '.env', '.service', '.jobs', '.json'):
        return path.read_text(encoding='utf-8-sig')
    return None


def extract_workbook(path, attributes):
    workbook = open_excel(path, False)
    try:
        rows = []
        rectangular = True
        for sheet in workbook:
            rows.append('[' + sheet.title + ']')
            for row in sheet.values:
                cells = ['' if value is None else str(value) for value in row]
                rectangular &= not any(re.search(r'[\t\r\n]', value) for value in cells)
                rows.append('\t'.join(cells))
                if len(rows) > 4000:
                    return '\n'.join(rows) + '\n[truncated]'
        if attributes is not None and rectangular:
            attributes['rectangular_workbook'] = True
        return '\n'.join(rows)
    finally:
        workbook.close()


def table_bounds(rows, width):
    """Find sets of horizontal rules, ignoring isolated page borders."""
    rule = re.compile(rb'[\x00-\xcd]{%d,}' % max(40, width // 6))
    lines = []
    for y, row in enumerate(rows):
        if rule.search(row) and (not lines or y > lines[-1] + 4):
            lines.append(y)
    if len(lines) >= 3:
        return max(0, lines[0] - 50), min(len(rows), lines[-1] + 12)


def table_preview(path):
    rows = _read_grayscale_rows(path, '760x520')
    if not rows:
        return None
    bounds = table_bounds(rows, len(rows[0]))
    if bounds:
        return [row.ljust(760, b'\xff') for row in rows[slice(*bounds)]]


def make_sheets(previews):
    sheets, refs, rows = [], [], []
    capacity = min(2050, max(1550, sum(len(image) + 5 for _, _, image in previews) // 4 + 180))
    def flush():
        if not rows:
            return
        with tempfile.NamedTemporaryFile(dir=TEMP_DIR, suffix='.png', delete=False) as target:
            destination = Path(target.name)
        written = False
        try:
            execute(['convert', 'pgm:-', str(destination)],
                    stdin=b'P5\n760 %d\n255\n' % len(rows) + b''.join(rows))
            written = True
        finally:
            if not written:
                with suppress(OSError):
                    destination.unlink(missing_ok=True)
        sheets.append({'path': str(destination), 'top_to_bottom': refs.copy()})
        rows.clear()
        refs.clear()
    for name, number, preview in previews:
        if len(rows) + len(preview) + 5 > capacity:
            try:
                flush()
            except DOCUMENT_COMMAND_ERRORS:
                return sheets
        if len(sheets) >= 10:
            break
        rows.extend([b'\x55' * 760] * 5)
        rows.extend(preview)
        refs.append([name, number])
    with suppress(*DOCUMENT_COMMAND_ERRORS):
        flush()
    return sheets


def archive_circulation_page(text):
    import unicodedata
    fold = unicodedata.normalize('NFD', text.casefold())
    plain = ''.join(char for char in fold if not unicodedata.combining(char))
    return bool(re.search(r'\bluu[ \t]+hanh[ \t|]*$', plain, flags=re.M))


def archive_circulation_holds(text, rows, archives):
    """Associate a crossed circulation row with a unique filename known to the archive inventory."""
    if not archive_circulation_page(text):
        return []

    def key(name):
        return re.sub(r'[\s_-]+', '', name.casefold())

    by_key = {}
    for name in archives:
        by_key.setdefault(key(name), set()).add(name)

    def names_in(value):
        matches = re.findall(r'(?<![\w.-])([\w.-]+(?:[ \t]+\d+)?\s*\.\s*(?:tar\s*\.\s*gz|tgz|tar))(?![\w.-])',
                             value, flags=re.I)
        return set().union(*(by_key.get(key(match), ()) for match in matches))

    marks = [(mark, row) for mark, row in rows if mark in {'cross', 'tick'}]
    holds = set()
    for mark, row in marks:
        if mark != 'cross':
            continue
        candidates = names_in(row)
        if not candidates and len(marks) == 1:
            candidates = names_in(text)
        if len(candidates) == 1:
            holds.update(candidates)
    return sorted(holds)


'''
