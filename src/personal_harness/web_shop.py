"""HTML record readers shared by scoped shop workflows."""


SHOP_HTML_PROGRAM = r'''
class ShopPage(PageParser):
    def __init__(self, url):
        super().__init__(url, include_hidden=True)
        self.title = ''
        self.section_text = {}
        self.quote_tag = None
        self.quote_parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'div', 'form', 'table', 'h1', 'h2', 'h3', 'blockquote'):
            self.end_paragraph()
        if tag == 'blockquote' or tag == 'div' and 'noi-dung' in dict(attrs).get('class', '').split():
            self.quote_tag = tag
        super().handle_starttag(tag, attrs)

    def display_text(self, data):
        if self.quote_tag:
            self.quote_parts.append(data)
        if self.section and not self.heading and not self.stack:
            self.section_text.setdefault(self.section, []).append(data)
        super().display_text(data)

    def handle_endtag(self, tag):
        if self.quote_tag == tag:
            self.quote_tag = None
        if tag in ('h1', 'h2', 'h3') and self.heading and self.heading[0] == tag:
            heading = clean(self.heading[1])
            if tag == 'h1':
                self.title = heading
        if tag in ('div', 'main', 'body'):
            self.end_paragraph()
        super().handle_endtag(tag)

    def end_paragraph(self):
        if self.paragraph is not None:
            for part in clean(self.paragraph).split(' · '):
                label, separator, value = part.partition(':')
                if separator and value.strip() and re.fullmatch(r'[\w /()\-]{1,60}', label):
                    self.definitions.append([label, value.strip()])
                elif part.startswith('Hiệu lực từ '):
                    self.definitions.append(['Hiệu lực', part.removeprefix('Hiệu lực từ ')])
        self.paragraph = None


def shop_page(url, cookie):
    html, final_url = fetch_html(url, cookie)
    page = ShopPage(final_url)
    page.feed(html)
    page.close()
    page.end_paragraph()
    return page


def local_links(page):
    return [link for link in [*page.links, *(link for table in page.tables
                     for row in table['row_links'] for link in row)]
            if origin(link['url']) == origin(page.url)]


def lookup_link(page, labels):
    urls = {link['url'] for link in local_links(page) if link['text'] in labels}
    if len(urls) == 1:
        return urls.pop()
    if urls:
        raise ValueError('Có nhiều liên kết khác nhau cho cùng một mục.')
    return None


def search_page(page, key, cookie):
    for form in page.forms:
        if form['method'] != 'GET' or origin(form['url']) != origin(page.url):
            continue
        fields = [field['name'] for field in form['fields']
                  if field['name'] in ('tim', 'loc', 'q', 'search') and field['type'] != 'hidden']
        if len(fields) == 1:
            target = urlsplit(form['url'])
            query = {**dict(parse_qsl(target.query)), **dict(form['hidden']), fields[0]: key}
            return shop_page(target._replace(query=urlencode(query), fragment='').geturl(), cookie)
    return None


def listing_next(page):
    base = urlsplit(page.url)
    params = dict(parse_qsl(base.query))
    paging = {'trang', 'page', 'page_number', 'offset'}
    fixed = {key: value for key, value in params.items() if key not in paging}
    for link in page.links:
        target = urlsplit(link['url'])
        values = dict(parse_qsl(target.query))
        if (origin(link['url']) == origin(page.url) and target.path == base.path
                and values.keys() & paging and {key: val for key, val in values.items() if key not in paging} == fixed):
            yield link['url']


def locate_records(listing, keys, cookie):
    found = {}
    for key in keys:
        url = lookup_link(listing, {key})
        if not url and (filtered := search_page(listing, key, cookie)):
            url = lookup_link(filtered, {key})
        if url:
            found[key] = url
    if len(found) == len(keys):
        return found
    pending = list(dict.fromkeys(listing_next(listing)))
    visited = {listing.url}
    while pending and len(visited) < 80 and len(found) < len(keys):
        url = pending.pop(0)
        if url in visited:
            continue
        visited.add(url)
        page = shop_page(url, cookie)
        for key in keys - found.keys():
            if match := lookup_link(page, {key}):
                found[key] = match
        pending.extend(next_url for next_url in listing_next(page)
                       if next_url not in visited and next_url not in pending)
    return found


def currency(value):
    value = re.sub(r'\s*(?:đ|₫|VND)\s*$', '', value.strip(), flags=re.I)
    if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:[., ][0-9]{3})+)', value):
        raise ValueError(f'Số tiền hoặc số lượng không hợp lệ: {value!r}')
    return int(re.sub(r'[., ]', '', value))


def page_defs(page):
    return {label.casefold(): value for label, value in page.definitions}


def definition(values, *labels):
    for label in labels:
        if label.casefold() in values:
            return values[label.casefold()]
    raise ValueError(f'Không thấy trường {labels[0]}.')


def table_rows(page, columns, *, section=(), empty_text=()):
    matches = []
    for table in page.tables:
        if section and table.get('heading') not in section:
            continue
        headers = [header.casefold() for header in table['headers']]
        indices = [next((headers.index(label.casefold()) for label in labels if label.casefold() in headers), None)
                   for labels in columns]
        if None not in indices:
            matches.append((table, indices))
    if not matches and not any(table.get('heading') in section for table in page.tables):
        if any(marker in clean(page.section_text.get(heading, ())).casefold()
               for marker in empty_text for heading in section):
            return []
    if len(matches) != 1:
        raise ValueError(f'Không tìm được một bảng có đủ cột {columns}.')
    table, indices = matches[0]
    return [tuple(row[index] for index in indices) for row in table['rows']]


def save_shop_report(output, report):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as target:
        json.dump(report, target, ensure_ascii=False, indent=2)
        target.write('\n')
    Path(target.name).replace(output)
    if json.loads(output.read_text(encoding='utf-8')) != report:
        raise ValueError('Không đọc lại được báo cáo.')
'''
