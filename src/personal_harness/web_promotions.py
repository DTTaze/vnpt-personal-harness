"""Scoped calculation and verified HTML writes for order discounts."""

import json
import re
import shlex

from .tool_runtime import exec_in_container
from .web_shop import SHOP_HTML_PROGRAM


DISCOUNT_CHECKS = (
    'unknown_code', 'before_start', 'after_end', 'usage_limit',
    'excluded_groups', 'minimum_subtotal', 'cannot_combine',
)

DISCOUNT_PROMPT = (
    'Đọc thể lệ PDF để chuyển thứ tự ưu tiên mã lý do sang các phép kiểm trong apply_discount_batch. '
    'Mỗi điều kiện phải dùng đúng mã ký tự và thứ tự ghi trong phần ưu tiên của thể lệ. '
    'Công cụ tự đối chiếu ngày, từng nhóm dòng hàng và lịch sử khách dùng đúng mã, '
    'tính số tiền nguyên đồng, kiểm phạm vi phiếu, ghi biểu mẫu và GET lại từng đơn. '
    'Công cụ hỗ trợ thời hạn bao gồm hai ngày đầu/cuối, ngưỡng theo tiền hàng đủ điều kiện, '
    'bỏ đơn đã hủy khi tính lượt, làm tròn xuống với tỷ lệ, trần số tiền và cờ cho phép cộng dồn. '
    'Dùng date_basis=order_date khi thể lệ lấy ngày đặt; chỉ dùng today khi thể lệ lấy ngày xử lý. '
    'Chỉ dùng supported=true nếu các phép kiểm và cách tính trên phù hợp với thể lệ. '
    'Chỉ gọi công cụ một lần với thứ tự phép kiểm, không gửi giá trị suy đoán từ nội dung khách viết.'
)

DISCOUNT_TOOL = {
    'type': 'function',
    'function': {
        'name': 'apply_discount_batch',
        'description': 'Áp đúng thể lệ cho toàn bộ phiếu đã đọc và kiểm lại các khoản đã lưu.',
        'parameters': {
            'type': 'object',
            'properties': {
                'supported': {'type': 'boolean'},
                'date_basis': {'type': 'string', 'enum': ['order_date', 'today']},
                'priority': {'type': 'array', 'items': {
                    'type': 'object',
                    'properties': {'check': {'type': 'string', 'enum': list(DISCOUNT_CHECKS)},
                                   'code': {'type': 'string'}},
                    'required': ['check', 'code'], 'additionalProperties': False,
                }},
            },
            'required': ['supported', 'date_basis', 'priority'],
            'additionalProperties': False,
        },
    },
}


def discount_scope(instruction, output, entry):
    if not re.search(r'\b(?:áp|đổi)\b[^.\n]{0,45}\bmã giảm giá\b', instruction, re.I):
        return None
    if not all(re.search(r'"' + key + r'"\s*:', instruction) for key in ('status', 'discount_vnd', 'reason_code')):
        return None
    tickets = list(dict.fromkeys(re.findall(r'\*\*([A-Z][A-Z0-9]*-\d+)\*\*', instruction)))
    if not 1 <= len(tickets) <= 32:
        return None
    declared_today = re.search(r'\bhôm nay là ngày\s+([\d./-]+)', instruction, re.I)
    return {'entry': entry, 'tickets': tickets, 'output': output,
            'today': declared_today[1].rstrip('.') if declared_today else None}


def discount_policy(documents):
    if len(documents) != 1 or documents[0].get('next_args'):
        return None
    text = ' '.join(documents[0].get('lines', ()))
    priority = re.search(r'\bthứ tự ưu tiên\s*:\s*([A-Z0-9_]+(?:\s*,\s*[A-Z0-9_]+)+)', text, re.I)
    if not priority:
        return None
    codes = [code.strip() for code in priority[1].split(',')]
    if len(codes) != len(DISCOUNT_CHECKS) or len(set(codes)) != len(codes) or any(
        not re.fullmatch(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+', code) for code in codes
    ):
        return None
    return {'text': text, 'codes': codes}


async def run_discounts(environment, helper, operation, **arguments):
    command = shlex.join(['python3', '-X', 'utf8', '-c', DISCOUNT_ENTRYPOINT, helper + '/task_web.py',
                          DISCOUNT_PROGRAM, operation, json.dumps(arguments, ensure_ascii=False)])
    try:
        result = await exec_in_container(environment, command, 65)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith('HARNESS_WEB_WRITE=')]
            return json.loads('\n'.join(lines))
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'discount_tool_failed', 'terminal': operation == 'apply'}


DISCOUNT_ENTRYPOINT = '''
import json, runpy, sys

runtime = runpy.run_path(sys.argv[1])
exec(sys.argv[2], runtime)
try:
    result = runtime[{'collect': 'collect_discounts', 'apply': 'apply_discounts'}[sys.argv[3]]](
        **json.loads(sys.argv[4]))
except (OSError, KeyError, LookupError, TypeError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
'''


DISCOUNT_PROGRAM = SHOP_HTML_PROGRAM + r'''
from decimal import Decimal

ITEM_COLUMNS = (('Mã hàng', 'Mã VT', 'SKU'), ('Nhóm hàng', 'Nhóm VT'),
                ('Đơn giá',), ('Số lượng', 'SL'))
APPLIED_COLUMNS = (('Mã giảm giá', 'Mã'), ('Số tiền giảm',))
HISTORY_COLUMNS = (('Đơn bán', 'Đơn', 'Số CT'), ('Tình trạng', 'Trạng thái', 'TT', 'Tình trạng đơn'),
                   ('Mã giảm giá', 'Mã'))
DISCOUNT_FIELDS = (('code', 'amount'), ('ma_giam_gia', 'so_tien_giam'), ('MOI[MA_GG]', 'MOI[TIEN_GG]'))
ORDER_LABELS = ('Đơn hàng', 'Đơn bán', 'Chứng từ bán')
CANCELED = {'đã hủy', 'đã huỷ', 'hu', 'cancelled', 'canceled'}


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
    if kind == 'giảm theo %' and re.fullmatch(r'[0-9]+(?:[.,][0-9]+)?\s*%', rate):
        method, value = 'percent', rate.rstrip('% ').replace(',', '.')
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
        subtotal = sum(price * qty for _, group, price, qty in order['items']
                       if group.casefold() not in campaign['excluded'])
        day = order['day'] if policy['date_basis'] == 'order_date' else parse_calendar_date(data['scope']['today']).isoformat()
        prior = {other for other, status, used in order['history']
                 if used == code and other != order_id and status.casefold() not in CANCELED}
        if order['customer_key']:
            prior.update(other for other, applied in planned.items() if other != order_id
                         and data['orders'][other]['customer_key'] == order['customer_key'] and code in applied
                         and data['orders'][other]['phase'].casefold() not in CANCELED)
        existing = planned[order_id]
        failures = {
            'unknown_code': False, 'before_start': day < campaign['start'], 'after_end': day > campaign['end'],
            'usage_limit': campaign['limit'] is not None and len(prior) >= campaign['limit'],
            'excluded_groups': all(group.casefold() in campaign['excluded'] for _, group, _, _ in order['items']),
            'minimum_subtotal': subtotal < campaign['minimum'],
            'cannot_combine': bool(not campaign['combine'] and
                                   any(campaigns[used]['method'] != 'shipping' for used in existing)),
        }
        reason = next((rule['code'] for rule in priority if failures[rule['check']]), None)
        if reason:
            report[key] = {'status': 'REFUSED', 'discount_vnd': 0, 'reason_code': reason}
            continue
        method, value, cap = campaign['method'], campaign['value'], campaign['cap']
        if method == 'percent':
            amount = int(Decimal(value) * subtotal / 100)
        elif method == 'fixed':
            amount = min(value, subtotal)
        else:
            amount = min(value, order['shipping'])
        if cap is not None:
            amount = min(amount, cap)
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
            save_shop_report(output, report)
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
            save_shop_report(output, report)
        for order, original in orders.items():
            saved = read_order(shop_page(original['url'], cookie), order)
            if order_state(saved) != {**order_state(original), 'applied': expected[order]}:
                raise ValueError(f'Trạng thái cuối của đơn {order} không khớp phạm vi đã duyệt.')
    except (KeyError, LookupError, OSError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'message': str(error)[:600], 'verified': verified, 'report': report}
    return {'ok': True, 'verified': verified, 'orders_read_back': len(orders), 'report': report}
'''
