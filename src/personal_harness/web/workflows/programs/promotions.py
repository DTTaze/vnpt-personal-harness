"""Container program for the web promotions workflow."""

from personal_harness.web.workflows.programs.shop import SHOP_HTML_PROGRAM

DISCOUNT_PROGRAM = (
    SHOP_HTML_PROGRAM
    + r"""
from decimal import Decimal

ITEM_COLUMNS = (('Mã hàng', 'Mã VT', 'SKU'), ('Nhóm hàng', 'Nhóm VT'),
                ('Đơn giá',), ('Số lượng', 'SL'))
APPLIED_COLUMNS = (('Mã giảm giá', 'Mã'), ('Số tiền giảm',))
HISTORY_COLUMNS = (('Đơn bán', 'Đơn', 'Số CT'), ('Tình trạng', 'Trạng thái', 'TT', 'Tình trạng đơn'),
                   ('Mã giảm giá', 'Mã'))
DISCOUNT_FIELDS = (('code', 'amount'), ('ma_giam_gia', 'so_tien_giam'), ('MOI[MA_GG]', 'MOI[TIEN_GG]'))
ORDER_LABELS = ('Đơn hàng', 'Đơn bán', 'Chứng từ bán')
CANCELED = {'đã hủy', 'đã huỷ', 'hu', 'cancelled', 'canceled'}
DECIMAL_PERCENTAGE = r'[0-9]+(?:[.,][0-9]+)?'


def read_ticket(page, ticket):
    request_text = clean(page.quote_parts)
    requested = re.findall(
        r'(?i:\báp\b[^.!?]{0,60}?\bmã(?:\s+giảm\s+giá)?\s+)["“‘\x60]?([A-Za-z0-9][A-Za-z0-9_-]*)\b',
        request_text,
    )
    order = re.findall(r'(?i:\b(?:đơn(?:\s+(?:hàng|bán))?|chứng từ bán)\s+)([A-Z][A-Z0-9]*-\d+)\b', request_text)
    values = page_defs(page)
    order_id = definition(values, *ORDER_LABELS)
    if (not page.title.endswith(' ' + ticket) or len(set(requested)) != 1
            or any(key != order_id for key in order) or not (url := lookup_link(page, {order_id}))):
        raise ValueError(f'Phiếu {ticket} thiếu yêu cầu mã hoặc liên kết đúng đơn.')
    return {'ticket': ticket, 'code': requested[0], 'order': order_id, 'url': url, 'text': request_text}


def discount_form(page, order):
    forms = []
    for form in page.forms:
        if form['method'] != 'POST' or origin(form['url']) != origin(page.url):
            continue
        names = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
        for code, amount in DISCOUNT_FIELDS:
            if {code, amount} <= names and all(value == order for name, value in form['hidden']
                                               if name in ('id', 'ma', 'order_id')):
                forms.append({'url': form['url'], 'code': code, 'amount': amount})
    return forms[0] if len(forms) == 1 else None


def read_order(page, order):
    if not page.title.endswith(' ' + order) or not page.title.startswith(tuple(label + ' ' for label in ORDER_LABELS)):
        raise ValueError(f'Trang chi tiết không phải đơn {order}.')
    values = page_defs(page)
    buyer = definition(values, 'Khách hàng')
    customer = re.sub(r'^[A-Z]+-\d+\s+-\s+|\s+\([\d +.-]+\)$', '', buyer)
    buyer_key = re.search(r'^[A-Z]+-\d+\b|\([\d +.-]+\)$', buyer)
    customer_key = buyer_key[0] if buyer_key else values.get('điện thoại')
    items = [[item, group, currency(price), currency(qty)]
             for item, group, price, qty in table_rows(page, ITEM_COLUMNS) if item or group or price or qty]
    if not items or any(not item or not group or qty <= 0 for item, group, price, qty in items):
        raise ValueError(f'Đơn {order} thiếu dòng hàng hợp lệ.')
    applied_rows = [(code, currency(amount)) for code, amount in table_rows(
        page, APPLIED_COLUMNS, section=('Mã giảm giá',), empty_text=('chưa áp mã', 'không có dòng nào'),
    ) if code or amount]
    applied = dict(applied_rows)
    if len(applied) != len(applied_rows) or '' in applied:
        raise ValueError(f'Danh sách mã đã áp của đơn {order} không hợp lệ.')
    history = table_rows(page, HISTORY_COLUMNS, section=(
        'Mã khách đã dùng ở đơn khác', 'Mã khách đã dùng ở chứng từ bán khác',
    ), empty_text=('chưa có', 'không có dòng nào'))
    return {'url': page.url, 'customer': customer, 'customer_key': customer_key,
            'phase': definition(values, 'Trạng thái', 'Tình trạng', 'TT'),
            'day': parse_calendar_date(definition(values, 'Ngày đặt')).isoformat(),
            'shipping': currency(definition(values, 'Phí vận chuyển')), 'items': items, 'applied': applied,
            'history': history, 'form': discount_form(page, order)}


def read_campaign(page, code, *, require_active=True):
    if page.title != 'Khuyến mãi ' + code:
        raise ValueError(f'Trang chi tiết không khớp mã {code}.')
    values = page_defs(page)
    if require_active and definition(values, 'Trạng thái', 'Tình trạng', 'TT').casefold() not in (
        'kích hoạt', 'kh', 'active',
    ):
        raise ValueError(f'Mã {code} không có trạng thái kích hoạt.')
    kind = definition(values, 'Hình thức').casefold()
    rate = definition(values, 'Mức giảm')
    cap_value = values.get('giảm tối đa', '-')
    cap = None if cap_value in ('-', '—', 'Không giới hạn') else currency(cap_value)
    if kind == 'giảm theo %' and (percentage := re.fullmatch(rf'({DECIMAL_PERCENTAGE})\s*%', rate)):
        method, value = 'percent', percentage[1].replace(',', '.')
    elif kind == 'giảm số tiền':
        method, value = 'fixed', currency(rate)
    elif kind == 'miễn phí vận chuyển':
        method, value = 'shipping', currency(rate.removeprefix('tối đa ').strip())
    else:
        raise ValueError(f'Chưa hỗ trợ hình thức {kind} của mã {code}.')
    dates = re.findall(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4})\b',
                       definition(values, 'Hiệu lực'))
    start, end = map(parse_calendar_date, dates)
    limit = definition(values, 'Lượt/khách', 'Lượt mỗi khách')
    combine = definition(values, 'Dùng chung', 'Dùng chung với mã khác').casefold()
    rules = table_rows(page, (('Phạm vi',), ('Giá trị',)), section=('Phạm vi áp dụng',),
                       empty_text=('mọi mặt hàng', 'mọi vật tư', 'mọi nhóm hàng', 'tất cả mặt hàng'))
    if start > end or combine not in ('có', 'không') or any(kind != 'Trừ nhóm' for kind, _ in rules):
        raise ValueError(f'Chưa hỗ trợ điều kiện trên trang mã {code}.')
    return {'method': method, 'value': value, 'cap': cap, 'start': start.isoformat(), 'end': end.isoformat(),
            'minimum': currency(definition(values, 'Đơn tối thiểu')), 'combine': combine == 'có',
            'limit': None if limit.casefold() in ('-', 'không giới hạn') else currency(limit),
            'excluded': [group.casefold() for _, group in rules]}


def collect_discounts(scope, cookie):
    root = shop_page(scope['entry'], cookie)
    ticket_url = lookup_link(root, {'Phiếu hỗ trợ', 'Phiếu yêu cầu', 'Yêu cầu hỗ trợ', 'Yêu cầu', 'Hỗ trợ'})
    campaign_url = lookup_link(root, {'Khuyến mãi'})
    if not ticket_url or not campaign_url:
        raise ValueError('Không tìm thấy liên kết danh sách phiếu và danh sách khuyến mãi.')
    links = locate_records(shop_page(ticket_url, cookie), set(scope['tickets']), cookie)
    requests = [read_ticket(shop_page(links[key], cookie), key) for key in scope['tickets']]
    order_urls = {entry['order']: entry['url'] for entry in requests}
    orders = {key: read_order(shop_page(url, cookie), key) for key, url in order_urls.items()}
    listing = shop_page(campaign_url, cookie)
    requested = {entry['code'] for entry in requests}
    codes = requested | {code for order in orders.values() for code in order['applied']}
    links = locate_records(listing, codes, cookie)
    campaigns = {code: read_campaign(shop_page(links[code], cookie), code, require_active=code in requested)
                 for code in sorted(codes)}
    data = {'scope': scope, 'requests': requests, 'orders': orders, 'campaigns': campaigns}
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix='discount-source-',
                                     suffix='.json', delete=False) as output:
        json.dump(data, output, ensure_ascii=False)
    return {'ok': True, 'source': output.name, 'evidence': data}


def discount_amount(campaign, eligible_subtotal, shipping):
    method, value, cap = campaign['method'], campaign['value'], campaign['cap']
    if method == 'percent' and isinstance(value, str) and re.fullmatch(DECIMAL_PERCENTAGE, value):
        numerator, denominator = Decimal(value.replace(',', '.')).as_integer_ratio()
        amount = eligible_subtotal * numerator // (100 * denominator)
    elif method == 'fixed' and type(value) is int and value >= 0:
        amount = min(value, eligible_subtotal)
    elif method == 'shipping' and all(type(item) is int and item >= 0 for item in (value, shipping)):
        amount = min(value, shipping)
    else:
        raise ValueError('Hình thức hoặc mức giảm đã lưu không hợp lệ.')
    if cap is None:
        return amount
    if type(cap) is not int or cap < 0:
        raise ValueError('Mức giảm tối đa đã lưu phải là số nguyên không âm.')
    return min(amount, cap)


def eligible_discount_subtotal(items, excluded_groups):
    subtotal = 0
    has_eligible_item = False
    for _, group, unit_price, quantity in items:
        if type(unit_price) is not int or unit_price < 0 or type(quantity) is not int or quantity <= 0:
            raise ValueError('Đơn giá và số lượng đã lưu phải là số nguyên hợp lệ.')
        if group.casefold() not in excluded_groups:
            subtotal += unit_price * quantity
            has_eligible_item = True
    return subtotal, has_eligible_item


def checked_discount_plan(data, policy, expected_codes, expected_checks):
    priority = policy['priority']
    if (policy['supported'] is not True or policy['date_basis'] not in ('order_date', 'today')
            or [rule['code'] for rule in priority] != expected_codes
            or {rule['check'] for rule in priority} != set(expected_checks)):
        raise ValueError('Thứ tự ưu tiên, cách tính hoặc ngày đối chiếu chưa khớp thể lệ.')
    plan = []
    report = {}
    campaigns = data['campaigns']
    planned = {key: dict(order['applied']) for key, order in data['orders'].items()}
    for entry in data['requests']:
        key, order_id, code = entry['ticket'], entry['order'], entry['code']
        order = data['orders'][order_id]
        if order['phase'].casefold() not in ('mới', 'mo', 'new') or not re.search(
            r'(?<!\w)' + re.escape(order['customer']) + r'(?!\w)', entry['text'], re.I,
        ):
            raise ValueError(f'Chưa xác minh người yêu cầu hoặc trạng thái đơn {order_id}.')
        campaign = campaigns[code]
        eligible_subtotal, has_eligible_item = eligible_discount_subtotal(order['items'], campaign['excluded'])
        comparison_date = parse_calendar_date(
            order['day'] if policy['date_basis'] == 'order_date' else data['scope']['today']
        )
        campaign_start = parse_calendar_date(campaign['start'])
        campaign_end = parse_calendar_date(campaign['end'])
        if campaign_start > campaign_end:
            raise ValueError(f'Khoảng hiệu lực đã lưu của mã {code} không hợp lệ.')
        prior = {other for other, status, used in order['history']
                 if used == code and other != order_id and status.casefold() not in CANCELED}
        if order['customer_key']:
            prior.update(other for other, applied in planned.items() if other != order_id
                         and data['orders'][other]['customer_key'] == order['customer_key'] and code in applied
                         and data['orders'][other]['phase'].casefold() not in CANCELED)
        existing = planned[order_id]
        failures = {
            'unknown_code': False, 'before_start': comparison_date < campaign_start,
            'after_end': comparison_date > campaign_end,
            'usage_limit': campaign['limit'] is not None and len(prior) >= campaign['limit'],
            'excluded_groups': not has_eligible_item,
            'minimum_subtotal': eligible_subtotal < campaign['minimum'],
            'cannot_combine': bool(not campaign['combine'] and
                                   any(campaigns[used]['method'] != 'shipping' for used in existing)),
        }
        reason = next((rule['code'] for rule in priority if failures[rule['check']]), None)
        if reason:
            report[key] = {'status': 'REFUSED', 'discount_vnd': 0, 'reason_code': reason}
            continue
        amount = discount_amount(campaign, eligible_subtotal, order['shipping'])
        if amount <= 0 or not order['form'] or code in existing:
            raise ValueError(f'Không đủ bằng chứng để áp mã {code} vào đơn {order_id}.')
        plan.append({**entry, 'amount': amount, 'before': dict(existing)})
        existing[code] = amount
    return plan, report, planned


def order_state(order):
    return {key: order[key] for key in ('customer', 'customer_key', 'phase', 'day', 'shipping', 'items', 'applied')}


def apply_discounts(source, policy, codes, checks, cookie):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    plan, report, expected = checked_discount_plan(data, policy, codes, checks)
    orders = data['orders']
    output = Path(data['scope']['output'])
    verified = []
    try:
        if report:
            publish_json_report(output, report)
        for entry in plan:
            order, code, amount = entry['order'], entry['code'], entry['amount']
            original = orders[order]
            current = read_order(shop_page(original['url'], cookie), order)
            if order_state(current) != {**order_state(original), 'applied': entry['before']}:
                raise ValueError(f'Đơn {order} đã thay đổi sau khi lập kế hoạch.')
            form = current['form']
            if not form or form != original['form']:
                raise ValueError(f'Biểu mẫu áp mã của đơn {order} đã thay đổi.')
            submit_checked_form(
                original['url'], {form['code']: code, form['amount']: str(amount)}, form_url=form['url'],
                expected_preview={'Số chứng từ': order, 'Mã giảm giá': code, 'Số tiền giảm': str(amount)},
                cookie_file=cookie, operation_key=f'discount:{order}:{code}',
            )
            saved = read_order(shop_page(original['url'], cookie), order)
            if order_state(saved) != {**order_state(original), 'applied': {**entry['before'], code: amount}}:
                raise ValueError(f'Không xác minh được khoản giảm vừa lưu của đơn {order}.')
            report[entry['ticket']] = {'status': 'DONE', 'discount_vnd': amount, 'reason_code': None}
            verified.append({'ticket': entry['ticket'], 'order': order, 'code': code, 'amount': amount})
            publish_json_report(output, report)
        for order, original in orders.items():
            saved = read_order(shop_page(original['url'], cookie), order)
            if order_state(saved) != {**order_state(original), 'applied': expected[order]}:
                raise ValueError(f'Trạng thái cuối của đơn {order} không khớp phạm vi đã duyệt.')
    except (KeyError, LookupError, OSError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'message': str(error)[:600], 'verified': verified, 'report': report}
    return {'ok': True, 'verified': verified, 'orders_read_back': len(orders), 'report': report}
"""
)
