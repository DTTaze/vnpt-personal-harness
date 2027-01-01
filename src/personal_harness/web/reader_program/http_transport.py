"""Fetch pages and account for accepted service writes."""

SOURCE = r'''def post_receipt_path(url, cookie, data, operation_key=None):
    identity = [url, cookie, data] if operation_key is None else [origin(url), cookie, operation_key]
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True).encode('utf-8')
    POST_RECEIPTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    return POST_RECEIPTS / (hashlib.sha256(payload).hexdigest() + '.json')


def claim_post(receipt, fingerprint=None):
    try:
        with receipt.open('x', encoding='utf-8'):
            pass
    except FileExistsError:
        try:
            saved = json.loads(receipt.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('POST trùng đã được gửi nhưng kết quả chưa rõ. Đọc lại trạng thái trước khi thử lại.') from None
        if fingerprint is not None and saved.get('fingerprint') != fingerprint:
            raise ValueError('Mã thao tác đã có phản hồi với payload khác. Đọc lại trạng thái và tiếp tục từ bản ghi đã lưu.')
        headers = Message()
        if saved['content_type']:
            headers['Content-Type'] = saved['content_type']
        return base64.b64decode(saved['body']), saved['url'], headers
    return None


def save_post(receipt, body, url, headers, fingerprint=None):
    data = {'body': base64.b64encode(body).decode('ascii'), 'url': url, 'content_type': headers.get('Content-Type')}
    if fingerprint is not None:
        data['fingerprint'] = fingerprint
    with tempfile.TemporaryDirectory(dir=receipt.parent) as directory:
        temporary = Path(directory) / receipt.name
        temporary.write_text(json.dumps(data), encoding='utf-8')
        temporary.replace(receipt)


def stock_adjustments_in_request(payload):
    fields = dict(payload)
    pairs = payload.items() if isinstance(payload, dict) else payload
    labels = (
        ('ma_kho', 'ma_hang', 'so_luong', 'so_bien_ban'),
        ('warehouse_id', 'sku', 'qty', 'count_ref'),
        ('warehouseId', 'sku', 'quantity', 'countRef'),
    )
    for keys in labels:
        if set(keys) <= fields.keys():
            if sum(name in keys for name, _ in pairs) != len(keys):
                raise ValueError('Phiếu điều chỉnh có trường kho, mã hàng, số lượng hoặc số biên bản bị lặp.')
            return [tuple(fields[key] for key in keys)]
    if reference := fields.get('MOI[SO_BB]'):
        if sum(name == 'MOI[SO_BB]' for name, _ in pairs) != 1:
            raise ValueError('Phiếu điều chỉnh có số biên bản bị lặp.')
        return [(*item.groups(), value, reference) for name, value in pairs
                if (item := re.fullmatch(r'DC\[([^/\[\]]+)/([^/\[\]]+)\]', name)) and str(value).strip() not in ('', '0')]
    return []


def validate_stock_adjustments(adjustments, scope, report, *, allow_correction=False):
    if any(warehouse != scope['warehouse'] or ref != scope['reference'] for warehouse, _, _, ref in adjustments):
        raise ValueError('Phiếu điều chỉnh không khớp kho hoặc số biên bản trong đề. Chưa gửi thao tác.')
    if len({sku for _, sku, _, _ in adjustments}) != len(adjustments):
        raise ValueError('Phiếu điều chỉnh có mã hàng bị lặp. Chưa gửi thao tác.')
    if any(not re.fullmatch(r'[+-]?\d+', str(quantity).strip()) or int(quantity) == 0
           for _, _, quantity, _ in adjustments):
        raise ValueError('Chỉ lập phiếu cho chênh lệch nguyên khác 0 đã đối chiếu.')
    entries = report.get('dieu_chinh') if isinstance(report, dict) else None
    if not isinstance(entries, list):
        return
    if any(not isinstance(entry, dict) or not isinstance(entry.get('ma_hang'), str)
           or type(entry.get('so_luong')) is not int or entry['so_luong'] == 0 for entry in entries):
        raise ValueError('Kiểm lại các mã và số chênh lệch trong báo cáo kiểm kê trước khi lập phiếu.')
    planned = {entry['ma_hang']: entry['so_luong'] for entry in entries}
    if len(planned) != len(entries):
        raise ValueError('Báo cáo kiểm kê có mã hàng trùng. Chưa lập phiếu.')
    for _, sku, quantity, _ in adjustments:
        if sku not in planned:
            raise ValueError(f'{sku} không thuộc danh sách điều chỉnh trong báo cáo đã lưu. Chưa lập phiếu.')
        if not allow_correction and int(quantity) != planned[sku]:
            raise ValueError(f'{sku} có chênh lệch {planned[sku]} trong báo cáo đã lưu. Chưa lập phiếu.')


def request(url, cookie_file=None, *, method='GET', data=None, json_body=None, allow_repeat=False, operation_key=None):
    destination = origin(url)
    if cookie_file is None:
        cookie_file = DEFAULT_COOKIE_FILES.get(destination)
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
    if method == 'POST' and (stock_scope := os.environ.get('VNPT_HARNESS_STOCK_SCOPE')) and (
        (isinstance(json_body, dict) or isinstance(data, (dict, list, tuple)))
        and (adjustments := stock_adjustments_in_request(fingerprint_data))
    ):
        scope = json.loads(stock_scope)
        report_path = Path(scope['report_path']).resolve()
        if not report_path.is_relative_to(Path('/app/output').resolve()):
            raise ValueError('Báo cáo kiểm kê phải nằm trong /app/output.')
        if basis := scope.get('basis_path'):
            source_path = Path(basis).resolve()
            if not re.fullmatch(r'/tmp/harness-web-[\w-]+/stock-report-plan\.json', str(source_path)):
                raise ValueError('Bản tính kiểm kê không đúng đường dẫn đã lưu.')
            report_path = source_path
        report = json.loads(report_path.read_text(encoding='utf-8-sig')) if report_path.is_file() else None
        validate_stock_adjustments(adjustments, scope, report, allow_correction=allow_repeat)
    opener = build_opener(SameOriginRedirect())
    receipt = None
    operation_receipt = None
    fingerprint = None
    if operation_key is not None:
        if allow_repeat:
            raise ValueError('Không dùng allow_repeat cùng operation_key. Đọc lại trạng thái trước khi gửi phần còn thiếu.')
        if (method != 'POST' or not isinstance(operation_key, str)
                or not operation_key.strip() or len(operation_key) > 160):
            raise ValueError('operation_key cần mã thao tác POST duy nhất, tối đa 160 ký tự.')
        receipt_data = [headers['Content-Type'], fingerprint_data]
        operation_receipt = post_receipt_path(url, headers.get('Cookie'), receipt_data, operation_key)
        fingerprint = post_receipt_path(url, headers.get('Cookie'), receipt_data).stem
        if (previous := claim_post(operation_receipt, fingerprint)) is not None:
            print(f'HARNESS_WEB_REPLAY=POST {urlsplit(url).path}', file=sys.stderr, flush=True)
            return previous
    if method == 'POST' and not allow_repeat:
        receipt = post_receipt_path(url, headers.get('Cookie'), [headers['Content-Type'], fingerprint_data])
        if (previous := claim_post(receipt)) is not None:
            if operation_receipt is not None:
                save_post(operation_receipt, *previous, fingerprint)
            print(f'HARNESS_WEB_REPLAY=POST {urlsplit(url).path}', file=sys.stderr, flush=True)
            return previous
    with opener.open(Request(url, data=body, headers=headers, method=method), timeout=12) as response:
        body = response.read(MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES:
            raise ValueError('HTTP response vượt 8 MiB.')
        if method == 'POST' and type(response.status) is int and 200 <= response.status < 300:
            if receipt is not None:
                save_post(receipt, body, response.url, response.headers)
            if operation_receipt is not None:
                save_post(operation_receipt, body, response.url, response.headers, fingerprint)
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


def fetch_html(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False, operation_key=None):
    body, final_url, headers = (
        get(url, cookie_file) if method == 'GET' and data is None else
        request(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat, operation_key=operation_key)
    )
    if not headers.get_content_type() in ('text/html', 'application/xhtml+xml', 'text/plain'):
        raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
    html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
    return html, final_url


def summarize_form_preview(tables):
    all_rows = [table['rows'] for table in tables]
    preview = [[[cell[:160] for cell in row[:6]] for row in rows[:10]] for rows in all_rows[:3]]
    summary = {'preview': preview}
    if preview != all_rows:
        summary['preview_truncated'] = True
    return summary


def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False, capture_forms=False,
               operation_key=None):
    """Read an HTML page or submit a form the task has requested."""
    options = {'operation_key': operation_key} if operation_key is not None else {}
    html, final_url = fetch_html(url, cookie_file, method=method, data=data, allow_repeat=allow_repeat, **options)
    page = parse_page(html, final_url)
    post_forms = [form for form in page['forms'] if form['method'] == 'POST']
    auto_confirm = (not capture_forms and not allow_repeat and method == 'POST' and url in AUTO_CONFIRM_POSTS
                    and data and (operation_key is None or len(operation_key) <= 150))
    if (capture_forms or auto_confirm) and post_forms:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', suffix='.json',
                                         prefix='web-response-', delete=False) as output:
            json.dump({'url': final_url, 'html': html}, output, ensure_ascii=False)
        page['captured_page'] = output.name
        if method == 'POST' and final_url == url and len(post_forms) == 1:
            form = post_forms[0]
            field_types = {field['type'].lower() for field in form['fields']}
            buttons = [field for field in form['fields'] if field['type'].lower() == 'submit']
            if 'hidden' in field_types and field_types <= {'hidden', 'submit'} and len(buttons) <= 1:
                fields = {field['name']: field.get('value', '') for field in buttons}
                page['confirmation'] = {
                    'page_url': final_url, 'form_url': form['url'], 'captured_page': output.name,
                    'fields': fields, **summarize_form_preview(page['tables']),
                }
                if auto_confirm and form['url'] == url and preview_matches_submission(page, data, AUTO_CONFIRM_POSTS[url]):
                    confirmation = page['confirmation']
                    confirmation_key = None if operation_key is None else operation_key + ':confirm'
                    return submit_form(url, fields, form_url=url, cookie_file=cookie_file,
                                       captured_page=confirmation['captured_page'], capture_forms=True,
                                       operation_key=confirmation_key)
    return page


def fetch_filtered_page(page_url, filters, *, form_url=None, cookie_file=None):
    """Update the requested fields on one GET form while retaining its current filter scope."""
    if not isinstance(filters, dict) or not filters or any(type(value) not in (str, int) for value in filters.values()):
        raise ValueError('Truyền tên trường lọc và giá trị dạng chuỗi hoặc số nguyên.')
    html, resolved = fetch_html(page_url, cookie_file)
    parser = PageParser(resolved, include_hidden=True)
    parser.feed(html)
    parser.close()
    target = urljoin(resolved, form_url) if form_url else None
    matches = []
    for form in parser.forms:
        if form['method'] != 'GET' or (target is not None and form['url'] != target):
            continue
        controls = [field for field in form['fields']
                    if field['type'].lower() in {'input', 'text', 'search', 'select', 'date', 'number', 'textarea'}]
        requested_names = [field['name'] for field in controls if field['name'] in filters]
        hidden_names = {name for name, _ in form['hidden']}
        if len(requested_names) == len(filters) and set(requested_names) == filters.keys() and not hidden_names.intersection(filters):
            matches.append((form, controls, hidden_names))
    if len(matches) != 1:
        raise ValueError('Cần chọn đúng một form GET đã quan sát và truyền tên các trường lọc hiện trên form.')
    form, controls, hidden_names = matches[0]
    if origin(form['url']) != origin(resolved):
        raise ValueError('Form lọc phải cùng origin với trang danh sách.')
    known_names = {field['name'] for field in controls} - hidden_names
    scoped = {}
    for name, value in parse_qsl(urlsplit(resolved).query, keep_blank_values=True):
        if name in known_names and name not in filters:
            if name in scoped:
                raise ValueError(f'Trang hiện tại có nhiều giá trị lọc cho {name}. Truyền rõ giá trị cần dùng.')
            scoped[name] = value
    values = {**scoped, **filters}
    for field in controls:
        name = field['name']
        if name in values and 'options' in field and not any(
            option['value'] == str(values[name]) and not option.get('disabled') for option in field['options']
        ):
            raise ValueError(f'Giá trị lọc không khớp lựa chọn đang dùng được của {name}.')
    query = urlencode([*form['hidden'], *values.items()])
    url = urlsplit(form['url'])._replace(query=query, fragment='').geturl()
    return fetch_page(url, cookie_file)


def fetch_numbered_pages(first_page, *, page_field, cookie_file=None, max_pages=24):
    """Follow observed page numbers while keeping the same listing and filters."""
    if not isinstance(page_field, str) or not page_field or type(max_pages) is not int or not 1 <= max_pages <= 100:
        raise ValueError('Cần tên tham số trang đã quan sát và giới hạn từ 1 đến 100 trang.')

    def position(url):
        try:
            source_origin, parsed = origin(url), urlsplit(url)
        except ValueError:
            return None
        query = parse_qsl(parsed.query, keep_blank_values=True)
        numbers = [value for key, value in query if key == page_field]
        if numbers and (len(numbers) != 1 or not re.fullmatch(r'[1-9][0-9]{0,8}', numbers[0])):
            return None
        filters = sorted((key, value) for key, value in query if key != page_field and value)
        return (source_origin, parsed.path, filters), int(numbers[0]) if numbers else 1

    first = position(first_page['url'])
    if first is None or first[1] != 1:
        raise ValueError('Bắt đầu từ trang đầu của danh sách đã lọc.')
    scope, number = first
    pages, pending = {}, {}
    page = first_page
    while True:
        pages[number] = page
        for link in page.get('links', ()):
            candidate = position(link['url'])
            if candidate and candidate[0] == scope and candidate[1] not in pages:
                pending.setdefault(candidate[1], urlsplit(link['url'])._replace(fragment='').geturl())
        if not pending:
            break
        if len(pages) + len(pending) > max_pages:
            raise ValueError('Danh sách còn trang vượt giới hạn đọc. Hãy thu hẹp bộ lọc trước khi ghi.')
        number = min(pending)
        page = fetch_page(pending.pop(number), cookie_file)
        if position(page['url']) != (scope, number):
            raise ValueError(f'Trang {number} không giữ bộ lọc và số trang đã quan sát.')
    if max(pages) != len(pages):
        raise ValueError('Danh sách liên kết bị thiếu trang. Kiểm tra bộ lọc và điều khiển phân trang.')
    return [pages[index] for index in range(1, len(pages) + 1)]


'''
