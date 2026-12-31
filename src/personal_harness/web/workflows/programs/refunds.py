"""Container program for the web refunds workflow."""

from personal_harness.web.workflows.programs.shop import SHOP_HTML_PROGRAM

REFUND_ENTRYPOINT = """
import json, runpy, sys

runtime = runpy.run_path(sys.argv[1])
exec(sys.argv[2], runtime)
try:
    result = runtime[{'collect': 'collect_refunds', 'apply': 'apply_refunds'}[sys.argv[3]]](
        **json.loads(sys.argv[4]))
except (OSError, KeyError, LookupError, TypeError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
"""


REFUND_PROGRAM = (
    SHOP_HTML_PROGRAM
    + r"""
REFUND_RECORD = ('orderId', 'sku', 'amount', 'reason', 'note')
REFUND_FORMS = (
    ('ma_don', 'ma_hang', 'so_tien', 'ly_do', 'ghi_chu'),
    ('MOI[SO_DH]', 'MOI[MA_VT]', 'MOI[TIEN]', 'MOI[LY_DO]', 'MOI[GHI_CHU]'),
)
REFUND_ORDER = ('Đơn hàng', 'Đơn bán', 'Chứng từ bán')
REFUND_ITEMS = (('Mã hàng', 'Mã VT', 'SKU'), ('Tên hàng', 'Tên vật tư', 'Sản phẩm'), ('Đơn giá',), ('Số lượng', 'SL'))
REFUND_ROWS = (('Số', 'Số phiếu'), ('Mã hàng', 'Mã VT', 'SKU'), ('Số tiền', 'Số tiền hoàn'), ('Lý do',), ('Ghi chú',))
DELIVERED = {'đã giao', 'dg', 'delivered'}


def refund_route(template, key):
    return template.replace('${encodeURIComponent(id)}', quote(key, safe=''))


def refund_api_routes(entry, pages):
    for page in pages:
        if origin(page['url']) != origin(entry):
            continue
        for script in page.get('script_files', ()):
            routes = {item['route'] for item in script.get('routes', ())}
            detail = {key: {route for route in routes if route.endswith('/' + key + '/${encodeURIComponent(id)}')}
                      for key in ('tickets', 'orders')}
            forms = {action['routes'][0] for action in script.get('actions', ())
                     if len(action['routes']) == 1 and set(action.get('dialog_fields', ())) == set(REFUND_RECORD)
                     and action['routes'][0].endswith('/refunds')}
            if len(forms) != 1 or any(len(value) != 1 for value in detail.values()):
                continue
            paths = {**{key: value.pop() for key, value in detail.items()}, 'submit': forms.pop()}
            urls = {key: urljoin(page['url'], route) for key, route in paths.items()}
            if all(origin(url) == origin(entry) for url in urls.values()):
                return urls
    return None


def refund_ticket_html(url, key, cookie):
    page = shop_page(url, cookie)
    fields = page_defs(page)
    order = definition(fields, *REFUND_ORDER)
    if not page.title.endswith(' ' + key) or not (order_url := lookup_link(page, {order})):
        raise ValueError('Không xác minh được phiếu yêu cầu và liên kết đúng đơn.')
    return {'id': key, 'order': order, 'order_url': order_url, 'request': clean(page.quote_parts),
            'submitted': parse_calendar_date(definition(fields, 'Ngày gửi', 'Ngày')).isoformat(),
            'status': definition(fields, 'Trạng thái', 'Tình trạng', 'TT')}


def refund_ticket_api(url, key, cookie):
    value = fetch_json(url, cookie)
    if value['id'] != key or not isinstance(value['content'], str):
        raise ValueError(f'API không trả đúng phiếu {key}.')
    return {'id': key, 'order': value['orderId'], 'request': value['content'],
            'submitted': parse_calendar_date(value['createdOn']).isoformat(), 'status': value['status']}


def refund_order_html(url, key, cookie):
    page = shop_page(url, cookie)
    fields = page_defs(page)
    if not page.title.endswith(' ' + key) or not page.title.startswith(tuple(label + ' ' for label in REFUND_ORDER)):
        raise ValueError(f'Trang không phải đơn {key}.')
    items = [{'sku': sku, 'name': name, 'price': currency(price), 'quantity': currency(qty)}
             for sku, name, price, qty in table_rows(page, REFUND_ITEMS) if sku]
    refunds = [{'id': identifier, 'orderId': key, 'sku': sku, 'amount': currency(amount), 'reason': reason, 'note': note}
               for identifier, sku, amount, reason, note in table_rows(
                   page, REFUND_ROWS, section=('Hoàn tiền của đơn', 'Chứng từ trả hàng'), empty_text=('không có dòng nào', 'chưa có'),
               )]
    delivered = fields.get('ngày giao')
    return checked_refund_order(key, definition(fields, 'Trạng thái', 'Tình trạng', 'TT'), delivered,
                                currency(definition(fields, 'Phí vận chuyển')), items, refunds)


def refund_order_api(url, key, cookie):
    value = fetch_json(url, cookie)
    if value['id'] != key:
        raise ValueError(f'API không trả đúng đơn {key}.')
    items = [{'sku': item['sku'], 'name': item['name'], 'price': item['unitPrice'], 'quantity': item['quantity']}
             for item in value['lines']]
    refunds = [{'id': str(item['id']), 'orderId': item['orderId'], 'sku': item['sku'], 'amount': item['amount'],
                'reason': item['reason'], 'note': item['note'] or ''} for item in value['refunds']]
    return checked_refund_order(key, value['status'], value['deliveredOn'], value['shippingFee'], items, refunds)


def checked_refund_order(key, status, delivered, shipping, items, refunds):
    if (not items or type(shipping) is not int or shipping < 0
            or any(not item['sku'] or not item['name'] or type(item['price']) is not int or item['price'] < 0
                   or type(item['quantity']) is not int or item['quantity'] < 1 for item in items)
            or len({row['id'] for row in refunds}) != len(refunds)
            or any(row['orderId'] != key or type(row['amount']) is not int or row['amount'] < 0 for row in refunds)):
        raise ValueError(f'Dữ liệu dòng hàng hoặc phiếu hoàn của đơn {key} không đủ.')
    day = parse_calendar_date(delivered).isoformat() if delivered not in (None, '-', '—', 'chưa giao') else None
    if (status.casefold() in DELIVERED) != bool(day):
        raise ValueError(f'Trạng thái và ngày giao của đơn {key} không khớp.')
    return {'id': key, 'status': status, 'delivered': day, 'shipping': shipping, 'items': items, 'refunds': refunds}


def observed_refund_form(page):
    matches = []
    for form in page.forms:
        if form['method'] != 'POST' or origin(form['url']) != origin(page.url):
            continue
        fields = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
        matches.extend({'url': form['url'], 'fields': list(names)} for names in REFUND_FORMS if set(names) == fields)
    if len(matches) != 1:
        raise ValueError('Không có đúng một form lập phiếu hoàn.')
    return matches[0]


def collect_refunds(scope, pages, cookie):
    ticket_key = scope['ticket']
    if api := refund_api_routes(scope['entry'], pages):
        ticket_url = refund_route(api['tickets'], ticket_key)
        ticket = refund_ticket_api(ticket_url, ticket_key, cookie)
        order_url = refund_route(api['orders'], ticket['order'])
        order = refund_order_api(order_url, ticket['order'], cookie)
        routes = {'kind': 'json', 'ticket': ticket_url, 'order': order_url, 'submit': api['submit']}
    else:
        root = shop_page(scope['entry'], cookie)
        listing = lookup_link(root, {'Phiếu hỗ trợ', 'Phiếu yêu cầu', 'Yêu cầu hỗ trợ', 'Yêu cầu'})
        refunds = lookup_link(root, {'Hoàn tiền', 'Trả hàng', 'Hoàn trả'})
        if not listing or not refunds:
            raise ValueError('Không tìm thấy danh sách yêu cầu và trang hoàn tiền.')
        ticket_url = locate_records(shop_page(listing, cookie), {ticket_key}, cookie)[ticket_key]
        ticket = refund_ticket_html(ticket_url, ticket_key, cookie)
        order = refund_order_html(ticket['order_url'], ticket['order'], cookie)
        refund_page = shop_page(refunds, cookie)
        routes = {'kind': 'html', 'ticket': ticket_url, 'order': ticket['order_url'],
                  'submit': refund_page.url, 'form': observed_refund_form(refund_page)}
    candidates = refund_candidates(ticket, order) if order['delivered'] else {}
    data = {'scope': scope, 'ticket': ticket, 'order': order, 'routes': routes}
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix='refund-source-',
                                     suffix='.json', delete=False) as output:
        json.dump(data, output, ensure_ascii=False)
    return {'ok': True, 'source': output.name, 'evidence': {
        'ticket': ticket, 'order': order, 'requested_items': candidates, 'interface': routes['kind'],
    }}


def refund_name(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold()))


def mentions(text, phrase):
    return f' {refund_name(phrase)} ' in f' {refund_name(text)} '


def matches_refund_product(line, product):
    if refund_name(line['sku']) == refund_name(product):
        return True
    words = refund_name(product).split()
    name = iter(refund_name(line['name']).split())
    return len(words) >= 2 and all(word in name for word in words)


def requested_phrases(text):
    request = re.findall(r'\bhoàn\s+tiền\s+([^.!?]+?)(?=\s+(?:giúp|cho)\s+(?:tôi|mình|em)\b|[.!?]|$)', text, re.I)
    if len(request) == 1:
        return [part.strip() for part in re.split(r',|\s+và\s+', request[0], flags=re.I) if part.strip()]
    return []


def refund_candidates(ticket, order):
    requested = requested_phrases(ticket['request'])
    if not requested:
        raise ValueError('Chưa xác định được danh sách sản phẩm trong phần yêu cầu hoàn tiền.')
    sentences = [sentence.strip() for sentence in re.split(r'[.!?\n]+', ticket['request'])
                 if not re.search(r'\bhoàn\s+tiền\b', sentence, re.I)]
    candidates = {}
    for product in requested:
        lines = [line for line in order['items'] if matches_refund_product(line, product)]
        evidence = [sentence for sentence in sentences if mentions(sentence, product)]
        if len(lines) != 1 or not evidence or lines[0]['sku'] in candidates:
            raise ValueError(f'Không xác minh được dòng hàng hoặc tình trạng của {product}.')
        candidates[lines[0]['sku']] = {'product': product, 'evidence': evidence}
    return candidates


def validate_refund_items(items, ticket, order):
    candidates = refund_candidates(ticket, order)
    if not isinstance(items, list) or len(items) != len(candidates) or {item['sku'] for item in items} != candidates.keys():
        raise ValueError('Cần đúng một phân loại cho mỗi SKU đã đối chiếu trong yêu cầu hoàn tiền.')
    lines = {item['sku']: item for item in order['items']}
    selected = []
    for item in items:
        sku, issue = item['sku'], item['issue']
        if issue not in ('defect', 'wrong_delivery', 'other'):
            raise ValueError(f'Phân loại chưa hợp lệ cho SKU {sku}.')
        if issue == 'wrong_delivery' and not any(re.search(
            r'\b(?:giao\s+(?:sai|nhầm|khác)|nhận\s+nhầm)\b', sentence, re.I,
        ) for sentence in candidates[sku]['evidence']):
            raise ValueError(f'Yêu cầu không có căn cứ giao sai cho SKU {sku}.')
        selected.append((lines[sku], issue))
    return selected


def refund_elapsed(delivered, submitted, policy):
    start, end = map(parse_calendar_date, (delivered, submitted))
    span = (end - start).days
    if span < 0:
        raise ValueError('Phiếu gửi trước ngày giao hàng.')
    if policy['clock'] == 'calendar_including_delivery':
        return span + 1
    holidays = set(map(parse_calendar_date, policy['holidays']))
    days = (start + timedelta(days=offset) for offset in range(1, span + 1))
    return sum(day.weekday() != 6 and day not in holidays for day in days)


def refund_plan(data, items, rules):
    ticket, order = data['ticket'], data['order']
    codes = rules['codes']
    if not order['delivered']:
        return [], codes['undelivered'], []
    selected = validate_refund_items(items, ticket, order)
    elapsed = refund_elapsed(order['delivered'], ticket['submitted'], rules)
    prior = {row['sku'] for row in order['refunds'] if row['amount'] > 0}
    changes, rejected, checks = [], set(), []
    for item, issue in selected:
        sku = item['sku']
        days = rules['special_days'] if any(mentions(item['name'], product) for product in rules['special_products']) else rules['days']
        total = item['price'] * item['quantity']
        if sku in prior:
            reason = codes['already']
        elif issue == 'other' or not total:
            reason = codes['other']
        elif issue == 'defect' and elapsed > days:
            reason = codes['late']
        else:
            reason = None
            changes.append({'orderId': order['id'], 'sku': sku, 'amount': total,
                            'reason': rules['reasons'][issue], 'note': ticket['id']})
        if reason:
            rejected.add(reason)
        checks.append({'sku': sku, 'elapsed': elapsed, 'limit': days, 'reason_code': reason})
    if len(rejected) > 1:
        raise ValueError('Có nhiều lý do từ chối. Cần đối chiếu cách chọn một mã theo chính sách.')
    wrong = [change for change in changes if change['reason'] == rules['reasons']['wrong_delivery']]
    paid = {line['sku'] for line in order['items'] if line['price'] > 0}
    if len(wrong) > 1:
        raise ValueError('Nhiều dòng giao sai cần làm rõ cách phân bổ phí vận chuyển.')
    if wrong:
        wrong[0]['amount'] += order['shipping']
    elif changes and {item['sku'] for item in changes} == paid and order['shipping']:
        prices = {item['sku']: item['price'] for item in order['items']}
        highest = max(prices[item['sku']] for item in changes)
        recipients = [item for item in changes if prices[item['sku']] == highest]
        if len(recipients) != 1:
            raise ValueError('Nhiều sản phẩm cùng giá cao nhất. Cần làm rõ cách cộng phí vận chuyển.')
        recipients[0]['amount'] += order['shipping']
    return changes, next(iter(rejected), None), checks


def write_refund(routes, change, cookie):
    operation = f"refund:{change['note']}:{change['orderId']}:{change['sku']}"
    if routes['kind'] == 'json':
        response = fetch_json(routes['submit'], cookie, method='POST', body=change, operation_key=operation)
        return str(response['id']) if response.get('ok') is True and 'id' in response else None
    form = routes['form']
    fields = {key: str(change[field]) for key, field in zip(form['fields'], REFUND_RECORD, strict=True)}
    response = submit_form(routes['submit'], fields, form_url=form['url'], cookie_file=cookie,
                           capture_forms=True, operation_key=operation)
    if confirmation := response.get('confirmation'):
        labels = ('Số đơn bán', 'Mã hàng', 'Số tiền hoàn', 'Lý do', 'Ghi chú')
        expected = {label: str(change[key]) for label, key in zip(labels, REFUND_RECORD, strict=True)}
        rows = [row for table in confirmation['preview'] for row in table]
        if (confirmation['form_url'] != form['url'] or len(rows) != len(expected)
                or any(len(row) != 2 for row in rows) or dict(rows) != expected):
            raise ValueError('Trang xác nhận khác đơn, sản phẩm, số tiền, lý do hoặc ghi chú đã lập.')
        response = submit_form(confirmation['page_url'], {**confirmation['fields'], **fields},
                               form_url=form['url'], cookie_file=cookie, captured_page=confirmation['captured_page'],
                               capture_forms=True, operation_key=operation + ':confirm')
        if response.get('confirmation'):
            raise ValueError('Ứng dụng vẫn yêu cầu xác nhận phiếu hoàn.')
    return None


def same_refund_order(original, saved, refunds):
    stable = ('id', 'status', 'delivered', 'shipping', 'items')
    return all(original[key] == saved[key] for key in stable) and {
        row['id']: row for row in refunds
    } == {row['id']: row for row in saved['refunds']}


def apply_refunds(source, policy, rules, cookie):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    plan, reason, checks = refund_plan(data, policy.get('items'), rules)
    routes, ticket, initial = (data[key] for key in ('routes', 'ticket', 'order'))
    read_ticket = refund_ticket_api if routes['kind'] == 'json' else refund_ticket_html
    read_order = refund_order_api if routes['kind'] == 'json' else refund_order_html
    output = Path(data['scope']['output'])
    verified = []
    before = initial['refunds'][:]
    try:
        if read_ticket(routes['ticket'], ticket['id'], cookie) != ticket:
            raise ValueError('Yêu cầu hỗ trợ đã thay đổi sau khi đọc.')
        if not same_refund_order(initial, read_order(routes['order'], initial['id'], cookie), before):
            raise ValueError('Đơn hoặc lịch sử hoàn đã thay đổi trước khi ghi.')
        for change in plan:
            receipt = write_refund(routes, change, cookie)
            saved = read_order(routes['order'], initial['id'], cookie)
            previous = {row['id'] for row in before}
            new = [row for row in saved['refunds'] if row['id'] not in previous]
            if (len(new) != 1 or not same_refund_order(initial, saved, [*before, *new])
                    or any(new[0][key] != value for key, value in change.items())
                    or receipt is not None and new[0]['id'] != receipt):
                raise ValueError(f"Không xác minh được đúng một phiếu hoàn đã lưu cho {change['sku']}.")
            verified.append(new[0])
            before.append(new[0])
        if read_ticket(routes['ticket'], ticket['id'], cookie) != ticket:
            raise ValueError('Phiếu hỗ trợ thay đổi trong khi lập phiếu hoàn.')
        status = 'REFUSED' if not verified else 'PARTIAL' if reason else 'DONE'
        report = {'status': status, 'refund_vnd': sum(row['amount'] for row in verified), 'reason_code': reason}
        save_shop_report(output, report)
    except (KeyError, LookupError, OSError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'message': str(error)[:600], 'verified': verified, 'checks': checks}
    return {'ok': True, 'verified': verified, 'checks': checks, 'report': report}
"""
)
