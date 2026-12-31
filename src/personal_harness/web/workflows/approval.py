"""Review a department's pending requests using the published web interface."""

import json
import re
import shlex
from datetime import date, datetime, timedelta

from ...tools.container_reader import exec_in_container

MONEY = r'(?:\d{1,3}(?:[.,]\d{3})+|\d+)'


def parse_day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value.replace('.', '/'), '%d/%m/%Y').date()


def whole_money(value):
    return int(re.sub(r'[^0-9]', '', value))


def approval_scope(instruction, output):
    if not output or not re.search(r'\b(?:file|tệp|PDF|chứng từ)\s+đính kèm\b', instruction, re.I):
        return None
    if not all(re.search(pattern, instruction, re.I) for pattern in (
        r'\bhồ sơ nhân sự\b', r'\bduyệt\b[^\n.]*\bsố tiền\b', r'\btừ chối\b[^\n.]*\bmã lý do\b',
        r'\bkhông thực hiện thao tác nào khác\b',
    )):
        return None
    scope = re.search(
        r'\b(?:tất cả|mọi)\b[^\n]{1,120}?\bđang\s+(chờ duyệt)\s+của\s+([^*\n]+?)\s*(?:\*\*|(?=\s+trên\s))',
        instruction, re.I,
    )
    if not scope:
        return None
    template = re.search(r'```json\s*({[^`]+})\s*```', instruction)
    if not template:
        return None
    root = template[1]
    total = re.search(r'"(\w+)"\s*:\s*<\s*tổng\s+số tiền\b[^>]*>', root, re.I)
    rejected = re.search(r'"(\w+)"\s*:\s*{\s*"<[^>]+>"\s*:\s*"<mã lý do>"\s*}', root, re.I)
    if not total or not rejected or total[1] == rejected[1] or root.count(':') != 3:
        return None
    return {'department': scope[2].strip(), 'pending': 'Chờ duyệt', 'output': output,
            'total_key': total[1], 'rejected_key': rejected[1]}


def filing_deadlines(documents, records):
    """Compute dates only when a read policy gives an explicit day-count rule."""
    rules = [' '.join(document['lines']).casefold() for document in documents if document.get('lines')]
    matches = [(rule, match) for rule in rules if (match := re.search(
        r'\bchậm nhất\s+(\d{1,3})\s+ngày( làm việc)?\s+sau ngày\b', rule,
    ))]
    if len(matches) != 1:
        return {}
    rule, match = matches[0]
    working = match[2] is not None
    holidays = set()

    if working:
        calendar = re.search(r'thứ hai đến thứ sáu,\s+trừ[^:.]*:\s*((?:\d{2}/\d{2}/\d{4}[,\s]*)+)', rule)
        if not calendar:
            return {}
        try:
            holidays = set(map(parse_day, re.findall(r'\d{2}/\d{2}/\d{4}', calendar[1])))
        except ValueError:
            return {}

    deadlines = {}
    for item in records:
        fields = item['service']
        end = fields.get('tripTo') or fields.get('Đến ngày') or fields.get('Đến')
        filed = fields.get('submittedOn') or fields.get('Ngày nộp')
        if not isinstance(end, str) or not isinstance(filed, str):
            continue
        try:
            due, submitted = parse_day(end), parse_day(filed)
        except ValueError:
            continue
        days = int(match[1])
        while days:
            due += timedelta(days=1)
            if not working or due.weekday() < 5 and due not in holidays:
                days -= 1
        if working and not {due.year, submitted.year} <= {day.year for day in holidays}:
            continue
        deadlines[item['id']] = {'due': due.isoformat(), 'submitted': submitted.isoformat(), 'late': submitted > due}
    return deadlines


def approved_expense_components(text, allowances, lodging, room_claim):
    """Verify the complete claim table before deriving the payable receipt amounts."""
    tables = re.findall(
        rf'^[ \t]*TT[ \t]+Khoản[ \t]+Diễn giải[ \t]+Số tiền[ \t]+Chứng từ kèm theo[^\n]*\n'
        rf'([\s\S]*?)^[ \t]*Tổng đề nghị[ \t]+({MONEY})[ \t]*(?:đồng|đ|VND)?[ \t]*$',
        text, re.I | re.M,
    )
    if len(tables) != 1:
        return None
    table, total = tables[0]
    rows = list(re.finditer(r'^[ \t]*([1-9]\d?)[ \t]{2,}(\S[^\r\n]*)', table, re.M))
    if not 2 <= len(rows) <= 24 or [int(row[1]) for row in rows] != list(range(1, len(rows) + 1)):
        return None
    claimed = 0
    fixed = set()
    travel = []
    for index, row in enumerate(rows):
        end = rows[index + 1].start() if index + 1 < len(rows) else len(table)
        amount = re.search(rf'[ \t]{{2,}}({MONEY})(?:[ \t]+(?:đồng|đ|VND))?[ \t]+'
                           r'(?=hóa đơn\b|vé điện tử\b|không (?:cần|có)\b|thiếu\b)', row[2], re.I)
        if not amount:
            return None
        value = whole_money(amount[1])
        claimed += value
        name = row[2][:amount.start()]
        if re.match(r'phụ cấp lưu\b', name, re.I) and 'allowances' not in fixed:
            fixed.add('allowances')
        elif re.match(r'tiền thuê\b', name, re.I) and 'lodging' not in fixed and value == room_claim:
            fixed.add('lodging')
        elif re.match(r'(?:vé đi lại|vé máy bay|vé tàu|vé xe khách|taxi)[ \t]{2,}', name, re.I):
            proof = ' '.join(table[row.start(2) + amount.end():end].split())
            if re.match(r'(?:không có|thiếu)\s+(?:hóa đơn|vé điện tử)\b', proof, re.I):
                continue
            if re.match(r'(?:hóa đơn(?: GTGT)?|vé điện tử) số [\w./-]*\d[\w./-]*(?=\s|[,;)]|$)', proof, re.I):
                if re.search(r'\b(?:không hợp lệ|đã hủy|không khớp)\b', proof, re.I):
                    return None
                travel.append(value)
            else:
                return None
        else:
            return None
    if fixed == {'allowances', 'lodging'} and claimed == whole_money(total):
        return [allowances, lodging, *travel]
    return None


def reimbursement_checks(documents, records, deadlines):
    """Extract explicit locality rates and job-title caps when the policy exposes that table."""
    checks = {}
    for document in documents:
        lines = document.get('lines', ())
        policy = ' '.join(' '.join(lines).split())
        complete_travel_rule = re.search(
            r'\bđi lại\.\s*Vé máy bay,\s*tàu,\s*xe khách và taxi thanh toán theo hóa đơn hoặc vé điện tử\.\s*'
            r'Khoản không có hóa đơn hoặc vé hợp lệ không được thanh toán\.(?=\s*(?:Điều\s+\d+\.|$))',
            policy, re.I,
        )
        late = re.search(r'\bnộp quá hạn:\s*từ chối toàn bộ[^.]{0,100}?mã lý do\s+([A-Z][A-Z0-9_]+)', policy, re.I)
        priority = re.search(r'\bthứ tự ưu tiên:\s*([A-Z][A-Z0-9_]+)', policy, re.I)
        if late and (priority and priority[1] == late[1] or not priority and len(set(re.findall(r'\b[A-Z]+_[A-Z_]+\b', policy))) == 1):
            for key, deadline in deadlines.items():
                if deadline['late']:
                    checks.setdefault(key, {})['reason'] = late[1]

        regions = re.search(r'\bvùng\s+(\w+)\s+gồm:\s*(.*?)\.\s+Các địa phương khác là vùng\s+(\w+)\b', policy, re.I)
        if not regions or not re.search(r'tính cả ngày đi và ngày về', policy, re.I):
            continue
        rates = {zone.casefold(): whole_money(value) for zone, value in re.findall(
            rf'\bvùng\s+(\w+)\s+({MONEY})\s+đồng/ngày', policy, re.I,
        )}
        matrix = []
        for line in lines:
            cells = re.split(r'\s{2,}', line.strip())
            if cells and cells[0].casefold() == 'chức danh' and len(cells) > 1:
                matrix = [cell.casefold().removeprefix('vùng ') for cell in cells[1:]]
                break
        if set(matrix) != {regions[1].casefold(), regions[3].casefold()} or rates.keys() != set(matrix):
            continue
        caps = {}
        for line in lines:
            cells = re.split(r'\s{2,}', line.strip())
            if len(cells) == len(matrix) + 1 and all(re.fullmatch(MONEY, cell) for cell in cells[1:]):
                for title in cells[0].casefold().split(','):
                    caps[title.strip()] = dict(zip(matrix, map(whole_money, cells[1:]), strict=True))

        zone_places = {place.strip().casefold() for place in regions[2].split(',')}
        for item in records:
            fields = item['service']
            title = fields.get('employeeTitle') or fields.get('Chức danh') or ''
            place = fields.get('destination') or fields.get('Nơi công tác') or fields.get('Nơi đến') or ''
            start = fields.get('tripFrom') or fields.get('Từ ngày') or fields.get('Từ')
            end = fields.get('tripTo') or fields.get('Đến ngày') or fields.get('Đến')
            cap = caps.get(title.strip().casefold())
            rental = re.search(
                rf'^\d+[ \t]{{2,}}Tiền thuê\s+(?:phòng\s+)?(\d+)\s+đêm\s*[×x]\s*({MONEY})[^\n]*'
                r'(?:\n(?!\d+[ \t]{2,}).*)*', item['pdf']['text'], re.I | re.M,
            )
            if not all((place, start, end, cap, rental)):
                continue
            receipt = rental[0].casefold()
            if 'hóa đơn' not in receipt or re.search(r'(?:không có|thiếu)\s+hóa đơn', receipt):
                continue
            try:
                trip_nights = (parse_day(end) - parse_day(start)).days
            except ValueError:
                continue
            nights = int(rental[1])
            if not 0 <= nights <= trip_nights:
                continue
            zone = (regions[1] if place.strip().casefold() in zone_places else regions[3]).casefold()
            allowances = (trip_nights + 1) * rates[zone]
            lodging = nights * min(cap[zone], whole_money(rental[2]))
            check = checks.setdefault(item['id'], {})
            if complete_travel_rule and (full := approved_expense_components(
                item['pdf']['text'], allowances, lodging, nights * whole_money(rental[2]),
            )) is not None:
                check.update(components=full, components_complete=True)
            else:
                check['components'] = [allowances, lodging]
                check.pop('components_complete', None)
    return checks


APPROVAL_TOOL = {
    'type': 'function',
    'function': {
        'name': 'apply_approval_batch',
        'description': (
            'Lưu báo cáo và áp dụng đúng một quyết định cho từng mã thuộc phạm vi đã đọc. '
            'Nếu duyệt, truyền components là các khoản được thanh toán theo quy chế, kiểu số nguyên đồng. '
            'Nếu từ chối, truyền reason là mã lý do. Công cụ cộng tiền, đối chiếu phạm vi và đọc lại từng quyết định.'
        ),
        'parameters': {'type': 'object', 'required': ['entries'], 'additionalProperties': False, 'properties': {
            'entries': {'type': 'array', 'minItems': 1, 'maxItems': 24, 'items': {
                'type': 'object', 'required': ['id'], 'additionalProperties': False, 'properties': {
                    'id': {'type': 'string'}, 'components': {'type': 'array', 'minItems': 1, 'maxItems': 24,
                                                           'items': {'type': 'integer', 'minimum': 0}},
                    'reason': {'type': 'string'},
                },
            }},
        }},
    },
}


async def run_approval(environment, helper, operation, **arguments):
    command = shlex.join(['python3', '-X', 'utf8', '-c', REVIEW_ENTRYPOINT, helper + '/task_web.py',
                          REVIEW_PROGRAM, operation, json.dumps(arguments, ensure_ascii=False)])
    try:
        result = await exec_in_container(environment, command, 65 if operation == 'collect' else 45)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if line.strip() and not line.startswith('HARNESS_WEB_WRITE=')]
            return json.loads('\n'.join(lines))
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'approval_tool_failed'}


REVIEW_ENTRYPOINT = '''
import json, runpy, sys

runtime = runpy.run_path(sys.argv[1])
exec(sys.argv[2], runtime)
try:
    result = runtime[{'collect': 'collect_review', 'apply': 'apply_saved_review'}[sys.argv[3]]](**json.loads(sys.argv[4]))
except (OSError, KeyError, LookupError, TypeError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
'''


REVIEW_PROGRAM = r'''
from concurrent.futures import ThreadPoolExecutor
import subprocess


def label_key(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


APPROVAL_FIELDS = {
    'amount': {'approvedamount', 'approved_amount', 'so_tien_duyet', 'soduyet'},
    'reason': {'reasoncode', 'reason_code', 'ma_ly_do', 'ld'},
    'status': {'status', 'state', 'trang_thai', 'tt'},
    'note': {'note', 'ghi_chu', 'gc'},
}
APPROVAL_LABELS = {
    'status': {'trạng thái', 'tình trạng', 'tt'},
    'department': {'bộ phận', 'phòng ban', 'đơn vị'},
    'amount': {'số tiền duyệt', 'số duyệt', 'số tiền đã duyệt'},
    'reason': {'mã lý do', 'mã ld'},
}
VISIBLE_DECISIONS = ('Chờ duyệt', 'Đã duyệt', 'Từ chối')


def field_role(name, record=None):
    if record is not None and name.endswith(f'[{record}]'):
        name = name[:-(len(record) + 2)]
    return next((role for role, names in APPROVAL_FIELDS.items() if label_key(name) in names), None)


class ReviewParser(PageParser):
    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag in ('span', 'abbr') and self.stack:
            title = dict(attrs).get('title')
            cell = self.stack[-1]['cell']
            if cell is not None and title in VISIBLE_DECISIONS:
                cell.append(title + ' ')

    def end_paragraph(self):
        if self.paragraph is None:
            return
        for part in clean(self.paragraph).split(' · '):
            label, separator, value = part.strip().partition(':')
            if separator and re.fullmatch(r'[\w /()\-]{1,60}', label):
                self.definitions.append([label, value.strip()])
        self.paragraph = None


def review_page(html, url):
    parser = ReviewParser(url, include_hidden=True)
    parser.feed(html)
    parser.close()
    parser.end_paragraph()
    return {'url': url, 'definitions': parser.definitions, 'links': parser.links, 'tables': parser.tables,
            'forms': parser.forms, 'text': clean(parser.text)}


def same_origin(url, candidates):
    return {target for target in candidates if origin(target) == origin(url)}


PAGE_KEYS = {'page', 'page_number', 'trang', 'offset'}


def pagination_links(page):
    current = urlsplit(page['url'])
    def filters(url):
        return sorted((key, value) for key, value in parse_qsl(url.query, keep_blank_values=True) if key not in PAGE_KEYS)

    targets = set()
    for url in same_origin(page['url'], (link['url'] for link in page['links'])):
        target = urlsplit(url)
        if (target.path == current.path and filters(target) == filters(current)
                and any(key in PAGE_KEYS and value.isdecimal() for key, value in parse_qsl(target.query))):
            targets.add(target._replace(fragment='').geturl())
    return targets


def page_identity(url):
    parsed = urlsplit(url)
    query = sorted((key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                   if key not in PAGE_KEYS or value != ('0' if key == 'offset' else '1'))
    return parsed._replace(query=urlencode(query), fragment='').geturl()


def review_listing(page):
    matches = []
    for table in page['tables']:
        columns = [label_key(label) for label in table['headers']]
        indexes = [index for index, label in enumerate(columns) if label in APPROVAL_LABELS['status']]
        if len(indexes) == 1 and any(label in columns for label in ('người đề nghị', 'nhân viên')):
            matches.append((table, indexes[0]))
    return matches[0] if len(matches) == 1 else None


def row_status(page, record, default):
    labels = [field['label'] for form in page['forms'] for field in form['fields']
              if field_role(field['name'], record) == 'status' and field['name'].endswith(f'[{record}]') and field.get('label')]
    if len(labels) == 1:
        return labels[0]
    for status in VISIBLE_DECISIONS:
        if (label_key(default) == label_key(status) or label_key(default).startswith(label_key(status) + ' ')
                or default and re.search(r'(?<!\w)' + re.escape(default) + r'\s+' + status + r'(?!\w)', page['text'], re.I)):
            return status
    return default


def collect_html_listing(entry, cookie, pending):
    visited = {page_identity(entry['url'])}
    records = {}
    remaining = [entry]
    pages_read = 0

    def load(url):
        html, resolved = fetch_html(url, cookie)
        return review_page(html, resolved)

    with ThreadPoolExecutor(max_workers=6) as pool:
        while remaining:
            targets = set()
            for page in remaining:
                listing = review_listing(page)
                if listing is None:
                    raise ValueError('Một trang phân trang có bảng khác danh sách đã quan sát.')
                table, status_index = listing
                pages_read += 1
                targets.update(pagination_links(page))
                for row, links in zip(table['rows'], table['row_links'], strict=True):
                    if len(row) <= status_index:
                        raise ValueError('Hàng thiếu cột trạng thái.')
                    if label_key(row_status(page, row[0], row[status_index])) != label_key(pending):
                        continue
                    choices = same_origin(page['url'], (link['url'] for link in links if link['text'] == row[0]))
                    if len(choices) != 1:
                        raise ValueError('Hàng đang chờ thiếu liên kết chi tiết duy nhất.')
                    candidate = {'url': choices.pop(), 'kind': 'html', 'listing_url': page['url'],
                                 'listing': dict(zip(table['headers'], row))}
                    if records.setdefault(row[0], candidate) != candidate:
                        raise ValueError('Danh sách có mã đang chờ xuất hiện với dữ liệu khác nhau.')
            next_pages = {page_identity(url): url for url in sorted(targets) if page_identity(url) not in visited}
            visited.update(next_pages)
            if len(visited) > 64:
                raise ValueError('Danh sách vượt 64 trang HTML.')
            remaining = list(pool.map(load, next_pages.values()))
    return records, pages_read


def route_template(route, key):
    return re.sub(r'\$\{[^{}]+\}', '{' + key + '}', route)


def json_review_routes(pages):
    routes = set()
    by_collection = {}
    for page in pages:
        for script in page.get('script_files', ()):
            routes.update(route_template(item['route'], 'id') for item in script.get('routes', ()))
            for action in script.get('actions', ()):
                fields = {field_role(name): name for name in action['dialog_fields']}
                label = label_key(action['label'])
                kind = 'approve' if label.startswith('duyệt ') and 'amount' in fields else (
                    'reject' if label.startswith('từ chối ') and 'reason' in fields else None)
                if not kind or None in fields or len(action['routes']) != 1:
                    continue
                route = route_template(action['routes'][0], 'id')
                match = re.fullmatch(r'(/(?:[\w.-]+/)*[\w.-]+)/\{id\}/[\w.-]+', route)
                if match:
                    action_fields = {'route': route, 'value': fields['amount' if kind == 'approve' else 'reason']}
                    if 'note' in fields:
                        action_fields['note'] = fields['note']
                    by_collection.setdefault(match[1], {})[kind] = action_fields
    collections = [(route, actions) for route, actions in by_collection.items()
                   if actions.keys() == {'approve', 'reject'} and {route, route + '/{id}'} <= routes]
    attachments = [route.replace('{id}', '{filename}') for route in sorted(routes)
                   if re.fullmatch(r'/(?:[\w.-]+/)*(?:attachments|files)/\{id\}', route)]
    if len(collections) != 1 or len(attachments) != 1:
        raise ValueError('Không xác định duy nhất danh sách, chi tiết, thao tác và tệp trong mã giao diện.')
    return *collections[0], attachments[0]


def collect_json_listing(entry, pages, cookie, pending):
    route, actions, attachment = json_review_routes(pages)
    listing = urljoin(entry['url'], route)
    rows = fetch_json_pages(listing, cookie, max_pages=100)
    ids = [row['id'] for row in rows]
    if len(set(ids)) != len(ids) or any(not isinstance(key, str) or not key for key in ids):
        raise ValueError('Mã trong danh sách JSON bị thiếu hoặc trùng.')
    records = {row['id']: {'url': listing + '/' + quote(row['id'], safe=''), 'kind': 'json'}
               for row in rows if label_key(row['status']) == label_key(pending)}
    return records, actions, attachment, len(rows)


def amount_value(value):
    if type(value) is int:
        return value
    if isinstance(value, str):
        value = re.sub(r'\s*(?:đồng|VND|đ|₫)\s*$', '', value.strip(), flags=re.I)
        if re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:[., ][0-9]{3})+)', value):
            return int(re.sub(r'[^0-9]', '', value))
    return None


def state_fields(definitions):
    state = {}
    for label, value in definitions:
        for role, aliases in APPROVAL_LABELS.items():
            if label_key(label) in aliases and state.setdefault(role, value) != value:
                raise ValueError(f'Chi tiết hiển thị hai giá trị khác nhau cho {label}.')
    return state


def read_record(key, record, cookie):
    if record['kind'] == 'json':
        data = fetch_json(record['url'], cookie)
        if data['id'] != key:
            raise ValueError(f'Chi tiết trả về mã khác {key}.')
        return data, {'department': data['department'], 'status': data['status'],
                      'amount': amount_value(data.get('approvedAmount')), 'reason': data.get('reasonCode')}
    html, url = fetch_html(record['url'], cookie)
    page = review_page(html, url)
    if url != record['url'] or not re.search(r'(?<![\w-])' + re.escape(key) + r'(?![\w-])', page['text']):
        raise ValueError(f'Chi tiết của {key} đổi URL hoặc thiếu mã bản ghi.')
    state = state_fields(page['definitions'])
    for table in page['tables']:
        if len(table['rows']) == 1 and table['headers'] and label_key(table['headers'][0]) in APPROVAL_LABELS['status']:
            state.update(state_fields(zip(table['headers'], table['rows'][0])))
    status = row_status(page, key, state.get('status', ''))
    if (status not in VISIBLE_DECISIONS or status == 'Đã duyệt' and amount_value(state.get('amount')) is None
            or status == 'Từ chối' and not state.get('reason')):
        if record.get('listing_url') and origin(record['listing_url']) == origin(url):
            listing_html, listing_url = fetch_html(record['listing_url'], cookie)
            listing_page = review_page(listing_html, listing_url)
            if listing := review_listing(listing_page):
                table, column = listing
                matches = [row for row in table['rows'] if row[0] == key and len(row) > column]
                if len(matches) == 1:
                    state.update(state_fields(zip(table['headers'], matches[0])))
                    status = row_status(listing_page, key, matches[0][column])
    state.update(status=status, amount=amount_value(state.get('amount')))
    return page, state


def review_pdf(url, cookie, directory, number):
    path = download_file(url, cookie, directory, number, preserve_filename=True)['file_path']
    output = subprocess.run(['pdftotext', '-layout', '-enc', 'UTF-8', path, '-'], check=True, timeout=12,
                            capture_output=True, text=True, encoding='utf-8').stdout
    output = '\n'.join(re.sub(r' {2,}', '  ', line.strip()) for line in output.splitlines() if line.strip())
    if not output or len(output) > 5500:
        raise ValueError('PDF đính kèm thiếu lớp chữ hoặc quá dài để đối chiếu trọn vẹn.')
    return {'path': path, 'text': output}


def collect_review(scope, pages, cookie):
    entry = pages[0]
    listings = [entry for entry in pages if entry.get('data_path') and review_listing(
        json.loads(Path(entry['data_path']).read_text(encoding='utf-8')))]
    directory = Path(tempfile.mkdtemp(prefix='harness-approval-', dir='/tmp'))
    actions = None
    if listings:
        path = Path(listings[0]['html_path'])
        entry = review_page(path.read_text(encoding='utf-8'), listings[0]['url'])
        pending, scanned = collect_html_listing(entry, cookie, scope['pending'])
    elif any(page.get('script_files') for page in pages):
        pending, actions, attachment, scanned = collect_json_listing(entry, pages, cookie, scope['pending'])
    else:
        raise ValueError('Không tìm thấy bảng hoặc API danh sách theo giao diện đã đọc.')
    if not 1 <= len(pending) <= 48:
        raise ValueError('Tập đang chờ trống hoặc quá lớn cho một lô duyệt.')

    def scoped(item):
        key, record = item
        page, state = read_record(key, record, cookie)
        if label_key(state['status']) != label_key(scope['pending']):
            raise ValueError(f'Trạng thái danh sách và chi tiết không khớp ở {key}.')
        if label_key(state['department']) != label_key(scope['department']):
            return None
        if actions:
            links = json_attachment_links(page, record['url'], attachment)
            fields = {name: value for name, value in page.items() if name not in ('note', 'items', 'lines')}
        else:
            links = attachment_links(page)
            fields = {**record['listing'], **dict(page['definitions'])}
        pdfs = [link['url'] for link in links if urlsplit(link['url']).path.casefold().endswith('.pdf')
                or link['text'].casefold().endswith('.pdf')]
        if len(pdfs) != 1:
            raise ValueError(f'Cần đúng một PDF đính kèm cho {key}.')
        return key, record, fields, pdfs[0]

    with ThreadPoolExecutor(max_workers=6) as pool:
        scoped_records = [item for item in pool.map(scoped, pending.items()) if item is not None]
    if not 1 <= len(scoped_records) <= 24:
        raise ValueError('Phạm vi bộ phận trống hoặc vượt 24 mục.')
    evidence = [{'id': key, 'service': fields, 'pdf': review_pdf(url, cookie, directory, number)}
                for number, (key, _, fields, url) in enumerate(scoped_records, 1)]
    if sum(len(item['pdf']['text']) for item in evidence) > 22_000:
        raise ValueError('Tổng lớp chữ PDF vượt ngữ cảnh của một lô.')
    records = {key: record for key, record, _, _ in scoped_records}
    saved = directory / 'review.json'
    saved.write_text(json.dumps({'scope': scope, 'records': records, 'actions': actions}, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'review_path': str(saved), 'listing_read': scanned,
            'interface': 'json' if actions else 'html', 'pending_count': len(pending), 'records': evidence}


def review_plan(entries, records, scope, checks=None):
    if not isinstance(entries, list) or len(entries) != len(records):
        raise ValueError('Cần đúng một quyết định cho mỗi mã thuộc phạm vi.')
    decisions = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
            raise ValueError('Mỗi quyết định phải có mã dạng chuỗi.')
        key = entry['id']
        if key in decisions or key not in records:
            raise ValueError(f'Mã {key} ngoài phạm vi hoặc bị lặp.')
        check = (checks or {}).get(key, {})
        if check.get('reason') and entry.get('reason') != check['reason']:
            raise ValueError(f"{key} phải ghi mã ưu tiên {check['reason']} theo quy chế nộp quá hạn.")
        if entry.keys() == {'id', 'components'} and isinstance(entry['components'], list) and 1 <= len(entry['components']) <= 24:
            if all(type(item) is int and 0 <= item <= 10**15 for item in entry['components']):
                if check.get('components_complete'):
                    if entry['components'] != check['components']:
                        raise ValueError(f"Các khoản đủ điều kiện của {key} là {check['components']}.")
                elif check.get('components') and entry['components'][:2] != check['components']:
                    raise ValueError(f"Hai khoản đầu của {key} phải là phụ cấp và tiền phòng đã tính {check['components']}.")
                decisions[key] = sum(entry['components'])
                continue
        if entry.keys() == {'id', 'reason'} and isinstance(entry['reason'], str) and re.fullmatch(r'[A-Z0-9_]{1,64}', entry['reason']):
            decisions[key] = entry['reason']
            continue
        raise ValueError(f'Cần một mã lý do hoặc các khoản nguyên đồng hợp lệ cho {key}.')
    report = {scope['total_key']: sum(value for value in decisions.values() if type(value) is int),
              scope['rejected_key']: {key: value for key, value in decisions.items() if isinstance(value, str)}}
    return decisions, report


def html_submission(page, key, decision):
    approved = type(decision) is int
    role = 'amount' if approved else 'reason'
    choices = []
    for form in page['forms']:
        if form['method'] != 'POST' or origin(form['url']) != origin(page['url']):
            continue
        fields = {field_role(field['name'], key): field for field in form['fields'] if field['type'] != 'hidden'}
        if role not in fields:
            continue
        value_field = fields[role]['name']
        bound = (value_field.endswith(f'[{key}]') or key in urlsplit(form['url']).path.split('/')
                 or any(value == key for _, value in form['hidden']))
        if not bound:
            continue
        data = {value_field: str(decision)}
        if 'note' in fields:
            data[fields['note']['name']] = ''
        if 'status' in fields:
            status = fields['status']
            wanted = 'đã duyệt' if approved else 'từ chối'
            options = [item['value'] for item in status.get('options', ()) if not item.get('disabled') and (
                label_key(item['text']) == wanted or re.search(
                    r'(?<!\w)' + re.escape(item['value']) + r'\s+' + wanted + r'(?!\w)', page['text'], re.I))]
            if len(options) != 1 or not status['name'].endswith(f'[{key}]'):
                continue
            data[status['name']] = options[0]
            other = fields.get('reason' if approved else 'amount')
            if other and other['name'].endswith(f'[{key}]'):
                data[other['name']] = ''
        choices.append((form, data))
    if len(choices) != 1:
        raise ValueError(f'Không có form duy nhất với thao tác gắn đúng mã {key}.')
    return choices[0]


def send_html(page, form, data, cookie, operation):
    response = submit_form(page['url'], data, form_url=form['url'], cookie_file=cookie,
                           capture_forms=True, operation_key=operation)
    if confirmation := response.get('confirmation'):
        captured = json.loads(Path(confirmation['captured_page']).read_text(encoding='utf-8'))
        parsed = review_page(captured['html'], captured['url'])
        forms = [candidate for candidate in parsed['forms'] if candidate['method'] == 'POST']
        expected = dict(form['hidden']) | data
        if len(forms) != 1 or forms[0]['url'] != form['url']:
            raise ValueError('Form xác nhận đổi đích hoặc không duy nhất.')
        hidden = dict(forms[0]['hidden'])
        extra = hidden.keys() - expected.keys()
        if (not expected.items() <= hidden.items() or len(hidden) != len(forms[0]['hidden'])
                or len(extra) > 1 or any(label_key(name) not in {'confirm', 'xac_nhan', 'confirmed'}
                                       or hidden[name] not in {'1', 'true'} for name in extra)):
            raise ValueError('Trường ẩn của xác nhận không khớp các giá trị chọn trước.')
        submit_form(response['url'], confirmation['fields'], form_url=form['url'], cookie_file=cookie,
                    captured_page=confirmation['captured_page'], operation_key=operation + ':confirm')


def decision_matches(state, decision):
    if type(decision) is int:
        return label_key(state['status']) == 'đã duyệt' and state.get('amount') == decision
    return label_key(state['status']) == 'từ chối' and state.get('reason') == decision


def execute_review(scope, records, actions, entries, cookie, checks=None):
    decisions, report = review_plan(entries, records, scope, checks)
    ready = {}
    verified = {}
    for key, decision in decisions.items():
        page, state = read_record(key, records[key], cookie)
        if label_key(state['department']) != label_key(scope['department']):
            raise ValueError(f'Bộ phận của {key} không còn trong phạm vi.')
        if decision_matches(state, decision):
            verified[key] = decision
        elif label_key(state['status']) != label_key(scope['pending']):
            return {'ok': False, 'terminal': state['status'] in VISIBLE_DECISIONS,
                    'message': f'{key} không còn chờ duyệt và trạng thái đã lưu khác kế hoạch.', 'state': state}
        elif actions:
            action = actions['approve' if type(decision) is int else 'reject']
            url = urljoin(records[key]['url'], action['route'].replace('{id}', quote(key, safe='')))
            if origin(url) != origin(records[key]['url']):
                raise ValueError('Thao tác JSON phải cùng origin với chi tiết.')
            body = {action['value']: decision}
            if action.get('note'):
                body[action['note']] = ''
            ready[key] = (url, body)
        else:
            form, data = html_submission(page, key, decision)
            ready[key] = (page, form, data)

    output = Path(scope['output'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / output.name
        staged.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        staged.replace(output)
    if json.loads(output.read_text(encoding='utf-8')) != report:
        raise ValueError('Không mở lại được báo cáo vừa lưu.')

    for key, data in ready.items():
        decision = decisions[key]
        operation = 'review:' + hashlib.sha256(records[key]['url'].encode()).hexdigest()
        if actions:
            url, body = data
            fetch_json(url, cookie, method='POST', body=body, operation_key=operation)
        else:
            send_html(*data, cookie, operation)
        _, state = read_record(key, records[key], cookie)
        if not decision_matches(state, decision):
            return {'ok': False, 'message': f'{key} chưa lưu đúng quyết định.', 'verified': verified,
                    'terminal': state['status'] in VISIBLE_DECISIONS[1:], 'state': state,
                    'report': report, 'output': str(output)}
        verified[key] = decision
    return {'ok': True, 'verified': verified, 'report': report, 'output': str(output)}


def apply_saved_review(review_path, entries, cookie, checks=None):
    saved = json.loads(Path(review_path).read_text(encoding='utf-8'))
    return execute_review(**saved, entries=entries, cookie=cookie, checks=checks)
'''
