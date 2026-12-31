"""Review warranty requests with scoped local evidence and verified web updates."""

import json
import re
import shlex

from ...tools.container_reader import READER_PROGRAM, exec_in_container
from .shop import SHOP_HTML_PROGRAM

WARRANTY_PROMPT = (
    'Chép nguyên văn serial của từng tem được liệt kê trong serials_to_read. '
    'Mỗi vùng ảnh ghi mã yêu cầu liên quan. Chỉ dùng dòng dấu tích, bỏ dòng dấu chéo. '
    'Chép chính xác chữ và số, đối chiếu danh sách serial sổ sửa chữa nếu có nhưng giữ nguyên chữ trên tem. '
    'Không trả serial cho phiếu đã đọc được serial từ thân thư. '
    'Nếu policy_to_read=true, đọc ảnh chính sách và khai báo mã loại đổi mới dùng Ngày trả làm mốc, '
    'mã loại sửa chữa, có hợp nhất khoảng trùng và các giá trị Ghi chú không gia hạn. '
    'Dùng nguyên mã loại và ghi chú ghi trong tài liệu. Khi policy_to_read=false, bỏ trường rules. '
    'Công cụ sẽ tính hạn bằng sổ bảo hành, gửi thư trả lời, kiểm trạng thái phiếu và ghi báo cáo.'
)
WARRANTY_TOOL = {
    'type': 'function',
    'function': {
        'name': 'apply_warranty_batch',
        'description': 'Đối chiếu serial và quy chế, ghi và đọc lại kết quả cho các yêu cầu bảo hành đã thu.',
        'parameters': {
            'type': 'object', 'additionalProperties': False,
            'properties': {
                'serials': {'type': 'array', 'items': {
                    'type': 'object', 'additionalProperties': False,
                    'properties': {'ticket': {'type': 'string'}, 'serial': {'type': 'string'}},
                    'required': ['ticket', 'serial'],
                }},
                'rules': {'type': 'object', 'additionalProperties': False,
                          'properties': {
                              'replacement': {'type': ['string', 'null']},
                              'repair': {'type': 'string'},
                              'merge': {'type': 'boolean'},
                              'excluded_notes': {'type': 'array', 'items': {'type': 'string'}},
                          }, 'required': ['replacement', 'repair', 'merge', 'excluded_notes']},
            },
            'required': ['serials'],
        },
    },
}


def warranty_scope(instruction, output, entry):
    if not re.search(r'\btất cả\b[^\n]{0,75}\byêu cầu kiểm tra bảo hành\b[^\n]{0,45}\bđang mở', instruction, re.I):
        return None
    if not all(re.search(r'"' + key + r'"\s*:', instruction)
               for key in ('yeu_cau', 'trang_thai', 'han_bao_hanh', 'dong_ticket')):
        return None
    if not all(label in instruction for label in ('Trạng thái bảo hành:', 'Hạn bảo hành:', 'KHONG_DU_DIEU_KIEN',
                                                  'CON_HAN', 'HET_HAN', 'Không áp dụng')):
        return None
    today = re.search(r'\bhôm nay là ngày\s+\**(\d{1,2}/\d{1,2}/\d{4})', instruction, re.I)
    if not today:
        return None
    return {'entry': entry, 'output': output, 'today': today[1], 'require_mark': '✓' in instruction}


READER_INSTALL = """
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

with NamedTemporaryFile(dir='/tmp', prefix='warranty-reader-', suffix='.py', delete=False) as file:
    Path(file.name).write_text(sys.argv[1], encoding='utf-8')
    print(file.name)
"""


async def run_warranties(environment, helper, operation, **arguments):
    reader_path = ''
    try:
        if operation == 'collect':
            install = shlex.join(['python3', '-X', 'utf8', '-c', READER_INSTALL, READER_PROGRAM])
            result = await exec_in_container(environment, install, 10)
            if result.return_code != 0:
                return {'ok': False, 'message': 'Không nạp được công cụ đọc tem trong container.'}
            reader_path = result.stdout.strip()
        command = shlex.join(['python3', '-X', 'utf8', '-c', WARRANTY_ENTRYPOINT, helper + '/task_web.py',
                              WARRANTY_PROGRAM, operation, reader_path, json.dumps(arguments, ensure_ascii=False)])
        result = await exec_in_container(environment, command, 110 if operation == 'collect' else 70)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith('HARNESS_WEB_WRITE=')]
            return json.loads('\n'.join(lines))
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'warranty_tool_failed', 'terminal': operation == 'apply'}


WARRANTY_ENTRYPOINT = '''
import json, runpy, subprocess, sys

runtime = runpy.run_path(sys.argv[1])
runtime['warranty_reader'] = runpy.run_path(sys.argv[4]) if sys.argv[4] else {}
exec(sys.argv[2], runtime)
try:
    result = runtime[{'collect': 'collect_warranties', 'apply': 'apply_warranties'}[sys.argv[3]]](
        **json.loads(sys.argv[5]))
except (OSError, KeyError, LookupError, TypeError, ValueError, subprocess.SubprocessError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
'''


WARRANTY_PROGRAM = SHOP_HTML_PROGRAM + r'''
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess

OPEN_STATES = {'mở', 'mới', 'mp', 'mo', 'open', 'new'}
CLOSED_STATES = {'đã đóng', 'do', 'closed'}
DELIVERED_STATES = {'đã giao', 'dg', 'delivered'}
TICKET_COLUMNS = (('Số phiếu', 'Mã', 'Mã yêu cầu'), ('Chứng từ bán', 'Đơn', 'Đơn hàng'),
                  ('Nội dung',), ('TT', 'Trạng thái', 'Tình trạng'))
SENT_COLUMNS = (('#', 'Số thư', 'Mã thư'), ('Người nhận', 'Đến'), ('Tiêu đề',),
                ('Trả lời', 'Trả lời thư', 'Trả lời thư số'))
LABEL_EXTENSIONS = {'.pdf', '.png', '.jpg', '.jpeg', '.webp'}
REPLY_FIELDS = (('to', 'subject', 'in_reply_to', 'body'), ('MOI[DEN]', 'MOI[TIEU_DE]', 'MOI[TRA_LOI]', 'MOI[NOI_DUNG]'))
SERIAL_VALUE = r'[A-Z0-9][A-Z0-9-]{3,39}'


def warranty_pages(url, cookie):
    pending, checked = [url], set()
    while pending:
        target = pending.pop(0)
        if len(checked) >= 80:
            raise ValueError('Danh sách phân trang chưa được đọc hết.')
        if target in checked:
            continue
        checked.add(target)
        page = shop_page(target, cookie)
        yield page
        pending.extend(link for link in listing_next(page) if link not in checked and link not in pending)


def warranty_ticket(page, key):
    fields = page_defs(page)
    order = definition(fields, 'Chứng từ bán', 'Đơn bán', 'Đơn hàng', 'Đơn')
    if not page.title.endswith(' ' + key) or not (url := lookup_link(page, {order})):
        raise ValueError(f'Không đọc được liên kết đơn gốc của phiếu {key}.')
    return {'ticket': key, 'status': definition(fields, 'TT', 'Trạng thái', 'Tình trạng').casefold(),
            'order': order, 'order_url': url, 'text': clean(page.quote_parts)}


def warranty_ticket_links(url, cookie):
    results = {}
    for page in warranty_pages(url, cookie):
        for key, order, body, phase in table_rows(page, TICKET_COLUMNS):
            if phase.casefold() not in OPEN_STATES or not re.search(r'\bkiểm tra bảo hành\b', body, re.I):
                continue
            target = lookup_link(page, {key})
            if not target or key in results:
                raise ValueError(f'Không xác định duy nhất phiếu {key} trong danh sách.')
            results[key] = target, order
    if not results:
        raise ValueError('Không thấy yêu cầu kiểm tra bảo hành đang mở.')
    return results


def check_warranty_order(page, key, catalogue):
    if not page.title.endswith(' ' + key):
        raise ValueError(f'Trang chi tiết không khớp đơn {key}.')
    values = page_defs(page)
    state = definition(values, 'Trạng thái', 'TT', 'Tình trạng')
    day = values.get('ngày giao')
    if state.casefold() not in DELIVERED_STATES or not day or day in ('-', '—', 'chưa giao'):
        return {'delivery': None, 'sku': None}
    items = table_rows(page, (('SKU', 'Mã VT', 'Mã hàng'),))
    skus = {sku for sku, in items if sku}
    if len(skus) != 1 or not skus <= catalogue.keys():
        raise ValueError(f'Không xác định duy nhất SKU bảo hành trong đơn {key}.')
    return {'delivery': parse_calendar_date(day).isoformat(), 'sku': skus.pop()}


def warranty_sheet(book, columns):
    tables = []
    for rows in book.values():
        if not rows:
            continue
        headers = [str(cell or '').strip().casefold() for cell in rows[0]]
        if columns <= set(headers) and all(headers.count(key) == 1 for key in columns):
            tables.append([dict(zip(headers, row)) for row in rows[1:] if any(cell is not None for cell in row)])
    if len(tables) != 1:
        raise ValueError('Không xác định duy nhất bảng có cột ' + ', '.join(sorted(columns)))
    return tables[0]


def warranty_workbook(path):
    book = json.loads(Path(path).read_text(encoding='utf-8'))
    catalogue = {}
    for row in warranty_sheet(book, {'sku', 'thời hạn bảo hành (tháng)'}):
        key, months = row['sku'], currency(str(row['thời hạn bảo hành (tháng)']))
        if not key or key in catalogue or not 1 <= months <= 240:
            raise ValueError('Số tháng bảo hành hoặc mã SKU bị thiếu hoặc trùng.')
        catalogue[key] = months
    history = defaultdict(list)
    for row in warranty_sheet(book, {'serial', 'loại', 'ngày nhận', 'ngày trả', 'ghi chú'}):
        serial = str(row['serial']).strip().upper()
        if not re.fullmatch(SERIAL_VALUE, serial):
            raise ValueError('Serial trong sổ lịch sử không hợp lệ.')
        history[serial].append({'kind': row['loại'], 'start': row['ngày nhận'], 'end': row['ngày trả'],
                                'note': str(row['ghi chú'] or '').strip()})
    return catalogue, dict(history)


def read_warranty_policy(text, notes):
    text = ' '.join(text.split())
    replacement = re.search(r'Ngày trả của lần\s+([A-Z][A-Z_0-9]+)\s+gần nhất', text, re.I)
    repair = re.search(r'Hợp nhất khoảng sửa chữa\s*\(([A-Z][A-Z_0-9]+)\)', text, re.I)
    folded = re.sub(r'\s+', '', text.casefold())
    exclusions = [note for note in notes if note and re.sub(r'\s+', '', note.casefold()) in folded
                  and 'không gia hạn' in note.casefold()]
    if not (replacement and repair and 'không cộng trùng' in text.casefold() and
            ('không gia hạn' not in text.casefold() or exclusions)):
        return None
    return {'replacement': replacement[1].upper(), 'repair': repair[1].upper(),
            'merge': True, 'excluded_notes': exclusions}


def serial_in_message(body):
    matches = re.findall(r'\bserial(?:\s+thiết bị)?\s*[:：#]\s*(' + SERIAL_VALUE + r')\b', body, re.I)
    if len({value.upper() for value in matches}) > 1:
        raise ValueError('Thân thư có nhiều serial khác nhau.')
    return matches[0].upper() if matches else None


def observed_warranty_reply(page):
    found = []
    for form in page.forms:
        if form['method'] != 'POST' or origin(form['url']) != origin(page.url):
            continue
        names = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
        found.extend((form['url'], fields) for fields in REPLY_FIELDS if set(fields) == names)
    if len(found) != 1:
        raise ValueError('Không xác định duy nhất form gửi thư trả lời.')
    target, names = found[0]
    return {'page': page.url, 'action': target, 'fields': list(names)}


def warranty_message(record, listing, ticket, cookie, directory):
    from_address = parseaddr(record['from'])[1]
    page = shop_page(record['url'], cookie)
    fields = page_defs(page)
    if (not page.title.endswith(' ' + record['id']) or not from_address or '@' not in from_address
            or from_address.casefold() != parseaddr(definition(fields, 'Từ', 'Người gửi'))[1].casefold()):
        raise ValueError('Không xác minh được người gửi hoặc mã thư.')
    title = definition(fields, 'Tiêu đề')
    body = '\n'.join(page.preformatted)
    for value in (ticket['ticket'], ticket['order']):
        if not re.search(r'(?<![\w-])' + re.escape(value) + r'(?![\w-])', title + '\n' + body):
            raise ValueError('Thư không khớp mã yêu cầu và đơn hàng.')
    if title != record['subject']:
        raise ValueError('Tiêu đề thư chi tiết khác với danh sách.')
    message = {'id': record['id'], 'recipient': from_address, 'title': title, 'serial': serial_in_message(body)}
    try:
        message['form'] = observed_warranty_reply(page)
    except ValueError:
        message['form'] = observed_warranty_reply(listing)
    if not message['serial']:
        assets = attachment_links({'url': page.url, 'links': page.links, 'tables': page.tables})
        assets = {link['url'].split('#')[0]: link['text'] for link in assets if LABEL_EXTENSIONS.intersection(
            (Path(urlsplit(link['url']).path).suffix.lower(), Path(link['text']).suffix.lower()),
        )}
        if len(assets) != 1:
            raise ValueError('Thư thiếu serial và không có duy nhất một tem đính kèm.')
        url, name = next(iter(assets.items()))
        downloaded = download_file(url, cookie, directory, ticket['ticket'], suggested_name=name)
        message['label'] = downloaded['file_path']
    return message


def reference_in_ticket(text, messages):
    keys = [key for key in re.findall(r'\b[A-Z][A-Z0-9]*-[0-9A-Z]+\b', text) if key in messages]
    if len(set(keys)) == 1:
        return keys[0]
    raise ValueError('Không xác định duy nhất mã thư gốc trong phiếu.')


def warranty_label_asset(ticket, path, directory, require_mark):
    reader = warranty_reader
    source = Path(path)
    if source.suffix.casefold() != '.pdf':
        return {'ticket': ticket, 'path': path, 'page': 1, 'cropped': False}
    count = reader['pdf_page_count'](source)
    if not require_mark:
        serial = serial_in_message(reader['pdf_text'](source, 1, count))
        if serial:
            return {'ticket': ticket, 'serial': serial}
    if count > 12:
        raise ValueError(f'Tem {ticket} có quá nhiều trang để xác minh dấu.')
    matches = []
    for number in range(1, count + 1):
        image = reader['render_pdf_page'](source, number, directory / f'{ticket}-page-{number}')
        for mark in reader['pdf_mark_boxes'](image):
            if mark['mark'] == 'selected':
                matches.append((image, number, mark['box']))
    if len(matches) != 1:
        raise ValueError(f'Không tìm thấy duy nhất một dòng đánh dấu chọn trong PDF của {ticket}.')
    image, page, (_, y, _, height) = matches[0]
    converter = shutil.which('magick') or shutil.which('convert')
    tile = directory / f'{ticket}-serial.png'
    top = max(0, y - max(8, height // 4))
    crop = f'x{height + 2 * (y - top)}+0+{top}'
    reader['execute']([converter, str(image), '-crop', crop, '+repage', '-fuzz', '10%', '-trim',
                       '+repage', '-background', 'white', '-alpha', 'remove', str(tile)], timeout=12)
    return {'ticket': ticket, 'path': str(tile), 'page': page, 'cropped': True}


def warranty_contact_sheets(assets, directory):
    images = []
    cropped = [asset for asset in assets if asset['cropped']]
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter and cropped:
        raise ValueError('Thiếu ImageMagick để ghép tem thiết bị.')
    for offset in range(0, len(cropped), 9):
        tiles, labels = [], []
        for asset in cropped[offset:offset + 9]:
            tag = asset['ticket']
            padded = directory / f'{tag}-labelled.png'
            warranty_reader['execute'](
                [converter, asset['path'], '-resize', '1000x100>', '-background', 'white', '-splice', '0x30',
                 '-font', 'DejaVu-Sans', '-pointsize', '23', '-fill', 'black', '-annotate', '+8+24',
                 tag, str(padded)], timeout=8,
            )
            tiles.append(str(padded))
            labels.append(tag)
        target = directory / f'serials-{offset}.png'
        warranty_reader['execute']([converter, *tiles, '-append', str(target)], timeout=12)
        images.append({'path': str(target), 'label': 'Dòng đã chọn của ' + ', '.join(labels), 'page': 1})
    for asset in assets:
        if not asset['cropped']:
            images.append({'path': asset['path'], 'label': 'Tem cho phiếu ' + asset['ticket'], 'page': asset['page']})
    return images


def collect_warranties(scope, snapshot, documents, cookie):
    root = shop_page(scope['entry'], cookie)
    tickets_url = lookup_link(root, {'Phiếu yêu cầu', 'Phiếu hỗ trợ', 'Yêu cầu hỗ trợ'})
    inbox_url = lookup_link(root, {'Thư điện tử', 'Hộp thư', 'Hộp thư đến'})
    if not tickets_url or not inbox_url:
        raise ValueError('Không thấy danh sách phiếu và hộp thư.')
    catalogue, history = warranty_workbook(snapshot)
    inbox = shop_page(inbox_url, cookie)
    messages = {}
    for page in warranty_pages(inbox_url, cookie):
        for record in mail_rows({'tables': page.tables}):
            if 'url' in record:
                if record['id'] in messages:
                    raise ValueError('Mã thư lặp trong danh sách.')
                messages[record['id']] = record
    directory = Path(tempfile.mkdtemp(prefix='warranty-evidence-', dir='/tmp'))
    by_ticket = {}
    used_messages = set()
    for key, (url, order_key) in warranty_ticket_links(tickets_url, cookie).items():
        ticket = warranty_ticket(shop_page(url, cookie), key)
        if ticket['status'] not in OPEN_STATES or ticket['order'] != order_key or not re.search(
            r'\bkiểm tra bảo hành\b', ticket['text'], re.I,
        ):
            raise ValueError('Phiếu không còn khớp phạm vi bảo hành đang mở.')
        message_key = reference_in_ticket(ticket['text'], messages)
        if message_key in used_messages:
            raise ValueError('Một mã thư gốc đang trỏ đến nhiều phiếu.')
        used_messages.add(message_key)
        message = warranty_message(messages[message_key], inbox, ticket, cookie, directory)
        order = check_warranty_order(shop_page(ticket['order_url'], cookie), order_key, catalogue)
        by_ticket[key] = {'url': url, 'ticket': ticket, 'message': message, 'order': order}
    labels = [(key, item['message']['label']) for key, item in by_ticket.items() if item['message'].get('label')]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assets = list(pool.map(lambda item: warranty_label_asset(*item, directory, scope['require_mark']), labels))
    for asset in assets:
        if 'serial' in asset:
            by_ticket[asset['ticket']]['message']['serial'] = asset['serial']
    images = warranty_contact_sheets([asset for asset in assets if 'path' in asset], directory)
    notes = sorted({row['note'] for rows in history.values() for row in rows if row['note']})
    rules = {'replacement': None, 'repair': 'SUA_CHUA', 'merge': False, 'excluded_notes': []}
    policy_text = ''
    if documents:
        if len(documents) != 1 or documents[0].get('next_args'):
            raise ValueError('Cần kiểm đầy đủ các trang của chính sách bổ sung.')
        doc = documents[0]
        policy_text = '\n'.join(doc.get('lines', ()))
        rules = read_warranty_policy(policy_text, notes) if policy_text.strip() else None
        if not rules and not policy_text.strip():
            if doc.get('page_count') != 1:
                raise ValueError('Cần đối chiếu ảnh chính sách nhiều trang.')
            images.append({'path': doc['path'], 'page': 1, 'label': 'Chính sách bổ sung tính hạn bảo hành'})
    data = {'scope': scope, 'catalogue': catalogue, 'history': history, 'requests': by_ticket,
            'inbox': inbox_url, 'rules': rules}
    source = directory / 'source.json'
    source.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'source': str(source), 'images': images, 'tickets': list(by_ticket),
            'evidence': {'serials_to_read': [key for key, item in by_ticket.items() if not item['message']['serial']],
                         'history_serials': sorted(history), 'policy_to_read': rules is None,
                         'policy_text': policy_text if rules is None else '', 'history_notes': notes,
                         'history_types': sorted({row['kind'] for rows in history.values() for row in rows})}}


def checked_warranty_rules(data, proposed):
    if data['rules'] is not None:
        return data['rules']
    keys = {'replacement', 'repair', 'merge', 'excluded_notes'}
    if (not isinstance(proposed, dict) or proposed.keys() != keys or type(proposed['merge']) is not bool
            or not isinstance(proposed['excluded_notes'], list)):
        raise ValueError('Thiếu quy tắc xác định hạn từ ảnh chính sách bổ sung.')
    rows = [row for entries in data['history'].values() for row in entries]
    notes = {row['note'].casefold(): row['note'] for row in rows if row['note']}
    exclusions = [notes[note.strip().casefold()] for note in proposed['excluded_notes']]
    for key in ('repair', 'replacement'):
        value = proposed[key]
        if value is None and key == 'replacement':
            continue
        if not isinstance(value, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{2,30}', value):
            raise ValueError('Mã loại trong chính sách không hợp lệ.')
    if proposed['repair'] == proposed['replacement']:
        raise ValueError('Mã sửa và đổi mới phải khác nhau.')
    return {**proposed, 'excluded_notes': exclusions}


def checked_warranty_plan(data, policy):
    serials = {}
    for item in policy['serials']:
        key = item['ticket']
        serial = item['serial'].strip().upper()
        if key in serials or not re.fullmatch(SERIAL_VALUE, serial):
            raise ValueError(f'Serial thiếu hoặc lặp cho {key}.')
        serials[key] = serial
    expected = {key for key, entry in data['requests'].items() if not entry['message']['serial']}
    if serials.keys() != expected:
        raise ValueError(f'Serial thiếu {sorted(expected - serials.keys())}, thừa {sorted(serials.keys() - expected)}.')
    rules = checked_warranty_rules(data, policy.get('rules'))
    today = parse_calendar_date(data['scope']['today'])
    report, basis, plan = {}, [], {}
    for key, entry in data['requests'].items():
        serial = entry['message']['serial'] or serials[key]
        delivery, sku = entry['order']['delivery'], entry['order']['sku']
        day = None
        if delivery:
            records = data['history'].get(serial, [])
            replacements = [row['end'] for row in records if row['kind'] == rules['replacement']]
            repairs = [(row['start'], row['end']) for row in records if row['kind'] == rules['repair']
                       and row['note'] not in rules['excluded_notes']]
            if rules['merge']:
                end = calendar_expiry(delivery, data['catalogue'][sku], reset_dates=replacements, extension_periods=repairs)
            else:
                end = calendar_expiry(delivery, data['catalogue'][sku], reset_dates=replacements)
                for first, last in repairs:
                    days = parse_calendar_date(last) - parse_calendar_date(first)
                    if days.days < 0:
                        raise ValueError(f'Ngày trả trước ngày nhận sửa của {serial}.')
                    end += days
            status = 'CON_HAN' if end >= today else 'HET_HAN'
            day = end.isoformat()
            basis.append({'ticket': key, 'serial': serial, 'sku': sku, 'delivery': delivery,
                          'replacements': replacements, 'repairs': repairs, 'expiry': day})
        else:
            status = 'KHONG_DU_DIEU_KIEN'
        report[key] = {'trang_thai': status, 'han_bao_hanh': day, 'dong_ticket': bool(day)}
        msg = entry['message']
        plan[key] = {'title': 'Re: ' + msg['title'], 'to': msg['recipient'], 'reply': msg['id'],
                     'body': f"Trạng thái bảo hành: {status}\nHạn bảo hành: {day or 'Không áp dụng'}"}
    return {'yeu_cau': report}, plan, basis


def warranty_sent(url, cookie):
    page = shop_page(url, cookie)
    sent = table_rows(page, SENT_COLUMNS, section=('Thư đã gửi',),
                      empty_text=('không có dòng nào', 'chưa có', 'chưa gửi'))
    return {key: (to, subject, reply) for key, to, subject, reply in sent}


def close_warranty_ticket(page, key, cookie):
    candidates = []
    for form in page.forms:
        if form['method'] != 'POST' or origin(form['url']) != origin(page.url):
            continue
        editable = [field for field in form['fields'] if field['type'] != 'hidden']
        if not editable and urlsplit(form['url']).path.endswith('/close'):
            candidates.append((form['url'], {}))
        for field in editable:
            if (field['name'] == f'TT[{key}]' and
                    any(option['value'] == 'DO' and not option.get('disabled') for option in field.get('options', ()))):
                candidates.append((form['url'], {field['name']: 'DO'}))
    if len(candidates) != 1:
        raise ValueError(f'Không xác minh được nút đóng trên phiếu {key}.')
    path, fields = candidates[0]
    submit_form(page.url, fields, form_url=path, cookie_file=cookie, operation_key=f'warranty-close:{key}')


def apply_warranties(source, policy, cookie):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    report, plan, basis = checked_warranty_plan(data, policy)
    requests, inbox = data['requests'], data['inbox']
    verified = {'tickets': [], 'replies': []}
    try:
        before = warranty_sent(inbox, cookie)
        target_replies = {item['reply'] for item in plan.values()}
        if any(reply in target_replies for _, _, reply in before.values()):
            raise ValueError('Hộp thư đã có phản hồi cho một thư đích. Cần kiểm tra nội dung trước khi gửi thêm.')
        for key, entry in requests.items():
            item = plan[key]
            form = entry['message']['form']
            fields = dict(zip(form['fields'], (item['to'], item['title'], item['reply'], item['body']), strict=True))
            submit_form(form['page'], fields, form_url=form['action'], cookie_file=cookie,
                        operation_key=f"warranty-reply:{item['reply']}")
        after = warranty_sent(inbox, cookie)
        fresh = Counter(value for key, value in after.items() if key not in before)
        expected = Counter((item['to'], item['title'], item['reply']) for item in plan.values())
        if any(after.get(key) != value for key, value in before.items()) or fresh != expected:
            raise ValueError('Thư đọc lại thiếu, trùng hoặc khác người nhận và mã thư gốc.')
        verified['replies'] = [reply for _, _, reply in fresh]
        for key, entry in requests.items():
            page = shop_page(entry['url'], cookie)
            current = warranty_ticket(page, key)
            if current != entry['ticket']:
                raise ValueError(f'Phiếu {key} thay đổi sau khi lập phương án.')
            if report['yeu_cau'][key]['dong_ticket']:
                close_warranty_ticket(page, key, cookie)
                current = warranty_ticket(shop_page(entry['url'], cookie), key)
                if current['status'] not in CLOSED_STATES or {**current, 'status': entry['ticket']['status']} != entry['ticket']:
                    raise ValueError(f'Phiếu {key} chưa đóng đúng trên ứng dụng.')
            verified['tickets'].append({'id': key, 'status': current['status']})
        save_shop_report(Path(data['scope']['output']), report)
    except (KeyError, LookupError, OSError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'message': str(error)[:600], 'verified': verified, 'basis': basis}
    return {'ok': True, 'verified': verified, 'basis': basis, 'report': report}
'''
