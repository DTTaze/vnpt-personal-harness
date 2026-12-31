"""Plan and confirm stock adjustments."""

SOURCE = r'''def plan_paginated_form_posts(pages, row_fields, *, shared_fields):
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
    required = {'ma_kho', 'ma_hang', 'so_luong', 'so_bien_ban'}
    matches = []
    for form in page['forms']:
        fields = {field['name']: field for field in form['fields'] if field['type'] != 'hidden'}
        if (form['method'] == 'POST' and origin(form['url']) == origin(page_url)
                and re.search(r'điều chỉnh kiểm kê', form.get('heading', '').strip(), re.I)
                and required <= fields.keys() <= required | {'ghi_chu'}
                and any(option.get('value') == warehouse and not option.get('disabled')
                        for option in fields['ma_kho'].get('options', ()))):
            matches.append(form)
    if len(matches) != 1:
        raise ValueError('Không có duy nhất một form điều chỉnh đã thấy cho kho trong đề.')
    form, = matches
    note = {'ghi_chu': ''} if any(field['name'] == 'ghi_chu' for field in form['fields']) else {}
    return [{'page_url': page_url, 'form_url': form['url'], 'fields': {
        'ma_kho': warehouse, 'ma_hang': sku, 'so_luong': str(delta), 'so_bien_ban': reference, **note,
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
    if len(rows) != len(adjustments) or snapshot.get('saved_page') or snapshot['warehouse'] != warehouse:
        raise ValueError('Chưa có đủ dữ liệu để đối chiếu tồn hiện tại trước khi gửi.')
    if not adjustments:
        return {'verified': True, 'saved': {}}
    baseline = stock_snapshot_quantities(snapshot_path, snapshot['columns'])
    if any((warehouse, sku) not in baseline for sku in adjustments):
        raise ValueError('Bản tính chứa mã ngoài bảng tồn đã đọc.')

    def read_current(directory):
        live = collect_stock_snapshot(**snapshot, cookie_file=cookie_file, directory=Path(directory))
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


'''
