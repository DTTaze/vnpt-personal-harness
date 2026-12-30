"""Keep scoped ticket, inbox and compose evidence from the remote desktop."""

import json
import re
import unicodedata
from datetime import date
from types import SimpleNamespace

from .remote_desktop import BODY_FORMAT, MAX_CHECKPOINTS, declared_body_enums, remote_action_list, valid_action


RECORD = r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}'
LIST_HEADINGS = {'yeu cau ho tro', 'phieu yeu cau', 'hop thu den', 'thu dien tu', 'support requests', 'inbox'}
TICKET_HEADINGS = {'yeu cau ho tro', 'phieu yeu cau', 'support requests'}
MAIL_HEADINGS = LIST_HEADINGS - TICKET_HEADINGS
RECEIVED_AT = re.compile(r'\b(\d{4}-\d{2}-\d{2}|\d{2}[./-]\d{2}[./-]\d{4})\s+(\d{2}:\d{2})\b')
ADDRESS = re.compile(r'\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b')
PROFILE_LABELS = ('Kết quả cập nhật', 'Mã khách hàng', 'Mã lý do', 'Địa chỉ mới')


def fold(text):
    text = unicodedata.normalize('NFD', text.casefold().replace('đ', 'd'))
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(ch for ch in text if not unicodedata.combining(ch))))


def correspondence_task(instruction):
    text = fold(instruction)
    return all(phrase in text for phrase in ('yeu cau ho tro', 'hop thu', 'thu moi nhat', 'tra loi', 'dinh kem'))


def correspondence_list(frame):
    if not frame or frame.get('region') or not frame.get('size'):
        return None
    headers = sorted((item for item in frame.get('labels', ()) if 120 < item['center'][1] <= 238
                      and fold(item['text']) in LIST_HEADINGS), key=lambda item: item['center'][1], reverse=True)
    if headers and (len(headers) == 1 or headers[0]['center'][1] - headers[1]['center'][1] > 16):
        return headers[0]
    return None


def aligned_rows(frame, heading):
    width, height = frame['size']
    _, top = heading['center']
    bottom = min((item['center'][1] for item in frame.get('labels', ()) if item['center'][1] > top + 80
                  and fold(item['text']) in {'thu da gui', 'sent mail', 'gui thu', 'soan thu'}), default=height - 28)
    observed = [item for item in [*frame.get('labels', ()), *frame.get('controls', ())] if item.get('text')]
    anchors = [item for item in observed if top + 42 <= item['center'][1] < bottom
               and item['center'][0] < min(115, width // 7) and re.fullmatch(RECORD, item['text'].strip(' .|'))]
    by_row = {}
    for item in anchors:
        record = item['text'].strip(' .|')
        previous = by_row.get(record)
        if previous is None or item['center'][0] < previous['center'][0]:
            by_row[record] = item
    leftmost = min((item['center'][0] for item in by_row.values()), default=0)
    for record, anchor in sorted(by_row.items(), key=lambda row: row[1]['center'][1]):
        x, y = anchor['center']
        if x > leftmost + 18:
            continue
        if any(other['center'][0] <= x - 12 and abs(other['center'][1] - y) <= 6 for other in by_row.values()):
            continue
        cells = [item['text'] for item in observed if item['center'][0] > x + 12 and abs(item['center'][1] - y) <= 6]
        yield record, cells


def support_status_codes(frame):
    codes = {}
    for item in frame.get('labels', ()):
        text = item['text']
        for match in re.finditer(r'\b([A-Z0-9]{2,4})(?=\s*(?:Đã\s*đóng|Đã\s*dóng|Đã\s*déng|Closed))', text):
            codes['closed'] = match[1]
        for match in re.finditer(r'\b([A-Z0-9]{2,4})\s+(?:Mở|Open)\b', text):
            codes['open'] = match[1]
    return codes


def support_ticket_detail(frame, records):
    if not frame or frame.get('region'):
        return None
    for item in frame.get('labels', ()):
        title = item['text'].strip("'’‘ .")
        if not 120 < item['center'][1] <= 238 or not (match := re.search(rf'\b({RECORD})$', title)):
            continue
        if match[1] in records and fold(title[:match.start()]) in {'yeu cau', 'phieu yeu cau', 'support request'}:
            return match[1]
    return None


def support_ticket_closed(frame, records, closed_code):
    record = support_ticket_detail(frame, records)
    labels = frame.get('labels', ())
    if record and any(fold(item['text']) in {'trang thai da dong', 'status closed'} for item in labels):
        return {record}
    if not closed_code or not (heading := correspondence_list(frame)) or fold(heading['text']) not in TICKET_HEADINGS:
        return set()
    code = fold(closed_code).replace('0', 'o')
    return {record for record, cells in aligned_rows(frame, heading) if record in records and any(
        fold(value).replace('0', 'o').split()[:1] == [code] for value in cells
    )}


def support_row_saved(frame, record, status_codes):
    heading = correspondence_list(frame)
    if not heading or not frame.get('ok') or not record:
        return False
    if not any(re.match(r'^(?:da|ba) luu 1 thay \w+', fold(item['text'])) for item in frame.get('labels', ())):
        return False
    closed = set(support_ticket_closed(frame, {record}, status_codes.get('closed')))
    if record in closed:
        return True
    open_code = status_codes.get('open')
    if not open_code:
        return False
    for identity, cells in aligned_rows(frame, heading):
        if identity == record:
            return bool(cells) and not any(fold(value).split()[:1] == [fold(open_code)] for value in cells)
    return False


def closed_ticket_edit(arguments, frame, closed):
    if not closed or not (record := support_ticket_detail(frame, closed)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    actions = remote_action_list(options.get('actions')) if isinstance(options, dict) else None
    if not actions or not all(valid_action(action) for action in actions):
        return None
    close_labels = {'dong yeu cau', 'bong yeu cau', 'close request'}
    close_buttons = [item['bounds'] for item in frame.get('controls', ()) if item['kind'] == 'button'
                     and fold(item.get('text', '')) in close_labels]
    for action in actions:
        kind = action['type']
        if kind == 'click':
            x, y = action['x'], action['y']
            blocks = any(left <= x < right and top <= y < bottom for left, top, right, bottom in close_buttons)
        elif kind == 'key':
            blocks = any(key.lower() in {'enter', 'return', 'space'} for key in action['keys'])
        else:
            blocks = fold(action.get('text', '')) in close_labels
        if blocks:
            return {'ok': False, 'error': 'ticket_already_closed', 'ticket': record,
                    'message': 'Đã đọc lại trạng thái Đã đóng của phiếu này. Chuyển sang mục còn thiếu.'}
    return None


def support_close_action(frame, accepted, closed, status_codes):
    if not frame or frame.get('region') or not (pending := accepted - closed):
        return None
    labels = frame.get('labels', ())
    if record := support_ticket_detail(frame, pending):
        buttons = [item for item in labels if fold(item['text']) in {'dong yeu cau', 'close request'}]
        if not buttons and any(fold(item['text']) in {'trang thai mo', 'status open'} for item in labels):
            buttons = [item for item in frame.get('controls', ()) if item['kind'] == 'button'
                       and fold(item.get('text', '')) == 'dong yeu cau'
                       and any(fold(label['text']) == 'bong yeu cau'
                               and abs(item['center'][0] - label['center'][0]) <= 12
                               and abs(item['center'][1] - label['center'][1]) <= 4 for label in labels)]
        if len(buttons) == 1:
            x, y = buttons[0]['center']
            return record, [{'type': 'click', 'x': x, 'y': y}]
    if not (heading := correspondence_list(frame)) or fold(heading['text']) not in TICKET_HEADINGS:
        return None
    seen = [item for item in [*frame.get('link_labels', ()), *frame.get('controls', ())]
            if item.get('text', '').strip(' .|') in pending]
    if not seen:
        record = min(pending)
        header_y = heading['center'][1]
        return record, [{'type': 'click_link', 'text': record,
                         'region': [0, header_y + 35, 125, frame['size'][1] - header_y - 65]}]
    ticket = min(seen, key=lambda item: (item['center'][1], item['center'][0]))
    record = ticket['text'].strip(' .|')
    x, y = ticket['center']
    open_code = status_codes.get('open', '')
    closed_code = status_codes.get('closed', '')
    if open_code and closed_code and open_code[0] != closed_code[0] and closed_code[0].isalpha():
        selects = [item for item in frame.get('controls', ()) if item['kind'] == 'field'
                   and abs(item['center'][1] - y) <= 6 and item['center'][0] > frame['size'][0] * 3 // 4
                   and fold(item.get('text', '')).split()[:1] == [fold(open_code)]]
        if len(selects) == 1:
            sx, sy = selects[0]['center']
            return record, [{'type': 'click', 'x': sx, 'y': sy}, {'type': 'key', 'keys': [closed_code[0].lower()]},
                            {'type': 'key', 'keys': ['enter']}, {'type': 'click_control', 'text': 'Lưu'}]
    return record, [{'type': 'click', 'x': x, 'y': y}]


def observed_support_rows(frame):
    heading = correspondence_list(frame)
    if not heading or fold(heading['text']) not in TICKET_HEADINGS:
        return {}
    states = {'mo', 'mu', 'open'}
    if code := support_status_codes(frame).get('open'):
        states.add(code.casefold())
    tickets = {}
    for record, cells in aligned_rows(frame, heading):
        if not any(fold(value).split()[:1] and fold(value).split()[0] in states for value in cells):
            continue
        customers = {match[1] for value in cells if 'ho so hien' in fold(value)
                     and (match := re.search(rf'\bcủa\s+({RECORD})\b', value, re.I))}
        if len(customers) != 1:
            continue
        ids = {match[1] for value in cells if (match := re.search(r'\bMST\s*[: ]\s*(\d{10}(?:-\d{3})?)\b', value, re.I))}
        tickets[record] = {'ticket': record, 'customer': customers.pop(), 'registration': ids.pop() if len(ids) == 1 else None}
    return tickets


def observed_inbox_rows(frame, customer_ids):
    heading = correspondence_list(frame)
    if not heading or fold(heading['text']) not in MAIL_HEADINGS or not customer_ids:
        return {}
    inbox = {}
    for record, cells in aligned_rows(frame, heading):
        if not any('cap nhat' in fold(cell) for cell in cells):
            continue
        customers = {identity for cell in cells for identity in re.findall(RECORD, cell) if identity in customer_ids}
        dates = {match.groups() for value in cells if (match := RECEIVED_AT.search(value))}
        if len(customers) != 1 or len(dates) != 1:
            continue
        stamp, clock = dates.pop()
        try:
            if len(stamp.split('-')[0]) == 4:
                day = date.fromisoformat(stamp)
            else:
                dd, mm, yyyy = map(int, re.split(r'[./-]', stamp))
                day = date(yyyy, mm, dd)
        except ValueError:
            continue
        customer = customers.pop()
        received = f'{day.isoformat()}T{clock}'
        emails = {email for value in cells for email in ADDRESS.findall(value)}
        entry = {'record': record, 'customer': customer, 'received': received,
                 'sender': emails.pop() if len(emails) == 1 else None}
        if customer not in inbox or received > inbox[customer]['received']:
            inbox[customer] = entry
    return inbox


def visible_sent_replies(frame, inbox):
    if not frame.get('size') or frame.get('region') or not inbox:
        return {}
    labels = frame.get('labels', ())
    headings = [item['center'][1] for item in labels if fold(item['text']) in {'thu da gui', 'sent mail'}]
    if len(headings) != 1:
        return {}
    y0, = headings
    end = min((item['center'][1] for item in labels if item['center'][1] > y0
               and fold(item['text']) in {'gui thu', 'soan thu', 'compose', 'send mail'}), default=frame['size'][1] - 27)
    cells = [item for item in labels if y0 + 10 < item['center'][1] < end]
    entries = {item['record']: item for item in inbox.values()}
    replies = {}
    for cell in cells:
        records = set(re.findall(RECORD, cell['text'])) & entries.keys()
        if len(records) != 1:
            continue
        record, = records
        row = ' | '.join(item['text'] for item in cells if abs(item['center'][1] - cell['center'][1]) <= 6)
        to = ADDRESS.findall(row)
        expected = entries[record].get('sender')
        if expected and expected.casefold() in row.casefold():
            to = [expected]
        if len(to) == 1 and (not expected or to[0].casefold() == expected.casefold()):
            replies[record] = {'to': to[0], 'readback': row[:280], 'path': frame.get('path')}
    return replies


def observed_correspondence_visits(frame, ids):
    if not ids:
        return None
    heading = correspondence_list(frame)
    if heading is None:
        return None
    top = heading['center'][1] + 36
    region = [0, top, min(115, frame['size'][0] // 7), frame['size'][1] - top - 30]
    call = SimpleNamespace(name='inspect_visible_links', arguments=json.dumps({
        'labels': list(ids)[:MAX_CHECKPOINTS], 'region': region,
    }))
    return safe_correspondence_reads(call, frame)


def safe_correspondence_reads(call, frame):
    """Turn consecutive requested record reads into visits that return to the same list."""
    heading = correspondence_list(frame)
    if heading is None:
        return None
    try:
        options = json.loads(call.arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict):
        return None
    if call.name == 'inspect_visible_links':
        values = options.get('labels')
        if options.get('tab_index') or not isinstance(values, list):
            return None
        search_region = options.get('region')
        scroll = len(values) == 1 and options.get('scroll_detail') is True
    elif call.name == 'view_remote_screen' and options.keys() <= {'actions', 'delay_ms'}:
        actions = remote_action_list(options.get('actions'))
        if not actions or not all(valid_action(action) for action in actions):
            return None
        if len(actions) == 1 and actions[0]['type'] == 'visit_links':
            return None
        reads = [action for action in actions if action['type'] not in ('capture', 'wait')]
        if len(reads) < 2 or any(action['type'] != 'click_link' or 'region' in action for action in reads):
            return None
        values = [action['text'] for action in reads]
        search_region = None
        scroll = False
    else:
        return None
    if (not 1 <= len(values) <= MAX_CHECKPOINTS or not all(isinstance(value, str) and re.fullmatch(RECORD, value)
                                                         for value in values) or len(values) != len(set(values))):
        return None
    width, height = frame['size']
    _, y = heading['center']
    header_region = [0, max(119, y - 18), min(width, 600), min(height - y, 36)]
    visit = {'type': 'visit_links', 'text': heading['text'].strip("'’‘ ."), 'values': values,
             'verify_records': True, 'return_region': header_region}
    if search_region:
        visit['region'] = search_region
    if scroll:
        visit['scroll_detail'] = True
    return {'actions': [visit], **({'delay_ms': options['delay_ms']} if 'delay_ms' in options else {})}


def remember_correspondence_frames(frames, frame):
    if not frame.get('path') or frame.get('region'):
        return
    titles = [match[1] for item in frame.get('labels', ()) if 120 < item['center'][1] <= 238
              and (match := re.search(rf'\b({RECORD})[. ]*$', item['text'], re.I))
              and fold(item['text'][:match.start()]) in {'thu', 'yeu cau', 'phieu yeu cau', 'message', 'ticket'}]
    if len(titles) == 1:
        record = titles[0].upper()
        rows = [item for item in frame['labels'] if 120 < item['center'][1] < frame.get('taskbar_top', 690)]
        ordered = sorted(rows, key=lambda item: (item['center'][1] // 7, item['center'][0]))
        text = ' | '.join(item['text'] for item in ordered)
        if len(text) > 1080:
            text = text[:365].rsplit(' | ', 1)[0] + ' | … | ' + text[-680:].split(' | ', 1)[-1]
        certificate_seen = any('giay chung nhan dang ky doanh nghiep' in fold(item['text']) for item in rows)
        heading_y = min(item['center'][1] for item in rows if record in item['text'].upper())
        addresses = {email for item in rows if heading_y + 24 <= item['center'][1] < heading_y + 105
                     for email in ADDRESS.findall(item['text'])}
        senders = {email for item in rows if heading_y + 24 <= item['center'][1] < heading_y + 105
                   and fold(item['text']).startswith('tu ')
                   for email in ADDRESS.findall(re.split(r'·|\bĐến\s*:', item['text'], maxsplit=1, flags=re.I)[0])}
        previous = frames.get(record)
        if not previous or certificate_seen or not previous.get('certificate_seen'):
            sender = next(iter(senders)) if len(senders) == 1 else next(iter(addresses)) if len(addresses) == 1 else None
            frames[record] = {'record': record, 'path': frame['path'], 'ocr': text,
                              'certificate_seen': certificate_seen, 'sender': sender}
            if (address := frame.get('certificate_preview', {}).get('address_excerpt')):
                frames[record]['address_excerpt'] = address


def correspondence_ready(tickets, inbox, evidence):
    return bool(tickets) and all((mail := inbox.get(item['customer']))
           and evidence.get(mail['record'], {}).get('certificate_seen')
           and (item['registration'] or record in evidence) for record, item in tickets.items())


def correspondence_report_images(inbox, evidence, previews):
    images = []
    for mail in inbox.values():
        record = mail['record']
        path = evidence.get(record, {}).get('path')
        if path in previews:
            images.extend([{'type': 'text', 'text': f'Giấy chứng nhận từ thư {record}'}, previews[path]])
        if len(images) == MAX_CHECKPOINTS * 2:
            break
    return images


def loses_address_marks(address, excerpt):
    label, separator, observed = excerpt.partition(':')
    if not separator or fold(label) != 'dia chi tru so chinh' or fold(address) != fold(observed):
        return False
    address_marks, observed_marks = (sum(bool(unicodedata.combining(ch)) for ch in unicodedata.normalize('NFD', text))
                                    for text in (address, observed))
    return address_marks < observed_marks


def correspondence_contract(instruction):
    fields = {label.strip() for label, _ in BODY_FORMAT.findall(instruction)}
    if not all(label in fields for label in PROFILE_LABELS):
        return None
    statuses = declared_body_enums(instruction)
    verdicts = statuses.get(PROFILE_LABELS[0])
    reasons = statuses.get(PROFILE_LABELS[2], ())
    empty = [code for code in reasons if fold(code) in {'khong', 'none'}]
    if not verdicts or len(empty) != 1:
        return None
    return verdicts, [code for code in reasons if code != empty[0]], empty[0]


def accepted_case(verdict):
    return fold(verdict) in {'chap nhan', 'accept', 'accepted', 'approve', 'approved'}


def correspondence_report_tool(instruction, tickets):
    if not (contract := correspondence_contract(instruction)):
        return None
    verdicts, reasons, _ = contract
    customers = sorted({entry['customer'] for entry in tickets.values()})
    return {'type': 'function', 'function': {
        'name': 'build_json',
        'description': 'Ghi kết quả hồ sơ đã đối chiếu và tạo nội dung trả lời từng thư gốc. '
                       'Chỉ chép địa chỉ trụ sở cho hồ sơ chấp nhận và mã lý do cho hồ sơ từ chối.',
        'parameters': {'type': 'object', 'additionalProperties': False, 'required': ['cases'], 'properties': {
            'cases': {'type': 'array', 'minItems': len(customers), 'maxItems': len(customers), 'items': {
                'type': 'object', 'additionalProperties': False, 'required': ['customer', 'ket_qua'],
                'properties': {
                    'customer': {'type': 'string', 'enum': customers},
                    'ket_qua': {'type': 'string', 'enum': verdicts},
                    'reason_code': {'type': ['string', 'null'], 'enum': [*reasons, None]},
                    'dia_chi_moi': {'type': ['string', 'null'], 'minLength': 1, 'maxLength': 500},
                },
            }},
        }},
    }}


def correspondence_report(inputs, instruction, tickets, inbox, evidence):
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(tickets, inbox, evidence):
        raise ValueError('Cần hồ sơ trong phạm vi và ảnh giấy chứng nhận từ thư mới nhất cho từng khách.')
    verdicts, reasons, empty = contract
    if not isinstance(inputs, dict) or inputs.keys() != {'cases'} or not isinstance(inputs['cases'], list):
        raise ValueError('Truyền cases gồm dữ kiện đã đối chiếu cho từng khách.')
    customers = {item['customer'] for item in tickets.values()}
    cases = {}
    for entry in inputs['cases']:
        if not isinstance(entry, dict) or entry.keys() - {'customer', 'ket_qua', 'reason_code', 'dia_chi_moi'}:
            raise ValueError('Mỗi mục cần customer, ket_qua và trường địa chỉ hoặc mã lý do tương ứng.')
        customer, verdict = entry.get('customer'), entry.get('ket_qua')
        if not isinstance(customer, str) or customer not in customers or customer in cases:
            raise ValueError('Khai báo mỗi mã khách hàng đã đọc đúng một lần.')
        if verdict not in verdicts:
            raise ValueError(f'{customer} cần một kết quả đúng mã trong đề.')
        reason, address = entry.get('reason_code'), entry.get('dia_chi_moi')
        if accepted_case(verdict):
            if reason not in (None, empty):
                raise ValueError(f'{customer} đã chấp nhận, kiểm lại mã lý do.')
            reason = None
        else:
            if reason not in reasons:
                raise ValueError(f'{customer} bị từ chối, cần mã lý do trong đề.')
            address = None
        cases[customer] = {'ket_qua': verdict, 'reason_code': reason, 'dia_chi_moi': address}
    report = {'khach_hang': cases}
    return report, case_replies(report, contract, tickets, inbox, evidence)


def case_reply_plan(instruction, path, output, tickets, inbox, evidence):
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(tickets, inbox, evidence):
        return None
    marker = f'Đã ghi {path}: '
    if marker not in output:
        return None
    try:
        report, _ = json.JSONDecoder().raw_decode(output.split(marker, 1)[1].strip())
        return case_replies(report, contract, tickets, inbox, evidence)
    except ValueError:
        return None


def case_replies(report, contract, tickets, inbox, evidence):
    if not isinstance(report, dict) or report.keys() != {'khach_hang'}:
        raise ValueError('Báo cáo cần đúng trường khach_hang.')
    cases = report['khach_hang']
    if not isinstance(cases, dict) or cases.keys() != {item['customer'] for item in tickets.values()}:
        raise ValueError('Kiểm đủ từng khách từ danh sách yêu cầu đang mở.')
    verdicts, reasons, empty = contract
    replies = {}
    accepted = set()
    for customer, entry in cases.items():
        if not isinstance(entry, dict) or entry.keys() != {'ket_qua', 'reason_code', 'dia_chi_moi'}:
            raise ValueError(f'{customer} cần đủ ket_qua, reason_code và dia_chi_moi.')
        verdict, reason_code, new_address = (entry[key] for key in ('ket_qua', 'reason_code', 'dia_chi_moi'))
        if verdict not in verdicts:
            raise ValueError(f'{customer} cần một kết quả đúng mã trong đề.')
        approved = accepted_case(verdict)
        if approved and (reason_code is not None or not isinstance(new_address, str) or not new_address.strip()):
            raise ValueError(f'{customer} đã chấp nhận, cần nguyên văn địa chỉ mới và mã lý do null.')
        if not approved and (reason_code not in reasons or new_address is not None):
            raise ValueError(f'{customer} bị từ chối, cần đúng mã lý do và địa chỉ null.')
        if approved:
            accepted.add(customer)
        record = inbox[customer]['record']
        if approved and loses_address_marks(new_address, evidence[record].get('address_excerpt', '')):
            raise ValueError(f'{customer} còn thiếu dấu trong địa chỉ nếu đối chiếu với dòng trụ sở đã đọc.')
        values = (verdict, customer, reason_code or empty, new_address or 'Không')
        if any(not isinstance(value, str) or '\n' in value or '\r' in value for value in values):
            raise ValueError(f'{customer} cần đủ bốn trường, mỗi trường nằm trên một dòng.')
        sender = inbox[customer].get('sender') or evidence[record].get('sender')
        if not sender or not ADDRESS.fullmatch(sender):
            continue
        body = '\n'.join(f'{label}: {value}' for label, value in zip(PROFILE_LABELS, values))
        replies[record] = [sender, f'{PROFILE_LABELS[0]} hồ sơ doanh nghiệp - {customer}', record, body]
    return replies, {record for record, entry in tickets.items() if entry['customer'] in accepted}


def compose_heading(frame):
    if not frame or frame.get('region') or not frame.get('size'):
        return None
    labels = frame.get('labels', ())
    sections = [item for item in labels if 110 < item['center'][1] < frame['size'][1] - 24
                and fold(item['text']) in {'soan thu', 'gui thu', 'compose', 'send mail'}]
    if len(sections) == 1:
        return sections[0]
    if not sections and (anchor := frame.get('compose_form_anchor')):
        return {'center': anchor}
    return None


def compose_layout(frame, heading):
    _, y = heading['center']
    controls = frame.get('compose_controls', frame.get('controls', ()))
    fields = [item for item in controls if item['kind'] == 'field' and item['bounds'][1] > y
              and item['bounds'][2] - item['bounds'][0] >= 100]
    recipients = [item for item in frame.get('labels', ()) if item['center'][1] > y
                  and fold(item['text']) in {'den', 'nguoi nhan', 'to', 'recipient'}]
    starts = [item for item in fields if any(0 < item['bounds'][0] - label['center'][0] <= 190
              and abs(item['center'][1] - label['center'][1]) <= 8 for label in recipients)]
    if len(starts) != 1 or len(fields) != 4:
        return None
    recipient, = starts
    x, y = recipient['center']
    if all(abs(item['bounds'][3] - recipient['bounds'][3]) <= 12 for item in fields):
        fields.sort(key=lambda item: item['center'][0])
    elif all(abs(item['bounds'][0] - recipient['bounds'][0]) <= 12 for item in fields):
        fields.sort(key=lambda item: item['center'][1])
    else:
        return None
    return [item['center'] for item in fields] if fields[0]['center'] == [x, y] else None


def compose_body_point(frame, heading):
    top = heading['center'][1]
    bottom = frame.get('taskbar_top', frame['size'][1])
    labels = [item['center'] for item in frame.get('labels', ())
              if top < item['center'][1] < bottom and fold(item['text']) in {'noi dung', 'body', 'message body'}]
    if len(labels) == 1:
        (x, y), = labels
        fields = [item['center'] for item in frame.get('compose_controls', frame.get('controls', ()))
                  if item['kind'] == 'field' and 5 <= item['bounds'][0] - x <= 160
                  and item['bounds'][2] - item['bounds'][0] >= 100
                  and top < item['bounds'][1] <= y < item['bounds'][3] <= bottom]
        if len(fields) == 1:
            return fields[0]
    if layout := compose_layout(frame, heading):
        return layout[3]
    return None


def compose_guide(frame):
    if not (heading := compose_heading(frame)):
        return None
    message = 'Nếu khối soạn thư bị cắt, cuộn xuống vừa đủ để thấy người nhận, tiêu đề, mã thư gốc và nội dung.'
    if layout := compose_layout(frame, heading):
        (x, entry_y), _, (parent_x, parent_y), (body_x, body_y) = layout
        message = (f'Ô người nhận ở x={x}, y={entry_y}. Khi thứ tự trên ảnh khớp, dùng một fill với bốn values theo thứ tự '
                   'người nhận, tiêu đề, mã thư trả lời, nội dung UTF-8. Chụp và đối chiếu rồi mới bấm Gửi hoặc Lưu. '
                   f'Ô mã thư ở x={parent_x}, y={parent_y} và ô nội dung ở x={body_x}, y={body_y}.')
    elif body := compose_body_point(frame, heading):
        message = (f'Ô Nội dung đã thấy ở x={body[0]}, y={body[1]}. Có thể dùng fill để thay riêng nội dung, '
                   'rồi đọc lại đủ bốn trường trước khi gửi.')
    if button := compose_submit(frame):
        x, submit_y = button['center']
        message += f" Nút gửi bản nháp ở x={x}, y={submit_y}, nhãn {button['text']}."
    return message


def compose_submit(frame):
    buttons = [item for item in frame.get('compose_controls', ()) if item['kind'] == 'button' and re.fullmatch(
        r'(?:gui|gui thu|luu|send|send mail|save)(?: \d{1,4})?', fold(item.get('text', '')),
    )]
    return buttons[0] if len(buttons) == 1 else None


def compose_parent_visible(frame, record):
    if not (heading := compose_heading(frame)):
        return False
    labels = [item for item in frame.get('labels', ()) if item['center'][1] > heading['center'][1]]
    target = fold(record)
    original_label = r'\b(?:tra loi thu|ma thu tra loi|reply to message|original message)\b'
    if any(re.search(rf'{original_label}.{{0,24}}\b{re.escape(target)}\b', fold(item['text'])) for item in labels):
        return True
    if not (layout := compose_layout(frame, heading)):
        return False
    x, y = layout[2]
    return any(abs(item['center'][0] - x) <= 32 and abs(item['center'][1] - y) <= 10
               and fold(item['text']) == target for item in labels)


def compose_draft_regions(before, after):
    first, current = compose_heading(before), compose_heading(after)
    if not first or not current or before['size'] != after['size'] or not compose_submit(after):
        return None
    if any(abs(a - b) > 15 for a, b in zip(first['center'], current['center'], strict=True)):
        return None
    layout = compose_layout(before, first)
    if not layout:
        return None
    fields = {tuple(item['center']): item['bounds'] for item in before.get('compose_controls', before.get('controls', ()))
              if item['kind'] == 'field'}
    recipient = fields.get(tuple(layout[0]))
    parent = fields.get(tuple(layout[2]))
    if not recipient or not parent or not any(
        item['kind'] == 'field' and all(abs(a - b) <= 3 for a, b in zip(item['bounds'], parent, strict=True))
        for item in after['compose_controls']
    ):
        return None
    return [[left + 2, top + 2, right - left - 4, bottom - top - 4]
            for left, top, right, bottom in (recipient, parent)]


def compose_draft_readback(reads, draft):
    recipient, _, parent, _ = draft
    if len(reads) != 2 or not all(read.get('ok') for read in reads):
        return None
    addresses = {address.casefold() for line in reads[0].get('lines', ()) for address in ADDRESS.findall(line)}
    records = {record for line in reads[1].get('lines', ()) for record in re.findall(rf'(?<![\w-]){RECORD}(?![\w-])', line)}
    return parent if addresses == {recipient.casefold()} and records == {parent} else None


def compose_draft_matches(frame, draft):
    heading = compose_heading(frame)
    if not heading:
        return False
    recipient, _, parent, _ = draft
    labels = [item['text'] for item in frame.get('labels', ()) if item['center'][1] > heading['center'][1]]
    return (frame.get('correspondence_verified_draft') == parent or
            any(parent in re.findall(RECORD, text) for text in labels)
            and any(recipient.casefold() in {address.casefold() for address in ADDRESS.findall(text)} for text in labels))


def correspondence_next_action(frame, plan, sent, drafted, send_attempts):
    heading = compose_heading(frame)
    if not heading:
        return None
    if drafted:
        if drafted in sent or drafted in send_attempts or not (button := compose_submit(frame)):
            return None
        if drafted not in plan or not compose_draft_matches(frame, plan[drafted]):
            return None
        x, y = button['center']
        return drafted, {'type': 'click', 'x': x, 'y': y}
    pending = [record for record in plan if record not in sent and record not in send_attempts]
    if pending and (layout := compose_layout(frame, heading)):
        record = pending[0]
        x, y = layout[0]
        return record, {'type': 'fill', 'x': x, 'y': y, 'values': plan[record]}
    if pending and not compose_submit(frame) and heading['center'][1] >= frame['size'][1] // 2:
        return None, {'type': 'key', 'keys': ['end']}
    return None


def preview_correspondence_draft(arguments, frame):
    if not (heading := compose_heading(frame)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict) or options.keys() - {'actions', 'delay_ms'}:
        return None
    actions = remote_action_list(options.get('actions'))
    if not actions or not all(valid_action(action) for action in actions):
        return None
    layout = compose_layout(frame, heading)
    for index, action in enumerate(actions):
        if action['type'] in ('fill', 'fill_label') and len(action['values']) == 4 and '\n' in action['values'][-1]:
            values = action['values']
            if ADDRESS.fullmatch(values[0]) and re.fullmatch(RECORD, values[2]) and layout:
                x, y = layout[0]
                action = {'type': 'fill', 'x': x, 'y': y, 'values': values}
            if any(item['type'] not in ('capture', 'wait') for item in actions[index + 1:]):
                return {**options, 'actions': [*actions[:index], action]}
            if action != actions[index]:
                return {**options, 'actions': [*actions[:index], action, *actions[index + 1:]]}
            return None
        if action['type'] == 'fill' and len(action['values']) == 1:
            value, = action['values']
            field = compose_body_point(frame, heading) if '\n' in value else (
                layout[2] if layout and re.fullmatch(RECORD, value) else None
            )
            if field and ([action['x'], action['y']] != field
                          or any(item['type'] not in ('capture', 'wait') for item in actions[index + 1:])):
                x, y = field
                return {**options, 'actions': [*actions[:index], {**action, 'x': x, 'y': y}]}
        if action['type'] not in ('capture', 'wait'):
            return None
    return None


def check_compose_draft(arguments, frame, inbox, evidence, sent):
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict):
        return None
    actions = remote_action_list(options.get('actions')) or ()
    heading = compose_heading(frame)
    for action in actions:
        if not valid_action(action) or action['type'] not in ('fill', 'fill_label'):
            continue
        values = action['values']
        if len(values) == 1 and all(label + ':' in values[0] for label in PROFILE_LABELS):
            if not heading or not compose_body_point(frame, heading):
                return {'ok': False, 'error': 'compose_body_field_unverified', 'message':
                        'Chưa xác nhận vị trí ô Nội dung trên ảnh hiện tại. '
                        'Xem lại nháp đã nhập, hoặc nhập lại đủ bốn trường từ ô Người nhận rồi chụp ảnh.'}
        if not heading or len(values) != 4:
            continue
        recipient, subject, parent, body = values
        labels = [line.partition(':')[0].strip() for line in body.splitlines() if ':' in line]
        if not (ADDRESS.fullmatch(recipient) and subject.strip() and re.fullmatch(RECORD, parent)
                and all(labels.count(label) == 1 for label in PROFILE_LABELS)):
            return {'ok': False, 'error': 'invalid_reply_draft', 'message':
                    'Cần đủ người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung theo đề. Chưa nhập hoặc gửi.'}
        if parent in sent:
            return {'ok': False, 'error': 'reply_already_observed', 'parent': parent, 'message':
                    'Mã thư gốc này đã có trong hộp thư đã gửi. Tiếp tục thư hoặc phiếu còn thiếu.'}
        matches = [entry for entry in inbox.values() if entry['record'] == parent]
        if inbox and not matches and not evidence.get(parent, {}).get('certificate_seen'):
            return {'ok': False, 'error': 'unobserved_reply_parent', 'parent': parent, 'message':
                    'Mã trả lời phải là thư mới nhất đã đọc của đúng khách trong phạm vi.'}
        if matches:
            entry, = matches
            sender = entry.get('sender') or evidence.get(parent, {}).get('sender')
            if sender and sender.casefold() != recipient.casefold():
                return {'ok': False, 'error': 'reply_recipient_mismatch', 'parent': parent, 'observed_sender': sender}
    return None


def compose_submit_action(arguments, frame):
    if not frame or frame.get('region') or not (submit := compose_submit(frame)):
        return None
    try:
        options = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(options, dict) or options.keys() - {'actions', 'delay_ms'}:
        return None
    actions = remote_action_list(options.get('actions'))
    if not actions or len(actions) != 1 or not valid_action(actions[0]):
        return None
    action = actions[0]
    if action['type'] == 'click':
        x, y = action['x'], action['y']
        if bounds := submit.get('bounds'):
            left, top, right, bottom = bounds
            if left <= x < right and top <= y < bottom:
                return {**options, 'actions': [action]}
        elif [x, y] == submit['center']:
            return {**options, 'actions': [action]}
        return None
    wanted = fold(action.get('text', ''))
    label = fold(submit['text'])
    if action['type'] in ('click_control', 'click_label') and wanted in {label, re.sub(r' \d{1,4}$', '', label)}:
        x, y = submit['center']
        if 'x' in action and (abs(x - action['x']) > 45 or abs(y - action['y']) > 12):
            return None
        if region := action.get('region'):
            left, top, width, height = region
            if not (left <= x < left + width and top <= y < top + height):
                return None
        return {**options, 'actions': [{'type': 'click', 'x': x, 'y': y}]}
    return None
