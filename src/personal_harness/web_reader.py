"""Standard-library HTML reader installed in a temporary task-container directory."""


WEB_READER_PROGRAM = r'''
import json
from html.parser import HTMLParser
from mimetypes import guess_extension
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BODY_BYTES = 8 * 1024 * 1024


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
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.tables = []
        self.stack = []
        self.links = []
        self.text = []
        self.anchor = None
        self.ignored = None
        self.forms = []
        self.form = None

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'template'):
            self.ignored = tag
        if self.ignored:
            return
        if tag == 'form':
            attributes = dict(attrs)
            self.form = {'url': urljoin(self.url, attributes.get('action') or self.url),
                         'method': (attributes.get('method') or 'GET').upper(), 'fields': []}
            self.forms.append(self.form)
        elif self.form is not None and tag in ('input', 'select', 'textarea', 'button'):
            attributes = dict(attrs)
            if attributes.get('name') and 'disabled' not in attributes:
                field = {'name': attributes['name'], 'type': attributes.get('type') or tag}
                if 'required' in attributes:
                    field['required'] = True
                self.form['fields'].append(field)
        if tag == 'table':
            table = {'headers': [], 'rows': [], 'row_links': []}
            self.tables.append(table)
            self.stack.append({'table': table, 'row': None, 'cell': None, 'links': [], 'header': False})
        current = self.stack[-1] if self.stack else None
        if current is not None:
            if tag == 'tr':
                current.update(row=[], cell=None, links=[], header=True)
            elif tag in ('th', 'td') and current['row'] is not None:
                current['cell'] = []
                current['header'] &= tag == 'th'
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
            'forms': parser.forms}


def get(url, cookie_file=None):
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
    opener = build_opener(SameOriginRedirect())
    with opener.open(Request(url, headers=headers, method='GET'), timeout=12) as response:
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            raise ValueError('HTTP response vượt 8 MiB.')
        return body, response.url, response.headers


def fetch_page(url, cookie_file=None):
    """Fetch a task URL with GET and return text, links, forms and complete parsed tables."""
    body, final_url, headers = get(url, cookie_file)
    if not headers.get_content_type() in ('text/html', 'application/xhtml+xml', 'text/plain'):
        raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
    html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
    return parse_page(html, final_url)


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
    return {'url': final_url, 'file_path': str(path), 'content_type': mime, 'bytes': len(body)}


def summarize(page, path):
    def summarize_table(index, table):
        rows = table['rows']
        shown = 8 if len(rows) <= 8 and len(table['headers']) <= 10 else 2
        return {'index': index, 'headers': [value[:120] for value in table['headers'][:16]],
                'row_count': table['row_count'],
                'sample_rows': [[value[:110] for value in row[:16]] for row in rows[:shown]],
                'first_row_links': table['row_links'][0][:3] if rows else [],
                'sample_row_links': [links[:3] for links in table['row_links'][:shown]]}

    return {
        'url': page['url'], 'data_path': str(path), 'text': page['text'][:1000],
        'links': [{'url': link['url'][:250], 'text': link['text'][:100]} for link in page['links'][:12]],
        'forms': [{**form, 'fields': form['fields'][:16]} for form in page['forms'][:6]],
        'tables': [summarize_table(index, table) for index, table in enumerate(page['tables'][:6])],
    }


def read_pages(urls, cookie_file, directory, download=False):
    if cookie_file and len({origin(url) for url in urls}) != 1:
        raise ValueError('Nhóm URL có cookie_file phải cùng origin.')
    pages = []
    for index, url in enumerate(urls, 1):
        try:
            if download:
                pages.append(download_file(url, cookie_file, directory, index))
            else:
                page = fetch_page(url, cookie_file)
                path = directory / f'page-{index}.json'
                path.write_text(json.dumps(page, ensure_ascii=False), encoding='utf-8')
                pages.append(summarize(page, path))
        except (OSError, ValueError, LookupError) as error:
            pages.append({'url': url, 'error': type(error).__name__, 'message': str(error)[:500]})
    return {'ok': any('data_path' in page or 'file_path' in page for page in pages),
            'pages': pages, 'helper_dir': str(directory)}
'''
