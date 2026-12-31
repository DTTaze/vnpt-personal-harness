"""Validate and submit forms with observed confirmation controls."""

SOURCE = r'''def preview_matches_submission(page, data, field_sets):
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


def closed_receipt_order_status(page):
    """Find an explicit cancelled or closed purchase-order status in the observed page."""
    definitions = {label.casefold(): value.casefold().strip() for label, value in page.get('definitions', ())}
    statuses = [page.get('status'), *(definitions.get(key) for key in ('tình trạng', 'trạng thái', 'status'))]
    for table in page.get('tables', ()):
        if table.get('heading', '').strip().casefold() not in {'trạng thái đơn', 'order status'}:
            continue
        columns = [index for index, label in enumerate(table['headers'])
                   if label.strip().casefold() in {'tt', 'trạng thái', 'tình trạng', 'status'}]
        if len(columns) == len(table['rows']) == 1 and len(table['rows'][0]) > columns[0]:
            statuses.append(table['rows'][0][columns[0]])
    cancellation = re.compile(r'^(?:đã\s+)?(?:hủy|huỷ|cancelled|canceled)\b', re.I)
    for status in statuses:
        if not isinstance(status, str):
            continue
        value = status.strip().casefold()
        if cancellation.search(value) or (value == 'hu' and (
            status == page.get('status') or cancellation.search(definitions.get('diễn giải', ''))
            or re.search(r'\bHU\s+Đã hủy\b', page.get('text', ''), re.I)
        )):
            return 'Đã hủy'
        if value in {'đã đóng', 'closed'} or (value == 'do' and re.search(r'\bDO\s+Đã đóng\b', page.get('text', ''), re.I)):
            return 'Đã đóng'
    return None


def check_receipt_form_state(page, delivery_reference):
    """Reject repeat receipts and purchases observed to be cancelled or closed."""
    if not isinstance(delivery_reference, str) or not delivery_reference.strip():
        return
    ref = delivery_reference.strip().casefold()
    if status := closed_receipt_order_status(page):
        raise ValueError(f'Đơn mua đang ở trạng thái {status.removeprefix("Đã ")}. Phiếu nhập chưa được gửi.')
    receipts = page.get('receipts')
    if isinstance(receipts, list):
        for receipt in receipts:
            if (isinstance(receipt, dict) and str(receipt.get('deliveryNote', '')).strip().casefold() == ref
                and str(receipt.get('type', '')).strip().casefold() == 'nhập kho' and not receipt.get('reversedBy')):
                raise ValueError('Phiếu giao đã có chứng từ nhập. Kiểm số lượng trên chứng từ đã lưu.')
    for table in page.get('tables', ()):
        headers = [label.strip().casefold() for label in table['headers']]
        reference = next((index for index, header in enumerate(headers)
                          if header in {'số phiếu giao', 'số phiếu giao hàng', 'delivery note'}), None)
        identifiers = [index for index, header in enumerate(headers) if header in {'số ct', 'số chứng từ', 'số phiếu'}]
        if reference is None or 'loại' not in headers or 'hủy bởi' not in headers or len(identifiers) != 1:
            continue
        kind, reversed_by = (headers.index(key) for key in ('loại', 'hủy bởi'))
        identifier, = identifiers
        for row in table['rows']:
            if (len(row) > max(reference, kind, reversed_by, identifier) and row[reference].strip().casefold() == ref
                    and row[kind].strip().casefold() == 'nhập kho' and not row[reversed_by].strip()):
                raise ValueError(f'Phiếu giao đã có chứng từ nhập {row[identifier]}. Kiểm số lượng trên chứng từ đã lưu.')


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
    editor_fields = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
    receipt_refs = editor_fields & {'MOI[SO_PG]', 'so_phieu_giao', 'delivery_ref'}
    delivery_reference = dict(fields).get(next(iter(receipt_refs))) if len(receipt_refs) == 1 else None
    receipt_edit = (isinstance(delivery_reference, str) and bool(delivery_reference.strip())
                    and (any(name.startswith(('NHAP[', 'nhap_', 'qty_')) for name in names & editor_fields)
                         or any(label.casefold() == 'lập phiếu nhập' for label in form.get('submit_labels', ()))
                         or form.get('heading', '').casefold().startswith('nhập kho theo đơn')))
    if receipt_edit:
        page = fetch_page(page_url, cookie_file) if captured_page else parse_page(html, resolved)
        if origin(page['url']) != origin(resolved):
            raise ValueError('Trang kiểm tra phiếu nhập không còn ở origin của đơn mua.')
        check_receipt_form_state(page, delivery_reference)
    if receipt_edit or any(label.casefold() == 'lập phiếu nhập' for label in form.get('submit_labels', ())):
        optional_names = {field['name'] for field in form['fields'] if field.get('receipt_quantity_optional')}
        optional_names -= {field['name'] for field in form['fields'] if not field.get('receipt_quantity_optional')}
        kept = [(name, value) for name, value in fields
                if name not in optional_names or str(value).strip() not in ('', '0')]
        if len(kept) != len(fields):
            quantity_names = {field['name'] for field in form['fields'] if 'receipt_quantity_optional' in field}
            if not any(name in quantity_names and str(value).strip() not in ('', '0') for name, value in kept):
                raise ValueError('Form chưa được gửi. Chọn dòng có số lượng thực nhập lớn hơn 0 để lập phiếu.')
            fields = kept
            names = {name for name, _ in fields}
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
    protected_hidden = []
    if captured_page:
        protected_hidden = form['hidden']
    else:
        observed_names = {field['name'] for field in form['fields']}
        if 'MOI[SO_BB]' in observed_names and any(name.startswith('DC[') for name in observed_names):
            protected_hidden = [(name, value) for name, value in form['hidden'] if value]
    if protected_hidden:
        hidden_names = {name for name, _ in protected_hidden}
        if any(name in hidden_names and (name, str(value)) not in protected_hidden
               and (captured_page or value != '') for name, value in fields):
            if captured_page:
                raise ValueError('Giá trị trường ẩn khác phản hồi đã lưu. Bỏ các trường ẩn khỏi fields để dùng nguyên giá trị của form.')
            raise ValueError('Giá trị trường ẩn khác form đã đọc. Bỏ các trường ẩn khỏi fields để giữ nguyên phạm vi của form.')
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


'''
