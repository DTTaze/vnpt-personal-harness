"""Read and reconcile observed stock ledger documents."""

SOURCE = r'''def stock_ledger_movements(pages, *, signs, expected_documents, listing=None):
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
        linked_key = linked.get(url)
        detail = _stock_detail(page, {linked_key} if linked else expected, linked_key)
        if detail is None:
            continue
        key, day, kind, lines = detail
        if not lines or kind not in signs:
            raise ValueError(f'Thiếu dòng hàng hoặc chưa xác định dấu của chứng từ {key!r} tại {url}.')
        try:
            day = parse_calendar_date(day)
        except ValueError as error:
            raise ValueError(f'Ngày của chứng từ {key!r} không hợp lệ tại {url}.') from error
        if listing is not None:
            source = listing[url]
            if kind != source['kind'] or day != parse_calendar_date(source['date']):
                raise ValueError(f'Ngày hoặc loại của chứng từ {key!r} khác danh sách đã đọc.')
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


def _stock_detail(page, expected_keys, linked_key):
    if isinstance(page.get('lines'), list):
        key = (page.get('warehouseId'), page.get('id'))
        if key not in expected_keys:
            return None
        lines = [(line.get('sku'), line.get('quantity')) for line in page['lines']]
        return key, page.get('date'), page.get('type'), lines

    key, day, kind = _html_stock_heading(page, linked_key)
    if key not in expected_keys:
        return None
    return key, day, kind, _stock_table_lines(page, key)


def _html_stock_heading(page, linked_key):
    fields = dict(page.get('definitions', ()))
    warehouse = fields.get('Kho')
    day, kind = fields.get('Ngày'), fields.get('Loại')
    reference = fields.get('Số CT') or fields.get('Số chứng từ') or fields.get('Số phiếu')
    summary = page.get('text', '')[:480]
    if linked_key and not all((warehouse, day, kind)):
        labels = re.search(
            r'\bLoại:\s*([^·]+?)\s*·\s*Kho:\s*([^·]+?)\s*·\s*Ngày:\s*'
            r'(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{4})(?![\d./-])',
            summary,
        )
        if labels:
            labeled_kind, labeled_warehouse, labeled_day = labels.groups()
            kind = kind or labeled_kind
            warehouse = warehouse or labeled_warehouse
            day = day or labeled_day
    if linked_key:
        linked_warehouse, linked_reference = linked_key
        if warehouse and matches_stock_warehouse(warehouse, linked_warehouse):
            warehouse = linked_warehouse
            if not reference:
                heading = (rf'\b(?:(?:phiếu|chứng từ)(?:\s+kho)?|voucher|document)\s+'
                           rf'(?:số\s+)?{re.escape(linked_reference)}(?![\w-])')
                if re.search(heading, summary, re.I):
                    reference = linked_reference
    return (warehouse, reference), day, kind


def _stock_table_lines(page, key):
    lines = []
    for table in page.get('tables', ()):
        headers = table['headers']
        product = next((label for label in ('Mã hàng', 'Mã VT', 'SKU') if label in headers), None)
        quantity = next((label for label in ('Số lượng', 'SL') if label in headers), None)
        if product and quantity:
            columns = headers.index(product), headers.index(quantity)
            if any(len(row) <= max(columns) for row in table['rows']):
                raise ValueError(f'Chi tiết chứng từ {key!r} có dòng thiếu cột mã hàng hoặc số lượng.')
            lines.extend((row[columns[0]], row[columns[1]]) for row in table['rows'])
    return lines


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
    movements = stock_ledger_movements(pages, signs=signs, expected_documents=expected, listing=documents)
    by_reference = {row['reference']: row for row in documents.values()}
    if any(delta * by_reference[reference]['sign'] < 0 for _, _, delta, reference in movements):
        raise ValueError('Dấu số lượng của chi tiết khác danh sách đã đọc.')
    balances = balances_at_cutoff(snapshot, movements, cutoff=cutoff, snapshot_date=snapshot_date)
    path = directory / 'stock-cutoff-balances.json'
    path.write_text(json.dumps({key[1]: balance for key, balance in balances.items()}, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'path': str(path), 'count': len(balances), 'documents': len(documents),
            'warehouse': warehouse, 'cutoff': cutoff}


'''
