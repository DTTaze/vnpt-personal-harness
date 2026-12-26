"""Standard-library HTML reader installed in a temporary task-container directory."""


WEB_READER_PROGRAM = r'''
import base64
import hashlib
import json
import re
import sys
import tempfile
from email.message import Message
from html.parser import HTMLParser
from mimetypes import guess_extension
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BODY_BYTES = 8 * 1024 * 1024
POST_RECEIPTS = Path('/tmp/harness-web-post-receipts')
JAVASCRIPT_ROUTE = re.compile(r"([`\"'])(/(?!/)[\w][^`\"'\r\n<>]{0,155})\1")
JAVASCRIPT_METHOD = re.compile(r"\bmethod\s*:\s*['\"](GET|POST|PUT|PATCH|DELETE)['\"]")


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
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6') and not self.stack:
            self.heading = (tag, [])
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
                field = {'name': attributes['name'], 'type': attributes.get('type') or tag}
                if 'required' in attributes:
                    field['required'] = True
                self.form['fields'].append(field)
                if self.include_hidden and field['type'].lower() == 'hidden':
                    self.form['hidden'].append((field['name'], attributes.get('value') or ''))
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
            target = dict(attrs).get('href')
            if target and not target.startswith('#'):
                href = urljoin(self.url, target)
                if urlsplit(href).scheme in ('http', 'https'):
                    self.anchor = (href, [], current)
        elif tag == 'br':
            self.handle_data(' ')

    def handle_data(self, data):
        if self.ignored:
            return
        if self.heading:
            self.heading[1].append(data)
        if self.anchor:
            self.anchor[1].append(data)
        if not self.stack:
            if data.strip():
                self.text.append(data.strip() + ' ')
        elif (cell := self.stack[-1]['cell']) is not None:
            cell.append(data)

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = None
            return
        if tag == 'a' and self.anchor:
            href, parts, current = self.anchor
            link = {'url': href, 'text': clean(parts)}
            (current['links'] if current is not None and current['row'] is not None else self.links).append(link)
            self.anchor = None
        if tag == 'form':
            self.form = None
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
    for table in parser.tables:
        table['row_count'] = len(table['rows'])
    return {'url': url, 'text': clean(parser.text), 'links': parser.links, 'tables': parser.tables,
            'forms': parser.forms, 'scripts': list(dict.fromkeys(parser.scripts))}


def post_receipt_path(url, cookie, data):
    payload = json.dumps([url, cookie, data], ensure_ascii=False, sort_keys=True).encode('utf-8')
    POST_RECEIPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    return POST_RECEIPTS / (hashlib.sha256(payload).hexdigest() + '.json')


def claim_post(receipt):
    try:
        with receipt.open('x', encoding='utf-8'):
            pass
    except FileExistsError:
        try:
            saved = json.loads(receipt.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('POST trùng đã được gửi nhưng kết quả chưa rõ. Đọc lại trạng thái trước khi thử lại.') from None
        headers = Message()
        if saved['content_type']:
            headers['Content-Type'] = saved['content_type']
        return base64.b64decode(saved['body']), saved['url'], headers
    return None


def save_post(receipt, body, response):
    data = {'body': base64.b64encode(body).decode('ascii'), 'url': response.url,
            'content_type': response.headers.get('Content-Type')}
    with tempfile.TemporaryDirectory(dir=receipt.parent) as directory:
        temporary = Path(directory) / receipt.name
        temporary.write_text(json.dumps(data), encoding='utf-8')
        temporary.replace(receipt)


def request(url, cookie_file=None, *, method='GET', data=None, json_body=None, allow_repeat=False):
    origin(url)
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
    if method == 'POST' and not allow_repeat:
        receipt = post_receipt_path(url, headers.get('Cookie'), [headers['Content-Type'], fingerprint_data])
        if (previous := claim_post(receipt)) is not None:
            print(f'HARNESS_WEB_WRITE=POST {urlsplit(url).path} dùng lại phản hồi trước', file=sys.stderr, flush=True)
            return previous
    with opener.open(Request(url, data=body, headers=headers, method=method), timeout=12) as response:
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            raise ValueError('HTTP response vượt 8 MiB.')
        if method == 'POST' and type(response.status) is int and 200 <= response.status < 300:
            if receipt is not None:
                save_post(receipt, body, response)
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


def fetch_html(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
    body, final_url, headers = (
        get(url, cookie_file) if method == 'GET' and data is None else
        request(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat)
    )
    if not headers.get_content_type() in ('text/html', 'application/xhtml+xml', 'text/plain'):
        raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
    html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
    return html, final_url


def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
    """Read an HTML page or submit a form the task has requested."""
    html, final_url = fetch_html(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat)
    return parse_page(html, final_url)


def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False):
    """Submit one confirmed POST form, preserving its existing hidden fields."""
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
    hidden = [(name, value) for name, value in form['hidden'] if name not in names]
    try:
        return fetch_page(form['url'], cookie_file, method='POST', data=[*hidden, *fields], allow_repeat=allow_repeat)
    except HTTPError as error:
        if detail := write_error_message(error):
            raise ValueError(f'HTTP {error.code}: {detail}') from error
        raise


def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False):
    """Read a documented task UI endpoint or send its JSON payload."""
    content, _, _ = request(url, cookie_file, method=method, json_body=body, allow_repeat=allow_repeat)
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


def download_file(url, cookie_file, directory, index):
    body, final_url, headers = get(url, cookie_file)
    mime = headers.get_content_type()
    if mime in ('text/html', 'application/xhtml+xml') or not body:
        raise ValueError('URL trả HTML hoặc dữ liệu rỗng. Kiểm tra link và cookie phiên.')
    suffix = Path(urlsplit(final_url).path).suffix.lower()
    if not (1 < len(suffix) <= 10 and suffix[1:].isalnum()):
        suffix = guess_extension(mime) or '.bin'
    if (suffix == '.pdf' or mime == 'application/pdf') and not body.startswith(b'%PDF-'):
        raise ValueError('Tệp tải về không có tiêu đề PDF hợp lệ.')
    if mime == 'application/pdf':
        suffix = '.pdf'
    path = directory / f'attachment-{index}{suffix}'
    path.write_bytes(body)
    result = {'url': final_url, 'file_path': str(path), 'content_type': mime, 'bytes': len(body)}
    if suffix in ('.js', '.mjs') or mime in ('application/javascript', 'text/javascript'):
        result['routes'] = javascript_routes(body.decode(headers.get_content_charset() or 'utf-8', errors='replace'))
    return result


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

    return {
        'url': page['url'], 'data_path': str(path), 'html_path': str(html_path), 'text': page['text'][:1000],
        'links': [{'url': link['url'][:250], 'text': link['text'][:100]} for link in page['links'][:12]],
        'scripts': [url[:250] for url in page['scripts'][:8]],
        'forms': [{**form, 'fields': form['fields'][:16]} for form in page['forms'][:6]],
        'tables': [summarize_table(index, table) for index, table in enumerate(page['tables'][:6])],
    }


def read_pages(urls, cookie_file, directory, download=False, inspect_scripts=False):
    if cookie_file and len({origin(url) for url in urls}) != 1:
        raise ValueError('Nhóm URL có cookie_file phải cùng origin.')
    pages = []
    script_reads = 0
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
                    pages.append({'url': final_url, 'json_path': str(path), 'content_type': mime,
                                  'sample': json.dumps(preview, ensure_ascii=False)[:1800]})
                    continue
                if mime not in ('text/html', 'application/xhtml+xml', 'text/plain'):
                    raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
                html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
                page = parse_page(html, final_url)
                html_path = directory / f'page-{index}.html'
                html_path.write_text(html, encoding='utf-8')
                path = directory / f'page-{index}.json'
                path.write_text(json.dumps(page, ensure_ascii=False), encoding='utf-8')
                summary = summarize(page, path, html_path)
                pages.append(summary)
                if inspect_scripts and not (page['tables'] or page['forms']):
                    for script_url in page['scripts'][:2 - script_reads]:
                        script_reads += 1
                        try:
                            script = download_file(script_url, cookie_file, directory, f'script-{script_reads}')
                        except (OSError, ValueError, LookupError):
                            continue
                        summary.setdefault('script_files', []).append(script)
        except (OSError, ValueError, LookupError) as error:
            pages.append({'url': url, 'error': type(error).__name__, 'message': str(error)[:500]})
    return {'ok': any({'data_path', 'file_path', 'json_path'}.intersection(page) for page in pages),
            'pages': pages, 'helper_dir': str(directory)}
'''
