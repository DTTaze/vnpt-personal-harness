"""Plan receipts, save them and confirm persisted quantities."""

SOURCE = r'''def compare_saved_fields(before, planned, read_back, *, report_field):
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


'''
