"""Find detail pages and reload records from observed listings."""

SOURCE = r'''def observed_listing_rows(paths, urls):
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


'''
