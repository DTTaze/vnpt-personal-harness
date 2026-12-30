"""Calculate exposures from the invoices, allocations and order rows observed on screen."""

from datetime import date, datetime
import json
import re
import unicodedata

from .file_tools import valid_field
from .remote_desktop import remote_action_list, valid_action
from .remote_desktop import return_to_queue_after_save as credit_queue_return


AMOUNT = {'type': 'integer', 'minimum': 0, 'maximum': 10**15}
CODE = {'type': 'string', 'minLength': 1, 'maxLength': 64}
DATE = {'type': 'string', 'minLength': 10, 'maxLength': 10}
IDENTIFIER = r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}'
MONEY = r'(?<![\d.-])(?:\d{1,3}(?:\.\d{3})+|\d+)(?![\d.-])'
STATUS_LABEL = re.compile(r'^(?:tinh trang|tr[a-z]{2,7} thai|status)(?:\s*:|$)')


def rows(fields, limit):
    return {'type': 'array', 'minItems': 0, 'maxItems': limit, 'items': {'type': 'object', 'properties': fields,
            'required': list(fields), 'additionalProperties': False}}


CREDIT_LEDGER_PARAMETERS = {
    'type': 'object',
    'properties': {
        'customer': {**CODE, 'description': 'Mã khách đã đọc trên hồ sơ và bảng nguồn.'},
        'as_of': {**DATE, 'description': 'Ngày xét theo đề, YYYY-MM-DD.'},
        'overdue_after_days': {'type': 'integer', 'minimum': 0, 'maximum': 3650,
                               'description': 'Chỉ tính quá hạn khi số ngày chậm vượt ngưỡng đọc từ quy chế.'},
        'limit': {**AMOUNT, 'description': 'Hạn mức áp dụng theo quy chế sau khi xét hạng và điều kiện.'},
        'limit_basis': {'type': 'string', 'minLength': 12, 'maxLength': 250,
                        'description': 'Đoạn nguyên văn trong quy chế cho phép thay hạn mức đọc từ hồ sơ.'},
        'invoices': rows({'id': CODE, 'due': DATE, 'amount': AMOUNT}, 40),
        'allocations': rows({'receipt': CODE, 'invoice': CODE, 'amount': AMOUNT}, 80),
        'orders': rows({'id': CODE, 'ordered_at': {'type': 'string', 'minLength': 16, 'maxLength': 19},
                        'amount': AMOUNT, 'prepaid': {'type': 'boolean'}}, 24),
    },
    'required': ['customer', 'as_of', 'overdue_after_days', 'limit', 'invoices', 'allocations', 'orders'],
    'additionalProperties': False,
}
CREDIT_LEDGER_TOOL = {
    'type': 'function',
    'function': {
        'name': 'check_credit_ledger',
        'description': 'Tính số dư từng hóa đơn và hạn mức theo thứ tự giờ đặt cho một khách. Truyền hóa đơn '
                       'và phân bổ khoản thu đủ điều kiện đã đối chiếu cùng khách, hạn mức áp dụng và các đơn '
                       'đang chờ của khách. Trả phép tính để kiểm quyết định theo quy chế.',
        'parameters': CREDIT_LEDGER_PARAMETERS,
    },
}


def credit_ledger_tool_for(read_rows, base_limit=None):
    function = CREDIT_LEDGER_TOOL['function']
    supplied = set(read_rows or ())
    properties = {field: schema for field, schema in CREDIT_LEDGER_PARAMETERS['properties'].items() if field not in supplied}
    if base_limit is not None:
        supplied.add('limit')
        properties['limit'] = {**AMOUNT, 'description': f'Hồ sơ hiện {base_limit} đồng. Bỏ trường để dùng số này. '
                               'Nếu điều chỉnh theo quy chế, truyền hạn mức áp dụng và trích nguyên văn limit_basis.'}
    parameters = {**CREDIT_LEDGER_PARAMETERS, 'properties': properties,
                  'required': [field for field in CREDIT_LEDGER_PARAMETERS['required'] if field not in supplied]}
    return {'type': 'function', 'function': {**function, 'parameters': parameters}}


def words(text):
    normalized = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
    return ''.join(char for char in normalized if not unicodedata.combining(char)).strip()


def apply_observed_limit(arguments, base_limit, policy_excerpts):
    if base_limit is None:
        return arguments, None
    requested = arguments.get('limit', base_limit)
    if requested == base_limit:
        return {**arguments, 'limit': base_limit}, None
    basis = arguments.get('limit_basis')
    if isinstance(basis, str):
        evidence = ' '.join(words(basis).split())
        if len(evidence) >= 12 and any(evidence in ' '.join(words(part).split()) for part in policy_excerpts):
            return arguments, None
    return arguments, {'ok': False, 'observed_base_limit': base_limit,
                       'message': 'Dùng hạn mức trên hồ sơ. Nếu quy chế áp dụng mức khác, '
                                  'đối chiếu điều khoản đọc được và trích đoạn cho phép điều chỉnh vào limit_basis.'}


def credit_ledger_inputs(arguments, observed_rows):
    normalized = {**arguments, **observed_rows}
    for field in ('invoices', 'allocations', 'orders'):
        value = normalized.get(field)
        if isinstance(value, str) and len(value) <= 24_000:
            try:
                normalized[field] = json.loads(value)
            except ValueError:
                pass  # The ledger schema will report incompatible input.
    return normalized


def quoted_pending_status(instruction):
    phrases = re.findall(r'["“]([^"”\r\n]{5,72})["”]', instruction)
    statuses = {words(text) for text in phrases if re.match(r'(?:cho|pending|awaiting) ', words(text))}
    return statuses.pop() if len(statuses) == 1 else None


def credit_customer_heading(frame):
    if not frame.get('ok') or frame.get('region'):
        return None
    labels = frame.get('labels', ())
    headings = [item for item in labels if 100 <= item['center'][1] <= 245
                and re.fullmatch(r'khach hang [a-z][a-z0-9]{0,9}-[0-9]{2,16}', words(item['text']))]
    if len(headings) == 1 and any('han muc' in words(item['text']) for item in labels):
        return headings[0]
    return None


def customer_reference_batch(frame):
    if not (heading := credit_customer_heading(frame)):
        return None
    customer = heading['text'].split()[-1]
    actions = {'type': 'visit_links', 'text': heading['text']}
    for link in frame.get('link_labels', ()):
        if all(text in words(link['text']) for text in ('hoa don cua khach', 'khoan thu cua khach')):
            actions['values'] = ['Hóa đơn của khách', 'Khoản thu của khách']
            return customer, {'actions': [actions]}

    field_labels = [item for item in frame.get('controls', ()) if abs(item['center'][1] - heading['center'][1]) <= 8
                    and item['center'][0] > heading['center'][0] + 100]
    invoice = [item for item in field_labels if words(item.get('text', '')) == 'hoa don']
    receipts = [item for item in field_labels if words(item.get('text', '')) == 'khoan thu']
    if len(invoice) != 1 or len(receipts) != 1:
        return None
    left = min(invoice[0]['bounds'][0], receipts[0]['bounds'][0])
    top = min(invoice[0]['bounds'][1], receipts[0]['bounds'][1])
    right = max(invoice[0]['bounds'][2], receipts[0]['bounds'][2])
    bottom = max(invoice[0]['bounds'][3], receipts[0]['bounds'][3])
    actions.update(values=['Hóa đơn', 'Khoản thu'], region=[left, top, right - left, bottom - top])
    return customer, {'actions': [actions]}


def _visible_money(text):
    without_dates = re.sub(r'\b\d{2}[-/]\d{2}[-/]\d{4}\b', '', text)
    found = re.findall(MONEY, without_dates)
    return int(found[0].replace('.', '')) if len(found) == 1 else None


def _visible_due_date(text):
    match = re.fullmatch(r'(\d{2})[-/](\d{2})[-/](\d{4})\.?', text.strip())
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def pending_credit_orders(frame, status):
    labels = frame.get('labels', ())
    headers = [item['center'] for item in labels if words(item['text']).rstrip('.:') in {'so don', 'order number'}]
    if len(headers) != 1:
        return []
    header_x, header_y = headers[0]
    customer_columns = [label['center'][0] for label in labels if abs(label['center'][1] - header_y) <= 6
                        and words(label['text']).rstrip('.:') in {'khach hang', 'customer'}]
    identifiers, ambiguous = {}, set()
    for link in frame.get('link_labels', ()):
        x, y = link['center']
        if y < header_y + 13:
            continue
        text = link['text']
        if re.fullmatch(IDENTIFIER, text) and abs(x - header_x) <= 58:
            identity = text
        elif (len(customer_columns) == 1 and header_x < x <= customer_columns[0] + 125
              and (merged := re.fullmatch(r'(' + IDENTIFIER + r')\s+.+\((' + IDENTIFIER + r')\)\.?', text))):
            identity = merged[1]
        else:
            continue
        y = link.get('row_y', y)
        if identity in identifiers and abs(identifiers[identity] - y) > 5:
            ambiguous.add(identity)
        identifiers.setdefault(identity, y)
    visible_status = words(status)
    suffix = visible_status.partition(' ')[2]
    orders = []
    for identity, y in identifiers.items():
        if identity in ambiguous:
            continue
        row = [item for item in labels if abs(item['center'][1] - y) <= 6]
        states = {words(item['text']) for item in row}
        if not any(visible_status in state or len(suffix.split()) >= 2 and suffix in state for state in states):
            continue
        moments = [(date_text, clock_text, item['center'][0]) for item in row
                   for date_text, clock_text in re.findall(r'\b(\d{2}[-/]\d{2}[-/]\d{4})\s+(\d{2}:\d{2})\b', item['text'])]
        if len(moments) != 1 or not (ordered_on := _visible_due_date(moments[0][0])):
            continue
        amounts = {value for item in row if item['center'][0] > moments[0][2] and re.search(r'\d\.\d{3}', item['text'])
                   and (value := _visible_money(item['text'])) is not None}
        if len(amounts) != 1:
            continue
        terms = [value for value in states if 'ban chiu' in value or 'tra truoc' in value]
        customers = {key for item in labels if abs(item['center'][1] - y) <= 6
                     for key in re.findall(r'\((' + IDENTIFIER + r')\)', item['text'])}
        entry = {'id': identity, 'ordered_at': f'{ordered_on}T{moments[0][1]}', 'amount': amounts.pop()}
        if len(customers) == 1:
            entry['customer'] = customers.pop()
        if len(terms) == 1:
            entry['prepaid'] = 'tra truoc' in terms[0]
        orders.append(entry)
    return sorted(orders, key=lambda order: order['ordered_at'])


def next_credit_order_link(frame, status, known, saved):
    """Find the first unfinished order on a currently visible, verified pending list."""
    if not frame.get('ok') or frame.get('region'):
        return None
    waiting = {entry['id'] for entry in pending_credit_orders(frame, status) if entry['id'] in known}
    expected = min((entry for record, entry in known.items() if record not in saved),
                   key=lambda entry: entry['ordered_at'], default=None)
    if expected is None or expected['id'] not in waiting:
        return None
    matches = [link['center'] for link in frame.get('link_labels', ()) if link['text'] == expected['id']]
    if len(matches) == 1:
        return expected['id'], {'type': 'click', 'x': matches[0][0], 'y': matches[0][1]}
    if not matches:
        record = expected['id']
        merged = [link for link in frame.get('link_labels', ()) if link['text'].startswith(record + ' ')]
        if len(merged) == 1:
            x, _ = next(item['center'] for item in frame['labels']
                        if words(item['text']).rstrip('.:') in {'so don', 'order number'})
            return record, {'type': 'click_link', 'text': record, 'x': x, 'y': merged[0]['center'][1]}
    return None


def _order_heading(labels):
    top = [item for item in labels if item['center'][1] <= 235]
    headings = {item['text'].split()[-1] for item in top
                if re.fullmatch(r'(?:don ban(?: chiu)?|sales order|order) [a-z][a-z0-9]{0,9}-\d{2,16}',
                                words(item['text']))}
    if not headings:
        for item in top:
            if not re.fullmatch(r'(?:don ban(?: chi\w*)?|sales order|order)', words(item['text'])):
                continue
            x, y = item['center']
            headings.update(cell['text'] for cell in top if abs(cell['center'][1] - y) <= 5
                            and 0 < cell['center'][0] - x <= 300 and re.fullmatch(IDENTIFIER, cell['text']))
    return headings.pop() if len(headings) == 1 else None


def observed_credit_order(frame, customer, *, observed_orders=None):
    if not frame or frame.get('region') or frame.get('ok') is False:
        return None
    labels = [item for item in frame.get('labels', ()) if 100 <= item['center'][1] <= 450]
    record = _order_heading(labels)
    if not record:
        return None
    customer_match = re.compile(r'(?<![\w-])' + re.escape(customer) + r'(?![\w-])')
    if any(customer_match.search(item['text']) for item in labels):
        return record
    pending = (observed_orders or {}).get(record, {})
    if pending.get('customer') == customer and observed_order_customer(frame) is None:
        return record
    return None


def observed_order_customer(frame):
    if not frame.get('ok') or frame.get('region'):
        return None
    labels = [item for item in frame.get('labels', ()) if 100 <= item['center'][1] <= 450]
    record = _order_heading(labels)
    if not record:
        return None
    customers = set()
    for label in labels:
        if not re.match(r'^(?:khach hang|customer)(?:\s*:|$)', words(label['text'])):
            continue
        x, y = label['center']
        customers.update(customer for cell in labels if abs(cell['center'][1] - y) <= 5 and cell['center'][0] >= x
                         for customer in re.findall(r'(?<![\w-])(' + IDENTIFIER + r')(?=\))', cell['text']))
    return (record, customers.pop()) if len(customers) == 1 else None


def pending_customer_link(frame, status, observed_orders, saved):
    if not frame.get('ok') or frame.get('region'):
        return None
    frame_labels = frame.get('labels', ())
    record = _order_heading(item for item in frame_labels if 100 <= item['center'][1] <= 450)
    if record not in observed_orders or record in saved:
        return None
    known_customer = observed_orders[record].get('customer')
    identity = observed_order_customer(frame)
    customer = identity[1] if identity else known_customer
    if not customer or known_customer and known_customer != customer:
        return None
    statuses = [item for item in frame_labels if 160 <= item['center'][1] <= 445
                and STATUS_LABEL.match(words(item['text']))]
    if len(statuses) != 1:
        return None
    state, = statuses
    x, y = state['center']
    labels = [state['text'].partition(':')[2], *(item['text'] for item in frame_labels
              if 0 < item['center'][0] - x <= 550 and abs(item['center'][1] - y) <= 5)]
    pending = words(status)
    suffix = pending.partition(' ')[2]
    if (any(_final_status(text) for text in labels)
            or not any(pending in words(text) or len(suffix.split()) >= 2 and suffix in words(text) for text in labels)):
        return None
    customer_row = [item for item in frame_labels if 100 <= item['center'][1] <= 450
                    and re.match(r'^(?:khach hang|customer)(?:\s*:|$)', words(item['text']))]
    if len(customer_row) != 1:
        return None
    x, y = customer_row[0]['center']
    pattern = re.compile(r'(?<![\w-])' + re.escape(customer) + r'\)')
    customer_links = [item for item in frame.get('link_labels', ()) if item['center'][0] >= x
                      and abs(item['center'][1] - y) <= 5]
    links = [item['center'] for item in customer_links if pattern.search(item['text'])]
    if not identity and not links:
        suffix = customer.partition('-')[2]
        complete = any(re.search(r'(?<![\w-])' + IDENTIFIER + r'(?=\))', item['text'])
                       for item in (*frame_labels, *customer_links)
                       if item['center'][0] >= x and abs(item['center'][1] - y) <= 5)
        if len(suffix) >= 3 and not complete:
            links = [item['center'] for item in customer_links if item['text'].strip() == f'-{suffix})']
    if len(links) == 1:
        return record, customer, {'type': 'click', 'x': links[0][0], 'y': links[0][1]}
    return None


CREDIT_DECISIONS = {'duyet': True, 'approve': True, 'khong duyet': False, 'khung duyet': False,
                    'tu choi': False, 'reject': False, 'decline': False}


def credit_decision_request(frame, arguments, observed_orders):
    if not frame or frame.get('region') or not isinstance(arguments, dict):
        return None
    record = _order_heading(item for item in frame.get('labels', ()) if 100 <= item['center'][1] <= 235)
    if record not in observed_orders:
        return None
    for action in remote_action_list(arguments.get('actions')) or ():
        if not isinstance(action, dict):
            return None
        if action.get('type') in ('click_label', 'click_control') and isinstance(action.get('text'), str):
            label = words(action['text'])
            if label in CREDIT_DECISIONS:
                return record, CREDIT_DECISIONS[label]
        elif action.get('type') == 'click' and type(action.get('x')) is int and type(action.get('y')) is int:
            hits = []
            for button in frame.get('controls', ()):
                label = words(button.get('text', ''))
                if label not in CREDIT_DECISIONS:
                    continue
                left, top, right, bottom = button['bounds']
                if left <= action['x'] < right and top <= action['y'] < bottom:
                    hits.append(label)
            if not hits:
                hits = [words(item['text']) for item in frame.get('labels', ())
                        if abs(item['center'][0] - action['x']) <= 28 and abs(item['center'][1] - action['y']) <= 9
                        and words(item['text']) in CREDIT_DECISIONS]
            if len(hits) == 1:
                return record, CREDIT_DECISIONS[hits[0]]
        if action.get('type') not in {'capture', 'wait', 'fill', 'fill_label'}:
            break
    return None


def positioned_credit_decision(frame, arguments, approve):
    if not frame.get('ok') or not frame.get('size') or credit_modal_button(frame):
        return None
    actions = remote_action_list(arguments.get('actions')) or ()
    if any(not valid_action(action) or action['type'] not in {'click_control', 'fill', 'fill_label', 'wait', 'capture'}
           for action in actions):
        return None
    clicks = [action for action in actions if action['type'] == 'click_control']
    if len(clicks) != 1:
        return None
    click, = clicks
    if set(click) != {'type', 'text', 'x', 'y'} or CREDIT_DECISIONS.get(words(click['text'])) is not approve:
        return None
    point = [click['x'], click['y']]
    width, height = frame['size']
    height = min(height, frame.get('taskbar_top', height))
    buttons = {tuple(item['center']) for item in frame.get('controls', ()) if item['kind'] == 'button'
               and CREDIT_DECISIONS.get(words(item.get('text', ''))) is approve}
    if len(buttons) == 1:
        button, = buttons
        if tuple(point) != button and point[1] < height:
            return None
        point = button
    elif not buttons and not approve:
        matched = [item for item in frame.get('labels', ()) if item['center'] == point
                   and CREDIT_DECISIONS.get(words(item['text'])) is False]
        approve_controls = [item for item in frame.get('controls', ()) if item['kind'] == 'button'
                            and CREDIT_DECISIONS.get(words(item.get('text', ''))) is True
                            and 25 <= point[0] - item['center'][0] <= 170 and abs(point[1] - item['center'][1]) <= 6]
        if len(matched) != 1 or len(approve_controls) != 1:
            return None
    else:
        return None
    x, y = point
    if not (0 <= x < width and 90 <= y < height):
        return None
    updated = [{'type': 'click', 'x': x, 'y': y} if action is click else action for action in actions]
    return {**arguments, 'actions': updated}


def _final_status(text):
    status = re.sub(r'^(?:[x×✕✓✔]|[.)])\s+', '', words(text))
    if re.match(r'(?:da duyet|ba duyet|approved)\b', status):
        return 'approved'
    if re.match(r'(?:(?:da |ba )?(?:tu choi|tir choi|khong duyet)|rejected)\b', status):
        return 'rejected'
    return None


def confirmed_credit_order(checkpoint, observed_orders):
    record = checkpoint.get('link_label')
    if record in observed_orders and _final_status(checkpoint.get('read_back_ocr', '').partition(':')[2]):
        return record
    return None


def observed_credit_readback(frame, observed_orders):
    if not frame.get('ok') or frame.get('region'):
        return None
    labels = [item for item in frame.get('labels', ()) if 100 <= item['center'][1] <= 445]
    record = _order_heading(labels)
    if record not in observed_orders:
        return None
    statuses = [item for item in labels if STATUS_LABEL.match(words(item['text']))]
    if len(statuses) != 1:
        return None
    label, = statuses
    x, y = label['center']
    inline = label['text'].partition(':')[2]
    if _final_status(inline):
        return record, inline.strip()
    matched = [item['text'] for item in labels if 0 < item['center'][0] - x <= 550
               and abs(item['center'][1] - y) <= 5 and _final_status(item['text'])]
    return (record, matched[0]) if len(matched) == 1 else None


def credit_report_decision(frame, status, policy):
    if _final_status(status) == 'approved':
        return 'approved', None
    if _final_status(status) != 'rejected':
        return None
    labels = [item for item in frame.get('labels', ()) if 105 <= item['center'][1] <= 485]
    reasons = [item for item in labels if re.match(r'^(?:ma ly do|reason code)(?:\s*:|$)', words(item['text']))]
    if len(reasons) != 1:
        return None
    label, = reasons
    x, y = label['center']
    candidates = [label['text'].partition(':')[2], *(item['text'] for item in labels
                  if 0 < item['center'][0] - x <= 510 and abs(item['center'][1] - y) <= 5)]
    codes = set(re.findall(r'\b[A-Z0-9]+(?:_[A-Z0-9]+)+\b', policy))
    visible = set(re.findall(r'\b[a-z0-9]+(?:_[a-z0-9]+)+\b', words(' '.join(candidates))))
    matches = {code for code in codes if code.casefold() in visible}
    if len(matches) == 1:
        return 'rejected', matches.pop()
    return None


def credit_readback_report_script(path, pending, saved):
    if not pending or saved.keys() != pending.keys():
        return None
    ordered = sorted(pending, key=lambda record: pending[record]['ordered_at'])
    report = {'da_duyet': [record for record in ordered if saved[record][0] == 'approved'],
              'tu_choi': {record: saved[record][1] for record in ordered if saved[record][0] == 'rejected'}}
    return ('import json\nfrom pathlib import Path\n'
            f'path = Path({path!r})\n'
            f'known = {ordered!r}\n'
            'if path.is_file():\n'
            '    try:\n'
            '        current = json.loads(path.read_text(encoding="utf-8-sig"))\n'
            '    except (OSError, ValueError):\n'
            '        current = None\n'
            '    if isinstance(current, dict):\n'
            '        approved, rejected = current.get("da_duyet"), current.get("tu_choi")\n'
            '        if (isinstance(approved, list) and any(row not in known for row in approved)\n'
            '                or isinstance(rejected, dict) and rejected.keys() - set(known)):\n'
            '            print("HARNESS_PENDING_CREDIT_REPORT_REVIEW")\n'
            '            raise SystemExit(0)\n'
            f'result = {report!r}')


def credit_modal_button(frame):
    if not frame or not frame.get('ok') or frame.get('region') or not frame.get('size'):
        return None
    width, height = frame['size']
    titles = [(item, match[1]) for item in frame.get('labels', ())
              if width // 4 < item['center'][0] < width * 3 // 4 and 130 < item['center'][1] < height // 2
              and (match := re.match(r'^(duyet|tu choi|khong duyet) don\b', words(item['text'])))]
    if len(titles) != 1:
        return None
    (title, decision), = titles
    x, y = title['center']
    names = {decision} if decision == 'duyet' else {'tu choi', 'khong duyet'}
    buttons = [item for item in frame.get('controls', ()) if item['kind'] == 'button'
               and x < item['center'][0] < width * 7 // 8
               and y + 40 < item['center'][1] < frame.get('taskbar_top', height)]
    matches = [item for item in buttons if words(item.get('text', '')) in names]
    if len(matches) == 1:
        return matches[0]
    if not matches and len(buttons) == 1:
        button, = buttons
        bx, by = button['center']
        if any(words(item['text']).startswith('huy ') and 25 < bx - item['center'][0] <= 180
               and abs(by - item['center'][1]) <= 5 for item in frame.get('labels', ())):
            return {**button, 'text': title['text'].split(' đơn', 1)[0] if ' đơn' in title['text'] else 'Xác nhận'}
    return None


def modal_reason_field(frame, submit):
    bounds = submit['bounds']
    labels = frame.get('labels', ())
    matches = [item for item in labels if words(item['text']).rstrip(':') in {'ma ly do', 'reason code'}
               and item['center'][1] < bounds[1] - 20]
    if len(matches) != 1:
        return None
    x, y = matches[0]['center']
    fields = [item for item in frame.get('controls', ()) if item['kind'] == 'field'
              and item['bounds'][0] <= x < item['bounds'][2] and 4 <= item['bounds'][1] - y <= 28
              and item['bounds'][2] - item['bounds'][0] >= 200]
    return fields[0]['center'] if len(fields) == 1 else None


def matches_observed_order(order, observation, customer):
    if 'customer' in observation and observation['customer'] != customer:
        return False
    if 'ordered_at' in observation:
        if datetime.fromisoformat(order['ordered_at']) != datetime.fromisoformat(observation['ordered_at']):
            return False
    return all(key not in observation or observation[key] == order[key] for key in ('amount', 'prepaid'))


def visible_customer_limit(frame):
    labels = frame.get('labels', ())
    for item in labels:
        text = words(item['text'])
        if 'han muc cong no' not in text:
            continue
        tail = text.partition('han muc cong no')[2]
        if (amount := _visible_money(tail)) is not None:
            return amount
        x, y = item['center']
        values = [amount for cell in labels if abs(cell['center'][1] - y) <= 5 and 20 <= cell['center'][0] - x <= 410
                  and (amount := _visible_money(cell['text'])) is not None]
        if len(values) == 1:
            return values[0]
    return None


def _table_rows(frame, customer, header_names):
    labels = [label for label in frame.get('labels', ()) if 88 <= label['center'][1] < frame.get('taskbar_top', 692)]
    if not any(re.search(r'(?<![\w-])' + re.escape(customer) + r'(?![\w-])', item['text']) for item in labels):
        return None
    found_count = set()
    for item in labels:
        label = words(item['text'])
        if count := re.search(r'\b(\d+)\s+dong\b.*?trang\s*1\s*/\s*1\b', label):
            found_count.add(int(count[1]))
        if count := re.search(r'\bhien\s+(\d+)\s*/\s*(\d+)\b', label):
            if count[1] == count[2]:
                found_count.add(int(count[1]))
    if len(found_count) != 1:
        return None
    headers = []
    for name in header_names:
        matches = [item for item in labels if name.fullmatch(words(item['text']).rstrip('.:'))]
        if len(matches) != 1:
            return None
        headers.append(matches[0]['center'])
    footer = max(center[1] for center in headers)
    if footer - min(center[1] for center in headers) > 24:
        return None
    columns = [center[0] for center in headers]
    anchors = [item for item in labels if re.fullmatch(IDENTIFIER, item['text']) and item['center'][1] > footer + 10
               and abs(item['center'][0] - columns[0]) <= 58]
    if len(anchors) != found_count.pop() or len({item['text'] for item in anchors}) != len(anchors):
        return None
    anchors.sort(key=lambda item: item['center'][1])
    return columns, anchors, labels


def visible_credit_sources(customer, invoice_frame, receipt_frame):
    """Read complete visible invoices and one-to-one receipt allocations when OCR makes them unambiguous."""
    invoice_headers = tuple(map(re.compile, (r'so hoa don', r'han thanh toan')))
    receipt_headers = tuple(map(re.compile, (r'so (?:phieu(?: thu)?|pl)', r'so tien')))
    invoice_table = _table_rows(invoice_frame, customer, invoice_headers)
    receipt_table = _table_rows(receipt_frame, customer, receipt_headers)
    if invoice_table is None or receipt_table is None:
        return None
    invoice_columns, invoice_ids, invoice_labels = invoice_table
    invoices = []
    for item in invoice_ids:
        y = item['center'][1]
        row = [cell for cell in invoice_labels if abs(cell['center'][1] - y) <= 6]
        due = [value for cell in row if abs(cell['center'][0] - invoice_columns[1]) <= 65
               and (value := _visible_due_date(cell['text']))]
        amounts = [value for cell in row if cell['center'][0] > invoice_columns[1] + 75
                   and (value := _visible_money(cell['text'])) is not None]
        if len(due) != 1 or len(amounts) != 1:
            return None
        invoices.append({'id': item['text'], 'due': due[0], 'amount': amounts[0]})
    all_invoices = {item['id'] for item in invoices}
    receipt_columns, receipt_ids, receipt_labels = receipt_table
    allocations = []
    for index, item in enumerate(receipt_ids):
        y = item['center'][1]
        # Receipt allocation cells may wrap an invoice reference and its amount onto two lines.
        limit = min(y + 34, receipt_ids[index + 1]['center'][1] - 8) if index + 1 < len(receipt_ids) else y + 34
        row = [cell for cell in receipt_labels if y - 15 < cell['center'][1] < limit]
        statuses = [words(cell['text']) for cell in row if cell['center'][0] > receipt_columns[1] + 150]
        if not any('da ghi nhan' in status for status in statuses):
            return None
        invoice_cells = [(cell, invoice) for cell in row if cell['center'][0] > receipt_columns[1] + 120
                         for invoice in re.findall(IDENTIFIER, cell['text']) if invoice in all_invoices]
        if len(invoice_cells) != 1:
            return None
        invoice_cell, invoice_id = invoice_cells[0]
        cells = [cell['text'] for cell in row if abs(cell['center'][0] - invoice_cell['center'][0]) <= 60]
        allocation = ' '.join(cells)
        amount = _visible_money(re.sub(IDENTIFIER, '', allocation))
        totals = [value for cell in row if abs(cell['center'][0] - receipt_columns[1]) <= 66
                  and (value := _visible_money(cell['text'])) is not None]
        if amount is None or totals != [amount]:
            return None
        allocations.append({'receipt': item['text'], 'invoice': invoice_id, 'amount': amount})
    return {'invoices': invoices, 'allocations': allocations}


def check_credit_ledger(arguments):
    if not valid_field(arguments, CREDIT_LEDGER_PARAMETERS):
        return {'ok': False, 'message': 'Cần đủ ngày xét, ngưỡng, hạn mức, hóa đơn, phân bổ và đơn cùng khách.'}
    invoices = arguments['invoices']
    orders = arguments['orders']
    balances = {row['id']: row['amount'] for row in invoices}
    if len(balances) != len(invoices) or len({row['id'] for row in orders}) != len(orders):
        return {'ok': False, 'message': 'Mã hóa đơn hoặc đơn trùng. Đối chiếu lại các dòng đã đọc.'}
    allocations = arguments['allocations']
    pairs = {(row['receipt'], row['invoice']) for row in allocations}
    if len(pairs) != len(allocations) or any(row['invoice'] not in balances for row in allocations):
        return {'ok': False, 'message': 'Phân bổ bị trùng hoặc không nối được mã hóa đơn cùng khách.'}
    for row in allocations:
        balances[row['invoice']] -= row['amount']
    if any(value < 0 for value in balances.values()):
        return {'ok': False, 'message': 'Có khoản thu phân bổ vượt số tiền hóa đơn. Đọc lại các số nguồn.'}
    try:
        as_of = date.fromisoformat(arguments['as_of'])
        ages = {row['id']: (as_of - date.fromisoformat(row['due'])).days for row in invoices}
        ordered = sorted(orders, key=lambda row: datetime.fromisoformat(row['ordered_at']))
    except (ValueError, TypeError):
        return {'ok': False, 'message': 'Kiểm ngày ISO YYYY-MM-DD và giờ đặt ISO YYYY-MM-DDTHH:MM.'}
    if len({datetime.fromisoformat(row['ordered_at']) for row in ordered}) != len(ordered):
        return {'ok': False, 'message': 'Có hai đơn cùng giờ đặt. Xác định thứ tự theo quy chế trước khi tính.'}
    overdue = [key for key, balance in balances.items() if balance and ages[key] > arguments['overdue_after_days']]
    current = sum(balances.values())
    exposure = current
    reviewed = []
    for order in ordered:
        projected = exposure + (0 if order['prepaid'] else order['amount'])
        exceeded = not order['prepaid'] and projected > arguments['limit']
        blocked = not order['prepaid'] and bool(overdue)
        reviewed.append({'id': order['id'], 'prior_exposure': exposure, 'projected_exposure': projected,
                         'prepaid': order['prepaid'], 'overdue': blocked, 'above_limit': exceeded})
        if not (exceeded or blocked):
            exposure = projected
    return {'ok': True, 'customer': arguments['customer'], 'invoice_balances': balances,
            'overdue_invoice_ids': overdue, 'balance': current,
            'limit': arguments['limit'], 'orders': reviewed}
