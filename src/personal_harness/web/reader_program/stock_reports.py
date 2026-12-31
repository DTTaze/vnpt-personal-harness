"""Reconcile stock sources and produce a report with readback."""

SOURCE = r'''def purchase_order_rows(index_path, *, active_label, visual_rows=None):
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


'''
