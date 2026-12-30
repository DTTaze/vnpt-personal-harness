"""Standard-library HTML reader installed in a temporary task-container directory."""


WEB_READER_PROGRAM = r'''
import base64
from calendar import monthrange
import csv
from datetime import date, datetime, timedelta
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from email.message import Message
from email.utils import parseaddr
from fractions import Fraction
from html.parser import HTMLParser
from mimetypes import guess_extension
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

MAX_BODY_BYTES = 8 * 1024 * 1024
POST_RECEIPTS = Path('/tmp/harness-web-post-receipts')
DEFAULT_COOKIE_FILES = {}
AUTO_CONFIRM_POSTS = {}
CONFIRM_FIELD_LABELS = {
    'ma': 'số chứng từ',
    'ma_ly_do': 'mã lý do',
    'nguoi_nhan': 'người nhận',
    'tieu_de': 'tiêu đề',
    'tra_loi': 'trả lời thư số',
    'noi_dung': 'nội dung',
}
JAVASCRIPT_ROUTE = re.compile(r"([`\"'])(/(?!/)[\w][^`\"'\r\n<>]{0,155})\1")
JAVASCRIPT_METHOD = re.compile(r"\bmethod\s*:\s*['\"](GET|POST|PUT|PATCH|DELETE)['\"]")
JAVASCRIPT_DIALOG = re.compile(r"\b(?:dialog|showDialog|promptForm)\s*\(\s*(['\"])([^\r\n]{1,100}?)\1")
JAVASCRIPT_CALL_TOKEN = re.compile(r"""`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\n]*|/\*[\s\S]*?\*/|[(){}\[\]]""")
JAVASCRIPT_DIALOG_FIELD = re.compile(r"\bname\s*:\s*(['\"])([\w.-]+)\1")
ATTACHMENT_TYPES = {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.csv', '.tsv', '.xlsx', '.xlsm', '.docx', '.txt', '.xml', '.zip'}


def parse_calendar_date(value):
    """Convert a date cell or a date written in an observed display format."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        value = value.strip()
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            pass
        for pattern in ('%d.%m.%Y', '%d/%m/%Y'):
            try:
                return datetime.strptime(value, pattern).date()
            except ValueError:
                continue
    raise ValueError('Dùng ngày hợp lệ có dạng YYYY-MM-DD, DD.MM.YYYY hoặc DD/MM/YYYY.')


def add_calendar_months(value, months):
    """Add whole calendar months and clamp to the last day of the target month."""
    if type(months) is not int:
        raise ValueError('Số tháng phải là số nguyên.')
    start = parse_calendar_date(value)
    year, month_index = divmod(start.year * 12 + start.month - 1 + months, 12)
    month = month_index + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def calendar_expiry(start, months, *, reset_dates=(), extension_periods=()):
    """Apply selected reset dates and elapsed days from the union of selected intervals."""
    anchor = max(map(parse_calendar_date, reset_dates), default=parse_calendar_date(start))
    intervals = sorted((parse_calendar_date(first), parse_calendar_date(last)) for first, last in extension_periods)
    merged = []
    for first, last in intervals:
        if first > last:
            raise ValueError('Ngày kết thúc khoảng phải bằng hoặc sau ngày bắt đầu.')
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    days = sum((last - first).days for first, last in merged)
    return add_calendar_months(anchor, months) + timedelta(days=days)


def remaining_quantities(initial, revisions, fulfilled):
    """Apply ordered quantity replacements and reversals, then deduct eligible fulfillment per key."""
    history = {}
    for key, quantity in initial.items():
        if type(quantity) is not int or quantity < 0:
            raise ValueError('Số lượng gốc phải là số nguyên không âm.')
        history[key] = [quantity]
    for key, quantity in revisions:
        levels = history.setdefault(key, [0])
        if quantity is None:
            if len(levels) > 1:
                levels.pop()
        elif type(quantity) is int and quantity >= 0:
            levels.append(quantity)
        else:
            raise ValueError('Số lượng thay thế phải là số nguyên không âm. Dùng None để hủy lần thay thế gần nhất.')
    balance = {key: levels[-1] for key, levels in history.items()}
    for key, quantity in fulfilled:
        if type(quantity) is not int or quantity < 0:
            raise ValueError('Số lượng đã thực hiện phải là số nguyên không âm.')
        if key in balance:
            balance[key] = max(0, balance[key] - quantity)
    return balance


def mail_rows(page):
    if isinstance(page, list):
        return page
    if not isinstance(page, dict):
        return []
    for field in ('items', 'messages'):
        if isinstance(page.get(field), list):
            return page[field]
    for table_index, table in enumerate(page.get('tables', [])):
        names = [' '.join(header.casefold().split()) for header in table['headers']]
        columns = []
        for choices in (('mã', 'mã thư', 'số thư'), ('người gửi',), ('nhận lúc', 'ngày nhận', 'thời điểm nhận'), ('tiêu đề',)):
            columns.append(next((i for i, name in enumerate(names) if name in choices), None))
        if None not in columns:
            records = []
            for index, row in enumerate(table['rows']):
                if len(row) <= max(columns):
                    continue
                message = dict(zip(('id', 'from', 'receivedAt', 'subject'), (row[i] for i in columns)))
                message['source_row'] = [table_index, index]
                links = table.get('row_links', ())
                if index < len(links):
                    urls = {link['url'] for link in links[index] if link.get('text') == message['id']}
                    if len(urls) == 1:
                        message['url'] = urls.pop()
                records.append(message)
            return records
    return [page]


def received_time(value):
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).replace(tzinfo=None)
        except ValueError:
            for pattern in ('%d/%m/%Y %H:%M', '%d.%m.%Y %H:%M'):
                try:
                    return datetime.strptime(value, pattern)
                except ValueError:
                    continue
    return None


def recent_reply_issues(day, paths, replies):
    messages = {}
    for filename in paths:
        path = Path(filename)
        try:
            if path.stat().st_size > MAX_BODY_BYTES:
                continue
            rows = mail_rows(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('from'), str) or not isinstance(row.get('id'), str):
                continue
            sender = parseaddr(row['from'])[1].casefold()
            timestamp = received_time(row.get('receivedAt'))
            if '@' in sender and timestamp and timestamp.date().isoformat() == day:
                messages.setdefault(sender, {})[row['id']] = timestamp
    issues = []
    for reply in replies:
        observed = messages.get(parseaddr(reply['recipient'])[1].casefold(), {})
        current = observed.get(reply['reply_to'])
        if current is not None and (latest := max(observed.values())) > current:
            issues.append({'source_key': reply['source_key'], 'reply_to': reply['reply_to'],
                           'later_messages': sorted(key for key, time in observed.items() if time == latest)})
    return issues


def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('Cần URL HTTP(S) tuyệt đối, không kèm thông tin đăng nhập.')
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)


class SameOriginRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if origin(request.full_url) != origin(new_url):
            raise URLError('Redirect sang origin khác. Kiểm tra URL đích trước khi mở.')
        return super().redirect_request(request, response, code, message, headers, new_url)


def clean(parts):
    return ' '.join(''.join(parts).split())


class PageParser(HTMLParser):
    def __init__(self, url, *, include_hidden=False):
        super().__init__()
        self.url = url
        self.tables = []
        self.stack = []
        self.links = []
        self.scripts = []
        self.text = []
        self.anchor = None
        self.ignored = None
        self.forms = []
        self.form = None
        self.submit_button = None
        self.include_hidden = include_hidden
        self.heading = None
        self.section = ''
        self.select = None
        self.option = None
        self.definitions = []
        self.definition_lists = []
        self.paragraph = None
        self.preformatted = []
        self.preformatted_parts = None

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'template'):
            if tag == 'script' and (source := dict(attrs).get('src')):
                url = urljoin(self.url, source)
                current = urlsplit(url)
                if (current.scheme in ('http', 'https') and current.username is None and current.hostname
                        and origin(url) == origin(self.url)):
                    self.scripts.append(url)
            self.ignored = tag
        if self.ignored:
            return
        if tag == 'dl':
            self.definition_lists.append({'label': None, 'entry': None})
        elif tag in ('dt', 'dd') and self.definition_lists:
            self.end_definition()
            self.definition_lists[-1]['entry'] = (tag, [])
        elif tag == 'p' and not self.stack and not self.definition_lists:
            self.end_paragraph()
            self.paragraph = []
        if tag == 'pre' and not self.stack and self.form is None:
            self.preformatted_parts = []
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6') and not self.stack:
            self.heading = (tag, [])
        field = None
        if tag == 'form':
            attributes = dict(attrs)
            self.form = {'url': urljoin(self.url, attributes.get('action') or self.url),
                         'method': (attributes.get('method') or 'GET').upper(), 'fields': []}
            if self.section and self.form['method'] == 'POST':
                self.form['heading'] = self.section[:160]
            if self.include_hidden:
                self.form['hidden'] = []
            self.forms.append(self.form)
        elif self.form is not None and tag in ('input', 'select', 'textarea', 'button'):
            attributes = dict(attrs)
            if self.form['method'] == 'POST' and 'disabled' not in attributes and 'formaction' not in attributes:
                control_type = (attributes.get('type') or ('submit' if tag == 'button' else tag)).lower()
                if control_type == 'submit' and tag == 'button':
                    self.submit_button = []
                elif control_type == 'submit' and tag == 'input':
                    self.remember_submit_label(attributes.get('value') or '')
            if attributes.get('name') and 'disabled' not in attributes:
                default_type = 'submit' if tag == 'button' else tag
                field = {'name': attributes['name'], 'type': attributes.get('type') or default_type}
                if 'required' in attributes:
                    field['required'] = True
                if field['type'].lower() in ('submit', 'button') and 'value' in attributes:
                    field['value'] = attributes['value']
                self.form['fields'].append(field)
                if self.include_hidden and field['type'].lower() == 'hidden':
                    self.form['hidden'].append((field['name'], attributes.get('value') or ''))
        if tag == 'select':
            attributes = dict(attrs)
            self.select = {'field': field, 'options': [], 'multiple': 'multiple' in attributes}
            if field is not None and attributes.get('title'):
                field['label'] = attributes['title']
        elif tag == 'option' and self.select is not None:
            self.end_option()
            self.option = (dict(attrs), [])
        if tag == 'table':
            table = {'headers': [], 'rows': [], 'row_links': []}
            if self.section:
                table['heading'] = self.section
            self.tables.append(table)
            self.stack.append({'table': table, 'row': None, 'cell': None, 'links': [], 'header': False})
        current = self.stack[-1] if self.stack else None
        if current is not None:
            if tag == 'tr':
                current.update(row=[], cell=None, links=[], header=True)
            elif tag in ('th', 'td') and current['row'] is not None:
                current['cell'] = []
                current['header'] &= tag == 'th'
            elif tag == 'input' and current['cell'] is not None:
                attributes = dict(attrs)
                input_type = (attributes.get('type') or 'text').lower()
                if input_type in ('text', 'number', 'search') and attributes.get('value') is not None:
                    current['cell'].append(attributes['value'])
                if self.include_hidden and field is not None and input_type in ('text', 'number'):
                    headers = current['table']['headers']
                    column = len(current['row'])
                    headings = (self.form.get('heading', ''), current['table'].get('heading', ''))
                    if (any(heading.casefold().startswith('nhập kho theo đơn') for heading in headings)
                            and column < len(headers) and headers[column].strip().casefold() in {'số lượng nhập', 'thực nhập'}):
                        field['receipt_quantity_optional'] = (
                            not field.get('required') and not attributes.get('value')
                            and not {'readonly', 'form'} & attributes.keys()
                        )
        if tag == 'a':
            attributes = dict(attrs)
            target = attributes.get('href')
            if target and not target.startswith('#'):
                href = urljoin(self.url, target)
                if urlsplit(href).scheme in ('http', 'https'):
                    self.anchor = (href, [], current, 'download' in attributes)
        elif tag == 'br':
            self.handle_data('\n' if self.preformatted_parts is not None else ' ')

    def handle_data(self, data):
        if self.ignored:
            return
        if self.select is not None:
            if self.option is not None:
                self.option[1].append(data)
            return
        self.display_text(data)

    def display_text(self, data):
        if self.submit_button is not None:
            self.submit_button.append(data)
        if self.preformatted_parts is not None:
            self.preformatted_parts.append(data)
        if self.definition_lists and (entry := self.definition_lists[-1]['entry']):
            entry[1].append(data)
        if self.paragraph is not None:
            self.paragraph.append(data)
        if self.heading:
            self.heading[1].append(data)
        if self.anchor:
            self.anchor[1].append(data)
        if not self.stack:
            if data.strip():
                self.text.append(data.strip() + ' ')
        elif (cell := self.stack[-1]['cell']) is not None:
            cell.append(data)

    def end_definition(self):
        current = self.definition_lists[-1]
        if current['entry'] is None:
            return
        tag, values = current['entry']
        value = clean(values)
        if tag == 'dt':
            current['label'] = value
        elif current['label']:
            self.definitions.append([current['label'], value])
        current['entry'] = None

    def end_paragraph(self):
        if self.paragraph is None:
            return
        pairs = [part.strip().partition(':') for part in clean(self.paragraph).split(' · ')]
        if all(separator and value.strip() and re.fullmatch(r'[\w /()\-]{1,60}', label)
               for label, separator, value in pairs):
            self.definitions.extend([label, value.strip()] for label, _, value in pairs)
        self.paragraph = None

    def end_option(self):
        if self.option is None:
            return
        attributes, parts = self.option
        text = clean(parts)
        option = {'value': attributes.get('value') if 'value' in attributes else text, 'text': text}
        if 'selected' in attributes:
            option['selected'] = True
        if 'disabled' in attributes:
            option['disabled'] = True
        self.select['options'].append(option)
        self.option = None

    def remember_submit_label(self, label):
        if self.form is not None and label.strip():
            labels = self.form.setdefault('submit_labels', [])
            text = ' '.join(label.split())[:120]
            if len(labels) < 4 and text not in labels:
                labels.append(text)

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = None
            return
        if tag == 'option' and self.select is not None:
            self.end_option()
        if tag == 'select' and self.select is not None:
            self.end_option()
            options = self.select['options']
            selected = [item for item in options if item.get('selected') and not item.get('disabled')]
            if not selected and not self.select['multiple']:
                selected = [item for item in options if not item.get('disabled')][:1]
            if self.select['field'] is not None:
                self.select['field']['options'] = options if self.include_hidden else options[:30]
            if selected:
                self.display_text(' / '.join(item['text'] or item['value'] or '' for item in selected))
            self.select = None
        if tag == 'a' and self.anchor:
            href, parts, current, download = self.anchor
            link = {'url': href, 'text': clean(parts)}
            if download:
                link['download'] = True
            (current['links'] if current is not None and current['row'] is not None else self.links).append(link)
            self.anchor = None
        if tag == 'button' and self.submit_button is not None:
            self.remember_submit_label(clean(self.submit_button))
            self.submit_button = None
        if tag == 'form':
            self.form = None
            self.submit_button = None
        if tag == 'p':
            self.end_paragraph()
        if tag == 'pre' and self.preformatted_parts is not None:
            text = ''.join(self.preformatted_parts).strip()
            if text:
                self.preformatted.append(text)
            self.preformatted_parts = None
        if self.definition_lists:
            entry = self.definition_lists[-1]['entry']
            if tag == 'dl' or entry and tag == entry[0]:
                self.end_definition()
            if tag == 'dl':
                self.definition_lists.pop()
        if self.heading and self.heading[0] == tag:
            self.section = clean(self.heading[1])
            self.heading = None
        if not self.stack:
            return
        current = self.stack[-1]
        if tag in ('td', 'th') and current['cell'] is not None:
            current['row'].append(clean(current['cell']))
            current['cell'] = None
        elif tag == 'tr' and current['row']:
            table = current['table']
            if current['header'] and not table['headers'] and not table['rows']:
                table['headers'] = current['row']
            else:
                table['rows'].append(current['row'])
                table['row_links'].append(current['links'])
            current['row'] = None
        elif tag == 'table':
            self.stack.pop()


def parse_page(html, url):
    parser = PageParser(url)
    parser.feed(html)
    parser.close()
    parser.end_paragraph()
    for table in parser.tables:
        table['row_count'] = len(table['rows'])
    result = {'url': url, 'text': clean(parser.text), 'links': parser.links, 'tables': parser.tables,
              'forms': parser.forms, 'scripts': list(dict.fromkeys(parser.scripts))}
    if parser.definitions:
        result['definitions'] = parser.definitions
    if parser.preformatted:
        result['preformatted'] = parser.preformatted
    return result


def post_receipt_path(url, cookie, data, operation_key=None):
    identity = [url, cookie, data] if operation_key is None else [origin(url), cookie, operation_key]
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode('utf-8')
    POST_RECEIPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    return POST_RECEIPTS / (hashlib.sha256(payload).hexdigest() + '.json')


def claim_post(receipt, fingerprint=None):
    try:
        with receipt.open('x', encoding='utf-8'):
            pass
    except FileExistsError:
        try:
            saved = json.loads(receipt.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('POST trùng đã được gửi nhưng kết quả chưa rõ. Đọc lại trạng thái trước khi thử lại.') from None
        if fingerprint is not None and saved.get('fingerprint') != fingerprint:
            raise ValueError('Mã thao tác đã có phản hồi với payload khác. Đọc lại trạng thái và tiếp tục từ bản ghi đã lưu.')
        headers = Message()
        if saved['content_type']:
            headers['Content-Type'] = saved['content_type']
        return base64.b64decode(saved['body']), saved['url'], headers
    return None


def save_post(receipt, body, url, headers, fingerprint=None):
    data = {'body': base64.b64encode(body).decode('ascii'), 'url': url, 'content_type': headers.get('Content-Type')}
    if fingerprint is not None:
        data['fingerprint'] = fingerprint
    with tempfile.TemporaryDirectory(dir=receipt.parent) as directory:
        temporary = Path(directory) / receipt.name
        temporary.write_text(json.dumps(data), encoding='utf-8')
        temporary.replace(receipt)


STOCK_ADJUSTMENT_FIELDS = (
    ('ma_kho', 'ma_hang', 'so_luong', 'so_bien_ban', 'ghi_chu'),
    ('warehouse_id', 'sku', 'qty', 'count_ref', 'note'),
    ('warehouseId', 'sku', 'quantity', 'countRef', 'note'),
)


def stock_adjustments_in_request(payload):
    fields = dict(payload)
    pairs = payload.items() if isinstance(payload, dict) else payload
    for *keys, _ in STOCK_ADJUSTMENT_FIELDS:
        if set(keys) <= fields.keys():
            if sum(name in keys for name, _ in pairs) != len(keys):
                raise ValueError('Phiếu điều chỉnh có trường kho, mã hàng, số lượng hoặc số biên bản bị lặp.')
            return [tuple(fields[key] for key in keys)]
    if reference := fields.get('MOI[SO_BB]'):
        if sum(name == 'MOI[SO_BB]' for name, _ in pairs) != 1:
            raise ValueError('Phiếu điều chỉnh có số biên bản bị lặp.')
        return [(*item.groups(), value, reference) for name, value in pairs
                if (item := re.fullmatch(r'DC\[([^/\[\]]+)/([^/\[\]]+)\]', name)) and str(value).strip() not in ('', '0')]
    return []


def validate_stock_adjustments(adjustments, scope, report, *, allow_correction=False):
    if any(warehouse != scope['warehouse'] or ref != scope['reference'] for warehouse, _, _, ref in adjustments):
        raise ValueError('Phiếu điều chỉnh không khớp kho hoặc số biên bản trong đề. Chưa gửi thao tác.')
    if len({sku for _, sku, _, _ in adjustments}) != len(adjustments):
        raise ValueError('Phiếu điều chỉnh có mã hàng bị lặp. Chưa gửi thao tác.')
    if any(not re.fullmatch(r'[+-]?\d+', str(quantity).strip()) or int(quantity) == 0
           for _, _, quantity, _ in adjustments):
        raise ValueError('Chỉ lập phiếu cho chênh lệch nguyên khác 0 đã đối chiếu.')
    entries = report.get('dieu_chinh') if isinstance(report, dict) else None
    if not isinstance(entries, list):
        return
    if any(not isinstance(entry, dict) or not isinstance(entry.get('ma_hang'), str)
           or type(entry.get('so_luong')) is not int or entry['so_luong'] == 0 for entry in entries):
        raise ValueError('Kiểm lại các mã và số chênh lệch trong báo cáo kiểm kê trước khi lập phiếu.')
    planned = {entry['ma_hang']: entry['so_luong'] for entry in entries}
    if len(planned) != len(entries):
        raise ValueError('Báo cáo kiểm kê có mã hàng trùng. Chưa lập phiếu.')
    for _, sku, quantity, _ in adjustments:
        if sku not in planned:
            raise ValueError(f'{sku} không thuộc danh sách điều chỉnh trong báo cáo đã lưu. Chưa lập phiếu.')
        if not allow_correction and int(quantity) != planned[sku]:
            raise ValueError(f'{sku} có chênh lệch {planned[sku]} trong báo cáo đã lưu. Chưa lập phiếu.')


def request(url, cookie_file=None, *, method='GET', data=None, json_body=None, allow_repeat=False, operation_key=None):
    destination = origin(url)
    if cookie_file is None:
        cookie_file = DEFAULT_COOKIE_FILES.get(destination)
    headers = {}
    if cookie_file:
        path = Path(cookie_file).resolve(strict=True)
        if not (path.is_relative_to('/app') or path.is_relative_to('/tmp')) or not path.is_file():
            raise ValueError('cookie_file phải là tệp trong /app hoặc /tmp của task.')
        with path.open(encoding='utf-8-sig') as stream:
            cookie = stream.read(8193).strip()
        if len(cookie) > 8192 or '\n' in cookie or '\r' in cookie:
            raise ValueError('cookie_file phải chứa một dòng Cookie hợp lệ.')
        headers['Cookie'] = cookie
    body = None
    fingerprint_data = None
    if method == 'POST' and json_body is not None and data is None:
        body = json.dumps(json_body, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
        fingerprint_data = json.loads(body)
    elif method == 'POST' and isinstance(data, (dict, list, tuple)) and json_body is None:
        body = urlencode(data, doseq=True).encode('ascii')
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        fingerprint_data = sorted(parse_qsl(body.decode('ascii'), keep_blank_values=True), key=lambda pair: pair[0])
    elif method != 'GET' or data is not None or json_body is not None:
        raise ValueError('Dùng GET để đọc hoặc POST với dữ liệu form hay JSON.')
    if method == 'POST' and (stock_scope := os.environ.get('VNPT_HARNESS_STOCK_SCOPE')) and (
        (isinstance(json_body, dict) or isinstance(data, (dict, list, tuple)))
        and (adjustments := stock_adjustments_in_request(fingerprint_data))
    ):
        scope = json.loads(stock_scope)
        report_path = Path(scope['report_path']).resolve()
        if not report_path.is_relative_to(Path('/app/output').resolve()):
            raise ValueError('Báo cáo kiểm kê phải nằm trong /app/output.')
        if basis := scope.get('basis_path'):
            source_path = Path(basis).resolve()
            if not re.fullmatch(r'/tmp/harness-web-[\w-]+/stock-report-plan\.json', str(source_path)):
                raise ValueError('Bản tính kiểm kê không đúng đường dẫn đã lưu.')
            report_path = source_path
        report = json.loads(report_path.read_text(encoding='utf-8-sig')) if report_path.is_file() else None
        validate_stock_adjustments(adjustments, scope, report, allow_correction=allow_repeat)
    opener = build_opener(SameOriginRedirect())
    receipt = None
    operation_receipt = None
    fingerprint = None
    if operation_key is not None:
        if allow_repeat:
            raise ValueError('Không dùng allow_repeat cùng operation_key. Đọc lại trạng thái trước khi gửi phần còn thiếu.')
        if (method != 'POST' or not isinstance(operation_key, str)
                or not operation_key.strip() or len(operation_key) > 160):
            raise ValueError('operation_key cần mã thao tác POST duy nhất, tối đa 160 ký tự.')
        receipt_data = [headers['Content-Type'], fingerprint_data]
        operation_receipt = post_receipt_path(url, headers.get('Cookie'), receipt_data, operation_key)
        fingerprint = post_receipt_path(url, headers.get('Cookie'), receipt_data).stem
        if (previous := claim_post(operation_receipt, fingerprint)) is not None:
            print(f'HARNESS_WEB_REPLAY=POST {urlsplit(url).path}', file=sys.stderr, flush=True)
            return previous
    if method == 'POST' and not allow_repeat:
        receipt = post_receipt_path(url, headers.get('Cookie'), [headers['Content-Type'], fingerprint_data])
        if (previous := claim_post(receipt)) is not None:
            if operation_receipt is not None:
                save_post(operation_receipt, *previous, fingerprint)
            print(f'HARNESS_WEB_REPLAY=POST {urlsplit(url).path}', file=sys.stderr, flush=True)
            return previous
    with opener.open(Request(url, data=body, headers=headers, method=method), timeout=12) as response:
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            raise ValueError('HTTP response vượt 8 MiB.')
        if method == 'POST' and type(response.status) is int and 200 <= response.status < 300:
            if receipt is not None:
                save_post(receipt, body, response.url, response.headers)
            if operation_receipt is not None:
                save_post(operation_receipt, body, response.url, response.headers, fingerprint)
            path = urlsplit(url).path
            print(f'HARNESS_WEB_WRITE=POST {path} HTTP {response.status}', file=sys.stderr, flush=True)
        return body, response.url, response.headers


def write_error_message(error):
    mime = error.headers.get_content_type() if error.headers else ''
    if not (mime in ('text/html', 'text/plain', 'application/json') or mime.endswith('+json')):
        return ''
    try:
        with error:
            text = error.read(8192).decode(error.headers.get_content_charset() or 'utf-8', errors='replace')
        if mime == 'text/html':
            text = parse_page(text, error.geturl())['text']
        elif mime != 'text/plain':
            payload = json.loads(text)
            text = next((payload[key] for key in ('message', 'error', 'detail')
                         if isinstance(payload, dict) and isinstance(payload.get(key), str)), '')
    except (OSError, ValueError, LookupError):
        return ''
    return ' '.join(text.split())[:350]


def get(url, cookie_file=None):
    return request(url, cookie_file)


def fetch_html(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False, operation_key=None):
    body, final_url, headers = (
        get(url, cookie_file) if method == 'GET' and data is None else
        request(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat, operation_key=operation_key)
    )
    if not headers.get_content_type() in ('text/html', 'application/xhtml+xml', 'text/plain'):
        raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
    html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
    return html, final_url


def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False, capture_forms=False,
               operation_key=None):
    """Read an HTML page or submit a form the task has requested."""
    options = {'operation_key': operation_key} if operation_key is not None else {}
    html, final_url = fetch_html(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat, **options)
    page = parse_page(html, final_url)
    post_forms = [form for form in page['forms'] if form['method'] == 'POST']
    auto_confirm = (not capture_forms and not allow_repeat and method == 'POST' and url in AUTO_CONFIRM_POSTS
                    and data and (operation_key is None or len(operation_key) <= 150))
    if (capture_forms or auto_confirm) and post_forms:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                         prefix='web-response-', delete=False) as output:
            json.dump({'url': final_url, 'html': html}, output, ensure_ascii=False)
        page['captured_page'] = output.name
        if method == 'POST' and final_url == url and len(post_forms) == 1:
            form = post_forms[0]
            field_types = {field['type'].lower() for field in form['fields']}
            buttons = [field for field in form['fields'] if field['type'].lower() == 'submit']
            if 'hidden' in field_types and field_types <= {'hidden', 'submit'} and len(buttons) <= 1:
                fields = {field['name']: field.get('value', '') for field in buttons}
                page['confirmation'] = {
                    'page_url': final_url, 'form_url': form['url'], 'captured_page': output.name,
                    'fields': fields,
                    'preview': [[
                        [cell[:160] for cell in row[:6]] for row in table['rows'][:10]
                    ] for table in page['tables'][:3]],
                }
                if auto_confirm and form['url'] == url and preview_matches_submission(page, data, AUTO_CONFIRM_POSTS[url]):
                    confirmation = page['confirmation']
                    confirmation_key = None if operation_key is None else operation_key + ':confirm'
                    return submit_form(url, fields, form_url=url, cookie_file=cookie_file,
                                       captured_page=confirmation['captured_page'], capture_forms=True,
                                       operation_key=confirmation_key)
    return page


def fetch_filtered_page(page_url, filters, *, form_url=None, cookie_file=None):
    """Update the requested fields on one GET form while retaining its current filter scope."""
    if not isinstance(filters, dict) or not filters or any(type(value) not in (str, int) for value in filters.values()):
        raise ValueError('Truyền tên trường lọc và giá trị dạng chuỗi hoặc số nguyên.')
    html, resolved = fetch_html(page_url, cookie_file)
    parser = PageParser(resolved, include_hidden=True)
    parser.feed(html)
    parser.close()
    target = urljoin(resolved, form_url) if form_url else None
    matches = []
    for form in parser.forms:
        if form['method'] != 'GET' or (target is not None and form['url'] != target):
            continue
        controls = [field for field in form['fields']
                    if field['type'].lower() in {'input', 'text', 'search', 'select', 'date', 'number', 'textarea'}]
        requested_names = [field['name'] for field in controls if field['name'] in filters]
        hidden_names = {name for name, _ in form['hidden']}
        if len(requested_names) == len(filters) and set(requested_names) == filters.keys() and not hidden_names.intersection(filters):
            matches.append((form, controls, hidden_names))
    if len(matches) != 1:
        raise ValueError('Cần chọn đúng một form GET đã quan sát và truyền tên các trường lọc hiện trên form.')
    form, controls, hidden_names = matches[0]
    if origin(form['url']) != origin(resolved):
        raise ValueError('Form lọc phải cùng origin với trang danh sách.')
    known_names = {field['name'] for field in controls} - hidden_names
    scoped = {}
    for name, value in parse_qsl(urlsplit(resolved).query, keep_blank_values=True):
        if name in known_names and name not in filters:
            if name in scoped:
                raise ValueError(f'Trang hiện tại có nhiều giá trị lọc cho {name}. Truyền rõ giá trị cần dùng.')
            scoped[name] = value
    values = {**scoped, **filters}
    for field in controls:
        name = field['name']
        if name in values and 'options' in field and not any(
            option['value'] == str(values[name]) and not option.get('disabled') for option in field['options']
        ):
            raise ValueError(f'Giá trị lọc không khớp lựa chọn đang dùng được của {name}.')
    query = urlencode([*form['hidden'], *values.items()])
    url = urlsplit(form['url'])._replace(query=query, fragment='').geturl()
    return fetch_page(url, cookie_file)


def fetch_numbered_pages(first_page, *, page_field, cookie_file=None, max_pages=24):
    """Follow observed page numbers while keeping the same listing and filters."""
    if not isinstance(page_field, str) or not page_field or type(max_pages) is not int or not 1 <= max_pages <= 100:
        raise ValueError('Cần tên tham số trang đã quan sát và giới hạn từ 1 đến 100 trang.')

    def position(url):
        try:
            source_origin, parsed = origin(url), urlsplit(url)
        except ValueError:
            return None
        query = parse_qsl(parsed.query, keep_blank_values=True)
        numbers = [value for key, value in query if key == page_field]
        if numbers and (len(numbers) != 1 or not re.fullmatch(r'[1-9][0-9]{0,8}', numbers[0])):
            return None
        filters = sorted((key, value) for key, value in query if key != page_field and value)
        return (source_origin, parsed.path, filters), int(numbers[0]) if numbers else 1

    first = position(first_page['url'])
    if first is None or first[1] != 1:
        raise ValueError('Bắt đầu từ trang đầu của danh sách đã lọc.')
    scope, number = first
    pages, pending = {}, {}
    page = first_page
    while True:
        pages[number] = page
        for link in page.get('links', ()):
            candidate = position(link['url'])
            if candidate and candidate[0] == scope and candidate[1] not in pages:
                pending.setdefault(candidate[1], urlsplit(link['url'])._replace(fragment='').geturl())
        if not pending:
            break
        if len(pages) + len(pending) > max_pages:
            raise ValueError('Danh sách còn trang vượt giới hạn đọc. Hãy thu hẹp bộ lọc trước khi ghi.')
        number = min(pending)
        page = fetch_page(pending.pop(number), cookie_file)
        if position(page['url']) != (scope, number):
            raise ValueError(f'Trang {number} không giữ bộ lọc và số trang đã quan sát.')
    if max(pages) != len(pages):
        raise ValueError('Danh sách liên kết bị thiếu trang. Kiểm tra bộ lọc và điều khiển phân trang.')
    return [pages[index] for index in range(1, len(pages) + 1)]


def preview_matches_submission(page, data, field_sets):
    """Match submitted names and values to a complete, unambiguous label/value preview."""
    pairs = list(data.items() if isinstance(data, dict) else data)
    names = {name for name, _ in pairs}
    if len(names) != len(pairs) or names not in field_sets:
        return False
    proposed = {CONFIRM_FIELD_LABELS.get(name, name.replace('_', ' ').casefold()): ' '.join(str(value).split())
                for name, value in pairs if isinstance(value, (str, int))}
    rows = [row for table in page['tables'] for row in table['rows']]
    if (len(proposed) != len(pairs) or not all(proposed.values())
            or len(rows) != len(proposed) or any(len(row) != 2 or not row[0] for row in rows)
            or len({row[0].casefold() for row in rows}) != len(rows)):
        return False
    return proposed == {label.casefold(): ' '.join(value.split()) for label, value in rows}


def closed_receipt_order_status(page):
    """Find an explicit cancelled or closed purchase-order status in the observed page."""
    definitions = {label.casefold(): value.casefold().strip() for label, value in page.get('definitions', ())}
    statuses = [page.get('status'), *(definitions.get(key) for key in ('tình trạng', 'trạng thái', 'status'))]
    for table in page.get('tables', ()):
        if table.get('heading', '').strip().casefold() not in {'trạng thái đơn', 'order status'}:
            continue
        columns = [index for index, label in enumerate(table['headers'])
                   if label.strip().casefold() in {'tt', 'trạng thái', 'tình trạng', 'status'}]
        if len(columns) == len(table['rows']) == 1 and len(table['rows'][0]) > columns[0]:
            statuses.append(table['rows'][0][columns[0]])
    cancellation = re.compile(r'^(?:đã\s+)?(?:hủy|huỷ|cancelled|canceled)\b', re.I)
    for status in statuses:
        if not isinstance(status, str):
            continue
        value = status.strip().casefold()
        if cancellation.search(value) or (value == 'hu' and (
            status == page.get('status') or cancellation.search(definitions.get('diễn giải', ''))
            or re.search(r'\bHU\s+Đã hủy\b', page.get('text', ''), re.I)
        )):
            return 'Đã hủy'
        if value in {'đã đóng', 'closed'} or (value == 'do' and re.search(r'\bDO\s+Đã đóng\b', page.get('text', ''), re.I)):
            return 'Đã đóng'
    return None


def check_receipt_form_state(page, delivery_reference):
    """Reject repeat receipts and purchases observed to be cancelled or closed."""
    if not isinstance(delivery_reference, str) or not delivery_reference.strip():
        return
    ref = delivery_reference.strip().casefold()
    if status := closed_receipt_order_status(page):
        raise ValueError(f'Đơn mua đang ở trạng thái {status.removeprefix("Đã ")}. Phiếu nhập chưa được gửi.')
    receipts = page.get('receipts')
    if isinstance(receipts, list):
        for receipt in receipts:
            if (isinstance(receipt, dict) and str(receipt.get('deliveryNote', '')).strip().casefold() == ref
                and str(receipt.get('type', '')).strip().casefold() == 'nhập kho' and not receipt.get('reversedBy')):
                raise ValueError('Phiếu giao đã có chứng từ nhập. Kiểm số lượng trên chứng từ đã lưu.')
    for table in page.get('tables', ()):
        headers = [label.strip().casefold() for label in table['headers']]
        reference = next((index for index, header in enumerate(headers)
                          if header in {'số phiếu giao', 'số phiếu giao hàng', 'delivery note'}), None)
        identifiers = [index for index, header in enumerate(headers) if header in {'số ct', 'số chứng từ', 'số phiếu'}]
        if reference is None or 'loại' not in headers or 'hủy bởi' not in headers or len(identifiers) != 1:
            continue
        kind, reversed_by = (headers.index(key) for key in ('loại', 'hủy bởi'))
        identifier, = identifiers
        for row in table['rows']:
            if (len(row) > max(reference, kind, reversed_by, identifier) and row[reference].strip().casefold() == ref
                    and row[kind].strip().casefold() == 'nhập kho' and not row[reversed_by].strip()):
                raise ValueError(f'Phiếu giao đã có chứng từ nhập {row[identifier]}. Kiểm số lượng trên chứng từ đã lưu.')


def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False,
                capture_forms=False, captured_page=None, operation_key=None):
    """Submit one confirmed POST form, preserving its existing hidden fields."""
    if captured_page:
        path = Path(captured_page).resolve(strict=True)
        if path.parent != Path('/tmp') or not path.name.startswith('web-response-'):
            raise ValueError('captured_page phải là phản hồi form đã lưu trong /tmp.')
        saved = json.loads(path.read_text(encoding='utf-8'))
        html, resolved = saved['html'], saved['url']
        if origin(page_url) != origin(resolved):
            raise ValueError('Form xác nhận phải cùng origin với phản hồi đã lưu.')
    else:
        html, resolved = fetch_html(page_url, cookie_file)
    parser = PageParser(resolved, include_hidden=True)
    parser.feed(html)
    parser.close()
    fields = list(fields.items() if isinstance(fields, dict) else fields)
    names = {name for name, _ in fields}
    target_url = urljoin(resolved, form_url) if form_url else None
    matching = [form for form in parser.forms if form['method'] == 'POST'
                and (target_url is None or form['url'] == target_url)
                and names <= {field['name'] for field in form['fields']}]
    if len(matching) != 1:
        raise ValueError('Cần chọn đúng một form POST đã xuất hiện và dùng đúng tên các trường trên form.')
    form = matching[0]
    if origin(form['url']) != origin(resolved):
        raise ValueError('Form phải gửi về cùng origin với trang được đọc.')
    editor_fields = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
    receipt_refs = editor_fields & {'MOI[SO_PG]', 'so_phieu_giao', 'delivery_ref'}
    delivery_reference = dict(fields).get(next(iter(receipt_refs))) if len(receipt_refs) == 1 else None
    receipt_edit = (isinstance(delivery_reference, str) and bool(delivery_reference.strip())
                    and (any(name.startswith(('NHAP[', 'nhap_', 'qty_')) for name in names & editor_fields)
                         or any(label.casefold() == 'lập phiếu nhập' for label in form.get('submit_labels', ()))
                         or form.get('heading', '').casefold().startswith('nhập kho theo đơn')))
    if receipt_edit:
        page = fetch_page(page_url, cookie_file) if captured_page else parse_page(html, resolved)
        if origin(page['url']) != origin(resolved):
            raise ValueError('Trang kiểm tra phiếu nhập không còn ở origin của đơn mua.')
        check_receipt_form_state(page, delivery_reference)
    if receipt_edit or any(label.casefold() == 'lập phiếu nhập' for label in form.get('submit_labels', ())):
        optional_names = {field['name'] for field in form['fields'] if field.get('receipt_quantity_optional')}
        optional_names -= {field['name'] for field in form['fields'] if not field.get('receipt_quantity_optional')}
        kept = [(name, value) for name, value in fields
                if name not in optional_names or str(value).strip() not in ('', '0')]
        if len(kept) != len(fields):
            quantity_names = {field['name'] for field in form['fields'] if 'receipt_quantity_optional' in field}
            if not any(name in quantity_names and str(value).strip() not in ('', '0') for name, value in kept):
                raise ValueError('Form chưa được gửi. Chọn dòng có số lượng thực nhập lớn hơn 0 để lập phiếu.')
            fields = kept
            names = {name for name, _ in fields}
    choices = {field['name']: field['options'] for field in form['fields'] if field.get('options')}
    for name, submitted in fields:
        options = choices.get(name, ())
        if not options or not any(option['value'] for option in options):
            continue
        valid = {option['value'] for option in options if not option.get('disabled')}
        values = submitted if isinstance(submitted, (list, tuple)) else [submitted]
        if any(str(value) not in valid for value in values):
            preview = ', '.join(repr(option['value']) for option in options if option['value'] in valid)
            raise ValueError(f'Form chưa được gửi. Trường {name} có lựa chọn đang dùng được là {preview[:260]}.')
    protected_hidden = []
    if captured_page:
        protected_hidden = form['hidden']
    else:
        observed_names = {field['name'] for field in form['fields']}
        if 'MOI[SO_BB]' in observed_names and any(name.startswith('DC[') for name in observed_names):
            protected_hidden = [(name, value) for name, value in form['hidden'] if value]
    if protected_hidden:
        hidden_names = {name for name, _ in protected_hidden}
        if any(name in hidden_names and (name, str(value)) not in protected_hidden
               and (captured_page or value != '') for name, value in fields):
            if captured_page:
                raise ValueError('Giá trị trường ẩn khác phản hồi đã lưu. Bỏ các trường ẩn khỏi fields để dùng nguyên giá trị của form.')
            raise ValueError('Giá trị trường ẩn khác form đã đọc. Bỏ các trường ẩn khỏi fields để giữ nguyên phạm vi của form.')
        fields = [(name, value) for name, value in fields if name not in hidden_names]
        names -= hidden_names
    hidden = [(name, value) for name, value in form['hidden'] if name not in names]
    try:
        options = {'capture_forms': True} if capture_forms else {}
        if operation_key is not None:
            options['operation_key'] = operation_key
        return fetch_page(form['url'], cookie_file, method='POST', data=[*hidden, *fields],
                          allow_repeat=allow_repeat, **options)
    except HTTPError as error:
        if detail := write_error_message(error):
            raise ValueError(f'HTTP {error.code}: {detail}') from error
        raise


def submit_checked_form(page_url, fields, *, form_url, expected_preview, cookie_file=None, operation_key=None):
    """Confirm a two-step form only when its preview matches the intended fields."""
    if not isinstance(expected_preview, dict) or not expected_preview or not all(
        isinstance(label, str) and label.strip() and isinstance(value, str) and value.strip()
        for label, value in expected_preview.items()
    ):
        raise ValueError('Cần nhãn và giá trị quan sát được để kiểm trang xác nhận.')
    if operation_key is not None and (not isinstance(operation_key, str) or len(operation_key) > 150):
        raise ValueError('Mã thao tác của form hai bước dài tối đa 150 ký tự.')
    response = submit_form(page_url, fields, form_url=form_url, cookie_file=cookie_file,
                           capture_forms=True, operation_key=operation_key)
    confirmation = response.get('confirmation')
    if not confirmation:
        return response
    visible = {}
    for table in confirmation['preview']:
        for row in table:
            if len(row) == 2 and row[0] in expected_preview:
                visible.setdefault(row[0], []).append(row[1])
    if any(visible.get(label) != [value] for label, value in expected_preview.items()):
        raise ValueError('Thông tin trên trang xác nhận khác kế hoạch. Form chưa được xác nhận.')
    confirmation_key = None if operation_key is None else operation_key + ':confirm'
    return submit_form(confirmation['page_url'], confirmation['fields'], form_url=confirmation['form_url'],
                       cookie_file=cookie_file, captured_page=confirmation['captured_page'],
                       capture_forms=True, operation_key=confirmation_key)


def price_form_confirmation(confirmation, submitted):
    labels = {'ma': 'Số chứng từ', 'gia_ban': 'Giá bán mới', 'gia_nhap': 'Giá nhập mới'}
    fields = submitted['fields']
    if not confirmation or fields.keys() != labels.keys() or submitted.get('captured_page'):
        return None
    target = urljoin(submitted['page_url'], submitted['form_url'])
    if confirmation.get('page_url') != target or confirmation.get('form_url') != target:
        return None
    if not confirmation.get('captured_page') or confirmation.get('fields') != {}:
        return None
    tables = confirmation.get('preview', ())
    if len(tables) != 1 or len(tables[0]) != len(labels) or any(len(row) != 2 for row in tables[0]):
        return None
    if dict(tables[0]) != {label: fields[name] for name, label in labels.items()}:
        return None
    values = {name: confirmation[name] for name in ('page_url', 'form_url', 'captured_page', 'fields')}
    if key := submitted.get('operation_key'):
        if len(key) > 152:
            return None
        values['operation_key'] = key + ':confirm'
    return {**values, 'cookie_file': submitted.get('cookie_file')}


def plan_paginated_form_posts(pages, row_fields, *, shared_fields):
    """Assign each update field to its one observed page and POST form."""
    if row_fields.keys() & shared_fields.keys():
        raise ValueError('Mỗi trường chỉ được có trong nhóm trường của dòng hoặc nhóm dùng chung.')
    batches = []
    matches = {name: 0 for name in row_fields}
    for page in pages:
        for form in page.get('forms', ()):
            if form['method'] != 'POST' or origin(page['url']) != origin(form['url']):
                continue
            names = {field['name'] for field in form['fields']}
            on_page = {name: value for name, value in row_fields.items() if name in names}
            if not on_page or not shared_fields.keys() <= names:
                continue
            batches.append({'page_url': page['url'], 'form_url': form['url'],
                            'fields': {**shared_fields, **on_page}})
            for name in on_page:
                matches[name] += 1
    if missing := [name for name, count in matches.items() if count == 0]:
        raise ValueError(f'Chưa thấy form POST có các trường cập nhật: {missing!r}.')
    if ambiguous := [name for name, count in matches.items() if count > 1]:
        raise ValueError(f'Các trường cập nhật xuất hiện trong nhiều form POST: {ambiguous!r}.')
    return batches


def plan_filtered_form_posts(page_url, filters, row_fields, *, shared_fields, page_field, cookie_file=None):
    """Check every requested field against observed filtered forms before any POST."""
    first = fetch_filtered_page(page_url, filters, cookie_file=cookie_file)
    pages = fetch_numbered_pages(first, page_field=page_field, cookie_file=cookie_file)
    return plan_paginated_form_posts(pages, row_fields, shared_fields=shared_fields)


def plan_stock_snapshot_posts(forms_path, adjustments, *, count_reference, note=''):
    """Match reviewed SKU deltas to their exact controls in a scoped stock snapshot."""
    source = json.loads(Path(forms_path).read_text(encoding='utf-8'))
    if (not isinstance(count_reference, str) or not count_reference.strip() or not isinstance(note, str)
            or any(not isinstance(sku, str) or not sku or type(delta) is not int or not delta
                   for sku, delta in adjustments.items())):
        raise ValueError('Cần số biên bản và chênh lệch nguyên khác 0 cho từng mã đã kiểm.')
    if missing := adjustments.keys() - set(source['products']):
        raise ValueError(f'Mã hàng chưa thấy trong kho đã lọc: {sorted(missing)!r}.')
    row_fields = {f"DC[{source['warehouse']}/{sku}]": delta for sku, delta in adjustments.items()}
    shared_fields = {'MOI[SO_BB]': count_reference}
    if note:
        shared_fields['MOI[GHI_CHU]'] = note
    return plan_paginated_form_posts(source['pages'], row_fields, shared_fields=shared_fields)


def plan_single_stock_posts(page_url, warehouse, reference, adjustments, cookie):
    page = fetch_page(page_url, cookie)
    matches = []
    for form in page['forms']:
        if (form['method'] != 'POST' or origin(form['url']) != origin(page_url)
                or not re.search(r'điều chỉnh kiểm kê', form.get('heading', '').strip(), re.I)):
            continue
        fields = {field['name']: field for field in form['fields'] if field['type'] != 'hidden'}
        for site_field, sku_field, qty_field, ref_field, note_field in STOCK_ADJUSTMENT_FIELDS:
            required = {site_field, sku_field, qty_field, ref_field}
            if not required <= fields.keys() <= required | {note_field}:
                continue
            site = fields[site_field]
            options = site.get('options', ())
            if (any(option.get('value') == warehouse and not option.get('disabled') for option in options)
                    or not options and site['type'] in ('input', 'text') and not site.get('disabled')):
                note = {note_field: ''} if note_field in fields else {}
                matches.append((form['url'], (site_field, sku_field, qty_field, ref_field), note))
    if len(matches) != 1:
        raise ValueError('Không có duy nhất một form điều chỉnh đã thấy cho kho trong đề.')
    (form_url, (site_field, sku_field, qty_field, ref_field), note), = matches
    return [{'page_url': page_url, 'form_url': form_url, 'fields': {
        site_field: warehouse, sku_field: sku, qty_field: str(delta), ref_field: reference, **note,
    }} for sku, delta in adjustments.items()]


def stock_snapshot_quantities(path, fields):
    warehouse, sku, quantity = fields
    rows = json.loads(Path(path).read_text(encoding='utf-8'))
    if not rows or any(key != row[sku] or not re.fullmatch(r'[+-]?\d+', row[quantity].strip())
                       for key, row in rows.items()):
        raise ValueError('Không đọc được mã hàng hoặc số dư nguyên trên bảng tồn kho.')
    return {(row[warehouse], key): int(row[quantity].strip()) for key, row in rows.items()}


def stock_count_confirmation(confirmation, post):
    """Match every field of the observed single-item adjustment preview."""
    fields = post['fields']
    target = post['form_url']
    labels = {'ma_kho': 'Kho', 'ma_hang': 'Mã hàng', 'so_luong': 'Số lượng', 'so_bien_ban': 'Số biên bản kiểm kê'}
    if (not labels.keys() <= fields.keys() or confirmation.get('page_url') != target
            or confirmation.get('form_url') != target or confirmation.get('fields') != {}
            or not confirmation.get('captured_page')):
        return None
    tables = confirmation.get('preview', ())
    if len(tables) != 1 or any(len(row) != 2 for row in tables[0]):
        return None
    visible = dict(tables[0])
    if len(visible) != len(tables[0]):
        return None
    if 'Ghi chú' in visible:
        labels['ghi_chu'] = 'Ghi chú'
    elif fields.get('ghi_chu'):
        return None
    expected = {label: str(fields.get(name, '')).strip() for name, label in labels.items()}
    if visible != expected:
        return None
    return {field: confirmation[field] for field in ('page_url', 'form_url', 'captured_page', 'fields')}


def apply_stock_count_snapshot(basis_path, snapshot, snapshot_path, scope, cookie_file, forms_path=None, adjust_page=None):
    """Submit each observed stock-count form once and compare persisted balances with the original plan."""
    warehouse, reference = scope['warehouse'], scope['reference']
    report = json.loads(Path(basis_path).read_text(encoding='utf-8'))
    rows = report['dieu_chinh']
    adjustments = {entry['ma_hang']: entry['so_luong'] for entry in rows}
    validate_stock_adjustments([(warehouse, sku, delta, reference) for sku, delta in adjustments.items()], scope, report)
    if (len(rows) != len(adjustments) or snapshot['warehouse'] != warehouse
            or snapshot.get('saved_page') and not snapshot.get('table_heading')):
        raise ValueError('Chưa có đủ dữ liệu để đối chiếu tồn hiện tại trước khi gửi.')
    if not adjustments:
        return {'verified': True, 'saved': {}}
    baseline = stock_snapshot_quantities(snapshot_path, snapshot['columns'])
    if any((warehouse, sku) not in baseline for sku in adjustments):
        raise ValueError('Bản tính chứa mã ngoài bảng tồn đã đọc.')

    live_snapshot = {key: value for key, value in snapshot.items() if key != 'saved_page'}

    def read_current(directory):
        live = collect_stock_snapshot(**live_snapshot, cookie_file=cookie_file, directory=Path(directory))
        return stock_snapshot_quantities(live['records']['path'], snapshot['columns'])

    with tempfile.TemporaryDirectory(prefix='stock-count-before-', dir='/tmp') as directory:
        if read_current(directory) != baseline:
            raise ValueError('Tồn hiện tại đã đổi kể từ lúc lập báo cáo. Đối chiếu lại trước khi ghi.')
    if forms_path:
        posts = plan_stock_snapshot_posts(forms_path, adjustments, count_reference=reference)
    elif adjust_page and origin(adjust_page) == origin(snapshot['url']):
        posts = plan_single_stock_posts(adjust_page, warehouse, reference, adjustments, cookie_file)
    else:
        raise ValueError('Chưa có form điều chỉnh thuộc giao diện của kho kiểm kê.')

    message = ''
    confirmation = None
    for post in posts:
        changed = stock_adjustments_in_request(post['fields'])
        identity = json.dumps(sorted((sku, int(delta)) for _, sku, delta, _ in changed), ensure_ascii=False)
        operation = hashlib.sha256(f'{warehouse}\0{reference}\0{identity}'.encode()).hexdigest()
        try:
            response = submit_form(**post, cookie_file=cookie_file, capture_forms=True, operation_key=operation)
            confirmation = response.get('confirmation')
            if confirmation and (checked := stock_count_confirmation(confirmation, post)):
                response = submit_form(**checked, cookie_file=cookie_file, capture_forms=True,
                                       operation_key=operation + ':confirm')
                confirmation = response.get('confirmation')
        except (OSError, ValueError) as error:
            message = str(error)[:400]
            break
        if confirmation:
            message = 'Cần đối chiếu và xác nhận bản xem trước đang mở.'
            break

    with tempfile.TemporaryDirectory(prefix='stock-count-after-', dir='/tmp') as directory:
        after = read_current(directory)
    expected = {key: value + adjustments.get(key[1], 0) for key, value in baseline.items()}
    observed = {sku: after[warehouse, sku] - baseline[warehouse, sku]
                for sku in adjustments if (warehouse, sku) in after}
    saved = {sku: delta for sku, delta in observed.items() if delta == adjustments[sku]}
    pending = {sku: delta - observed.get(sku, 0) for sku, delta in adjustments.items() if sku not in saved}
    return {'verified': after == expected and not confirmation, 'saved': saved, 'remaining': pending,
            'message': message, **({'confirmation': confirmation} if confirmation else {})}


def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
    """Read a documented task UI endpoint or send its JSON payload."""
    content, _, _ = request(url, cookie_file, method=method, json_body=body, allow_repeat=allow_repeat,
                            operation_key=operation_key)
    return json.loads(content)


def fetch_json_pages(url, cookie_file=None, *, rows_key='items', next_key='nextOffset', cursor_key='offset',
                     max_pages=200, initial_page=None, max_bytes=None):
    """Read every page of a JSON endpoint with an explicit next cursor."""
    start = urlsplit(url)
    parameters = [(key, value) for key, value in parse_qsl(start.query, keep_blank_values=True) if key != cursor_key]
    visited = set()
    rows = []
    bytes_read = 0
    for page_number in range(max_pages):
        if url in visited:
            raise ValueError('Phân trang lặp lại con trỏ. Kiểm tra tên tham số theo giao diện.')
        visited.add(url)
        response = initial_page if page_number == 0 and initial_page is not None else fetch_json(url, cookie_file)
        batch = response.get(rows_key) if isinstance(response, dict) else None
        if not isinstance(batch, list):
            raise ValueError(f'Phản hồi không chứa danh sách {rows_key}.')
        if max_bytes is not None:
            bytes_read += len(json.dumps(batch, ensure_ascii=False).encode('utf-8'))
            if bytes_read > max_bytes:
                raise ValueError('Lô JSON vượt giới hạn lưu tệp. Dùng bộ lọc của giao diện để giới hạn phạm vi đọc.')
        rows.extend(batch)
        total = response.get('total')
        if type(total) is int and len(rows) == total:
            return rows
        if type(total) is int and len(rows) > total:
            raise ValueError('Phân trang trả dữ liệu lặp hoặc thay đổi tổng số bản ghi.')
        cursor = response.get(next_key)
        if cursor is None:
            if type(total) is int and total != len(rows):
                raise ValueError(f'Đã đọc {len(rows)} trong {total} bản ghi. Kiểm tra tên trường phân trang.')
            return rows
        url = start._replace(query=urlencode([*parameters, (cursor_key, cursor)])).geturl()
    raise ValueError('Đã đạt giới hạn số trang trước khi đọc hết bản ghi.')


def download_file(url, cookie_file, directory, index, *, suggested_name='', preserve_filename=False):
    body, final_url, headers = get(url, cookie_file)
    mime = headers.get_content_type()
    if mime in ('text/html', 'application/xhtml+xml') or not body:
        raise ValueError('URL trả HTML hoặc dữ liệu rỗng. Kiểm tra link và cookie phiên.')
    filename = headers.get_filename() or suggested_name or Path(urlsplit(final_url).path).name
    suffix = Path(filename).suffix.lower()
    if not (1 < len(suffix) <= 10 and suffix[1:].isalnum()):
        suffix = guess_extension(mime) or '.bin'
    if (suffix == '.pdf' or mime == 'application/pdf') and not body.startswith(b'%PDF-'):
        raise ValueError('Tệp tải về không có tiêu đề PDF hợp lệ.')
    if mime == 'application/pdf':
        suffix = '.pdf'
    basename = Path(filename.replace('\\', '/')).name
    path = directory / f'attachment-{index}{suffix}'
    if preserve_filename:
        candidates = [path]
        if (suffix in ATTACHMENT_TYPES and Path(basename).suffix.casefold() == suffix
                and not basename.startswith('.') and re.fullmatch(r'[\w .()\-]{1,180}', basename)):
            candidates.insert(0, directory / basename)
        for candidate in candidates:
            try:
                with candidate.open('xb') as output:
                    output.write(body)
            except FileExistsError:
                continue
            path = candidate
            break
        else:
            with tempfile.NamedTemporaryFile(prefix=f'attachment-{index}-', suffix=suffix, dir=directory,
                                             delete=False) as output:
                output.write(body)
                path = Path(output.name)
    else:
        path.write_bytes(body)
    result = {'url': final_url, 'file_path': str(path), 'content_type': mime, 'bytes': len(body)}
    if filename:
        result['filename'] = basename
    if suffix == '.xml' and (invoice := electronic_invoice(body)) is not None:
        result['invoice'] = invoice
    if suffix in ('.js', '.mjs') or mime in ('application/javascript', 'text/javascript'):
        source = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
        result['routes'] = javascript_routes(source)
        if actions := javascript_actions(source):
            result['actions'] = actions
    return result


def electronic_invoice(body):
    """Read the labeled sections of a Vietnamese electronic invoice, preserving text values."""
    if len(body) > 64_000:
        return None  # Keep the saved XML available for larger invoices.
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return None

    def local_name(tag):
        return tag.rsplit('}', 1)[-1]

    def child(node, name):
        if node is None:
            return None
        return next((element for element in node if local_name(element.tag).casefold() == name), None)

    def leaf_fields(node):
        if node is None:
            return {}
        return {local_name(field.tag).casefold(): (field.text or '').strip() for field in node if not len(field)}

    invoice = root if local_name(root.tag).casefold() == 'dlhdon' else child(root, 'dlhdon')
    header = leaf_fields(child(invoice, 'ttchung'))
    contents = child(invoice, 'ndhdon')
    seller = leaf_fields(child(contents, 'nban'))
    payment = leaf_fields(child(contents, 'ttoan'))
    details = child(contents, 'dshhdvu')
    if not header or not seller or not payment or details is None:
        return None
    return {'header': header, 'seller': seller, 'payment': payment,
            'lines': [leaf_fields(row) for row in details if local_name(row.tag).casefold() == 'hhdvu']}


def javascript_routes(source):
    hints = {}
    for number, line in enumerate(source.splitlines(), 1):
        for match in JAVASCRIPT_ROUTE.finditer(line):
            route = match[2]
            if any(ch.isspace() for ch in route):
                continue
            tail = line[match.end():match.end() + 90]
            method = JAVASCRIPT_METHOD.search(tail)
            hint = {'line': number, 'route': route}
            if method:
                hint['source'] = line[max(0, match.start() - 20):match.end() + method.end()].strip()
            hints.setdefault((route, method[1] if method else None), hint)
            if len(hints) >= 96:
                return list(hints.values())
    return list(hints.values())


def javascript_block(source, start, opener, closer, limit):
    depth = 1
    for token in JAVASCRIPT_CALL_TOKEN.finditer(source, start, min(len(source), start + limit)):
        depth += (token[0] == opener) - (token[0] == closer)
        if not depth:
            return source[start:token.start()]
    return ''


def javascript_json_helpers(source):
    helpers = {}
    seen_names = set()
    for helper in re.finditer(r'\bfunction\s+([\w$]+)\s*\(\s*([\w$]+)\s*,\s*([\w$]+)\s*\)\s*\{', source):
        name, path, body = helper.groups()
        if name in seen_names:
            helpers.pop(name, None)
            continue
        seen_names.add(name)
        code = javascript_block(source, helper.end(), '{', '}', 1800)
        conditional = re.search(rf'\bif\s*\(\s*{re.escape(body)}\s*!==\s*undefined\s*\)\s*\{{([^{{}}]+)\}}', code)
        if not conditional:
            continue
        method = re.search(r"\b([\w$]+)\.method\s*=\s*(['\"])(POST|PUT|PATCH|DELETE)\2", conditional[1])
        if not method:
            continue
        options = re.escape(method[1])
        uses_json = re.search(rf'\b{options}\.body\s*=\s*JSON\.stringify\(\s*{re.escape(body)}\s*\)', conditional[1])
        uses_fetch = re.search(rf'\bfetch\(\s*{re.escape(path)}\s*,\s*{options}\s*\)', code[conditional.end():])
        if uses_json and uses_fetch:
            helpers[name] = (method[3], source.count('\n', 0, helper.start()) + 1)
    return helpers


def javascript_actions(source):
    actions = []
    helpers = javascript_json_helpers(source)
    for match in JAVASCRIPT_DIALOG.finditer(source):
        call = javascript_block(source, match.end(), '(', ')', 3000)
        route_matches = list(JAVASCRIPT_ROUTE.finditer(call))
        if not route_matches:
            continue
        routes = list(dict.fromkeys(route[2] for route in route_matches))
        fields = [field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(call)]
        conditional_fields = []
        context = source[max(0, match.start() - 2200):match.start()]
        if arg := re.match(r'\s*,\s*([\w$]+)\s*,', call):
            identifier = re.escape(arg[1])
            declarations = list(re.finditer(rf'\b(?:const|let|var)\s+{identifier}\s*=\s*\[', context))
            if declarations:
                declaration = declarations[-1]
                array = javascript_block(context, declaration.end(), '[', ']', 900)
                fields.extend(field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(array))
                tail = context[declaration.end() + len(array) + 1:]
                for pushed in re.finditer(rf'\b{identifier}\.push\s*\(', tail):
                    added = javascript_block(tail, pushed.end(), '(', ')', 400)
                    conditional_fields.extend(field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(added))
        if not fields:
            continue
        action = {'label': match[2], 'line': source.count('\n', 0, match.start()) + 1,
                  'routes': routes[:6], 'dialog_fields': list(dict.fromkeys(fields))[:16]}
        if conditional_fields:
            action['conditional_dialog_fields'] = list(dict.fromkeys(conditional_fields))[:12]
        writes = []
        for route in route_matches:
            prefix = call[max(0, route.start() - 90):route.start()]
            callee = re.search(r'\b([\w$]+)\s*\(\s*$', prefix)
            suffix = call[route.end():].lstrip()
            if callee and callee[1] in helpers and re.match(r',\s*[^\s)]', suffix):
                method, line = helpers[callee[1]]
                write = {'route': route[2], 'method': method, 'helper_line': line}
                if body := re.match(r',\s*\{([^{}]+)\}\s*\)', suffix):
                    properties = [re.fullmatch(r'\s*([\w$]+)(?:\s*:\s*[\w$.]+)?\s*', part)
                                  for part in body[1].split(',')]
                    if all(properties):
                        write['body_fields'] = [part[1] for part in properties]
                writes.append(write)
        if writes:
            action['json_writes'] = writes[:6]
            bindings = {}
            for template in (write['route'] for write in writes[:6]):
                for name in re.findall(r'\$\{([\w$]+)\}', template):
                    expressions = set(re.findall(rf'\b(?:const|let|var)\s+{re.escape(name)}\s*=\s*([^;\r\n]{{1,120}});',
                                                 context))
                    if len(expressions) == 1:
                        bindings[name] = expressions.pop().strip()
            if bindings:
                action['route_values'] = bindings
        actions.append(action)
        if len(actions) == 30:
            break
    return actions


def attachment_links(page):
    candidates = [(link, None) for link in page['links']]
    candidates.extend((link, [table_index, row_index])
                      for table_index, table in enumerate(page['tables'])
                      for row_index, row in enumerate(table['row_links']) for link in row)
    links = {}
    page_origin = origin(page['url'])
    for link, row in candidates:
        url, label = link['url'], link['text']
        suffix = Path(urlsplit(url).path).suffix.casefold()
        if not (link.get('download') or suffix in ATTACHMENT_TYPES or Path(label).suffix.casefold() in ATTACHMENT_TYPES):
            continue
        try:
            same_origin = origin(url) == page_origin
        except ValueError:
            same_origin = False
        if same_origin:
            attachment = links.setdefault(url, dict(link))
            if row is not None and row not in attachment.setdefault('source_rows', []):
                attachment['source_rows'].append(row)
    return list(links.values())


def json_attachment_links(content, url, template):
    if not isinstance(content, dict):
        return []
    attachments = content.get('attachments', content.get('attachment'))
    items = attachments if isinstance(attachments, list) else [attachments]
    links = {}
    for item in items:
        href = item.get('url') if isinstance(item, dict) else None
        name = item.get('name') if isinstance(item, dict) else item
        if not isinstance(name, str) or '\x00' in name:
            name = ''
        if href is None and name.startswith(('/', 'http://', 'https://')):
            href, name = name, ''
        if not isinstance(href, str) or not href:
            if not template or Path(name).suffix.casefold() not in ATTACHMENT_TYPES or '/' in name or '\\' in name:
                continue
            href = template.replace('{filename}', quote(name, safe=''))
        target = urljoin(url, href)
        try:
            same_origin = origin(target) == origin(url)
        except ValueError:
            same_origin = False
        if same_origin:
            links.setdefault(target, {'url': target, 'text': name})
    return list(links.values())


def listing_row(page_url, table, index):
    headers, values = table['headers'], table['rows'][index]
    if headers and len(headers) == len(values) == len(set(headers)):
        return {'page_url': page_url, 'row_index': index, 'fields': dict(zip(headers, values))}
    return None


def matches_stock_warehouse(value, warehouse):
    label = value.strip().casefold()
    code = warehouse.casefold()
    return label == code or any(label.startswith(f'{code} {separator} ') for separator in ('·', '-', '–', '—'))


def stock_source_pages(url, saved_page, filters, form_url, page_field, cookie_file, documented_query=None):
    if saved_page:
        first = load_web_records(saved_page).get(url)
        if first is None:
            raise ValueError('URL bảng không khớp trang đã lưu.')
        if not page_field and any(link['text'].strip().casefold() in {'trang sau', 'trang kế', 'next', 'next page', '›', '»'}
                                  or any(name.casefold() in {'page', 'trang', 'offset', 'cursor'}
                                         for name, _ in parse_qsl(urlsplit(link['url']).query))
                                  for link in first.get('links', ())):
            raise ValueError('Cần đọc đủ các trang trước khi dùng bảng tồn hoặc lịch sử.')
    elif documented_query:
        parsed = urlsplit(url)
        pairs = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                 if key not in documented_query]
        scoped_url = parsed._replace(query=urlencode([*pairs, *documented_query.items()]), fragment='').geturl()
        first = fetch_page(scoped_url, cookie_file)
        scope = urlsplit(first['url'])
        if parsed.path != scope.path or not documented_query.items() <= set(parse_qsl(scope.query)):
            raise ValueError('Phản hồi danh sách không giữ các tham số lọc đã quan sát.')
    else:
        first = fetch_filtered_page(url, filters, form_url=form_url, cookie_file=cookie_file)
    if origin(first['url']) != origin(url):
        raise ValueError('Trang nguồn nằm ngoài origin đã quan sát.')
    return fetch_numbered_pages(first, page_field=page_field, cookie_file=cookie_file, max_pages=8) if page_field else [first]


def collect_stock_history(url, *, columns, page_field, warehouse, cutoff, as_of, cookie_file, directory=None,
                          filters=None, form_url=None, saved_page=None, documented_query=None):
    """Scope the observed history to a warehouse and period before loading its linked records."""
    pages = stock_source_pages(url, saved_page, filters, form_url, page_field, cookie_file, documented_query)
    start, end = map(parse_calendar_date, (cutoff, as_of))
    listing = {}
    seen = set()
    for page in pages:
        tables = [table for table in page['tables'] if set(columns) <= set(table['headers'])]
        if len(tables) != 1:
            raise ValueError('Cần duy nhất một bảng lịch sử đúng cột đã đọc.')
        table, = tables
        for index in range(len(table['rows'])):
            row = listing_row(page['url'], table, index)
            if row is None:
                raise ValueError('Dòng lịch sử thiếu cột.')
            key, site, text = (row['fields'][name].strip() for name in columns)
            in_scope = matches_stock_warehouse(site, warehouse) and start < parse_calendar_date(text) <= end
            if saved_page and not in_scope:
                continue
            if not key or not in_scope:
                raise ValueError('Bộ lọc lịch sử không trả đúng kho và khoảng ngày yêu cầu.')
            links = {link['url'] for link in table['row_links'][index]
                     if link['text'].strip().casefold() == key.casefold() and origin(link['url']) == origin(url)}
            if len(links) != 1 or key.casefold() in seen:
                raise ValueError('Thiếu liên kết chi tiết duy nhất hoặc trùng số chứng từ.')
            link, = links
            if link in listing:
                raise ValueError('Hai chứng từ được nối vào cùng liên kết chi tiết.')
            seen.add(key.casefold())
            row['fields'][columns[1]] = warehouse
            listing[link] = [row]
    if len(listing) > 16:
        raise ValueError('Danh sách chi tiết vượt giới hạn đọc trước.')
    first_url = pages[0]['url']
    if not listing:
        return {'ok': True, 'count': 0, 'listing_url': first_url, 'documents': []}
    details = read_pages(list(listing), cookie_file, directory, compact_batch=True,
                         listing_rows=listing, inherit_listing_fields=True)
    if any(page.get('error') or not page.get('data_path') for page in details['pages']):
        raise ValueError('Chưa đọc đủ trang chi tiết trong danh sách lịch sử.')
    return {**details, 'ok': True, 'count': len(listing), 'listing_url': first_url,
            'documents': [{'url': link, **rows[0]['fields']} for link, rows in listing.items()]}


def collect_stock_snapshot(url, *, warehouse, columns, page_field, cookie_file, directory,
                           form_url=None, filter_name=None, saved_page=None, table_heading=None):
    """Read each observed page of a single warehouse's current stock table."""
    filters = {filter_name: warehouse} if filter_name else None
    pages = stock_source_pages(url, saved_page, filters, form_url, page_field, cookie_file)
    warehouse_column, product_column, _ = columns
    required_columns = columns[1:] if table_heading else columns
    expected_counts = set()
    records = {}
    for page in pages:
        tables = [table for table in page['tables'] if set(required_columns) <= set(table['headers'])
                  and (not table_heading or table.get('heading', '').strip() == table_heading)]
        if len(tables) != 1:
            raise ValueError('Cần duy nhất một bảng tồn kho đúng cột quan sát.')
        if not table_heading and (total := re.search(r'\b(\d+)\s+dòng\b', page['text'], re.I)):
            expected_counts.add(int(total[1]))
        table, = tables
        for index in range(len(table['rows'])):
            row = listing_row(page['url'], table, index)
            if not row:
                raise ValueError('Trang tồn kho có dòng thiếu cột.')
            fields = row['fields']
            observed_warehouse = fields.get(warehouse_column, warehouse if table_heading else '')
            if not matches_stock_warehouse(observed_warehouse, warehouse):
                raise ValueError('Trang tồn kho có dòng thiếu cột hoặc sai kho đã lọc.')
            sku = fields[product_column].strip()
            if not sku or sku in records:
                raise ValueError('Bảng tồn có mã hàng trống hoặc trùng.')
            records[sku] = {**fields, warehouse_column: warehouse}
    if not records or expected_counts and expected_counts != {len(records)}:
        raise ValueError('Chưa đọc đủ dòng tồn kho trong phạm vi.')
    path = directory / 'stock-snapshot.json'
    path.write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
    result = {'ok': True, 'listing_url': pages[0]['url'], 'pages': [page['url'] for page in pages],
              'records': {'path': str(path), 'count': len(records), 'fields': list(next(iter(records.values())))}}
    observed_forms = []
    for page in pages:
        forms = []
        for form in page.get('forms', ()):
            if form['method'] != 'POST' or origin(form['url']) != origin(page['url']):
                continue
            names = {field['name'] for field in form['fields'] if field.get('type') != 'hidden'}
            if 'MOI[SO_BB]' in names and any(name.startswith(f'DC[{warehouse}/') for name in names):
                forms.append({'method': 'POST', 'url': form['url'], 'fields': [{'name': name} for name in sorted(names)]})
        if forms:
            observed_forms.append({'url': page['url'], 'forms': forms})
    if observed_forms:
        form_index = directory / 'stock-snapshot-forms.json'
        form_index.write_text(json.dumps({'warehouse': warehouse, 'products': list(records), 'pages': observed_forms},
                                        ensure_ascii=False), encoding='utf-8')
        result['forms_path'] = str(form_index)
        result['form_sources'] = observed_forms
    return result


def observed_listing_rows(paths, urls):
    """Associate direct GETs with rows from previously saved same-origin listings."""
    targets = set(urls)
    rows, tables = {}, []
    for path in paths:
        try:
            page = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(page, dict) or not page.get('url'):
            continue
        page_url = page['url']
        for table_index, table in enumerate(page.get('tables', ())):
            matched = set()
            for index, links in enumerate(table['row_links']):
                candidates = targets.intersection(link['url'] for link in links)
                if not candidates or not (row := listing_row(page_url, table, index)):
                    continue
                for url in candidates:
                    if origin(url) == origin(page_url):
                        rows.setdefault(url, []).append(row)
                        matched.add(url)
            if matched:
                tables.append({'data_path': path, 'table_index': table_index, 'row_count': len(table['rows']),
                               'matched_urls': len(matched)})
    return rows, tables


def table_links(path, table_index, row_indices=None, link_index=0, cell_prefix=None, *, with_rows=False,
                cell_filters=()):
    page = json.loads(Path(path).read_text(encoding='utf-8'))
    tables = page['tables']
    if not 0 <= table_index < len(tables):
        raise ValueError('Chỉ số bảng không có trong trang đã đọc.')
    table = tables[table_index]
    links = table['row_links']
    if cell_prefix is not None:
        column, prefix = cell_prefix['column'], cell_prefix['value'].strip().casefold()
        if not 0 <= column < len(table['headers']):
            raise ValueError('Chỉ số cột không có trong tiêu đề bảng đã đọc.')
        row_indices = [index for index, row in enumerate(table['rows'])
                       if column < len(row) and row[column].casefold().startswith(prefix)]
    if cell_filters:
        by_header = {label.casefold(): index for index, label in enumerate(table['headers'])}
        columns = [(by_header[label], match, needle) for label, match, needle in cell_filters]
        row_indices = [
            index for index, row in enumerate(table['rows'])
            if all(column < len(row) and (needle in row[column].strip().casefold() if match == 'contains'
                                          else row[column].strip().casefold() == needle)
                   for column, match, needle in columns)
        ]
        if not row_indices:
            return ([], {}) if with_rows else []
    selected = list(dict.fromkeys(row_indices)) if row_indices is not None else list(range(len(links)))
    if not 1 <= len(selected) <= 32:
        raise ValueError('Chọn từ 1 đến 32 hàng trong bảng đã đọc.')
    page_origin = origin(page['url'])
    result = []
    source_rows = {}
    for row in selected:
        if not 0 <= row < len(links) or not 0 <= link_index < len(links[row]):
            raise ValueError(f'Hàng {row} không có liên kết tại vị trí {link_index}.')
        url = links[row][link_index]['url']
        if origin(url) != page_origin:
            raise ValueError(f'Liên kết ở hàng {row} nằm ngoài origin của trang đã đọc.')
        result.append(url)
        if with_rows and (source_row := listing_row(page['url'], table, row)):
            source_rows.setdefault(url, []).append(source_row)
    urls = list(dict.fromkeys(result))
    return (urls, source_rows) if with_rows else urls


def load_web_batch(index_path):
    """Load the complete saved pages from a batch index without fetching them again."""
    index = Path(index_path).resolve(strict=True)
    if index.name != 'pages-index.json':
        raise ValueError('Dùng batch_index.path của lô trang đã đọc.')
    entries = json.loads(index.read_text(encoding='utf-8'))
    pages = {}
    for entry in entries:
        source = Path(entry.get('data_path') or entry['json_path']).resolve(strict=True)
        if source.parent != index.parent or not re.fullmatch(r'page-\d+\.json', source.name):
            raise ValueError('Trang phải thuộc cùng thư mục với chỉ mục lô.')
        pages[entry['url']] = json.loads(source.read_text(encoding='utf-8'))
    return pages


def load_web_records(saved_path):
    """Return saved HTML records by URL, with exact labels and full tables."""
    source = Path(saved_path).resolve(strict=True)
    if re.fullmatch(r'page-\d+\.json', source.name):
        page = json.loads(source.read_text(encoding='utf-8'))
        if not isinstance(page, dict) or not isinstance(page.get('url'), str) or 'tables' not in page:
            raise ValueError('Dùng data_path của trang HTML hoặc batch_index.path cho lô trang.')
        pages = {page['url']: page}
    else:
        pages = load_web_batch(source)
    records = {}
    for url, page in pages.items():
        if (isinstance(page, dict) and page.get('url') == url
                and isinstance(page.get('definitions'), list) and 'tables' in page):
            record = {**page, 'fields': dict(page['definitions'])}
        else:
            record = page
        records[url] = record
    return records


def load_invoice_attachments(index_paths):
    """Load normalized invoice records and their original message references from saved batches."""
    records = {}
    for index_path in index_paths:
        entries = json.loads(Path(index_path).read_text(encoding='utf-8'))
        for entry in entries:
            for asset in entry.get('attachments', ()):
                if invoice := asset.get('invoice'):
                    fields = dict(entry.get('definitions', ()))
                    if json_path := entry.get('json_path'):
                        page = json.loads(Path(json_path).read_text(encoding='utf-8'))
                        if isinstance(page, dict) and isinstance(page.get('id'), str) and isinstance(page.get('from'), str):
                            fields.update({'Số thư': page['id'], 'Từ': page['from']})
                    records[entry['url'], asset['url']] = {
                        **invoice,
                        'file_path': asset['file_path'],
                        'message_url': entry['url'],
                        'message_fields': fields,
                    }
    return list(records.values())


def stock_movements(index_paths):
    """Flatten receipt and return rows from saved inventory document pages."""
    by_url = {}
    for index_path in index_paths:
        by_url.update(load_web_records(index_path))
    movements = []
    for url, page in by_url.items():
        if not isinstance(page, dict):
            continue
        if (page.get('type') in {'Nhập kho', 'Xuất trả'} and isinstance(page.get('lines'), list)
                and 'orderId' in page and 'id' in page):
            movements.extend({'order': page['orderId'], 'product': row.get('sku'), 'quantity': row.get('quantity'),
                              'kind': page['type'], 'document': page['id'], 'url': url} for row in page['lines'])
            continue
        if not isinstance(page.get('fields'), dict):
            continue
        fields = page['fields']
        kind = fields.get('Loại')
        if kind not in {'Nhập kho', 'Xuất trả'}:
            continue
        for table in page.get('tables', ()):
            headers = table['headers']
            if not {'Mã hàng', 'Số lượng'} <= set(headers):
                continue
            for row in table['rows']:
                values = dict(zip(headers, row))
                movements.append({'order': fields.get('Đơn bán'), 'product': values.get('Mã hàng'),
                                  'quantity': values.get('Số lượng'), 'kind': kind,
                                  'document': fields.get('Số chứng từ'), 'url': url})
    return movements


def apply_reviewed_forms(entries, pages, invoices, mail_labels, rejection_value):
    """Execute a checked report through observed decision and reply forms."""
    prepared, reply_form = {}, None
    records = entries
    has_rejections = any(entry['reason_code'] for entry in records.values())
    for page_url, page in pages.items():
        identifiers = {
            value for label, value in page.get('definitions', ())
            if label.casefold() in {'số phiếu', 'số chứng từ'} and value in records
        }
        for form in page.get('forms', ()):
            if form['method'] != 'POST' or origin(page_url) != origin(form['url']):
                continue
            names = {field['name'] for field in form['fields']
                     if field['type'].casefold() not in {'submit', 'button'}}
            if has_rejections and names == {'nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung'}:
                candidate = (page_url, form['url'])
                if reply_form and reply_form != candidate:
                    raise ValueError('Có nhiều form trả lời thư.')
                reply_form = candidate
            if len(identifiers) == 1 and names in ({'ma'}, {'ma', 'ma_ly_do'}):
                identifier, = identifiers
                key = (identifier, 'ma_ly_do' in names)
                candidate = (page_url, form['url'])
                if key in prepared and prepared[key] != candidate:
                    raise ValueError(f'{identifier}: có nhiều form cho một quyết định.')
                prepared[key] = candidate

    if has_rejections and (not reply_form or len(mail_labels) != 3 or not rejection_value):
        raise ValueError('Chưa xác minh được form và nội dung thư trả lời.')
    actions = []
    for identifier, entry in records.items():
        reason = entry['reason_code']
        if (identifier, bool(reason)) not in prepared:
            raise ValueError(f'{identifier}: chưa thấy form phù hợp.')
        page_url, endpoint = prepared[identifier, bool(reason)]
        reply = None
        if reason:
            fields = dict(pages[page_url]['definitions'])
            description = fields.get('Nội dung', '')
            tokens = set(re.findall(r'[\w-]+', description))
            messages = {
                (i['message_url'], i['message_fields'].get('Số thư'),
                 parseaddr(i['message_fields'].get('Từ') or i['message_fields'].get('Người gửi') or '')[1])
                for i in invoices if i['header'].get('sopo') in tokens and i['header'].get('shdon') in tokens
            }
            if len(messages) != 1:
                raise ValueError(f'{identifier}: không ghép được duy nhất thư gốc.')
            mail_url, original_id, recipient = messages.pop()
            if not original_id or '@' not in recipient or origin(mail_url) != origin(reply_form[0]):
                raise ValueError(f'{identifier}: chưa xác minh được địa chỉ hoặc mã thư gốc.')
            subject = f'Phản hồi đối chiếu {identifier}'
            values = (rejection_value, reason, identifier)
            body = '\n'.join(f'{label.rstrip(":")}: {value}' for label, value in zip(mail_labels, values))
            reply = {'nguoi_nhan': recipient, 'tieu_de': subject, 'tra_loi': original_id, 'noi_dung': body}
        actions.append((identifier, entry, page_url, endpoint, reply))

    def state(page):
        fields = dict(page.get('definitions', ()))
        return {'status': fields.get('Tình trạng'), 'reason_code': fields.get('Mã lý do') or None}

    def sent_count(page, reply):
        recipient, subject = reply['nguoi_nhan'], reply['tieu_de']
        return sum(recipient in row and subject in row for table in page['tables']
                   if (table.get('heading', '').strip().casefold() == 'thư đã gửi'
                       or {'người nhận', 'tiêu đề'} <= {label.strip().casefold() for label in table['headers']})
                   for row in table['rows'])

    verified = {}
    for identifier, entry, page_url, endpoint, reply in actions:
        expected = {key: entry[key] for key in ('status', 'reason_code')}
        current = state(fetch_page(page_url))
        if current != expected:
            if current['status'] != 'Chờ duyệt':
                raise ValueError(f'{identifier}: trạng thái đã lưu khác báo cáo.')
            data = {'ma': identifier}
            if entry['reason_code']:
                data['ma_ly_do'] = entry['reason_code']
            submit_checked_form(page_url, data, form_url=endpoint,
                                expected_preview={CONFIRM_FIELD_LABELS[k].capitalize(): v for k, v in data.items()},
                                operation_key=f'review:{identifier}')
            current = state(fetch_page(page_url))
            if current != expected:
                raise ValueError(f'{identifier}: kết quả đọc lại khác báo cáo.')
        verified[identifier] = current
    unverified_replies = []
    for identifier, _, _, _, reply in actions:
        if not reply:
            continue
        mail_page, mail_endpoint = reply_form
        seen = sent_count(fetch_page(mail_page), reply)
        if not seen:
            submit_checked_form(
                mail_page, reply, form_url=mail_endpoint,
                expected_preview={CONFIRM_FIELD_LABELS[k].capitalize(): ' '.join(v.split()) for k, v in reply.items()},
                operation_key=f'reply:{identifier}',
            )
        if sent_count(fetch_page(mail_page), reply) != 1:
            unverified_replies.append(identifier)
    if unverified_replies:
        raise ValueError(f'Cần đọc lại đúng một thư trả lời cho {", ".join(unverified_replies)}.')
    return verified


def apply_reviewed_json_approvals(entries, listing_url, routes):
    """Approve the checked records when the API's approval action was observed."""
    if not entries or any(entry['reason_code'] or entry['status'] != 'Đã duyệt' for entry in entries.values()):
        raise ValueError('Cần xử lý riêng các quyết định có thư trả lời qua API.')
    path = urlsplit(listing_url).path.rstrip('/')
    template = re.compile(re.escape(path) + r'/\$\{[^/{}]+\}/approve\Z')
    if not any(template.fullmatch(route) for route in routes):
        raise ValueError('Chưa thấy endpoint duyệt ở script giao diện.')
    actions = {identifier: listing_url.rstrip('/') + '/' + quote(identifier, safe='') for identifier in entries}
    for identifier, detail in actions.items():
        current = fetch_json(detail)
        if current['id'] != identifier or current['status'] not in {'Chờ duyệt', 'Đã duyệt'} or current['reasonCode']:
            raise ValueError(f'{identifier}: trạng thái hiện tại khác dự kiến.')
    verified = {}
    for identifier, detail in actions.items():
        current = fetch_json(detail)
        if current['status'] == 'Chờ duyệt':
            response = fetch_json(detail + '/approve', method='POST', body={},
                                  operation_key=f'review:{identifier}')
            if isinstance(response, dict) and response.get('ok') is False:
                raise ValueError(f'{identifier}: API từ chối thao tác.')
            current = fetch_json(detail)
        if current['id'] != identifier or current['status'] != 'Đã duyệt' or current['reasonCode'] is not None:
            raise ValueError(f'{identifier}: kết quả đọc lại khác báo cáo.')
        verified[identifier] = {'status': current['status'], 'reason_code': current['reasonCode']}
    return verified


def indexed_selected_rows(index_path, active_label, *, visual_rows=None):
    indexed = json.loads(Path(index_path).read_text(encoding='utf-8'))

    def normalized(text):
        characters = unicodedata.normalize('NFD', text.casefold())
        return ' '.join(''.join(char for char in characters if not unicodedata.combining(char)).split())

    suffix = ' ' + normalized(active_label) if active_label else None
    results = {}
    for filename, document in indexed['documents'].items():
        selected = []
        if visual_rows and filename in visual_rows:
            unread = [page for page in document['pages'] if page['source'] == 'unread']
            transcription = visual_rows[filename]
            if (len(unread) != 1 or not unread[0].get('visual_marks')
                    or len(transcription) != sum(mark['mark'] == 'selected' for mark in unread[0]['visual_marks'])
                    or len(set(transcription)) != len(transcription)):
                raise ValueError(f'{filename}: kiểm số dòng có dấu tích trên trang PDF chưa đọc được.')
            selected.extend({'text': text} for text in transcription)
        for page in document['pages']:
            if rows := page.get('marked_rows'):
                selected.extend(row for row in rows if row['mark'] == 'selected')
            elif suffix:
                for line in page['text'].splitlines():
                    if normalized(line).endswith(suffix):
                        selected.append({'text': line.strip()})
        results[filename] = selected
        for duplicate in indexed.get('duplicates', {}).get(filename, []):
            results[duplicate] = list(selected)
    return results


def selected_pdf_rows(index_path, *, active_label=None):
    """Group visibly selected PDF rows by original filename, with the cropped OCR when available."""
    return {filename: [row.get('row_ocr') or row['text'] for row in rows]
            for filename, rows in indexed_selected_rows(index_path, active_label).items()}


def purchase_order_rows(index_path, *, active_label, visual_rows=None):
    """Extract source-supported seller and item fields from visibly selected purchase-order rows."""
    tax_id = re.compile(r'(?<![\w.-])\d{10}(?:-\d{3})?(?![\w.-])')
    item_code = re.compile(r'^[A-Z0-9]+(?:-[A-Z0-9]+)+\b', re.I)
    number = r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)'
    amounts = re.compile(rf'\b({number})\s+({number})\s+({number})(?=\D*$)')
    results = {}
    for filename, source_rows in indexed_selected_rows(index_path, active_label, visual_rows=visual_rows).items():
        sellers, items, unread = [], [], []
        for source_row in source_rows:
            evidence = list(dict.fromkeys(filter(None, [source_row.get('row_ocr'), source_row['text']])))
            seller_ids = set()
            codes, values = [], set()
            for reading in evidence:
                line = ' '.join(reading.replace('|', ' ').split())
                if code := item_code.match(line):
                    codes.append(code.group())
                    if found := amounts.search(line):
                        quantity, price, total = (int(value.replace('.', '')) for value in found.groups())
                        if quantity * price == total:
                            values.add((quantity, price, total))
                else:
                    seller_ids.update(tax_id.findall(line))
            if codes and len(values) == 1 and not seller_ids:
                quantity, price, total = values.pop()
                items.append({'codes': list(dict.fromkeys(codes)), 'quantity': quantity,
                              'unit_price': price, 'line_total': total, 'source': evidence})
            elif not codes and len(seller_ids) == 1:
                sellers.append({'tax_id': seller_ids.pop(), 'source': evidence})
            else:
                unread.append(evidence)
        results[filename] = {'sellers': sellers, 'items': items, 'unparsed_rows': unread}
    return results


def signed_totals(rows, key_fields, *, sign_field, value_field, signs, reference_field=None):
    """Accumulate signed integer values by an exact composite key and preserve contributing row IDs."""
    totals = {}
    for row in rows:
        kind = row[sign_field]
        if kind not in signs:
            continue
        key = tuple(row[field] for field in key_fields)
        if any(part is None or part == '' for part in key):
            raise ValueError(f'Thiếu thành phần khóa ở dòng {row.get(reference_field, "?")!r}.')
        value = row[value_field]
        if type(value) is not int and (not isinstance(value, str) or not re.fullmatch(r'[+-]?\d+', value.strip())):
            raise ValueError(f'Giá trị {value_field!r} phải là số nguyên.')
        entry = totals.setdefault(key, {'total': 0, 'references': []})
        entry['total'] += signs[kind] * int(value)
        if reference_field is not None:
            entry['references'].append(row[reference_field])
    return totals


def balances_at_cutoff(snapshot, movements, *, cutoff, snapshot_date):
    """Reverse posted movements after the end-of-day cutoff for the keys in a balance snapshot."""
    cutoff_day, snapshot_day = map(parse_calendar_date, (cutoff, snapshot_date))
    if cutoff_day > snapshot_day:
        raise ValueError('Ngày chốt không được sau ngày của bảng số dư.')
    audit = {}
    for key, balance in snapshot.items():
        if not isinstance(key, tuple) or not key or any(part is None or part == '' for part in key):
            raise ValueError('Khóa số dư phải là tuple đầy đủ, gồm các thành phần phạm vi.')
        if type(balance) is not int:
            raise ValueError(f'Số dư hiện tại của {key!r} phải là số nguyên.')
        audit[key] = {'at_cutoff': balance, 'snapshot': balance, 'movements': []}
    for key, day, delta, reference in movements:
        if key not in audit:
            continue
        try:
            day = parse_calendar_date(day)
        except ValueError as error:
            raise ValueError(f'Ngày không hợp lệ tại dòng biến động {reference!r}.') from error
        if cutoff_day < day <= snapshot_day:
            if type(delta) is not int:
                raise ValueError(f'Biến động {reference!r} phải là số nguyên có dấu.')
            audit[key]['at_cutoff'] -= delta
            audit[key]['movements'].append({'date': day.isoformat(), 'delta': delta, 'reference': reference})
    return audit


def plan_stock_count_adjustments(counted, balances, *, loss_rates):
    """Compare eligible counts with balances at cutoff and apply fractional loss allowances."""
    if missing := counted.keys() - balances.keys():
        raise ValueError(f'Chưa có tồn ngày chốt cho các dòng đủ điều kiện: {sorted(missing)!r}.')
    plan = {}
    for key, quantity in counted.items():
        at_cutoff = balances[key]['at_cutoff']
        if type(quantity) is not int or quantity < 0 or type(at_cutoff) is not int:
            raise ValueError(f'Số kiểm đếm phải là số nguyên không âm và tồn ngày chốt phải là số nguyên tại {key!r}.')
        delta = quantity - at_cutoff
        loss_limit = None
        if key in loss_rates:
            try:
                rate = Fraction(str(loss_rates[key]))
            except (ValueError, ZeroDivisionError) as error:
                raise ValueError(f'Định mức hao hụt không hợp lệ tại {key!r}.') from error
            if not 0 <= rate <= 1:
                raise ValueError(f'Định mức hao hụt phải là tỷ lệ từ 0 đến 1 tại {key!r}.')
            loss_limit = max(0, at_cutoff) * rate.numerator // rate.denominator
        plan[key] = {
            'counted': quantity,
            'at_cutoff': at_cutoff,
            'delta': delta,
            'loss_limit': loss_limit,
            'within_loss_limit': loss_limit is not None and 0 < -delta <= loss_limit,
        }
    return plan


def stock_ledger_movements(pages, *, signs, expected_documents):
    """Read movement rows from the selected details and verify the listing has no missing details."""
    linked = ({url: tuple(key) if isinstance(key, list) else key for url, key in expected_documents.items()}
              if isinstance(expected_documents, dict) else {})
    expected = set(linked.values()) if linked else set(expected_documents)
    if any(type(sign) is not int or sign not in (-1, 1) for sign in signs.values()):
        raise ValueError('Dấu của từng loại chứng từ phải là 1 hoặc -1 theo quy chế.')
    documents = {}
    for url, page in pages.items():
        if not isinstance(page, dict):
            continue
        if linked and (url not in linked or page.get('url', url) != url):
            continue
        expected_keys = {linked[url]} if linked else expected
        lines = []
        if isinstance(page.get('lines'), list):
            key = (page.get('warehouseId'), page.get('id'))
            day, kind = page.get('date'), page.get('type')
            if key not in expected_keys:
                continue
            lines = [(line.get('sku'), line.get('quantity')) for line in page['lines']]
        else:
            fields = dict(page.get('definitions', ()))
            warehouse = fields.get('Kho')
            day, kind = fields.get('Ngày'), fields.get('Loại')
            reference = fields.get('Số CT') or fields.get('Số chứng từ') or fields.get('Số phiếu')
            summary = page.get('text', '')[:480]
            if linked and not all((warehouse, day, kind)):
                labels = re.search(
                    r'\bLoại:\s*([^·]+?)\s*·\s*Kho:\s*([^·]+?)\s*·\s*Ngày:\s*'
                    r'(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{4})(?![\d./-])',
                    summary,
                )
                if labels:
                    labeled_kind, labeled_warehouse, labeled_day = labels.groups()
                    kind, warehouse, day = kind or labeled_kind, warehouse or labeled_warehouse, day or labeled_day
            if linked:
                linked_warehouse, linked_reference = linked[url]
                if warehouse and matches_stock_warehouse(warehouse, linked_warehouse):
                    warehouse = linked_warehouse
                    if not reference:
                        heading = (rf'\b(?:(?:phiếu|chứng từ)(?:\s+kho)?|voucher|document)\s+'
                                   rf'(?:số\s+)?{re.escape(linked_reference)}(?![\w-])')
                        if re.search(heading, summary, re.I):
                            reference = linked_reference
            key = (warehouse, reference)
            if key not in expected_keys:
                continue
            for table in page.get('tables', ()):
                headers = table['headers']
                product = next((label for label in ('Mã hàng', 'Mã VT', 'SKU') if label in headers), None)
                quantity = next((label for label in ('Số lượng', 'SL') if label in headers), None)
                if product and quantity:
                    columns = headers.index(product), headers.index(quantity)
                    if any(len(row) <= max(columns) for row in table['rows']):
                        raise ValueError(f'Chi tiết chứng từ {key!r} có dòng thiếu cột mã hàng hoặc số lượng.')
                    lines.extend((row[columns[0]], row[columns[1]]) for row in table['rows'])
        if not lines or kind not in signs:
            raise ValueError(f'Thiếu dòng hàng hoặc chưa xác định dấu của chứng từ {key!r} tại {url}.')
        try:
            day = parse_calendar_date(day)
        except ValueError as error:
            raise ValueError(f'Ngày của chứng từ {key!r} không hợp lệ tại {url}.') from error
        movements = []
        for product, quantity in lines:
            if (not isinstance(product, str) or not product.strip() or type(quantity) is not int
                    and (not isinstance(quantity, str) or not re.fullmatch(r'[+-]?\d+', quantity.strip()))):
                raise ValueError(f'Số lượng hoặc mã hàng không hợp lệ trên chứng từ {key!r}.')
            movements.append(((key[0], product), day, int(quantity) * signs[kind], key[1]))
        if key in documents and sorted(documents[key]) != sorted(movements):
            raise ValueError(f'Hai chi tiết của chứng từ {key!r} không khớp.')
        documents.setdefault(key, movements)
    if missing := expected - documents.keys():
        raise ValueError(f'Chưa đọc chi tiết các chứng từ: {sorted(missing)!r}.')
    return [movement for movements in documents.values() for movement in movements]


def collect_cutoff_stock_snapshot(warehouse, columns, snapshot_path, history_index, documents, cutoff, snapshot_date, directory):
    """Roll back a verified warehouse snapshot using its matching receipt and issue details."""
    warehouse_field, product_field, balance_field = columns
    rows = json.loads(Path(snapshot_path).read_text(encoding='utf-8'))
    snapshot = {}
    for sku, row in rows.items():
        quantity = row[balance_field].strip()
        if row[warehouse_field] != warehouse or row[product_field] != sku or not re.fullmatch(r'[+-]?\d+', quantity):
            raise ValueError('Kho, mã hàng hoặc số dư trên bảng tồn không khớp.')
        snapshot[warehouse, sku] = int(quantity)
    pages = load_web_records(history_index) if history_index else {}
    if documents.keys() != pages.keys():
        raise ValueError('Các chi tiết đã lưu phải tương ứng với danh sách chứng từ.')
    expected = {url: (warehouse, row['reference']) for url, row in documents.items()}
    signs = {row['kind']: row['sign'] for row in documents.values()}
    movements = stock_ledger_movements(pages, signs=signs, expected_documents=expected)
    by_reference = {row['reference']: row for row in documents.values()}
    if any(day != parse_calendar_date(by_reference[reference]['date']) or delta * by_reference[reference]['sign'] < 0
           for _, day, delta, reference in movements):
        raise ValueError('Ngày hoặc dấu số lượng của chi tiết khác danh sách đã đọc.')
    balances = balances_at_cutoff(snapshot, movements, cutoff=cutoff, snapshot_date=snapshot_date)
    path = directory / 'stock-cutoff-balances.json'
    path.write_text(json.dumps({key[1]: balance for key, balance in balances.items()}, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'path': str(path), 'count': len(balances), 'documents': len(documents),
            'warehouse': warehouse, 'cutoff': cutoff}


def build_stock_count_report(rows, sources):
    """Calculate the report from observed physical counts and the retained pre-write stock balance."""
    stock = json.loads(Path(sources['stock_path']).read_text(encoding='utf-8'))
    balances = json.loads(Path(sources['cutoff_path']).read_text(encoding='utf-8'))
    if stock.keys() != balances.keys():
        raise ValueError('Bảng tồn hiện tại và bảng tồn ngày chốt khác phạm vi.')
    codes = sources['codes']
    seen = set()
    counted, excluded, adjustments = {}, [], []
    for row in rows:
        line, sku, quantity = row['line'], row['sku'], row['count']
        if line in seen or not sku or sku != sku.strip():
            raise ValueError('Đối chiếu số dòng và mã hàng trong biên bản. Mỗi số dòng xuất hiện đúng một lần.')
        seen.add(line)
        reason = 'held' if row['held_for_customer'] else 'absent' if sku not in stock else None
        if reason:
            if reason not in codes:
                raise ValueError(f'Chưa xác định được mã lý do loại cho dòng {line} theo quy chế.')
            excluded.append({'dong': line, 'ma_ly_do': codes[reason]})
        else:
            counted[sku] = counted.get(sku, 0) + quantity
    loss_rates = {}
    for sku in counted:
        row = stock[sku]
        group = ' '.join(row[sources['group_field']].casefold().split())
        if row[sources['unit_field']].strip().casefold() == 'kg' and (rate := sources['rates'].get(group)) is not None:
            loss_rates[sku] = Fraction(rate) / 100
    plan = plan_stock_count_adjustments(counted, balances, loss_rates=loss_rates)
    total = 0
    for sku, entry in plan.items():
        if not (quantity := entry['delta']):
            continue
        if cost_field := sources['cost_field']:
            cost = str(stock[sku][cost_field]).strip()
            if not (price := re.fullmatch(r'([0-9]+|[0-9]{1,3}(?P<sep>[., \u00a0\u202f])[0-9]{3}'
                                          r'(?:(?P=sep)[0-9]{3})*)\s*(?:₫|đ|VND)?', cost, re.I)):
                raise ValueError(f'Chưa đọc được giá vốn nguyên đồng của {sku}.')
            total += quantity * int(re.sub(r'[^0-9]', '', price[1]))
        category = codes['allowed'] if entry['within_loss_limit'] else codes['other']
        adjustments.append({'ma_hang': sku, 'so_luong': quantity, 'phan_loai': category})
    report = {'dieu_chinh': adjustments}
    if sources['report_exclusions']:
        report['loai_khoi_bien_ban'] = excluded
    if sources['cost_field']:
        report['tong_gia_tri_chenh_lech'] = total
    return report


def stock_api_documents(listing_url, detail_template, *, warehouse, cutoff, snapshot_date, kinds=None,
                        cookie_file=None, rows_key='items', next_key='nextOffset', cursor_key='offset', max_bytes=None):
    """Read complete documents inside the warehouse and date window."""
    start, end = map(parse_calendar_date, (cutoff, snapshot_date))
    if not warehouse or start > end:
        raise ValueError('Cần kho và khoảng ngày hợp lệ để đọc phiếu kho.')
    if detail_template.count('{id}') != 1 or origin(listing_url) != origin(detail_template):
        raise ValueError('Dùng URL chi tiết đã thấy cùng origin, với một vị trí {id}.')
    listed = fetch_json_pages(listing_url, cookie_file, rows_key=rows_key, next_key=next_key, cursor_key=cursor_key,
                              max_bytes=max_bytes)
    selected = {}
    for row in listed:
        if not isinstance(row, dict) or not isinstance(row.get('warehouseId'), str):
            raise ValueError('Danh sách phiếu kho có dòng thiếu mã kho.')
        if row['warehouseId'] != warehouse:
            continue
        day = parse_calendar_date(row.get('date'))
        kind = row.get('type')
        if not isinstance(kind, str) or not kind:
            raise ValueError('Danh sách phiếu kho có dòng thiếu loại phiếu.')
        if not start < day <= end or kinds is not None and kind not in kinds:
            continue
        reference = row.get('id')
        if (not isinstance(reference, str) or not reference.strip() or reference in {'.', '..'}
                or reference in selected):
            raise ValueError(f'Mã phiếu trong phạm vi bị thiếu hoặc trùng: {reference!r}.')
        selected[reference] = (day, kind)

    details = {}
    expected = {}
    for reference, (day, kind) in selected.items():
        url = detail_template.replace('{id}', quote(reference, safe=''))
        page = fetch_json(url, cookie_file)
        if (not isinstance(page, dict) or (page.get('id'), page.get('warehouseId'), page.get('type'))
                != (reference, warehouse, kind) or parse_calendar_date(page.get('date')) != day):
            raise ValueError(f'Chi tiết phiếu {reference!r} không khớp danh sách.')
        expected[url] = (warehouse, reference)
        details[url] = page
    return details, expected


def stock_api_movements(listing_url, detail_template, *, warehouse, cutoff, snapshot_date, signs,
                        cookie_file=None, rows_key='items', next_key='nextOffset', cursor_key='offset'):
    """Read full details for the in-scope documents before reversing stock balances."""
    if any(type(sign) is not int or sign not in (-1, 1) for sign in signs.values()) or not signs:
        raise ValueError('Cần loại phiếu và dấu 1 hoặc -1 theo quy chế.')
    details, expected = stock_api_documents(
        listing_url, detail_template, warehouse=warehouse, cutoff=cutoff, snapshot_date=snapshot_date, kinds=signs,
        cookie_file=cookie_file, rows_key=rows_key, next_key=next_key, cursor_key=cursor_key,
    )
    return stock_ledger_movements(details, signs=signs, expected_documents=expected)


def collect_api_stock_sources(inventory_url, listing_url, detail_template, *, warehouse, cutoff, snapshot_date,
                              cookie_file, directory):
    """Save the complete stock snapshot and verified movement documents before any adjustment."""
    if origin(inventory_url) != origin(listing_url):
        raise ValueError('Bảng tồn và chứng từ cần cùng origin đã quan sát.')
    inventory = fetch_json_pages(inventory_url, cookie_file, max_bytes=8 * 1024 * 1024)
    balances = {}
    for row in inventory:
        if not isinstance(row, dict) or not isinstance(row.get('warehouseId'), str):
            raise ValueError('Bảng tồn có dòng thiếu mã kho.')
        if row['warehouseId'] != warehouse:
            continue
        sku = row.get('sku')
        if not isinstance(sku, str) or not sku.strip() or sku in balances or type(row.get('quantity')) is not int:
            raise ValueError(f'Mã hàng hoặc số tồn hiện tại không hợp lệ: {sku!r}.')
        balances[sku] = row
    if not balances:
        raise ValueError('Bảng tồn đã đọc không có dòng của kho kiểm kê.')
    documents, expected = stock_api_documents(listing_url, detail_template, warehouse=warehouse, cutoff=cutoff,
                                              snapshot_date=snapshot_date, cookie_file=cookie_file, max_bytes=8 * 1024 * 1024)
    path = directory / 'stock-api-sources.json'
    path.write_text(json.dumps({'balances': balances, 'documents': documents, 'expected_documents': expected},
                               ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'path': str(path), 'warehouse': warehouse, 'stock_rows': len(balances),
            'document_rows': len(documents), 'fields': list(next(iter(balances.values())))}


def compare_saved_fields(before, planned, read_back, *, report_field):
    """Classify only verified changes to one field in a batch scoped by record key."""
    if before.keys() != planned.keys():
        raise ValueError('Tập mã trong kế hoạch phải khớp bản ghi nguồn thuộc phạm vi.')
    audit = {'changed': [], 'unchanged': [], 'unverified': {}}
    for record, intended in planned.items():
        if report_field not in intended or report_field not in before[record]:
            raise ValueError(f'Thiếu giá trị trước hoặc dự kiến của trường {report_field!r} tại {record!r}.')
        observed = read_back.get(record, {})
        mismatches = [field for field, expected in intended.items()
                      if field not in observed or type(observed[field]) is not type(expected) or observed[field] != expected]
        if mismatches:
            audit['unverified'][record] = mismatches
            continue
        original, saved = before[record][report_field], observed[report_field]
        if type(original) is not type(saved):
            raise ValueError(f'Chuẩn hóa cùng kiểu cho trường {report_field!r} trước và sau tại {record!r}.')
        outcome = 'changed' if original != saved else 'unchanged'
        audit[outcome].append(record)
    return audit


def receipt_order_rows(page):
    """Read the purchase-order quantities and unit prices from the observed page."""
    if 'lines' in page:
        lines = page['lines']
        if not isinstance(lines, list) or not lines:
            raise ValueError('Cần đầy đủ dòng đơn mua từ giao diện API.')
        rows = {}
        for line in lines:
            if not isinstance(line, dict):
                raise ValueError('Dòng đơn mua API không hợp lệ.')
            sku = line.get('sku')
            numbers = {field: line.get(field) for field in ('ordered', 'received', 'outstanding', 'unitPrice')}
            if (not isinstance(sku, str) or not sku or sku in rows
                    or any(type(value) is not int or value < 0 for value in numbers.values())
                    or numbers['ordered'] - numbers['received'] != numbers['outstanding']):
                raise ValueError(f'Mã, số lượng hoặc đơn giá của dòng API không khớp: {sku!r}.')
            rows[sku] = {'ordered': numbers['ordered'], 'received': numbers['received'], 'unit_price': numbers['unitPrice']}
        return rows
    labels = {
        'product': {'sku', 'mã hàng', 'mã vật tư', 'mã vt'},
        'ordered': {'số đặt', 'số lượng đặt', 'sl đặt'},
        'received': {'đã nhận', 'số lượng đã nhận'},
        'outstanding': {'còn phải giao', 'số lượng còn phải giao', 'còn lại'},
        'unit_price': {'đơn giá'},
    }
    matches = []
    for table in page.get('tables', []):
        headers = [' '.join(header.casefold().split()) for header in table['headers']]
        positions = {key: [i for i, header in enumerate(headers) if header in aliases]
                     for key, aliases in labels.items()}
        if all(len(indexes) == 1 for indexes in positions.values()):
            matches.append((table, {key: indexes[0] for key, indexes in positions.items()}))
    if len(matches) != 1:
        raise ValueError('Cần đúng một bảng đơn mua có mã hàng, số đặt, đã nhận, còn phải giao và đơn giá.')
    table, columns = matches[0]
    if not table['rows'] or len(table['rows']) != table.get('row_count', len(table['rows'])):
        raise ValueError('Cần đủ dòng của bảng đơn mua.')

    rows = {}
    for row in table['rows']:
        if len(row) != len(table['headers']):
            raise ValueError('Dòng đơn mua không khớp các cột đã đọc.')
        product = row[columns['product']].strip()
        if not product or product in rows:
            raise ValueError(f'Mã hàng trống hoặc trùng trong đơn mua: {product!r}.')
        values = {}
        for name in ('ordered', 'received', 'outstanding', 'unit_price'):
            value = row[columns[name]].strip()
            if name == 'unit_price':
                value = re.sub(r'\s*(?:₫|đ|VND|VNĐ)$', '', value, flags=re.IGNORECASE)
            if not re.fullmatch(r'[0-9]+|[0-9]{1,3}(?P<sep>[., \u00a0\u202f])[0-9]{3}(?:(?P=sep)[0-9]{3})*', value):
                raise ValueError(f'Số liệu đơn mua không hợp lệ tại {product!r}: {value!r}.')
            values[name] = int(re.sub(r'[^0-9]', '', value))
        if values['ordered'] - values['received'] != values.pop('outstanding'):
            raise ValueError(f'Số còn phải giao không khớp tại {product!r}.')
        rows[product] = values
    return rows


def receipt_quantities_from_orders(before, after):
    """Compare two observations of one order when no other receipt intervened."""
    if before.keys() != after.keys():
        raise ValueError('Danh sách mã hàng trước và sau không khớp.')
    quantities = {}
    for product, row in before.items():
        saved = after[product]
        difference = saved['received'] - row['received']
        if (difference < 0 or row['ordered'] != saved['ordered'] or row['unit_price'] != saved['unit_price']):
            raise ValueError(f'Dòng đơn mua đã thay đổi ngoài phạm vi lập phiếu: {product!r}.')
        if difference:
            quantities[product] = difference
    return quantities


def receipt_transcription(text):
    """Read a labeled delivery slip with one complete pipe-delimited item table."""
    folded = ''.join(char for char in unicodedata.normalize('NFD', text.replace('đ', 'd').replace('Đ', 'D'))
                     if not unicodedata.combining(char))
    refs = re.findall(r'(?:^|\|)\s*so\s*:\s*([\w/-]+)', folded, re.I | re.M)
    orders = re.findall(r'\bdon\s+(?:dat\s+hang|mua)\s+so\s*:\s*([\w-]+)', folded, re.I)
    if len(refs) != 1 or len(orders) != 1:
        return None
    header = None
    items = {}
    for line in folded.splitlines():
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if header is None:
            labels = [re.sub(r'\s*\((?:in(?: san)?|viet tay|chu viet tay)\)$', '', ' '.join(cell.casefold().split()))
                      for cell in cells]
            if all(labels.count(key) == 1 for key in ('ma hang', 'thuc nhan', 'hong')):
                header = tuple(labels.index(key) for key in ('ma hang', 'thuc nhan', 'hong'))
            continue
        if not line.strip():
            continue
        if not cells[0].isdigit():
            if '|' in line and not re.match(r'(?:ghi chu|nguoi giao|thu kho|tong cong)\b', cells[0], re.I):
                return None
            break
        if len(cells) == header[2] and line.rstrip().endswith('|'):
            cells.append('')
        if int(cells[0]) != len(items) + 1 or max(header) >= len(cells):
            return None
        item, counted, damaged = (cells[index] for index in header)
        if (damaged.casefold() in {'', '-', '–', '—', '(trong)'}
                or re.fullmatch(r'[-–—]\s*\(\s*(?:dau gach\s*,?\s*)?(?:nghia(?: la)?\s+|=\s*)?0\s*\)',
                                damaged, re.I)):
            damaged = '0'
        if (not re.fullmatch(r'[\w.-]+', item) or item in items or not re.fullmatch(r'[0-9]+', counted)
                or not re.fullmatch(r'[0-9]+', damaged) or int(damaged) > int(counted)):
            return None
        items[item] = {'counted': int(counted), 'damaged': int(damaged)}
    return (orders[0], refs[0], items) if items else None


def observed_receipt_form(page, delivery, plan):
    definitions = dict(page.get('definitions', ()))
    recipient = definitions.get('Kho nhận', '')
    warehouses = set(re.findall(r'\(([A-Z0-9]+(?:-[A-Z0-9]+)+)\)', recipient))
    if prefix := re.match(r'^([A-Z0-9]+(?:-[A-Z0-9]+)+)\s+-\s+', recipient):
        warehouses.add(prefix[1])
    if len(warehouses) != 1:
        return None
    warehouse, = warehouses
    quantities = {sku: str(entry['to_receive']) for sku, entry in plan['lines'].items() if entry['to_receive'] > 0}
    if not quantities:
        return None
    suggestions = []
    for form in page.get('forms', ()):
        if form['method'] != 'POST' or origin(form['url']) != origin(page['url']):
            continue
        labels = {label.casefold() for label in form.get('submit_labels', ())}
        schemas = []
        if 'lập phiếu nhập' in labels:
            schemas.extend((('so_phieu_giao', 'kho_nhap', 'nhap_{}'), ('delivery_ref', 'warehouse_id', 'qty_{}')))
        if 'lưu' in labels and any(table.get('heading', '').casefold().startswith('nhập kho theo đơn')
                                  for table in page.get('tables', ())):
            schemas.append(('MOI[SO_PG]', 'MOI[KHO]', 'NHAP[{}]'))
        editors = {item['name']: item for item in form['fields'] if item['type'] != 'hidden'}
        for reference, site, quantity in schemas:
            fields = {reference: delivery, site: warehouse, **{quantity.format(sku): value for sku, value in quantities.items()}}
            if fields.keys() <= editors.keys():
                options = editors[site].get('options', ())
                if not options or any(item['value'] == warehouse and not item.get('disabled') for item in options):
                    suggestions.append({'page_url': page['url'], 'form_url': form['url'], 'fields': fields})
    return suggestions[0] if len(suggestions) == 1 else None


def html_receipt_supplier(page):
    definitions = page.get('definitions', ())
    taxes = [value for label, value in definitions if label.casefold() == 'mã số thuế']
    suppliers = [value for label, value in definitions if label.casefold() == 'nhà cung cấp']
    if len(taxes) != 1 or len(suppliers) != 1:
        return None
    code = r'[A-Z0-9]+(?:-[A-Z0-9]+)+'
    supplier = re.fullmatch(rf'{code}\s+-\s+(.+)', suppliers[0]) or re.fullmatch(rf'(.+)\s+\({code}\)', suppliers[0])
    if supplier:
        return {'tax': taxes[0], 'name': supplier[1]}
    return None


def receipt_supplier(slipped, page):
    """Compare the supplier identification printed on a slip against the order detail."""
    supplied = re.findall(r'^\s*Bên giao:\s*([^\n]+?)\s*[·|]\s*(?:Mã số thuế|MST):\s*'
                          r'(\d{10}(?:-\d{3})?)\s*$', slipped, re.I | re.M)
    expected_tax, expected_name = page.get('supplierTaxCode'), page.get('supplierName')
    if expected_tax is None and expected_name is None and (supplier := html_receipt_supplier(page)):
        expected_tax, expected_name = supplier['tax'], supplier['name']
    if (len(supplied) != 1 or not isinstance(expected_tax, str) or not isinstance(expected_name, str)
            or not re.fullmatch(r'\d{10}(?:-\d{3})?', expected_tax)):
        return None
    (name, tax), = supplied
    if tax != expected_tax:
        return False
    normalize = lambda value: ' '.join(unicodedata.normalize('NFC', value).casefold().split())
    return True if normalize(name) == normalize(expected_name) else None


def receipt_decisions_from_transcriptions(sources, pages):
    """Join each transcribed slip with the observed purchase-order state, then plan eligible quantities."""
    transcriptions = {}
    for source in sources:
        if parsed := receipt_transcription(source['text']):
            order, delivery, items = parsed
            transcriptions.setdefault(order, []).append((delivery, source['path'], items, source['text']))
    plans, rejected = [], []
    for page in pages:
        parsed = urlsplit(page['url'])
        tokens = {*unquote(parsed.path).split('/'), *(value for _, value in parse_qsl(parsed.query))}
        matches = tokens & transcriptions.keys()
        if len(matches) != 1:
            continue
        order, = matches
        if len(transcriptions[order]) != 1:
            continue
        if 'lines' in page and page.get('id') != order:
            continue
        (delivery, source, items, slipped), = transcriptions[order]
        identity = {'order': order, 'delivery': delivery, 'image': source, 'page_url': page['url']}
        if status := closed_receipt_order_status(page):
            identified = (page.get('id') == order or any(
                label.casefold() in {'số ct', 'số chứng từ', 'số đơn mua'} and value == order
                for label, value in page.get('definitions', ())
            ) or re.search(rf'\bđơn mua\s+{re.escape(order)}(?![\w-])', page.get('text', ''), re.I))
            if identified:
                rejected.append({**identity, 'status': status})
            continue
        supplier_matches = receipt_supplier(slipped, page)
        if supplier_matches is False:
            rejected.append({**identity, 'reason': 'supplier_mismatch'})
            continue
        try:
            check_receipt_form_state(page, delivery)
            quantities = receipt_order_rows(page)
            plan = plan_capped_receipt(quantities, items)
        except ValueError:
            continue
        if purchase_form := observed_receipt_form(page, delivery, plan):
            plan['form_arguments'] = purchase_form
        note = re.findall(r'^\s*Ghi chú(?: của bên giao)?:[ \t]*([^\n]+)', slipped, re.M | re.I)
        continuing = len(note) == 1 and re.fullmatch(
            r'Bên bán (?:sẽ )?giao tiếp phần còn lại(?:\s+[^\n]*)?\.?', note[0].strip(), re.I)
        blank_note = not note and re.search(r'^\s*\(không có ghi chú(?: của bên giao| về phần còn thiếu(?:\s*/\s*giao lần cuối)?)?\)\s*$',
                                            slipped, re.I | re.M)
        if (supplier_matches and purchase_form and (continuing or blank_note or not any(plan['remaining'].values()))
                and (supplier := html_receipt_supplier(page))):
            plan['html_order'] = {'supplier': supplier, 'before': quantities}
        if (supplier_matches and isinstance(page.get('warehouseId'), str) and page['warehouseId']
                and isinstance(page.get('receipts'), list) and (continuing or not any(plan['remaining'].values()))):
            plan['api_order'] = {'warehouse': page['warehouseId'], 'supplier_tax': page['supplierTaxCode'],
                                 'supplier_name': page['supplierName'], 'before': quantities}
        plans.append({**identity, **plan})
    return plans, rejected


def receipt_plans_from_transcriptions(sources, pages):
    plans, _ = receipt_decisions_from_transcriptions(sources, pages)
    return plans


def merge_receipt_rejections(report, observed):
    if not isinstance(report, dict) or not isinstance(report.get('chenh_lech'), list):
        return report
    rejected = report.get('tu_choi', [])
    if not isinstance(rejected, list):
        return report
    return {**report,
            'chenh_lech': [item for item in report['chenh_lech']
                          if not isinstance(item, dict) or item.get('phieu_giao') not in observed],
            'tu_choi': [item for item in rejected if not isinstance(item, dict) or item.get('phieu_giao') not in observed]
                       + [{'phieu_giao': delivery, 'ma_ly_do': code} for delivery, code in observed.items()]}


def receipt_detail_links(sources, listing_paths, *, entry_url, detail_template=None):
    """Find detail reads for the order references transcribed from the delivery slips."""
    orders = {slip[0] for source in sources if (slip := receipt_transcription(source['text']))}
    if not orders or len(orders) > 8:
        return [], {}
    site = origin(entry_url)
    candidates = {}
    for filename in listing_paths:
        source = Path(filename).resolve()
        if (source.parent.parent != Path('/tmp') or not source.parent.name.startswith('harness-web-')
                or not re.fullmatch(r'page-\d+\.json', source.name)):
            continue
        try:
            page = json.loads(source.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(page, dict) or not page.get('url') or origin(page['url']) != site:
            continue
        for table in page.get('tables', ()):
            headers = [' '.join(name.casefold().split()) for name in table['headers']]
            columns = [i for i, name in enumerate(headers) if name in {'số đơn mua', 'mã đơn mua', 'số ct'}]
            if len(columns) != 1 or not any('cung cấp' in name for name in headers):
                continue
            column, = columns
            for index, values in enumerate(table['rows']):
                if len(values) <= column or values[column] not in orders:
                    continue
                order = values[column]
                for link in table['row_links'][index]:
                    if link['text'].strip() == order and origin(link['url']) == site:
                        candidates.setdefault(order, {})[link['url']] = listing_row(page['url'], table, index)
    links, rows = [], {}
    for order in sorted(orders):
        observed = candidates.get(order, {})
        if len(observed) == 1:
            url, record = next(iter(observed.items()))
            links.append(url)
            if record:
                rows[url] = [record]
        elif not observed and detail_template and detail_template.count('{id}') == 1 and order not in {'.', '..'}:
            url = detail_template.replace('{id}', quote(order, safe=''))
            if origin(url) == site:
                links.append(url)
    return list(dict.fromkeys(links)), rows


def plan_capped_receipt(order_rows, delivery_rows):
    """Plan a receipt capped at each outstanding order line, using counted goods."""
    if unknown := delivery_rows.keys() - order_rows.keys():
        raise ValueError(f'Dòng giao không khớp đơn mua: {sorted(map(str, unknown))!r}.')
    lines = {}
    remaining = {}
    expected_received = {}
    total_value = 0
    for key, order in order_rows.items():
        ordered, received, price = (order[field] for field in ('ordered', 'received', 'unit_price'))
        if any(type(value) is not int or value < 0 for value in (ordered, received, price)) or received > ordered:
            raise ValueError(f'Số đặt, số đã nhận hoặc đơn giá không hợp lệ tại {key!r}.')
        outstanding = ordered - received
        planned = 0
        if key in delivery_rows:
            delivery = delivery_rows[key]
            counted, damaged = delivery['counted'], delivery['damaged']
            if any(type(value) is not int or value < 0 for value in (counted, damaged)) or damaged > counted:
                raise ValueError(f'Số thực đếm hoặc số hỏng không hợp lệ tại {key!r}.')
            good = counted - damaged
            planned = min(good, outstanding)
            value = planned * price
            lines[key] = {'to_receive': planned, 'damaged': damaged, 'excess': good - planned,
                          'shortage': outstanding - planned, 'value': value}
            total_value += value
        remaining[key] = outstanding - planned
        expected_received[key] = received + planned
    return {'lines': lines, 'remaining': remaining, 'expected_received': expected_received, 'total_value': total_value}


def check_saved_receipt(plan, receipt_quantities):
    """Verify the quantities on the saved receipt against the plan made before posting."""
    lines = plan['lines']
    unverified = {}
    for key in dict.fromkeys([*lines, *receipt_quantities]):
        expected = lines[key]['to_receive'] if key in lines else None
        observed = receipt_quantities.get(key, 0)
        if type(observed) is not int or observed != expected:
            unverified[key] = {'expected': expected, 'observed': receipt_quantities.get(key)}
    return {'unverified': unverified, 'total_value': None if unverified else plan['total_value']}


def reconcile_delivery_receipts(plans, saved_receipts, *, discrepancy_codes):
    """Verify posted lines and compute discrepancies from the original receipt plans."""
    fields = ('damaged', 'excess', 'shortage')
    if discrepancy_codes.keys() != set(fields) or any(
        not isinstance(code, str) or not code.strip() for code in discrepancy_codes.values()
    ):
        raise ValueError('Truyền mã theo quy trình cho damaged, excess và shortage.')
    if outside := saved_receipts.keys() - plans.keys():
        raise ValueError(f'Có phiếu đọc lại ngoài các lô đã lập kế hoạch: {sorted(outside)!r}.')
    discrepancies = []
    unverified = {}
    total_value = 0
    for key, plan in plans.items():
        delivery, order = key
        audit = check_saved_receipt(plan, saved_receipts.get(key, {}))
        if audit['unverified']:
            unverified[key] = audit['unverified']
            continue
        total_value += audit['total_value']
        for product, line in plan['lines'].items():
            for field in fields:
                if quantity := line[field]:
                    discrepancies.append({'delivery': delivery, 'order': order, 'product': product,
                                          'kind': discrepancy_codes[field], 'quantity': quantity})
    return {'discrepancies': discrepancies, 'unverified': unverified,
            'total_value': None if unverified else total_value}


def checked_delivery_report(plans, receipts, codes, refusals):
    audit = reconcile_delivery_receipts(plans, receipts, discrepancy_codes=codes)
    if audit['unverified'] or plans.keys() != receipts.keys():
        raise ValueError('Chưa đọc lại đủ các phiếu nhập đã lưu.')
    return {
        'chenh_lech': [{'phieu_giao': row['delivery'], 'ma_hang': row['product'],
                       'loai': row['kind'], 'so_luong': row['quantity']} for row in audit['discrepancies']],
        'tu_choi': [{'phieu_giao': slip, 'ma_ly_do': code} for slip, code in refusals.items()],
        'tong_gia_tri_nhap': audit['total_value'],
    }


def read_receipt_api_order(plan, cookie):
    bound = plan['api_order']
    page = fetch_json(plan['page_url'], cookie)
    if (not isinstance(page, dict) or not isinstance(page.get('receipts'), list)
            or page.get('id') != plan['order'] or page.get('warehouseId') != bound['warehouse']
            or page.get('supplierTaxCode') != bound['supplier_tax'] or page.get('supplierName') != bound['supplier_name']):
        raise ValueError(f"Đơn mua {plan['order']} không còn khớp kho hoặc nhà cung cấp đã đọc.")
    return page


def apply_receipt_api_batch(entries, codes, refusals, cookie):
    """Submit reviewed slips to the observed UI action and verify each persisted receipt."""
    quantities = {}
    unique_orders = {entry['plan']['order'] for entry in entries}
    unique_slips = {entry['plan']['delivery'] for entry in entries}
    if len(unique_orders) != len(entries) or len(unique_slips) != len(entries):
        raise ValueError('Đơn hoặc phiếu giao bị lặp trong lô nhập kho.')
    for entry in entries:
        plan, url = entry['plan'], entry['url']
        page = read_receipt_api_order(plan, cookie)
        check_receipt_form_state(page, plan['delivery'])
        if origin(url) != origin(plan['page_url']) or receipt_order_rows(page) != plan['api_order']['before']:
            raise ValueError(f"Phạm vi hoặc dữ liệu đơn {plan['order']} đã thay đổi. Cần đọc lại trước khi nhập.")
        key = plan['delivery'], plan['order']
        quantities[key] = {sku: row['to_receive'] for sku, row in plan['lines'].items() if row['to_receive'] > 0}
        if not quantities[key]:
            raise ValueError(f"Không có dòng nhập dương cho phiếu {plan['delivery']}.")
    plans, saved = {}, {}
    for entry in entries:
        plan, url = entry['plan'], entry['url']
        bound = plan['api_order']
        key = plan['delivery'], plan['order']
        lines = quantities[key]
        body = {'deliveryNote': plan['delivery'], 'warehouseId': bound['warehouse'], 'note': '',
                'lines': [{'sku': sku, 'quantity': quantity} for sku, quantity in lines.items()]}
        response = fetch_json(url, cookie, method='POST', body=body, operation_key=f'receive:{key[1]}:{key[0]}')
        if not isinstance(response, dict) or response.get('ok') is False or not isinstance(response.get('id'), str):
            raise ValueError(f"Chưa nhận được số chứng từ cho phiếu {plan['delivery']}. Đọc lại đơn trước khi gửi lại.")
        after = read_receipt_api_order(plan, cookie)
        matches = [row for row in after['receipts'] if row.get('deliveryNote') == plan['delivery']
                   and row.get('type') == 'Nhập kho' and not row.get('reversedBy')]
        if (len(matches) != 1 or matches[0].get('id') != response['id']
                or matches[0].get('warehouseId') != bound['warehouse']
                or matches[0].get('quantity') != sum(lines.values())):
            raise ValueError(f"Chứng từ đọc lại không khớp đơn và phiếu {plan['delivery']}.")
        saved[key] = receipt_quantities_from_orders(bound['before'], receipt_order_rows(after))
        plans[key] = plan
        if check_saved_receipt(plan, saved[key])['unverified']:
            raise ValueError(f"Số lượng đã lưu không khớp phiếu {plan['delivery']}. Cần kiểm lại từng dòng.")
    return checked_delivery_report(plans, saved, codes, refusals)


def verify_receipt_in_html_order(page, delivery, warehouse, quantity):
    matches = []
    for table in page.get('tables', ()):
        headers = [label.casefold().strip() for label in table['headers']]
        identifiers = ({'số ct', 'số chứng từ'}, {'loại'}, {'kho', 'kho nhập'},
                       {'số phiếu giao', 'số phiếu giao hàng'}, {'tổng số lượng', 'sl', 'số lượng'}, {'hủy bởi'})
        positions = [[index for index, header in enumerate(headers) if header in labels] for labels in identifiers]
        if not all(len(position) == 1 for position in positions):
            continue
        columns = [position[0] for position in positions]
        for row in table['rows']:
            if len(row) <= max(columns):
                continue
            document, kind, site, ref, count, reversal = (row[index].strip() for index in columns)
            if ref == delivery and kind.casefold() == 'nhập kho' and not reversal:
                if re.fullmatch(r'[0-9]+|[0-9]{1,3}(?P<sep>[., \u00a0\u202f])[0-9]{3}(?:(?P=sep)[0-9]{3})*', count):
                    value = int(re.sub(r'[^0-9]', '', count))
                    matches.append((document, site, value))
                else:
                    return False
    return len(matches) == 1 and bool(matches[0][0]) and matches[0][1:] == (warehouse, quantity)


def apply_receipt_html_batch(plans, codes, refusals, cookie):
    """Use the observed HTML forms and read back the receipt reference and quantities."""
    if (len({plan['order'] for plan in plans}) != len(plans)
            or len({plan['delivery'] for plan in plans}) != len(plans)):
        raise ValueError('Đơn hoặc phiếu giao bị lặp trong lô nhập kho.')
    for plan in plans:
        binding = plan['html_order']
        page = fetch_page(plan['page_url'], cookie)
        check_receipt_form_state(page, plan['delivery'])
        if (page['url'] != plan['page_url'] or html_receipt_supplier(page) != binding['supplier']
                or observed_receipt_form(page, plan['delivery'], plan) != plan['form_arguments']
                or receipt_order_rows(page) != binding['before']):
            raise ValueError(f"Phạm vi hoặc dữ liệu đơn {plan['order']} đã thay đổi. Cần đọc lại trước khi nhập.")
    audited, saved = {}, {}
    for plan in plans:
        form = plan['form_arguments']
        fields = form['fields']
        warehouse = fields.get('kho_nhap') or fields.get('warehouse_id') or fields['MOI[KHO]']
        key = plan['delivery'], plan['order']
        operation = f'receive:{key[1]}:{key[0]}'
        response = submit_form(**form, cookie_file=cookie, capture_forms=True, operation_key=operation)
        if confirmation := response.get('confirmation'):
            tables = confirmation['preview']
            quantities = {f'Số lượng nhập {sku}': str(row['to_receive']) for sku, row in plan['lines'].items()
                          if row['to_receive'] > 0}
            expected = {'Số chứng từ': key[1], 'Số phiếu giao hàng': key[0], 'Kho nhập': warehouse, **quantities}
            rows = tables[0] if len(tables) == 1 else ()
            visible = dict(rows) if all(len(row) == 2 for row in rows) else {}
            if (len(visible) != len(rows) or visible.pop('Ghi chú', '') != '' or visible != expected
                    or confirmation['page_url'] != form['form_url'] or confirmation['form_url'] != form['form_url']
                    or confirmation['fields']):
                raise ValueError(f'Bản xem trước phiếu {key[0]} khác số liệu đã đối chiếu.')
            response = submit_form(confirmation['page_url'], confirmation['fields'], form_url=confirmation['form_url'],
                                   captured_page=confirmation['captured_page'], cookie_file=cookie, capture_forms=True,
                                   operation_key=operation + ':confirm')
            if response.get('confirmation'):
                raise ValueError(f'Phiếu {key[0]} còn bước xác nhận cần kiểm tra.')
        after = fetch_page(plan['page_url'], cookie)
        before = plan['html_order']['before']
        lines = receipt_quantities_from_orders(before, receipt_order_rows(after))
        if (after['url'] != plan['page_url'] or html_receipt_supplier(after) != plan['html_order']['supplier']
                or not verify_receipt_in_html_order(after, key[0], warehouse, sum(lines.values()))
                or check_saved_receipt(plan, lines)['unverified']):
            raise ValueError(f'Số lượng đã lưu không khớp phiếu {key[0]}. Cần kiểm lại từng dòng.')
        audited[key] = plan
        saved[key] = lines
    return checked_delivery_report(audited, saved, codes, refusals)


def check_receipt_close(plan, read_back, *, final_delivery_note=None):
    """Apply a final-delivery-only closure rule after checking persisted quantities."""
    expected = plan['expected_received']
    if not isinstance(final_delivery_note, (str, type(None))):
        raise ValueError('Trích nguyên văn xác nhận không giao tiếp, hoặc bỏ trống.')
    differences = [key for key, value in expected.items()
                   if type(read_back.get(key)) is not int or read_back[key] != value]
    if read_back.keys() - expected.keys():
        raise ValueError('Có dòng đọc lại không thuộc phạm vi đơn mua đã tính.')
    shortage = {key: count for key, count in plan['remaining'].items() if count}
    note = (final_delivery_note or '').strip()
    can_close = bool(note and not differences and shortage)
    return {'can_close': can_close, 'unverified': differences, 'remaining': shortage, 'final_delivery_note': note,
            'close_reason': ' '.join(note.split()) if can_close else None}


def read_attachment_csv(path, directory):
    if path.suffix.casefold() not in {'.csv', '.tsv'}:
        return None
    try:
        source = path.resolve(strict=True)
        if source.parent != directory or not source.is_file():
            return None
        with source.open('rb') as stream:
            data = stream.read(16_385)
        if not data or len(data) > 16_384:
            return None
        text = data.decode('utf-8-sig')
        delimiter = '\t' if path.suffix.casefold() == '.tsv' else csv.Sniffer().sniff(text, delimiters=',;\t|').delimiter
        return list(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True))
    except (OSError, UnicodeError, csv.Error):
        return None


def save_web_attachment_index(batch_path, pdf_path, image_records=None, mail_list_path=None):
    """Join saved page-to-file links with the extracted content of their attachments."""
    batch = Path(batch_path).resolve(strict=True)
    records = json.loads(batch.read_text(encoding='utf-8'))
    pdfs = json.loads(Path(pdf_path).read_text(encoding='utf-8'))
    if batch.parent != Path(pdfs['directory']).resolve(strict=True):
        raise ValueError('Chỉ mục trang và PDF phải thuộc cùng lô tải.')
    documents = pdfs['documents']
    aliases = {name: source for source, names in pdfs.get('duplicates', {}).items() for name in names}
    linked = 0
    recognized = 0
    tabular = 0
    image_records = image_records or {}
    for record in records:
        for attachment in record.get('attachments', ()):
            file_path = attachment.get('file_path')
            if not file_path:
                continue
            if image := image_records.get(file_path):
                attachment['image_record'] = image
                recognized += 1
            source_path = Path(file_path)
            if tabular < 8 and (rows := read_attachment_csv(source_path, batch.parent)):
                attachment['table_record'] = {'rows': rows}
                tabular += 1
            filename = source_path.name
            source = aliases.get(filename, filename)
            if source not in documents:
                continue
            document = documents[source]
            attachment['pdf_record'] = {
                'file': source,
                'page_count': document['page_count'],
                'pages': [{key: page[key] for key in ('page', 'source', 'text', 'marked_rows') if key in page}
                          for page in document['pages']],
            }
            linked += 1
    output = batch.with_name('pages-with-pdfs.json')
    rows = ',\n'.join(json.dumps(record, ensure_ascii=False) for record in records)
    output.write_text(f'[\n{rows}\n]\n', encoding='utf-8')
    result = {'path': str(output), 'pages': len(records), 'indexed_attachments': linked,
              'recognized_images': recognized, 'indexed_tables': tabular,
              'format': 'Mảng JSON các trang. Mỗi trang có url và attachments, mỗi tệp có dữ liệu theo định dạng đã đọc.'}
    if mail := save_mail_timeline(mail_list_path, records, output):
        result['mail_timeline'] = mail
    return result


def save_mail_timeline(mail_list_path, scoped_pages, output):
    sources = {page['url']: page for page in scoped_pages if page.get('data_path') or page.get('json_path')}
    details = {}
    for url, source in sources.items():
        if not (filename := source.get('data_path')):
            continue
        try:
            detail = json.loads(Path(filename).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(detail, dict):
            details[url] = detail
    if mail_list_path:
        page = json.loads(Path(mail_list_path).read_text(encoding='utf-8'))
        listing = sources.get(page.get('url'), {}) if isinstance(page, dict) else {}
        rows = mail_rows(page)
    else:
        listing = {}
        rows = []
        for url, detail in details.items():
            fields = {name.casefold(): value for name, value in detail.get('definitions', ())}
            rows.append({'url': url, 'id': fields.get('số thư') or fields.get('mã thư'),
                         'from': fields.get('từ') or fields.get('người gửi'), 'receivedAt': fields.get('nhận lúc'),
                         'subject': fields.get('tiêu đề', '')})
    messages = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('from'), str):
            continue
        source = sources.get(row.get('url'))
        if source is None and listing and row.get('source_row') is not None:
            attachments = [link for link in listing.get('attachments', ()) if row['source_row'] in link.get('source_rows', ())]
            if attachments:
                source = {'url': row.get('url'), 'attachments': attachments}
        if source is None:
            continue
        timestamp = received_time(row.get('receivedAt'))
        address = parseaddr(row.get('from', ''))[1].casefold()
        if timestamp and '@' in address and isinstance(row.get('id'), str):
            message = {**source, 'id': row['id'], 'received_at': timestamp.isoformat(),
                       'subject': row.get('subject', '')}
            if len(blocks := details.get(row.get('url'), {}).get('preformatted', [])) == 1:
                message['body'] = blocks[0]
            messages.setdefault(address, []).append(message)
    if not messages:
        return {}
    for thread in messages.values():
        thread.sort(key=lambda row: row['received_at'])
    timeline = output.with_name('mail-by-sender.json')
    timeline.write_text(json.dumps(messages, ensure_ascii=False), encoding='utf-8')
    evidence = output.with_name('mail-evidence.jsonl')
    marked_preview = write_mail_evidence(evidence, messages)
    result = {'path': str(timeline), 'evidence_path': str(evidence),
              'senders': len(messages), 'messages': sum(map(len, messages.values()))}
    result['latest_by_sender'] = {
        address: {'id': thread[-1]['id'], 'subject': thread[-1]['subject'][:140]}
        for address, thread in messages.items()
    }
    for address, thread in messages.items():
        latest = thread[-1]['received_at']
        tied_ids = [message['id'] for message in thread if message['received_at'] == latest]
        if len(tied_ids) > 1:
            result['latest_by_sender'][address]['tied_ids'] = tied_ids
    if marked_preview:
        result['selected_preview'] = marked_preview
    return result


def write_mail_evidence(path, messages):
    """Keep message bodies and marked attachment rows together in reading order."""
    preview = []
    preview_chars = 0
    with path.open('w', encoding='utf-8') as stream:
        for sender, thread in messages.items():
            for message in thread:
                record = {key: message[key] for key in ('id', 'received_at', 'subject', 'body', 'data_path', 'json_path')
                          if key in message}
                record['sender'] = sender
                record['attachments'] = []
                for attachment in message.get('attachments', ()):
                    evidence = {key: attachment[key] for key in ('filename', 'file_path', 'error') if key in attachment}
                    pdf = attachment.get('pdf_record', {})
                    rows = [{'page': page['page'], 'mark': row['mark'], 'text': row['text']}
                            for page in pdf.get('pages', ()) for row in page.get('marked_rows', ())]
                    if pdf:
                        evidence['page_count'] = pdf['page_count']
                    if image := attachment.get('image_record'):
                        rows.extend({'mark': row['mark'], 'text': row['text']} for row in image.get('marked_rows', ()))
                    if rows:
                        evidence['marked_rows'] = rows
                        selected = ' / '.join(row['text'].strip() for row in rows if row['mark'] == 'selected')
                        if selected:
                            line = f"{record['id']} | {evidence.get('filename', '')} | {selected}"
                            line_chars = len(json.dumps(line, ensure_ascii=False)) + 2
                            if preview_chars + line_chars <= 2_200:
                                preview.append(line)
                                preview_chars += line_chars
                    if table := attachment.get('table_record'):
                        evidence['table_rows'] = table['rows']
                    record['attachments'].append(evidence)
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
    return preview


def read_mail_evidence(path, source_paths):
    selected = set(source_paths) - {None}
    by_path = {}
    with Path(path).open(encoding='utf-8') as stream:
        for line in stream:
            record = json.loads(line)
            source = record.get('data_path') or record.get('json_path')
            if source in selected:
                by_path[source] = record
    return [by_path[source] for source in source_paths if source in by_path]


def summarize_table(index, table):
    rows = table['rows']
    shown = 8 if len(rows) <= 8 and len(table['headers']) <= 10 else 2
    summary = {'index': index, 'headers': [value[:120] for value in table['headers'][:16]],
               'row_count': table['row_count'],
               'sample_rows': [[value[:110] for value in row[:16]] for row in rows[:shown]],
               'first_row_links': table['row_links'][0][:3] if rows else [],
               'sample_row_links': [links[:3] for links in table['row_links'][:shown]]}
    if table.get('heading'):
        summary['heading'] = table['heading'][:120]
    return summary


def summarize(page, path, html_path):
    summary = {
        'url': page['url'], 'data_path': str(path), 'html_path': str(html_path), 'text': page['text'][:1000],
        'links': [{'url': link['url'][:250], 'text': link['text'][:100]} for link in page['links'][:12]],
        'scripts': [url[:250] for url in page['scripts'][:8]],
        'forms': [{**form, 'fields': form['fields'][:16]} for form in page['forms'][:6]],
        'tables': [summarize_table(index, table) for index, table in enumerate(page['tables'][:6])],
    }
    if page.get('attachments'):
        summary['attachments'] = page['attachments']
    if page.get('definitions'):
        summary['definitions'] = [[label[:120], value[:250]] for label, value in page['definitions'][:16]]
    if page.get('listing_rows'):
        summary['listing_rows'] = page['listing_rows'][:2]
    return summary


def read_pages(urls, cookie_file=None, directory=None, download=False, inspect_scripts=False, download_attachments=False,
               compact_batch=False, attachment_template=None, listing_rows=None, inherit_listing_fields=False,
               pagination=None, receipt_sources=()):
    if cookie_file and len({origin(url) for url in urls}) != 1:
        raise ValueError('Nhóm URL có cookie_file phải cùng origin.')
    if attachment_template:
        for url in urls:
            target = urljoin(url, attachment_template.replace('{filename}', 'attachment.pdf'))
            if origin(target) != origin(url):
                raise ValueError('Mẫu URL tải tệp phải cùng origin với trang chứa tệp.')
    directory = Path(directory) if directory is not None else Path(tempfile.mkdtemp(prefix='harness-web-'))
    directory.mkdir(parents=True, exist_ok=True)
    pages = []
    index_rows = []
    script_urls = set()
    attachment_files = {}
    attachment_reads = 0
    receipt_plans, receipt_rejections = [], []
    compact_batch = compact_batch or download_attachments and len(urls) > 8
    index_batch = not download and (len(urls) > 1 or download_attachments)

    def download_links(links):
        nonlocal attachment_reads
        for link in links:
            target = urlsplit(link['url'])._replace(fragment='').geturl()
            if target in attachment_files:
                link.update(attachment_files[target])
                continue
            if attachment_reads >= 32:
                link['error'] = 'Đã đạt giới hạn tải 32 tệp mỗi lô.'
                continue
            attachment_reads += 1
            try:
                downloaded = download_file(target, cookie_file, directory, f'linked-{attachment_reads}',
                                           suggested_name=link['text'], preserve_filename=True)
            except (OSError, ValueError, LookupError) as error:
                link['error'] = str(error)[:250]
            else:
                attachment_files[target] = downloaded
                link.update(downloaded)

    for index, url in enumerate(urls, 1):
        try:
            if download:
                pages.append(download_file(url, cookie_file, directory, index))
            else:
                body, final_url, headers = get(url, cookie_file)
                mime = headers.get_content_type()
                if mime == 'application/json' or mime.endswith('+json'):
                    content = json.loads(body)
                    path = directory / f'page-{index}.json'
                    path.write_text(json.dumps(content, ensure_ascii=False), encoding='utf-8')
                    if receipt_sources and isinstance(content, dict) and 'lines' in content:
                        plans, rejected = receipt_decisions_from_transcriptions(receipt_sources, [{**content, 'url': final_url}])
                        receipt_plans.extend(plans)
                        receipt_rejections.extend(rejected)
                    if isinstance(content, dict):
                        preview = {key: (value[:2] if isinstance(value, list) else value) for key, value in content.items()}
                    else:
                        preview = content[:2] if isinstance(content, list) else content
                    summary = {'url': final_url, 'json_path': str(path), 'content_type': mime}
                    if pagination:
                        options = {'max_pages': 100, **pagination}
                        if options.pop('allow_array', False) and isinstance(content, list):
                            total = headers.get('X-Total-Count')
                            links = ', '.join(headers.get_all('Link', ()))
                            if (re.search(r'\brel\s*=\s*[\"\']?next\b', links, re.IGNORECASE)
                                    or (total is not None and total.strip() != str(len(content)))):
                                raise ValueError('Mảng JSON có dấu hiệu còn trang khác. Đọc theo cách phân trang của giao diện.')
                            rows, records = content, path
                        else:
                            rows = fetch_json_pages(final_url, cookie_file, initial_page=content,
                                                   max_bytes=MAX_BODY_BYTES, **options)
                            records = directory / f'records-{index}.json'
                            records.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
                        summary['records'] = {'path': str(records), 'format': 'json_array', 'count': len(rows)}
                        if rows and isinstance(rows[0], dict):
                            summary['records']['fields'] = list(rows[0])[:30]
                    if not compact_batch or index == 1:
                        summary['sample'] = json.dumps(preview, ensure_ascii=False)[:1800]
                    if download_attachments:
                        links = json_attachment_links(content, final_url, attachment_template)
                        download_links(links)
                        summary['attachments'] = links
                    pages.append(summary)
                    if index_batch:
                        index_rows.append({**summary, 'sample': json.dumps(preview, ensure_ascii=False)[:1800]})
                    continue
                if pagination:
                    raise ValueError('URL không trả danh sách JSON. Kiểm tra URL đọc trong giao diện.')
                if mime not in ('text/html', 'application/xhtml+xml', 'text/plain'):
                    raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
                html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
                page = parse_page(html, final_url)
                if receipt_sources:
                    plans, rejected = receipt_decisions_from_transcriptions(receipt_sources, [page])
                    receipt_plans.extend(plans)
                    receipt_rejections.extend(rejected)
                if listing_rows and (rows := listing_rows.get(url)):
                    page['listing_rows'] = rows
                    if inherit_listing_fields and final_url == url and len(rows) == 1:
                        definitions = page.get('definitions', [])
                        detail_labels = {label for label, _ in definitions}
                        inherited = [[label, value] for label, value in rows[0]['fields'].items()
                                     if label and value and label not in detail_labels]
                        if inherited:
                            page['definitions'] = [*definitions, *inherited]
                page['attachments'] = attachment_links(page)
                if download_attachments:
                    download_links(page['attachments'])
                html_path = directory / f'page-{index}.html'
                html_path.write_text(html, encoding='utf-8')
                path = directory / f'page-{index}.json'
                path.write_text(json.dumps(page, ensure_ascii=False), encoding='utf-8')
                if compact_batch and index > 1:
                    summary = {'url': final_url, 'data_path': str(path), 'html_path': str(html_path),
                               'attachments': page['attachments']}
                else:
                    summary = summarize(page, path, html_path)
                pages.append(summary)
                if index_batch:
                    index_row = {'url': final_url, 'data_path': str(path), 'text': page['text'][:1800],
                                 'attachments': page['attachments']}
                    if page.get('definitions'):
                        index_row['definitions'] = page['definitions']
                    if page.get('listing_rows'):
                        index_row['listing_rows'] = page['listing_rows']
                    index_rows.append(index_row)
                if inspect_scripts:
                    for script_url in (url for url in page['scripts'] if url not in script_urls):
                        if len(script_urls) >= 2:
                            break
                        script_urls.add(script_url)
                        try:
                            script = download_file(script_url, cookie_file, directory, f'script-{len(script_urls)}')
                        except (OSError, ValueError, LookupError):
                            continue
                        summary.setdefault('script_files', []).append(script)
        except (OSError, ValueError, LookupError) as error:
            pages.append({'url': url, 'error': type(error).__name__, 'message': str(error)[:500]})
    report = {'ok': any({'data_path', 'file_path', 'json_path'}.intersection(page) for page in pages),
              'pages': pages, 'helper_dir': str(directory)}
    if receipt_plans:
        report['receipt_plans'] = receipt_plans
    if receipt_rejections:
        report['receipt_rejections'] = receipt_rejections
    pdfs = {item['file_path'] for page in pages for item in (page, *page.get('attachments', ()))
            if item.get('file_path', '').casefold().endswith('.pdf')}
    if pdfs:
        report['pdf_batch'] = {'directory': str(directory), 'count': len(pdfs)}
    if index_rows:
        index = directory / 'pages-index.json'
        rows = ',\n'.join(json.dumps(row, ensure_ascii=False) for row in index_rows)
        index.write_text(f'[\n{rows}\n]\n', encoding='utf-8')
        labels = list(dict.fromkeys(label for row in index_rows for label, _ in row.get('definitions', ())))
        report['batch_index'] = {'path': str(index), 'count': len(index_rows),
                                 'definition_labels': labels[:16],
                                 'format': 'Mảng JSON các mục theo vị trí từ 0, dùng trực tiếp qua json.load.',
                                 'fields': ['url', 'data_path hoặc json_path', 'text hoặc sample', 'attachments',
                                            'definitions khi trang có cặp nhãn và giá trị']}
        if listing_rows:
            report['batch_index']['listing_fields'] = list(dict.fromkeys(
                field for rows in listing_rows.values() for row in rows for field in row['fields']
            ))[:16]
    return report
'''
