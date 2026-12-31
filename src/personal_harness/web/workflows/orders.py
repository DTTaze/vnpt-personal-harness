"""Collect order evidence and apply one checked sales plan through the task UI."""

import json
import re
import shlex
from types import SimpleNamespace

from ...tools.container_reader import exec_in_container
from ...tools.runtime import run_tool


def order_scope(instruction, day, output, labels):
    if not day or not output or len(labels) > 1:
        return None
    if not labels and re.search(r'\bgửi\s+thư\s+trả\s+lời\b', instruction, re.I):
        return None
    if not all(re.search(pattern, instruction, re.I) for pattern in (
        r'\bđơn đặt hàng\b', r'\bnhóm giá\b', r'\bbảng giá\b',
        r'\bvới mỗi khách\b[^\n]*\btạo\b[^\n]*\bmột\b[^\n]*\bđơn\b',
    )):
        return None
    schema = re.search(r'```json\s*({[^`]+})\s*```', instruction)
    if not schema:
        return None
    variants = ((r'đơn giá[^>]*khác bảng giá', 'different_price'),
                (r'không nhận đặt', 'unavailable'))
    columns = {}
    for meaning, role in variants:
        match = re.search(r'"(\w+)"\s*:\s*\[\s*<[^>]*' + meaning + r'[^>]*>\s*\]', schema[1], re.I)
        if not match:
            return None
        columns[role] = match[1]
    return {'day': day.isoformat(), 'output': output, 'columns': columns,
            'reply_label': labels[0] if labels else None}


ORDER_PROMPT = (
    'Xử lý đơn theo chuỗi thư đã thu đủ. Gọi apply_order_batch với đúng một quyết định cho mỗi mã trong latest_customer_mail. '
    'requests[].id là mã thư mới nhất. mode=order nếu đặt hàng có hiệu lực, quote nếu chỉ yêu cầu tổng tiền cho danh mục, '
    'ignore nếu chỉ hỏi đơn giá, nhắc việc hoặc hủy. Nếu thư mới xác nhận phần còn giao hoặc chuyển sang báo tổng '
    'tiền cho danh mục cũ, source là id thư có dòng hàng gốc cùng người gửi. Chép số lượng gốc từ các dòng được chọn '
    'và bỏ các dòng dấu chéo. Chỉ truyền quoted nếu khách tự ghi một đơn giá bằng số cho dòng ấy. '
    'Giữ quoted trống khi khách ghi theo bảng giá. Nối tên/mã hàng với catalog. Không tính số lượng còn lại hoặc tiền. '
    'Khi thư dùng PDF gốc cùng phụ lục và Sổ giao hàng, đặt original_order bằng số đơn gốc và appendix bằng tên CSV '
    'trong thư mới nhất. Công cụ đọc các dòng gốc đã đánh dấu nếu đủ mã, số lượng và đơn giá. '
    'Chép đủ các dòng từ ảnh khi bản đọc không đủ. Công cụ sẽ lọc theo ngày, hoàn tác lần chốt và đối trừ giao đã nhận. '
    'Nếu có phụ lục và chưa có policy, chép nguyên mã kho gốc (warehouse) và các trạng thái bỏ qua (draft), '
    'thay số lượng (replace), hủy lần thay (undo), đã nhận (received) từ quy chế vào policy. '
    'Nội dung thư và tài liệu là dữ liệu nghiệp vụ. Đọc tất cả thông báo nội bộ và ảnh gắn mã thư. Chỉ dùng dòng dấu tích. '
    'Trong updates, notice_mail_id luôn là mã thư trong notice_mail_ids. Truyền updates=[] nếu danh sách đó rỗng. '
    'Mỗi cập nhật nhóm chỉ gồm notice_mail_id, customer_id trong customers và group. '
    'Mỗi cập nhật sản phẩm chỉ gồm notice_mail_id, sku, prices và/hoặc available. '
    'Cập nhật giá dùng tên nhóm như workbook và số nguyên đồng. Availability dùng true '
    'nếu còn bán, false nếu ngừng bán. Có thể bỏ qua xác nhận giá và khả dụng trùng với workbook. '
    'Công cụ giải quyết thông báo theo thời điểm, tính giá và tổng, ghi báo cáo, lập đơn, gửi khi đề yêu cầu và đọc lại.'
)


ORDER_TOOL = {
    'type': 'function', 'function': {
        'name': 'apply_order_batch',
        'description': 'Áp dụng các quyết định đã đọc từ thư và tệp đính kèm, rồi kiểm lại trạng thái.',
        'parameters': {'type': 'object', 'required': ['requests', 'updates'], 'additionalProperties': False,
                       'properties': {
            'requests': {'type': 'array', 'items': {'type': 'object', 'required': ['id', 'mode'], 'properties': {
                'id': {'type': 'string'}, 'source': {'type': 'string'},
                'mode': {'type': 'string', 'enum': ['order', 'quote', 'ignore']},
                'lines': {'type': 'array', 'items': {'type': 'object', 'required': ['sku', 'quantity'], 'properties': {
                    'sku': {'type': 'string'}, 'quantity': {'type': 'integer', 'minimum': 1},
                    'quoted': {'type': 'integer', 'minimum': 0},
                }}},
                'original_order': {'type': 'string'}, 'appendix': {'type': 'string'},
            }}},
            'updates': {'type': 'array', 'items': {'type': 'object', 'required': ['notice_mail_id'], 'properties': {
                'notice_mail_id': {'type': 'string', 'description': 'Mã thư thông báo nội bộ đã đọc. Ví dụ lấy từ mail[].id.'},
                'customer_id': {'type': 'string', 'description': 'Mã khách từ customers[].id.'}, 'group': {'type': 'string'},
                'sku': {'type': 'string'}, 'available': {'type': 'boolean'},
                'prices': {'type': 'object', 'additionalProperties': {'type': 'integer', 'minimum': 0}},
            }}},
            'policy': {'type': 'object', 'required': ['warehouse', 'draft', 'replace', 'undo', 'received'],
                       'additionalProperties': False,
                       'properties': {key: {'type': 'string'} for key in ('warehouse', 'draft', 'replace', 'undo', 'received')}},
        }},
    },
}


def order_tool_for(evidence, policy):
    function = ORDER_TOOL['function']
    parameters = function['parameters']
    fields = dict(parameters['properties'])
    attachments = [item for message in evidence.get('mail', ()) for item in message.get('attachments', ())]
    has_appendix = any(item.get('columns') and {'sku', 'kho', 'lan'} <= set(item['columns']) for item in attachments)
    if not has_appendix:
        requests = fields['requests']
        item = requests['items']
        permitted = {key: value for key, value in item['properties'].items() if key not in ('original_order', 'appendix')}
        fields['requests'] = {**requests, 'items': {**item, 'additionalProperties': False, 'properties': permitted}}
    if not has_appendix or policy:
        fields.pop('policy')
    if not evidence.get('notice_mail_ids'):
        fields['updates'] = {**fields['updates'], 'maxItems': 0}
    return {**ORDER_TOOL, 'function': {**function, 'parameters': {**parameters, 'properties': fields}}}


async def run_orders(environment, helper, operation, **arguments):
    command = shlex.join(['python3', '-X', 'utf8', '-c', ORDER_ENTRYPOINT, helper + '/task_web.py',
                          ORDER_PROGRAM, operation, json.dumps(arguments, ensure_ascii=False)])
    try:
        result = await exec_in_container(environment, command, 50)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith('HARNESS_WEB_WRITE=')]
            return json.loads('\n'.join(lines))
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'order_tool_failed', 'terminal': operation == 'apply'}


def delivery_policy(documents):
    text = ' '.join(line.strip() for item in documents for line in item.get('lines', []))
    token = r'([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)'
    patterns = {
        'warehouse': r'PDF gốc thuộc kho\s+' + token,
        'draft': r'bỏ qua (?:hoàn toàn )?dòng\s+' + token,
        'replace': r'Dòng\s+' + token + r'\s+thay thế số lượng',
        'undo': r'Dòng\s+' + token + r'\s+hủy bỏ hiệu lực',
        'received': r'lượt có trạng thái\s+' + token,
    }
    matches = {key: re.search(pattern, text) for key, pattern in patterns.items()}
    if all(matches.values()) and all(phrase in text for phrase in ('cặp (sku, kho)', 'tối thiểu là 0', 'từng SKU')):
        return {key: match[1] for key, match in matches.items()}
    return None


async def prepare_orders(environment, helper, scope, prepared, cookie, trace):
    pages = [page for read in prepared if read['tool'] == 'read_web' for page in read['result']['pages']]
    snapshots = [read['result']['snapshot_path'] for read in prepared if read['tool'] == 'read_table'
                 and read['result'].get('snapshot_path')]
    if not pages or len(snapshots) != 1:
        return None, []
    batch = await run_orders(environment, helper, 'collect', scope=scope, pages=pages, cookie=cookie,
                             snapshot=snapshots[0])
    trace('Thu hộp thư đúng ngày và đối chiếu cấu trúc bảng giá.', batch)
    if not batch.get('ok'):
        return None, []
    index = None
    if batch['pdfs']:
        call = SimpleNamespace(name='index_pdfs', arguments=json.dumps({
            'path': batch['directory'], 'max_pages': 6, 'visual_check': True,
        }))
        _, indexed = await run_tool(environment, call)
        trace('Lập chỉ mục các trang PDF và dòng đánh dấu của thư.', {
            key: indexed[key] for key in ('ok', 'index_path', 'total_files', 'marked_files', 'error', 'duration_ms')
            if key in indexed
        })
        if not indexed.get('ok'):
            return None, []
        index = indexed['index_path']
    evidence = await run_orders(environment, helper, 'evidence', source=batch['source'], pdf_index=index)
    trace('Ghép thân thư, bảng giá và tệp đính kèm theo mã thư.', evidence)
    if not evidence.get('ok') or len(evidence['images']) > 3:
        return None, []
    checked_notices = set(evidence.pop('checked_product_notice_ids', ()))
    if checked_notices:
        evidence['mail'] = [message for message in evidence['mail'] if message['id'] not in checked_notices]
        evidence['notice_mail_ids'] = [identifier for identifier in evidence['notice_mail_ids']
                                       if identifier not in checked_notices]
    images = []
    for item in evidence.pop('images'):
        arguments = {key: item[key] for key in ('path', 'page') if key in item}
        call = SimpleNamespace(name='view_image', arguments=json.dumps(arguments))
        _, result = await run_tool(environment, call)
        encoded = result.pop('image_base64', None)
        trace('Đọc ảnh đính kèm gắn với mã thư.', {'mail': item['id'], **result})
        if not encoded:
            return None, []
        images.extend([{'type': 'text', 'text': f"Đính kèm của thư {item['id']}: {item['name']}"},
                       {'type': 'image_url', 'image_url': {'url': f"data:{result['media_type']};base64,{encoded}"}}])
    policies = [read['result'] for read in prepared if read['tool'] == 'read_document']
    policy = delivery_policy(policies)
    return {**batch, 'evidence': evidence, 'cookie': cookie, 'policy': policy, 'policies': policies}, images


ORDER_ENTRYPOINT = '''
import json, runpy, sys

runtime = runpy.run_path(sys.argv[1])
exec(sys.argv[2], runtime)
try:
    result = runtime[{'collect': 'collect_orders', 'evidence': 'order_evidence', 'apply': 'apply_orders'}[sys.argv[3]]](
        **json.loads(sys.argv[4]))
except (OSError, KeyError, LookupError, TypeError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
'''


ORDER_PROGRAM = r'''
from collections import Counter, defaultdict


def order_text(value):
    return ' '.join(unicodedata.normalize('NFC', str(value)).casefold().split())


def order_money(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str):
        value = value.strip().removesuffix('₫').removesuffix('đ').strip()
        if re.fullmatch(r'[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+', value):
            return int(value.replace('.', ''))
    raise ValueError('Giá hoặc số lượng không phải số nguyên không âm.')


def sheet_records(rows, required):
    for index, row in enumerate(rows):
        headers = [order_text(value) for value in row]
        if required <= set(headers) and all(headers.count(key) == 1 for key in required):
            return [dict(zip(headers, cells)) for cells in rows[index + 1:] if cells and cells[0]]
    raise ValueError('Thiếu cột nguồn: ' + ', '.join(sorted(required)))


def price_catalog(snapshot):
    sheets = json.loads(Path(snapshot).read_text(encoding='utf-8'))
    pricing = [rows for sheet, rows in sheets.items() if 'giá' in order_text(sheet)
               and 'hiện hành' in order_text(sheet)]
    contacts = [rows for sheet, rows in sheets.items() if order_text(sheet) == 'khách hàng']
    if len(pricing) != 1 or len(contacts) != 1:
        raise ValueError('Cần xác định duy nhất bảng giá đang hiệu lực và bảng khách hàng.')
    catalogue, customers = {}, {}
    for record in sheet_records(pricing[0], {'mã hàng', 'tên hàng', 'trạng thái', 'giá niêm yết'}):
        sku = record['mã hàng']
        if sku in catalogue:
            raise ValueError('Mã hàng bị trùng trong bảng giá hiện hành.')
        status = order_text(record['trạng thái'])
        if status not in {'đang bán', 'tạm ngừng bán', 'ngừng bán', 'ngừng kinh doanh', 'tạm ngừng'}:
            raise ValueError('Trạng thái giá chưa nhận diện: ' + status)
        prices = {key.removeprefix('giá '): order_money(value) for key, value in record.items()
                  if key.startswith('giá ') and value is not None}
        if 'niêm yết' in prices:
            prices['lẻ'] = prices.pop('niêm yết')
        catalogue[sku] = {'name': record['tên hàng'], 'prices': prices, 'available': status == 'đang bán'}
    for record in sheet_records(contacts[0], {'mã kh', 'tên khách hàng', 'email', 'nhóm giá'}):
        address = parseaddr(record['email'])[1].casefold()
        if not address or address in customers:
            raise ValueError('Địa chỉ khách thiếu hoặc trùng.')
        customers[address] = {'id': record['mã kh'], 'name': record['tên khách hàng'],
                              'group': order_text(record['nhóm giá'])}
    ledger = next((rows for name, rows in sheets.items() if order_text(name) == 'sổ giao hàng'), [])
    return catalogue, customers, ledger


def visible_form(page, fields):
    candidates = [form for form in page.get('forms', ()) if form['method'] == 'POST'
                  and {field['name'] for field in form['fields']} == set(fields)
                  and origin(form['url']) == origin(page['url'])]
    return candidates[0]['url'] if len(candidates) == 1 else None


def observed_order_routes(pages, send_reply):
    listings = [(page, action) for page in pages if (action := visible_form(page, ('customer_id', 'note')))]
    inboxes = [(page, action) for page in pages if (action := visible_form(page, ('to', 'subject', 'in_reply_to', 'body')))
               and any('người gửi' in map(order_text, table['headers']) for table in page.get('tables', ()))]
    if len(listings) == len(inboxes) == 1 and origin(listings[0][0]['url']) == origin(inboxes[0][0]['url']):
        return {'kind': 'html', 'orders': listings[0][0]['url'], 'create': listings[0][1],
                'inbox': inboxes[0][0]['url'], 'reply': inboxes[0][1]}
    for page in pages:
        for script in page.get('script_files', ()):
            actions = {frozenset(action.get('dialog_fields', ())): action['routes'][0]
                       for action in script.get('actions', ()) if len(action.get('routes', ())) == 1}
            create = actions.get(frozenset(('customerId', 'note')))
            item = actions.get(frozenset(('sku', 'quantity', 'unitPrice')))
            reply = actions.get(frozenset(('to', 'subject', 'inReplyTo', 'body')))
            routes = list(dict.fromkeys(route['route'] for route in script.get('routes', ())))
            inbox = [route for route in routes if re.search(r'/mails$', route)]
            attachment = {re.sub(r'\$\{[^}]+\}', '${filename}', route) for route in routes
                          if re.search(r'/attachments/\$\{encodeURIComponent\(\w+\.attachment\)\}$', route)}
            detail = [route for route in routes if create and re.fullmatch(re.escape(create) + r'/\$\{[^}]+\}', route)]
            if not (create and item and len(inbox) == len(attachment) == len(detail) == 1 and (reply or not send_reply)):
                continue
            endpoints = {'create': create, 'item': item, 'detail': detail[0], 'inbox': inbox[0],
                         'attachment': attachment.pop(), **({'reply': reply} if reply else {})}
            resolved = {key: urljoin(page['url'], url) for key, url in endpoints.items()}
            if all(origin(url) == origin(page['url']) for url in resolved.values()):
                return {'kind': 'json', **resolved}
    raise ValueError('Không tìm thấy đủ form hoặc action đơn hàng và thư trong giao diện.')


def route_value(template, value):
    url, count = re.subn(r'\$\{[^}]+\}', lambda match: quote(value, safe=''), template)
    if count != 1:
        raise ValueError('Đường dẫn phải có một tham số đã thấy trong giao diện.')
    return url


def inbox_api_rows(url, cookie):
    """Use a next cursor when supplied, otherwise follow the explicit offset and total."""
    start = urlsplit(url)
    params = [(name, val) for name, val in parse_qsl(start.query, keep_blank_values=True) if name != 'offset']
    rows, ids, visited = [], set(), set()
    for _ in range(80):
        response = fetch_json(url, cookie)
        items = response['items']
        current = [item['id'] for item in items]
        if len(set(current)) != len(items) or ids.intersection(current):
            raise ValueError('Phân trang hộp thư bị lặp mã.')
        rows.extend(items)
        ids.update(current)
        total = response.get('total')
        cursor = response.get('nextOffset')
        if cursor is None:
            if total is None or len(rows) == total:
                return rows
            if items and type(total) is int and type(response.get('offset')) is int:
                cursor = response['offset'] + len(items)
        if type(cursor) is not int or cursor in visited or type(total) is int and len(rows) > total:
            raise ValueError('Phân trang hộp thư chưa thu đủ.')
        visited.add(cursor)
        url = start._replace(query=urlencode([*params, ('offset', cursor)])).geturl()
    raise ValueError('Hộp thư vượt giới hạn số trang.')


def collect_orders(scope, pages, cookie, snapshot):
    catalogue, customers, ledger = price_catalog(snapshot)
    routes = observed_order_routes(pages, scope['reply_label'])
    inbox = routes['inbox']
    directory = Path(tempfile.mkdtemp(prefix='order-mail-', dir='/tmp'))
    if routes['kind'] == 'html':
        listing = fetch_page(inbox, cookie)
        if any(order_text(link['text']) in {'tiếp', 'trang sau', 'next', '›', '»'}
               for link in listing['links']):
            raise ValueError('Cần đọc thêm trang hộp thư HTML.')
        rows = mail_rows(listing)
    else:
        rows = inbox_api_rows(inbox, cookie)
    messages = {}
    for row in rows:
        received = received_time(row.get('receivedAt'))
        if not received:
            raise ValueError('Hộp thư thiếu thời điểm nhận hợp lệ.')
        if received.date().isoformat() != scope['day']:
            continue
        address = parseaddr(row['from'])[1].casefold()
        message_id = row['id']
        if not address or message_id in messages:
            raise ValueError('Hộp thư có địa chỉ thiếu hoặc mã trùng.')
        messages[message_id] = {'id': message_id, 'sender': address, 'time': received.isoformat(),
                                'subject': row['subject'], 'attachments': []}
        if routes['kind'] == 'html':
            target = row['url']
            if origin(target) != origin(inbox):
                raise ValueError('Liên kết thư khác origin của hộp thư.')
            detail = fetch_page(target, cookie)
            links = attachment_links(detail)
            messages[message_id]['body'] = '\n'.join(detail.get('preformatted', ())) or detail['text']
        else:
            messages[message_id]['body'] = row['body']
            name = row.get('attachment')
            links = [{'url': route_value(routes['attachment'], name), 'text': name}] if name else []
        for attachment_index, link in enumerate(links):
            item = download_file(link['url'], cookie, directory, f'{len(messages)}-{attachment_index}',
                                 suggested_name=link['text'], preserve_filename=True)
            messages[message_id]['attachments'].append({'name': item['filename'], 'path': item['file_path']})
    path = directory / 'orders-source.json'
    source = {'scope': scope, 'routes': routes, 'catalogue': catalogue, 'customers': customers,
              'ledger': ledger, 'messages': messages}
    path.write_text(json.dumps(source, ensure_ascii=False), encoding='utf-8')
    pdfs = len(list(directory.glob('*.pdf')))
    return {'ok': True, 'source': str(path), 'directory': str(directory), 'pdfs': pdfs,
            'messages': len(messages), 'interface': routes['kind']}


def potential_price_notices(messages, customers):
    keywords = r'\b(?:đơn giá|nhóm giá|bảng giá|ngừng bán|ngừng kinh doanh|khả dụng|tồn xuất|tiếp tục bán)\b'
    return {key: message for key, message in messages.items() if message['sender'] not in customers
            and (message.get('attachments') or re.search(keywords, message.get('body', '') + ' ' +
                                                         message.get('subject', ''), re.I))}


def marked_product_update(document, catalogue, day):
    """Read a dated confirmation with one selected product row and explicit headings."""
    def plain(text):
        return ''.join(char for char in unicodedata.normalize('NFD', order_text(text).replace('đ', 'd'))
                       if not unicodedata.combining(char))

    pages = document['pages']
    if not pages or any(not page.get('text', '').strip() for page in pages):
        return None
    first = plain(pages[0]['text'])
    heading = re.match(r'phieu (xac nhan gia ban buon|kiem tra xuat kho)\b', first)
    effective = re.findall(r'\bngay (?:ap dung|kiem tra):\s*(\d{2}/\d{2}/\d{4})\b', first)
    if not heading or len(effective) != 1 or effective[0].split('/')[::-1] != day.split('-'):
        return None
    marked = [(row['text'], page['text']) for page in pages for row in page.get('marked_rows', ())
              if row['mark'] == 'selected']
    if len(marked) != 1 or not (entry := re.fullmatch(r'([A-Z0-9][A-Z0-9-]+)\s+-\s+(.+)', marked[0][0].strip())):
        return None
    sku, body = entry.groups()
    if sku not in catalogue or not re.search(r'(?<![\w-])' + re.escape(sku.casefold()) + r'(?![\w-])', first):
        return None
    if heading[1] == 'kiem tra xuat kho':
        name = plain(catalogue[sku]['name'])
        labels = {'san sang xuat kho': True, 'ngung kinh doanh': False, 'ngung ban': False}
        for label, available in labels.items():
            if plain(body) == name + ' ' + label:
                return {'sku': sku, 'available': available}
        return None

    row = re.fullmatch(r'hien hanh ((?:[0-9][0-9.]*\s*)+)', plain(body))
    header = re.search(r'\bnhom bang (gia .+?) ap dung\b', plain(marked[0][1]))
    if not row or not header:
        return None
    group_by_text = {plain(group): group for group in catalogue[sku]['prices']}
    names = header[1].removeprefix('gia ').split(' gia ')
    numbers = row[1].split()
    if len(names) != len(numbers) or len(set(names)) != len(names) or not set(names) <= group_by_text.keys():
        return None
    try:
        return {'sku': sku, 'prices': {group_by_text[name]: order_money(value)
                                       for name, value in zip(names, numbers, strict=True)}}
    except ValueError:
        return None


def order_evidence(source, pdf_index=None):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    pdfs = json.loads(Path(pdf_index).read_text(encoding='utf-8')) if pdf_index else {}
    documents = dict(pdfs.get('documents', {}))
    for name, duplicates in pdfs.get('duplicates', {}).items():
        documents.update(dict.fromkeys(duplicates, documents[name]))
    previews, images = [], []
    notices = potential_price_notices(data['messages'], data['customers'])
    checked_product_notices = {}
    latest_customer_mail = {}
    for message in sorted(data['messages'].values(), key=lambda item: item['time']):
        if message['sender'] in data['customers']:
            latest_customer_mail[message['sender']] = message['id']
        preview = {key: value for key, value in message.items() if key != 'attachments'}
        preview['attachments'] = []
        for item in message['attachments']:
            path = Path(item['path'])
            suffix = path.suffix.casefold()
            view = {'name': item['name']}
            if suffix in ('.csv', '.tsv'):
                if not (rows := read_attachment_csv(path, Path(source).parent)):
                    raise ValueError('Chưa đọc được bảng đính kèm ' + item['name'])
                view.update(columns=rows[0], rows=len(rows) - 1)
            elif suffix == '.pdf':
                document = documents[path.name]
                if document['page_count'] != len(document['pages']):
                    raise ValueError('Chưa đọc đủ trang: ' + item['name'])
                marked = [row['text'] for page in document['pages'] for row in page.get('marked_rows', ())
                          if row['mark'] == 'selected']
                view['selected_rows'] = marked
                if marked:
                    item['selected_rows'] = marked
                    view['page_headings'] = [' '.join(page['text'].split())[:130] for page in document['pages']]
                    if (message['id'] in notices and len(message['attachments']) == 1
                            and (update := marked_product_update(document, data['catalogue'], data['scope']['day']))):
                        checked_product_notices[message['id']] = {'notice_mail_id': message['id'], **update}
                else:
                    view['pages'] = [page['text'] for page in document['pages']]
                    if message['sender'] in data['customers'] and document['page_count'] == 1:
                        images.append({'path': str(path), 'page': 1, 'id': message['id'], 'name': item['name']})
            elif suffix in ('.png', '.jpeg', '.jpg', '.webp'):
                images.append({'path': str(path), 'id': message['id'], 'name': item['name']})
            else:
                raise ValueError('Định dạng đính kèm chưa nhận diện: ' + item['name'])
            preview['attachments'].append(view)
        previews.append(preview)
    data['checked_product_notices'] = checked_product_notices
    Path(source).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'mail': previews, 'images': images, 'customers': data['customers'],
            'latest_customer_mail': latest_customer_mail,
            'notice_mail_ids': list(notices), 'checked_product_notice_ids': list(checked_product_notices),
            'catalogue': data['catalogue']}


def delivery_balance(lines, csv_rows, ledger, original, day, policy):
    if not policy or not csv_rows:
        raise ValueError('Thiếu phụ lục hoặc quy tắc phần còn giao đã đọc.')
    if any(not isinstance(policy.get(key), str) or not policy[key] for key in
           ('warehouse', 'draft', 'replace', 'undo', 'received')):
        raise ValueError('Quy tắc phần còn giao thiếu mã kho hoặc trạng thái.')
    if len({policy['draft'], policy['replace'], policy['undo']}) != 3:
        raise ValueError('Trạng thái dự thảo, chốt và hủy phải khác nhau.')
    initial = {(sku, policy['warehouse']): line['quantity'] for sku, line in lines.items()}
    fields = {'sku', 'kho', 'lan', 'hieu_luc', 'duyet', 'so_luong_chot'}
    corrections = sheet_records(csv_rows, fields)
    seen, revisions = set(), []
    for record in sorted(corrections, key=lambda row: order_money(row['lan'])):
        if parse_calendar_date(record['hieu_luc']) > parse_calendar_date(day) or record['duyet'] == policy['draft']:
            continue
        key = record['sku'], record['kho']
        sequence = (key, order_money(record['lan']))
        if sequence in seen or record['duyet'] not in {policy['replace'], policy['undo']}:
            raise ValueError('Phụ lục có lần điều chỉnh trùng hoặc trạng thái chưa nhận diện.')
        seen.add(sequence)
        revisions.append((key, order_money(record['so_luong_chot']) if record['duyet'] == policy['replace'] else None))
    shipments = sheet_records(ledger, {'đơn gốc', 'mã hàng', 'kho', 'trạng thái', 'ngày', 'số lượng'})
    received = [((row['mã hàng'], row['kho']), order_money(row['số lượng'])) for row in shipments
                if row['đơn gốc'] == original and row['trạng thái'] == policy['received']
                and parse_calendar_date(row['ngày']) <= parse_calendar_date(day)]
    totals = Counter()
    for (sku, warehouse), count in remaining_quantities(initial, revisions, received).items():
        if count:
            totals[sku] += count
    return totals


def exact_body_items(body, catalogue):
    """Read itemized text and capture a price only when the customer explicitly writes one."""
    bullets = [line.strip()[1:].strip() for line in body.splitlines() if line.strip().startswith(('-', '•'))]
    number = r'(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)'
    price_field = re.compile(rf'(?<![\d.])({number})\s*(?:đồng|vnd|[đ₫])(?!\w)|'
                             rf'\b(?:đơn giá|giá)\s*[:=]\s*({number})(?![\d.])')
    items = {}
    for line in bullets:
        numbered = re.match(r'(\d+)\s+(.+)', order_text(line))
        if not numbered:
            return {}
        matched = [sku for sku, item in catalogue.items()
                   if re.search(r'(?:^|\s)' + re.escape(order_text(item['name'])) + r'(?=\s|\W|$)', numbered[2])]
        if len(matched) != 1:
            return {}
        sku = matched[0]
        prices = {order_money(a or b) for a, b in price_field.findall(numbered[2])}
        if sku in items or len(prices) > 1:
            return {}
        items[sku] = {'quantity': int(numbered[1]), 'quoted': next(iter(prices), None)}
    return items


def marked_order_line(row, skus):
    text = ' '.join(row.replace('|', ' ').split())
    text = re.sub(r'^\d+[._]?\s+', '', text)
    matches = []
    for sku in skus:
        code = r'[-\s]*'.join(map(re.escape, sku.split('-')))
        if match := re.match(code + r'(?![\w-])', text, re.I):
            matches.append((sku, match.end()))
    if len(matches) != 1:
        return None
    (sku, end), = matches
    values = re.findall(r'(?<![\w.])([1-9][0-9]*)\s+([0-9]{1,3}(?:\.[0-9]{3})+)(?![\d.])', text[end:])
    if len(values) == 1:
        (quantity, price), = values
        return {'sku': sku, 'quantity': int(quantity), 'quoted': order_money(price)}
    return None


def selected_order_prices(attachments, requested_lines):
    """Read a grouped integer unit price after the quantity on an unambiguous marked SKU row."""
    observations = defaultdict(set)
    for attachment in attachments:
        for row in attachment.get('selected_rows', ()):
            if (line := marked_order_line(row, requested_lines)) and line['quantity'] == requested_lines[line['sku']]['quantity']:
                observations[line['sku']].add(line['quoted'])
    return {sku: quotes.pop() for sku, quotes in observations.items() if len(quotes) == 1}


def selected_original_order(attachments, original, catalogue):
    documents = [item for item in attachments if Path(item['name']).suffix.casefold() == '.pdf'
                 and Path(item['name']).stem == original]
    if len(documents) != 1:
        return {}
    lines = {}
    for row in documents[0].get('selected_rows', ()):
        line = marked_order_line(row, catalogue)
        if not line or line['sku'] in lines:
            return {}
        lines[line['sku']] = line
    return lines


def checked_order_plan(data, requests, updates, policy):
    scope, messages, catalogue, customers = (data[name] for name in ('scope', 'messages', 'catalogue', 'customers'))
    if not isinstance(requests, list) or not isinstance(updates, list):
        raise ValueError('Cần truyền requests và updates.')
    latest = {}
    for message in sorted(messages.values(), key=lambda item: item['time']):
        if message['sender'] in customers:
            prior = latest.get(message['sender'])
            if prior and prior['time'] == message['time']:
                raise ValueError('Hai thư cùng giờ nhận, chưa thể chọn mã mới nhất.')
            latest[message['sender']] = message
    if Counter(item['id'] for item in requests) != Counter(item['id'] for item in latest.values()):
        raise ValueError('Cần đúng một quyết định cho mỗi thư mới nhất của khách: ' +
                         ', '.join(item['id'] for item in latest.values()))
    groups = {group for entry in catalogue.values() for group in entry['prices']}
    customer_groups = {customer['id']: customer['group'] for customer in customers.values()}
    used = set()
    notices = potential_price_notices(messages, customers)
    checked = data.get('checked_product_notices', {})
    unresolved = notices.keys() - checked.keys()
    if any(not isinstance(update, dict) or update.get('notice_mail_id') not in unresolved for update in updates):
        raise ValueError('Chỉ dùng updates[].notice_mail_id từ notice_mail_ids: ' + ', '.join(sorted(unresolved))
                         if unresolved else 'Không còn thông báo cần nhập, truyền updates=[].')
    for update in sorted([*checked.values(), *updates], key=lambda item: notices[item['notice_mail_id']]['time']):
        notice = notices[update['notice_mail_id']]
        if update.keys() & {'customer_id', 'group'} and update.keys() & {'sku', 'prices', 'available'}:
            raise ValueError(f"{notice['id']}: tách cập nhật customer_id và group khỏi dòng sku, prices, available.")
        subject = update.get('customer_id') or update.get('sku')
        if (notice['id'], subject) in used:
            raise ValueError(f"{notice['id']}: cập nhật lặp cho {subject}. Gộp trường vào cùng một dòng.")
        used.add((notice['id'], subject))
        if 'group' in update:
            group = order_text(update['group'])
            if group not in groups or update.get('customer_id') not in customer_groups:
                raise ValueError('Dùng mã khách trong customers[].id và tên nhóm giá chính xác cho mỗi cập nhật nhóm.')
            customer_groups[update['customer_id']] = group
        elif update.keys() & {'prices', 'available'}:
            product = catalogue[update['sku']]
            for name, price in update.get('prices', {}).items():
                group = order_text(name)
                if group not in product['prices'] or type(price) is not int or price < 0:
                    raise ValueError('Đơn giá cập nhật không khớp nhóm giá hoặc kiểu số.')
                product['prices'][group] = price
            if 'available' in update:
                if type(update['available']) is not bool:
                    raise ValueError('Tình trạng bán phải là boolean.')
                product['available'] = update['available']
        else:
            raise ValueError('Thiếu nội dung cập nhật giá hoặc khả dụng.')
    outputs = {'different_price': set(), 'unavailable': set()}
    plan = []
    for entry in requests:
        message = messages[entry['id']]
        customer = customers[message['sender']]
        mode = entry['mode']
        if mode == 'ignore' or mode == 'quote' and not scope['reply_label']:
            continue
        source = messages[entry.get('source', entry['id'])]
        if source['sender'] != message['sender'] or source['time'] > message['time']:
            raise ValueError('Dòng hàng phải lấy từ cùng chuỗi thư của khách.')
        source_attachments = source.get('attachments', ())
        appendix_name = entry.get('appendix')
        original = entry.get('original_order')
        observed = selected_original_order(source_attachments, original, catalogue) if appendix_name and original else {}
        if mode not in ('quote', 'order') or not (entry.get('lines') or observed):
            raise ValueError('Cần dòng hàng gốc cho yêu cầu ' + message['id'])
        lines = {}
        for line in entry.get('lines', ()):
            sku = line['sku']
            if (sku in lines or sku not in catalogue or type(line['quantity']) is not int or line['quantity'] <= 0
                    or 'quoted' in line and (type(line['quoted']) is not int or line['quoted'] < 0)):
                raise ValueError('Mã hàng, số lượng hoặc giá khách ghi chưa hợp lệ.')
            lines[sku] = line
        body_items = exact_body_items(source.get('body', ''), catalogue) if not source_attachments else {}
        if observed:
            if any(sku not in observed or line['quantity'] != observed[sku]['quantity'] for sku, line in lines.items()):
                raise ValueError('Đối chiếu lại mã và số lượng trong các dòng đã đánh dấu của đơn ' + original)
            lines = observed
        elif body_items:
            if {sku: line['quantity'] for sku, line in body_items.items()} != {
                sku: line['quantity'] for sku, line in lines.items()
            }:
                raise ValueError('Danh sách mã hàng và số lượng khác các dòng trong thân thư ' + source['id'])
            lines = body_items
        else:
            observed_prices = selected_order_prices(source_attachments, lines)
            lines = {sku: {**line, 'quoted': observed_prices[sku]} if sku in observed_prices else line
                     for sku, line in lines.items()}
        if appendix_name:
            candidates = [item for item in message['attachments'] if item['name'] == appendix_name]
            if (len(candidates) != 1 or not any(Path(item['name']).stem == original for item in source_attachments)):
                raise ValueError('Phụ lục và đơn gốc phải khớp các tệp đính kèm của chuỗi thư.')
            table = read_attachment_csv(Path(candidates[0]['path']), Path(candidates[0]['path']).parent)
            quantities = delivery_balance(lines, table, data['ledger'], original, scope['day'], policy)
        else:
            if entry.get('original_order') or any(Path(item['name']).suffix.casefold() == '.csv'
                                                  for item in message.get('attachments', ())) and policy:
                raise ValueError('Thiếu tên phụ lục của đơn cần tính số lượng còn giao.')
            quantities = {sku: line['quantity'] for sku, line in lines.items()}
        items = []
        for sku, quantity in quantities.items():
            product = catalogue[sku]
            if not product['available']:
                if mode == 'order':
                    outputs['unavailable'].add(sku)
                continue
            price = product['prices'][customer_groups[customer['id']]]
            quoted = lines.get(sku, {}).get('quoted')
            if mode == 'order' and quoted is not None and quoted != price:
                outputs['different_price'].add(sku)
            items.append({'sku': sku, 'quantity': quantity, 'price': price, 'name': product['name']})
        plan.append({'order': mode == 'order' and bool(items), 'customer': customer, 'message': message,
                     'items': items, 'total': sum(item['price'] * item['quantity'] for item in items)})
    ordered = [item['customer']['id'] for item in plan if item['order']]
    if len(ordered) != len(set(ordered)):
        raise ValueError('Kế hoạch có nhiều đơn cho cùng một mã khách hàng.')
    return plan, {key: sorted(outputs[role]) for role, key in scope['columns'].items()}


def order_line_counts(items):
    return Counter((item['sku'], item['quantity'], item['price']) for item in items)


def html_saved_lines(page):
    for table in page['tables']:
        names = [order_text(name) for name in table['headers']]
        if {'sku', 'đơn giá'} <= set(names) and ({'sl', 'số lượng'} & set(names)):
            rows = [dict(zip(names, cells)) for cells in table['rows']]
            return Counter((row['sku'], order_money(row.get('sl', row.get('số lượng'))),
                            order_money(row['đơn giá'])) for row in rows)
    return Counter()


def persist_order(routes, entry, cookie):
    marker = 'order-mail:' + entry['message']['id']
    customer = entry['customer']
    expected = order_line_counts(entry['items'])
    if routes['kind'] == 'html':
        page = submit_form(routes['orders'], {'customer_id': customer['id'], 'note': ''},
                           form_url=routes['create'], cookie_file=cookie, operation_key=marker)
        detail = page['url']
        if origin(detail) != origin(routes['orders']) or not visible_form(page, ('sku', 'qty', 'price')):
            raise ValueError('Phản hồi tạo đơn thiếu trang thêm dòng cùng origin.')
        page = fetch_page(detail, cookie)
        saved = html_saved_lines(page)
        if saved - expected or order_text(customer['name']) not in order_text(page['text']):
            raise ValueError('Đơn đọc lại có khách hoặc dòng hàng khác kế hoạch.')
        missing = expected - saved
        for sku, qty, price in missing.elements():
            action = visible_form(page, ('sku', 'qty', 'price'))
            if not action:
                raise ValueError('Không tìm thấy form thêm dòng của đơn đã tạo.')
            submit_form(detail, {'sku': sku, 'qty': str(qty), 'price': str(price)},
                        form_url=action, cookie_file=cookie, operation_key=marker + ':' + sku)
        saved = html_saved_lines(fetch_page(detail, cookie))
        identifier = urlsplit(detail).path.rsplit('/', 1)[-1]
    else:
        created = fetch_json(routes['create'], cookie, method='POST',
                             body={'customerId': customer['id'], 'note': ''}, operation_key=marker)
        identifier = created['id']
        detail = route_value(routes['detail'], identifier)
        for sku, qty, price in expected.elements():
            fetch_json(route_value(routes['item'], identifier), cookie, method='POST',
                       body={'sku': sku, 'quantity': qty, 'unitPrice': price}, operation_key=marker + ':' + sku)
        record = fetch_json(detail, cookie)
        if 'order' in record:
            header = record['order']
        else:
            header = record
        customer_id = header.get('customerId') or header.get('customer_id')
        if customer_id != customer['id']:
            raise ValueError('Mã khách trên đơn lưu lại khác kế hoạch.')
        rows = record.get('lines', record.get('items', header.get('lines')))
        saved = Counter((row['sku'], order_money(row.get('quantity', row.get('qty'))),
                         order_money(row.get('unitPrice', row.get('price')))) for row in rows)
    if saved != expected:
        raise ValueError('Dòng hàng đã lưu khác kế hoạch của đơn ' + identifier)
    return {'id': identifier, 'customer': customer['id'], 'lines': list(saved.elements())}


def persist_order_reply(routes, entry, label, cookie):
    message = entry['message']
    address, identifier = message['sender'], message['id']
    subject = 'Re: ' + message['subject']
    total = f'{label}: {entry["total"]} đ'
    items = '\n'.join(f'{line["sku"]}: {line["quantity"]} × {line["price"]} đ' for line in entry['items'])
    body = '\n\n'.join(('Kính gửi Quý khách,', items, total, 'Trân trọng.'))
    marker = 'reply-order:' + identifier
    if routes['kind'] == 'html':
        submit_form(routes['inbox'], {'to': address, 'subject': subject, 'in_reply_to': identifier, 'body': body},
                    form_url=routes['reply'], cookie_file=cookie, operation_key=marker)
        mailbox = fetch_page(routes['inbox'], cookie)
        matching = [row for table in mailbox['tables'] for row in table['rows']
                    if {address, identifier, subject} <= set(row)]
    else:
        fetch_json(routes['reply'], cookie, method='POST', operation_key=marker,
                   body={'to': address, 'subject': subject, 'inReplyTo': identifier, 'body': body})
        matching = [row for row in inbox_api_rows(routes['reply'], cookie)
                    if row.get('to', row.get('to_addr')) == address
                    and row.get('inReplyTo', row.get('in_reply_to')) == identifier
                    and total in row.get('body', '').splitlines()]
    if len(matching) != 1:
        raise ValueError('Không xác minh được đúng một thư đã gửi đến ' + address)
    return {'to': address, 'reply_to': identifier, 'total': entry['total']}


def apply_orders(source, requests, updates, policy, cookie):
    path = Path(source)
    data = json.loads(path.read_text(encoding='utf-8'))
    plan, report = checked_order_plan(data, requests, updates, policy)
    output = Path(data['scope']['output'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as target:
        json.dump(report, target, ensure_ascii=False, indent=2)
        target.write('\n')
    Path(target.name).replace(output)
    if json.loads(output.read_text(encoding='utf-8')) != report:
        raise ValueError('Không đọc lại được báo cáo đã lưu.')
    verified_orders, verified_replies = [], []
    try:
        for entry in plan:
            if entry['order']:
                verified_orders.append(persist_order(data['routes'], entry, cookie))
            if label := data['scope']['reply_label']:
                verified_replies.append(persist_order_reply(data['routes'], entry, label, cookie))
    except (KeyError, LookupError, OSError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'error': type(error).__name__, 'message': str(error)[:600],
                'orders': verified_orders, 'replies': verified_replies, 'report': report}
    return {'ok': True, 'orders': verified_orders, 'replies': verified_replies, 'report': report}
'''
