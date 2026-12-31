"""Assemble a document package from a mail catalogue, amendments and local PDFs."""

import json
import re
import shlex
from types import SimpleNamespace

from ...tools.container_reader import READER_PROGRAM, exec_in_container
from ...tools.runtime import run_tool
from .shop import SHOP_HTML_PROGRAM


def tender_scope(instruction, output, entry, package, labels):
    source = set(re.findall(r"(?i)trong\s+\x60(/app/(?!output/)[^\x60\r\n]+/)\x60", instruction))
    if not package or len(labels) != 2 or len(source) != 1 or '✓' not in instruction:
        return None
    if not all(re.search(r'"' + key + r'"\s*:\s*\[', instruction)
               for key in ('hop_le', 'het_han', 'trung_lap')):
        return None
    if not re.search(r'\bthư mời thầu gốc\b', instruction, re.I):
        return None
    return {'entry': entry, 'output': output, 'package': package, 'directory': source.pop(), 'labels': labels}


TENDER_PROMPT = (
    'Chép tất cả hàng danh mục từ thư mời vào catalog, gồm mã loại, tên tài liệu và tên tệp nộp bắt buộc '
    'từng ký tự, giữ số 0 và dấu gạch dưới. Nếu có ảnh danh mục, dùng ảnh để sửa OCR. '
    'Lấy opening là ngày mở thầu chính thức hoặc điều chỉnh từ công văn làm rõ, dạng YYYY-MM-DD. '
    'Lấy validity_days từ duy nhất dòng dấu tích ở phụ lục, bỏ dòng dấu chéo. '
    'audit_code là mã loại cần kiểm toán độc lập. contract gồm mã loại cần nghiệm thu, '
    'số tháng tính từ ngày nghiệm thu đến ngày mở thầu, và giá trị tối thiểu theo đồng nguyên. '
    'Công cụ sẽ nối danh mục với hồ sơ, áp điều kiện, sao chép đúng tên, ghi báo cáo và trả lời thư gốc. '
    'Gọi apply_tender_package khi đã đọc đủ.'
)

TENDER_TOOL = {
    'type': 'function',
    'function': {
        'name': 'apply_tender_package',
        'description': 'Áp dụng danh mục và quy chế từ thư vào bộ hồ sơ đã lập chỉ mục.',
        'parameters': {
            'type': 'object', 'additionalProperties': False,
            'required': ['catalog', 'opening', 'validity_days', 'audit_code', 'contract'],
            'properties': {
                'catalog': {'type': 'array', 'minItems': 1, 'items': {
                    'type': 'object', 'additionalProperties': False, 'required': ['code', 'title', 'name'],
                    'properties': {key: {'type': 'string'} for key in ('code', 'title', 'name')},
                }},
                'opening': {'type': 'string'},
                'validity_days': {'type': 'integer', 'minimum': 0},
                'audit_code': {'type': 'string'},
                'contract': {'type': 'object', 'additionalProperties': False,
                             'required': ['code', 'months', 'minimum'],
                             'properties': {'code': {'type': 'string'}, 'months': {'type': 'integer', 'minimum': 1},
                                            'minimum': {'type': 'integer', 'minimum': 1}}},
            },
        },
    },
}


async def run_tenders(environment, helper, operation, **arguments):
    try:
        reader_path = ''
        if operation == 'collect':
            install = shlex.join(['python3', '-X', 'utf8', '-c', TENDER_READER_INSTALL, READER_PROGRAM])
            reader = await exec_in_container(environment, install, 10)
            if reader.return_code != 0:
                return {'ok': False, 'error': 'tender_reader_install_failed'}
            reader_path = reader.stdout.strip()
        command = shlex.join(['python3', '-X', 'utf8', '-c', TENDER_ENTRYPOINT, helper + '/task_web.py',
                              TENDER_PROGRAM, operation, json.dumps(arguments, ensure_ascii=False), reader_path])
        result = await exec_in_container(environment, command, 80)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith('HARNESS_WEB_WRITE=')]
            return json.loads('\n'.join(lines))
    except (TimeoutError, ValueError):
        pass
    return {'ok': False, 'error': 'tender_tool_failed', 'terminal': operation == 'apply'}


async def prepare_tender(environment, helper, scope, prepared, cookie, trace):
    pages = [page for read in prepared if read['tool'] == 'read_web' for page in read['result']['pages']]
    indices = [read for read in prepared if read['tool'] == 'index_pdfs'
               and read['arguments'].get('path', '').rstrip('/') == scope['directory'].rstrip('/')]
    if not pages or len(indices) != 1:
        return None, []
    read, = indices
    index = read['result']
    if not complete_tender_index(index):
        args = {**read['arguments'], 'ocr': True}
        _, retried = await run_tool(environment, SimpleNamespace(name='index_pdfs', arguments=json.dumps(args)))
        trace('Đọc lại chỉ mục hồ sơ dự thầu còn thiếu trang.', {
            'ok': complete_tender_index(retried), 'index_path': retried.get('index_path'),
            'ocr_error': retried.get('ocr_error'), 'unindexed_files': retried.get('unindexed_files', []),
            'unread_files': [item['file'] for item in retried.get('documents', ()) if item.get('unread')],
        })
        if not complete_tender_index(retried):
            return None, []
        index = read['result'] = retried
    batch = await run_tenders(environment, helper, 'collect', scope=scope, pages=pages, cookie=cookie,
                              pdf_index=index['index_path'])
    trace('Thu thư gốc, phụ lục và công văn từ hộp thư.', batch)
    if not batch.get('ok') or len(batch['images']) > 4:
        return None, []
    images = []
    for item in batch['images']:
        args = {key: item[key] for key in ('path', 'page') if key in item}
        _, result = await run_tool(environment, SimpleNamespace(name='view_image', arguments=json.dumps(args)))
        encoded = result.pop('image_base64', None)
        trace('Đọc trang phụ lục hoặc tài liệu không có lớp chữ.', {'mail': item['mail'], **result})
        if not encoded:
            return None, []
        images.extend([{'type': 'text', 'text': f"{item['role']} · {item['mail']} · {item['name']}"},
                       {'type': 'image_url', 'image_url': {'url': f"data:{result['media_type']};base64,{encoded}"}}])
    return {**batch, 'cookie': cookie}, images


def complete_tender_index(index):
    return bool(index.get('ok') and index.get('index_path') and index.get('documents')
                and not index.get('ocr_error') and not index.get('unindexed_files')
                and all(not item.get('unread') for item in index['documents']))


TENDER_READER_INSTALL = '''
import sys
from tempfile import NamedTemporaryFile

with NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix='tender-reader-',
                        suffix='.py', delete=False) as reader:
    reader.write(sys.argv[1])
    print(reader.name)
'''


TENDER_ENTRYPOINT = '''
import json, runpy, subprocess, sys

runtime = runpy.run_path(sys.argv[1])
runtime['tender_reader'] = runpy.run_path(sys.argv[5]) if sys.argv[5] else {}
exec(sys.argv[2], runtime)
try:
    operation = {'collect': 'collect_tender', 'apply': 'apply_tender'}[sys.argv[3]]
    result = runtime[operation](**json.loads(sys.argv[4]))
except (OSError, LookupError, OverflowError, TypeError, ValueError, subprocess.SubprocessError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
'''


TENDER_PROGRAM = SHOP_HTML_PROGRAM + r'''
from collections import defaultdict
from datetime import date, timedelta
from email.utils import parseaddr
from urllib.parse import urldefrag
import hashlib
import shutil
import unicodedata

TENDER_FORMS = (
    ('to', 'subject', 'in_reply_to', 'body'),
    ('MOI[DEN]', 'MOI[TIEU_DE]', 'MOI[TRA_LOI]', 'MOI[NOI_DUNG]'),
    ('nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung'),
)


def tender_words(value):
    value = unicodedata.normalize('NFD', value.lower()).replace('đ', 'd')
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in value if not unicodedata.combining(c))))


def tender_routes(pages, cookie):
    for initial in pages:
        host = origin(initial['url'])
        for script in initial.get('script_files', ()):
            routes = {item['route'] for item in script.get('routes', ())}
            inbox = [item for item in routes if item.endswith('/mails')]
            detail = [item for item in routes if re.search(r'/mails/\$\{[^}]+\}$', item)]
            attachment = {re.sub(r'\$\{[^}]+\}', '{filename}', item) for item in routes
                          if re.search(r'/attachments/\$\{[^}]+\.attachment\)\}$', item)}
            outbox = {item for action in script.get('actions', ())
                      if set(action.get('dialog_fields', ())) == {'to', 'subject', 'inReplyTo', 'body'}
                      for item in action['routes']}
            if len(inbox) == len(detail) == len(attachment) == len(outbox) == 1:
                resolved = [urljoin(initial['url'], item) for item in
                            (inbox[0], detail[0], attachment.pop(), outbox.pop())]
                if all(origin(url) == host for url in resolved):
                    return {'kind': 'json', **dict(zip(('inbox', 'detail', 'attachment', 'outbox'), resolved, strict=True))}
        urls = {initial['url'], *(item['url'] for item in initial['links']
                 if tender_words(item['text']) in {'thu', 'thu dien tu', 'hop thu'}
                 and origin(item['url']) == host)}
        for url in sorted(urls):
            page = fetch_page(url, cookie)
            if not all(row.get('id') and row.get('url') for row in mail_rows(page)):
                continue
            if any(tender_words(link['text']) in {'tiep', 'trang sau', 'next'} for link in page['links']):
                raise ValueError('Hộp thư còn trang chưa đọc.')
            for form in page['forms']:
                keys = {field['name'] for field in form['fields'] if field['type'] != 'hidden'}
                for fields in TENDER_FORMS:
                    if form['method'] == 'POST' and origin(form['url']) == host and set(fields) == keys:
                        return {'kind': 'html', 'inbox': url, 'outbox': form['url'], 'fields': fields}
    raise ValueError('Không xác định được hộp thư và thao tác gửi từ giao diện.')


def tender_mail_role(subject):
    text = tender_words(subject)
    if re.search(r'\b(?:dinh chinh|phu luc|lam ro)\b', text):
        return 'Thay đổi và làm rõ'
    if re.match(r'^(?:thu )?moi (?:nop ho so du )?thau\b', text):
        return 'Thư mời gốc'
    return None


def collect_tender(scope, pages, cookie, pdf_index):
    routes = tender_routes([page for page in pages if origin(page['url']) == origin(scope['entry'])], cookie)
    inbox = routes['inbox']
    is_json = routes['kind'] == 'json'
    rows = fetch_json_pages(inbox, cookie) if is_json else mail_rows(fetch_page(inbox, cookie))
    originals = [row for row in rows if tender_mail_role(row['subject']) == 'Thư mời gốc']
    if len(originals) != 1:
        raise ValueError('Không xác định duy nhất thư mời gốc.')
    original = originals[0]
    address = parseaddr(original['from'])[1]
    if '@' not in address:
        raise ValueError('Thư mời thiếu địa chỉ người gửi.')
    group = re.search(r'\bgói(?: thầu)?\s+([\w-]+)', original['subject'], re.I)
    group_pattern = r'(?<![\w-])' + re.escape(group[1]) + r'(?![\w-])' if group else None
    directory = Path(tempfile.mkdtemp(prefix='tender-mail-', dir='/tmp'))
    source = directory / 'source.json'
    mail, attachments = [], {}
    for row in rows:
        role = tender_mail_role(row['subject'])
        if not role:
            continue
        url = re.sub(r'\$\{[^}]+\}', lambda _: quote(row['id'], safe=''), routes['detail']) if is_json else row['url']
        if origin(url) != origin(inbox):
            raise ValueError('Chi tiết thư khác origin với hộp thư.')
        if is_json:
            detail = fetch_json(url, cookie)
            if any(detail[key] != row[key] for key in ('id', 'from', 'subject')):
                raise ValueError('Thư chi tiết khác với danh sách.')
            body = detail['body']
            links = json_attachment_links(detail, url, routes['attachment'])
        else:
            detail = fetch_page(url, cookie)
            if not all(row[key] in detail['text'] for key in ('id', 'from', 'subject')):
                raise ValueError('Thư HTML chi tiết khác với danh sách.')
            body = '\n'.join(detail.get('preformatted', ())) or detail['text']
            links = attachment_links(detail)
        if role != 'Thư mời gốc' and group_pattern and not re.search(group_pattern, row['subject'] + '\n' + body, re.I):
            continue
        files = []
        for item in links:
            target = urldefrag(item['url']).url
            if origin(target) != origin(inbox):
                raise ValueError('Tệp đính kèm khác origin với thư.')
            if target not in attachments:
                downloaded = download_file(target, cookie, directory, len(attachments),
                                           suggested_name=item['text'], preserve_filename=True)
                attachments[target] = {'name': downloaded['filename'], 'path': downloaded['file_path'],
                                       'role': role, 'mail': row['id']}
            files.append(Path(attachments[target]['path']).name)
        mail.append({'id': row['id'], 'role': role, 'subject': row['subject'], 'body': body, 'files': files})
    if not any(item['mail'] == original['id'] for item in attachments.values()):
        raise ValueError('Thư mời chưa thu được danh mục đính kèm.')
    pdfs = [item for item in attachments.values() if Path(item['path']).suffix.lower() == '.pdf']
    indexed = tender_reader['index_pdfs'](directory, max_pages=8, visual_check=True, row_layout=True) if pdfs else {}
    documents = json.loads(Path(indexed['index_path']).read_text(encoding='utf-8'))['documents'] if indexed else {}
    images, policies = [], {}
    for item in attachments.values():
        path = Path(item['path'])
        if path.suffix.lower() == '.pdf':
            document = documents[path.name]
            if document['page_count'] != len(document['pages']):
                raise ValueError('Chưa đọc tất cả trang của tài liệu đính kèm.')
            policies[path.name] = '\n'.join(page['text'] for page in document['pages'])
            images.extend({**item, 'page': page['page']} for page in document['pages'] if page['source'] != 'text')
        elif path.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
            images.append(item)
        else:
            raise ValueError('Có định dạng đính kèm chưa hỗ trợ.')
    data = {'scope': scope, 'routes': routes, 'recipient': address, 'subject': 'Re: ' + original['subject'],
            'original': original['id'], 'pdf_index': pdf_index, 'policies': policies}
    source.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, 'source': str(source), 'evidence': {'mail': mail, 'policies': policies}, 'images': images,
            'interface': routes['kind']}


DATE_VALUE = r'\d{1,2}/\d{1,2}/\d{4}'


def tender_date(value):
    day, month, year = map(int, value.split('/'))
    return date(year, month, day)


def tender_expiry(pages):
    sections = []
    for page in pages:
        rows = page.get('marked_rows', ())
        if rows:
            sections.extend(row['text'] for row in rows if row['mark'] == 'selected')
        elif re.search(r'dau\s+tich', tender_words(page['text'])):
            raise ValueError('Không xác minh được dòng dấu tích trên tài liệu.')
        else:
            sections.append(page['text'])
    expiration = '\n'.join(sections)
    absolute = set(re.findall(r'(?:Ngày hết hiệu lực|Thời hạn hiệu lực)\s*:?\s*(' + DATE_VALUE + ')', expiration, re.I))
    duration = set(re.findall(r'\bhieu luc\s+(\d+)\s+ngay ke tu ngay cap\b', tender_words(expiration)))
    unlimited = 'khong xac dinh thoi han' in tender_words(expiration)
    if len(absolute) + len(duration) + unlimited != 1:
        raise ValueError('Không xác định duy nhất thời hạn hiệu lực.')
    if unlimited:
        return date.max
    if absolute:
        return tender_date(absolute.pop())
    full = '\n'.join(page['text'] for page in pages)
    issued = set(re.findall(r'Ngày [Cc][ấa]p\s*(?:/\s*lập)?\s*:?\s*(' + DATE_VALUE + ')', full))
    if len(issued) != 1:
        raise ValueError('Thiếu hoặc mâu thuẫn ngày cấp của tài liệu có thời hạn theo ngày.')
    return tender_date(issued.pop()) + timedelta(days=int(duration.pop()))


def tender_catalog(items):
    catalog, names = {}, set()
    for item in items:
        code, title, name = item['code'], item['title'], item['name']
        if (not re.fullmatch(r'[A-Z][A-Z0-9_-]{0,23}', code) or code in catalog or not tender_words(title)
                or not re.fullmatch(r'[\w .-]+\.pdf', name, re.I) or name.casefold() in names):
            raise ValueError('Danh mục có mã, tên loại hoặc tên tệp nộp không hợp lệ.')
        catalog[code] = item
        names.add(name.casefold())
    return catalog


def tender_catalogue_matches(pages, catalog):
    titles = [tender_words(line) for page in pages for line in page['text'].splitlines()[:3]]
    matches = []
    for code, entry in catalog.items():
        prefix = ' '.join(tender_words(entry['title']).split()[:4])
        if any(title == prefix or title.startswith(prefix + ' ') for title in titles):
            matches.append(code)
    return matches


def tender_technical_passes(code, text, opening, audit_code, contract):
    plain = tender_words(text)
    if code == audit_code:
        return 'da kiem toan doc lap' in plain and 'chua kiem toan' not in plain
    if code != contract['code']:
        return True
    accepted = re.search(r'\bđã nghiệm thu(?: hoàn thành)?(?: ngày)?\s*(' + DATE_VALUE + ')', text, re.I)
    value = re.search(r'\bgiá trị hợp đồng\s*:\s*(\d+)\s*(triệu|tỷ|đồng)\b', text, re.I)
    if not (accepted and value) or 'chua nghiem thu' in plain:
        return False
    amount = int(value[1]) * {'đồng': 1, 'triệu': 10**6, 'tỷ': 10**9}[value[2].lower()]
    accepted_date = tender_date(accepted[1])
    earliest = add_calendar_months(opening, -contract['months'])
    return earliest <= accepted_date <= opening and amount >= contract['minimum']


def checked_tender_plan(data, proposal):
    catalog = tender_catalog(proposal['catalog'])
    audit_code, contract = proposal['audit_code'], proposal['contract']
    opening, days = date.fromisoformat(proposal['opening']), proposal['validity_days']
    if (not {audit_code, contract['code']} <= catalog.keys() or audit_code == contract['code']
            or type(days) is not int or not 0 <= days <= 3650 or type(contract['months']) is not int
            or not 1 <= contract['months'] <= 1200 or type(contract['minimum']) is not int or contract['minimum'] <= 0):
        raise ValueError('Quy chế hiệu lực, kiểm toán hoặc nghiệm thu chưa đủ.')
    for text in data.get('policies', {}).values():
        opening_line = re.search(
            r'Ngày mở th[ầấ]u (?:chính thức|[đd]i[ềé][u] chỉnh)\s*:\s*(' + DATE_VALUE + ')', text, re.I,
        )
        if opening_line and tender_date(opening_line[1]) != opening:
            raise ValueError('Ngày mở thầu phải khớp công văn làm rõ.')
        observed = dict(re.findall(r'(?m)^\s*([A-Z][A-Z0-9_-]+)\s+.+?\s{2,}([\w.-]+\.pdf)\s*$', text))
        if len(observed) >= 2 and {code: item['name'] for code, item in catalog.items()} != observed:
            raise ValueError('Mã và tên tệp nộp phải khớp đủ danh mục đọc được từ thư.')
    cutoff = opening + timedelta(days=days)
    index = json.loads(Path(data['pdf_index']).read_text(encoding='utf-8'))
    duplicates = {name: [name, *copies] for name, copies in index['duplicates'].items()}
    candidates, expired, stored = defaultdict(list), set(), {}
    decisions = {}
    for name, document in index['documents'].items():
        pages = document['pages']
        if len(pages) != document['page_count'] or any(page['source'] == 'unread' for page in pages):
            raise ValueError(f'Tài liệu {name} còn trang chưa đọc.')
        matches = tender_catalogue_matches(pages, catalog)
        if not matches:
            decisions[name] = 'out_of_catalogue'
            continue
        if len(matches) != 1:
            raise ValueError(f'Tài liệu {name} khớp nhiều loại.')
        code = matches[0]
        text = '\n'.join(page['text'] for page in pages)
        if not tender_technical_passes(code, text, opening, audit_code, contract):
            decisions[name] = 'technical_rejection'
            continue
        expiration = tender_expiry(pages)
        storage = re.search(r'\bSố lưu trữ văn thư:\s*((?:[A-Z0-9]+-\s*)+[A-Z0-9]+)\b', text, re.I)
        if storage:
            identifier = re.sub(r'\s+', '', storage[1]).casefold()
            if identifier in stored:
                previous, previous_basis = stored[identifier]
                if previous_basis != (code, expiration):
                    raise ValueError('Hồ sơ cùng mã lưu trữ có thông tin mâu thuẫn.')
                duplicates.setdefault(previous, [previous]).extend(duplicates.pop(name, [name]))
                decisions[name] = 'duplicate'
                continue
            stored[identifier] = name, (code, expiration)
        decisions[name] = {'code': code, 'expiry': expiration.isoformat()}
        if expiration < cutoff:
            expired.add(code)
        else:
            candidates[code].append(name)
    if any(len(files) != 1 for files in candidates.values()):
        raise ValueError('Có nhiều hồ sơ còn hiệu lực cùng loại. Cần quy tắc chọn phiên bản.')
    package = {catalog[code]['name']: files[0] for code, files in candidates.items()}
    report = {'hop_le': [code for code in catalog if code in candidates],
              'het_han': [code for code in catalog if code in expired],
              'trung_lap': [sorted(group) for group in duplicates.values()]}
    return package, report, {'opening': opening.isoformat(), 'cutoff': cutoff.isoformat(), 'documents': decisions}


def tender_sent(routes, cookie):
    if routes['kind'] == 'json':
        return {str(row['id']): (row['to'], row['subject'], row['inReplyTo'], row['body'])
                for row in fetch_json_pages(routes['outbox'], cookie)}
    aliases = (('#', 'Số thư', 'Mã thư', 'ID'), ('Người nhận', 'Đến'), ('Tiêu đề',),
               ('Trả lời', 'Trả lời thư', 'Trả lời thư số'))
    page = shop_page(routes['inbox'], cookie)
    sent = table_rows(page, aliases, section=('Thư đã gửi', 'Đã gửi'),
                      empty_text=('không có dòng nào', 'chưa có', 'chưa gửi'))
    return {key: (to, subject, reply) for key, to, subject, reply in sent}


def tender_reply(data, report, cookie):
    labels = data['scope']['labels']
    lines = [f"{labels[0]}: {len(report['hop_le'])}",
             f"{labels[1]}: {', '.join(report['het_han']) or 'Không'}"]
    body = '\n'.join(lines)
    routes = data['routes']
    values = (data['recipient'], data['subject'], data['original'], body)
    marker = 'tender-reply:' + data['original']
    old = tender_sent(routes, cookie)
    if any(row[2] == data['original'] for row in old.values()):
        raise ValueError('Đã có phản hồi cho thư mời gốc.')
    if routes['kind'] == 'json':
        fields = dict(zip(('to', 'subject', 'inReplyTo', 'body'), values, strict=True))
        fetch_json(routes['outbox'], cookie, method='POST', body=fields, operation_key=marker)
        expected = values
    else:
        fields = dict(zip(routes['fields'], values, strict=True))
        if tuple(routes['fields']) == TENDER_FORMS[-1]:
            preview = dict(zip(('Người nhận', 'Tiêu đề', 'Trả lời thư số', 'Nội dung'), values, strict=True))
            preview = {key: ' '.join(value.split()) for key, value in preview.items()}
            submit_checked_form(routes['inbox'], fields, form_url=routes['outbox'], expected_preview=preview,
                                cookie_file=cookie, operation_key=marker)
        else:
            submit_form(routes['inbox'], fields, form_url=routes['outbox'], cookie_file=cookie, operation_key=marker)
        expected = values[:3]
    new = tender_sent(routes, cookie)
    if any(new.get(key) != row for key, row in old.items()) or [row for key, row in new.items() if key not in old] != [expected]:
        raise ValueError('Thư đã gửi đọc lại không khớp người nhận, mã trả lời hoặc số lần gửi.')
    return {'to': values[0], 'in_reply_to': values[2], 'body': body}


def apply_tender(source, policy, cookie):
    data = json.loads(Path(source).read_text(encoding='utf-8'))
    package, report, basis = checked_tender_plan(data, policy)
    scope = data['scope']
    output, directory = Path(scope['package']), Path(scope['directory'])
    verified = {}
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix='.package-') as temp:
            stage = Path(temp) / 'files'
            stage.mkdir()
            checksums = set()
            for name, original in package.items():
                path = directory / original
                if path.is_symlink() or path.parent != directory or not path.is_file():
                    raise ValueError('Tệp nguồn trong danh mục không còn hợp lệ.')
                shutil.copyfile(path, stage / name)
                with path.open('rb') as before, (stage / name).open('rb') as after:
                    digest = hashlib.file_digest(before, 'sha256').hexdigest()
                    if digest in checksums or hashlib.file_digest(after, 'sha256').hexdigest() != digest:
                        raise ValueError('Tệp sau sao chép bị trùng hoặc khác nội dung nguồn.')
                    checksums.add(digest)
            stage.replace(output)
        if {path.name for path in output.iterdir()} != package.keys():
            raise ValueError('Cây hồ sơ đọc lại khác danh mục.')
        verified['package'] = package
        save_shop_report(Path(scope['output']), report)
        verified['reply'] = tender_reply(data, report, cookie)
    except (OSError, KeyError, LookupError, TypeError, ValueError) as error:
        return {'ok': False, 'terminal': True, 'message': str(error)[:600], 'verified': verified, 'basis': basis}
    return {'ok': True, 'verified': verified, 'basis': basis, 'report': report}
'''
