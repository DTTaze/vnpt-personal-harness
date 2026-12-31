"""Collect stock history and snapshot records."""

SOURCE = r'''def listing_row(page_url, table, index):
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


'''
