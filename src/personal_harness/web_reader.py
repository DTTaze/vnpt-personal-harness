"""Standard-library HTML reader installed in a temporary task-container directory."""


WEB_READER_PROGRAM = r'''
import base64
from calendar import monthrange
import csv
from datetime import date, datetime, timedelta
import hashlib
import io
import json
import re
import sys
import tempfile
import unicodedata
from email.message import Message
from email.utils import parseaddr
from html.parser import HTMLParser
from mimetypes import guess_extension
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit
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
JAVASCRIPT_CALL_TOKEN = re.compile(r"""`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\n]*|/\*[\s\S]*?\*/|[()]""")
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
            if self.include_hidden:
                self.form['hidden'] = []
            self.forms.append(self.form)
        elif self.form is not None and tag in ('input', 'select', 'textarea', 'button'):
            attributes = dict(attrs)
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
                field = dict(attrs)
                if ((field.get('type') or 'text').lower() in ('text', 'number', 'search')
                        and field.get('value') is not None):
                    current['cell'].append(field['value'])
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
        if tag == 'form':
            self.form = None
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
    opener = build_opener(SameOriginRedirect())
    receipt = None
    operation_receipt = None
    fingerprint = None
    if operation_key is not None:
        if (method != 'POST' or allow_repeat or not isinstance(operation_key, str)
                or not operation_key.strip() or len(operation_key) > 160):
            raise ValueError('operation_key cần mã thao tác POST duy nhất, tối đa 160 ký tự.')
        receipt_data = [headers['Content-Type'], fingerprint_data]
        operation_receipt = post_receipt_path(url, headers.get('Cookie'), receipt_data, operation_key)
        fingerprint = post_receipt_path(url, headers.get('Cookie'), receipt_data).stem
        if (previous := claim_post(operation_receipt, fingerprint)) is not None:
            print(f'HARNESS_WEB_WRITE=POST {urlsplit(url).path} dùng lại phản hồi trước', file=sys.stderr, flush=True)
            return previous
    if method == 'POST' and not allow_repeat:
        receipt = post_receipt_path(url, headers.get('Cookie'), [headers['Content-Type'], fingerprint_data])
        if (previous := claim_post(receipt)) is not None:
            if operation_receipt is not None:
                save_post(operation_receipt, *previous, fingerprint)
            print(f'HARNESS_WEB_WRITE=POST {urlsplit(url).path} dùng lại phản hồi trước', file=sys.stderr, flush=True)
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
    if captured_page:
        hidden_names = {name for name, _ in form['hidden']}
        if any(name in hidden_names and (name, str(value)) not in form['hidden'] for name, value in fields):
            raise ValueError('Giá trị trường ẩn khác phản hồi đã lưu. Bỏ các trường ẩn khỏi fields để dùng nguyên giá trị của form.')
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


def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
    """Read a documented task UI endpoint or send its JSON payload."""
    content, _, _ = request(url, cookie_file, method=method, json_body=body, allow_repeat=allow_repeat,
                            operation_key=operation_key)
    return json.loads(content)


def fetch_json_pages(url, cookie_file=None, *, rows_key='items', next_key='nextOffset', cursor_key='offset', max_pages=200):
    """Read every page of a JSON endpoint with an explicit next cursor."""
    start = urlsplit(url)
    parameters = [(key, value) for key, value in parse_qsl(start.query, keep_blank_values=True) if key != cursor_key]
    visited = set()
    rows = []
    for _ in range(max_pages):
        if url in visited:
            raise ValueError('Phân trang lặp lại con trỏ. Kiểm tra tên tham số theo giao diện.')
        visited.add(url)
        response = fetch_json(url, cookie_file)
        batch = response.get(rows_key) if isinstance(response, dict) else None
        if not isinstance(batch, list):
            raise ValueError(f'Phản hồi không chứa danh sách {rows_key}.')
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


def javascript_actions(source):
    actions = []
    for match in JAVASCRIPT_DIALOG.finditer(source):
        depth = 1
        for token in JAVASCRIPT_CALL_TOKEN.finditer(source, match.end(), min(len(source), match.end() + 3000)):
            if token[0] not in ('(', ')'):
                continue
            depth += 1 if token[0] == '(' else -1
            if not depth:
                call = source[match.end():token.start()]
                routes = list(dict.fromkeys(route[2] for route in JAVASCRIPT_ROUTE.finditer(call)))
                fields = list(dict.fromkeys(field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(call)))
                if routes and fields:
                    actions.append({'label': match[2], 'line': source.count('\n', 0, match.start()) + 1,
                                    'routes': routes[:6], 'dialog_fields': fields[:16]})
                break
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


def indexed_selected_rows(index_path, active_label):
    indexed = json.loads(Path(index_path).read_text(encoding='utf-8'))

    def normalized(text):
        characters = unicodedata.normalize('NFD', text.casefold())
        return ' '.join(''.join(char for char in characters if not unicodedata.combining(char)).split())

    suffix = ' ' + normalized(active_label) if active_label else None
    results = {}
    for filename, document in indexed['documents'].items():
        selected = []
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


def purchase_order_rows(index_path, *, active_label):
    """Extract source-supported seller and item fields from visibly selected purchase-order rows."""
    tax_id = re.compile(r'(?<![\w.-])\d{10}(?:-\d{3})?(?![\w.-])')
    item_code = re.compile(r'^[A-Z0-9]+(?:-[A-Z0-9]+)+\b', re.I)
    number = r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)'
    amounts = re.compile(rf'\b({number})\s+({number})\s+({number})(?=\D*$)')
    results = {}
    for filename, source_rows in indexed_selected_rows(index_path, active_label).items():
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


def summarize(page, path, html_path):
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


def read_pages(urls, cookie_file, directory, download=False, inspect_scripts=False, download_attachments=False,
               compact_batch=False, attachment_template=None, listing_rows=None, inherit_listing_fields=False):
    if cookie_file and len({origin(url) for url in urls}) != 1:
        raise ValueError('Nhóm URL có cookie_file phải cùng origin.')
    if attachment_template:
        for url in urls:
            target = urljoin(url, attachment_template.replace('{filename}', 'attachment.pdf'))
            if origin(target) != origin(url):
                raise ValueError('Mẫu URL tải tệp phải cùng origin với trang chứa tệp.')
    directory.mkdir(parents=True, exist_ok=True)
    pages = []
    index_rows = []
    script_urls = set()
    attachment_files = {}
    attachment_reads = 0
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
                    if isinstance(content, dict):
                        preview = {key: (value[:2] if isinstance(value, list) else value) for key, value in content.items()}
                    else:
                        preview = content[:2] if isinstance(content, list) else content
                    summary = {'url': final_url, 'json_path': str(path), 'content_type': mime}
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
                if mime not in ('text/html', 'application/xhtml+xml', 'text/plain'):
                    raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
                html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
                page = parse_page(html, final_url)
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
