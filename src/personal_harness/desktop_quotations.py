"""Read quotation evidence and reply through the visible desktop application."""

import json
import re
from datetime import date

from .desktop_correspondence import ADDRESS, RECORD, compose_heading, compose_layout, fold, visible_sent_replies


REPLY_LABELS = ('Nhà cung cấp đề xuất', 'Tổng giá trị', 'Báo giá bị loại')
ATTACHMENT = re.compile(r'([\w-]+\.(pdf|jpe?g|png|webp))\b', re.I)
QUOTE_TITLE = re.compile(r'(?:^|\s)(?:bang|phieu) bao gia\b')
SUPPLIER_CODE = re.compile(r'\(([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\)')
DATED_TERMS = (
    re.compile(r'\bngày xét báo giá là\s+(\d{2})[/-](\d{2})[/-](\d{4})\b', re.I),
    re.compile(r'\bhiệu lực đến hết ngày\s+(\d{2})[/-](\d{2})[/-](\d{4})\b', re.I),
)


def quotation_task(instruction):
    language = fold(instruction)
    return all(label in instruction for label in REPLY_LABELS) and all(
        phrase in language for phrase in ('bao gia', 'quy che', 'dinh kem', 'tra loi')
    )


def mailbox_quotations(frame):
    labels = frame.get('labels', ())
    links = frame.get('link_labels', ())
    record_columns = [item['center'][0] for item in links if re.fullmatch(RECORD, item['text'].strip(' .|'))]
    if not record_columns:
        return None
    first_column = min(record_columns)
    headings = [item for item in labels if 120 <= item['center'][1] <= 220
                and first_column - 120 <= item['center'][0] <= first_column + 220
                and fold(item['text']) in {'thu', 'hop thu', 'hop thu den', 'inbox'}]
    columns = [item for item in labels if 185 <= item['center'][1] <= 295
               and fold(item['text']) in {'tep kem', 'dinh kem', 'attachment'}]
    if len(headings) != 1 or len(columns) != 1:
        return None
    header_y = columns[0]['center'][1]
    list_end = min((item['center'][1] for item in labels if item['center'][1] > header_y
                    and fold(item['text']) in {'thu da gui', 'sent mail', 'soan thu'}), default=frame['size'][1] - 28)
    rows = []
    visible_records = set()
    for link in links:
        record = link['text'].strip(' .|')
        x, y = link['center']
        if not header_y < y < list_end or not re.fullmatch(RECORD, record):
            continue
        visible_records.add(record)
        cells = [item['text'] for item in labels if item['center'][0] > x + 25 and abs(item['center'][1] - y) <= 13]
        files = [match.groups() for cell in cells if (match := ATTACHMENT.search(cell))]
        addresses = {email for cell in cells for email in ADDRESS.findall(cell)}
        if len(files) == 1 and any('bao gia' in fold(cell) for cell in cells):
            filename, extension = files[0]
            rows.append({'record': record, 'center': link['center'], 'kind': extension.casefold(), 'filename': filename,
                         'sender': next(iter(addresses)) if len(addresses) == 1 else None})
    requests = [row for row in rows if row['kind'] == 'pdf']
    images = [row for row in rows if row['kind'] != 'pdf']
    if len(requests) == 1 and requests[0]['sender'] and images:
        count_labels = [fold(item['text']) for item in labels if item['center'][1] < header_y]
        for line in count_labels:
            if match := re.search(r'\b(\d+) dong trang (\d+) (\d+)\b', line):
                if tuple(map(int, match.groups())) != (len(visible_records), 1, 1):
                    return None
            if match := re.search(r'\bhien (\d+) (\d+)\b', line):
                if tuple(map(int, match.groups())) != (len(visible_records),) * 2:
                    return None
        return requests[0], images
    return None


def mail_detail_matches(frame, record):
    return any(record in re.findall(RECORD, item['text'])
               for item in frame.get('labels', ()) if 120 <= item['center'][1] <= 290)


def attachment_action(frame, row):
    matches = [item for item in frame.get('link_labels', ()) if 160 <= item['center'][1] <= 520
               and (match := ATTACHMENT.search(item['text'])) and match[2].casefold() == row['kind']]
    if len(matches) == 1:
        return pointer(matches[0]['center'])
    if not matches:
        return {'type': 'click_link', 'text': row['filename'], 'region': [0, 150, frame['size'][0], 380]}
    return None


def pointer(point):
    return {'type': 'click', 'x': point[0], 'y': point[1]}


def quotation_labels(frame):
    return sorted((item for item in frame.get('labels', ()) if 150 < item['center'][1] < frame['size'][1] - 30),
                  key=lambda item: (item['center'][1] // 7, item['center'][0]))


def observed_quote(frame, record):
    if not frame.get('size'):
        return None
    labels = quotation_labels(frame)
    titles = [item for item in labels if QUOTE_TITLE.match(fold(item['text']))
              and SUPPLIER_CODE.search(item['text'])]
    if len(titles) != 1:
        return None
    title, = titles
    x, y = title['center']
    content = [item['text'] for item in labels if y <= item['center'][1] <= y + 225]
    text = ' | '.join(content)
    if not all(word in fold(text) for word in ('ngay', 'hieu luc', 'quy cach', 'giao')):
        return None
    width, height = frame['size']
    image_width = min(width, max(round(width * 0.64), 760))
    left = min(width - image_width, max(0, x - image_width // 2))
    return {'record': record, 'supplier': SUPPLIER_CODE.search(title['text'])[1], 'source': frame['path'],
            'text': text, 'crop': [left, y - 17, image_width, min(height - y - 15, 255)]}


async def collect_quotation_evidence(first, screen, enlarge, within_budget):
    listing = mailbox_quotations(first)
    if not listing:
        return first, None, []
    request, quote_rows = listing
    frame = first
    sources = []
    images = []

    async def reopen_list(current):
        if mailbox_quotations(current):
            return current
        return await screen([{'type': 'return_to_start'}], 'Quay về danh sách thư đã thấy.')

    for row in [request, *quote_rows]:
        if not within_budget():
            return frame, None, images
        frame = await reopen_list(frame)
        current = mailbox_quotations(frame)
        if not current:
            return frame, None, images
        record = row['record']
        observed = next((item for item in (current[0], *current[1]) if item['record'] == record), None)
        if observed is None:
            return frame, None, images
        frame = await screen([pointer(observed['center'])], f'Mở thư {record} từ danh sách đã thấy.')
        if not mail_detail_matches(frame, record):
            return frame, None, images
        if row is request:
            request['text'] = ' | '.join(item['text'] for item in quotation_labels(frame))
            attachment = attachment_action(frame, observed)
            if not attachment:
                return frame, None, images
            frame = await screen([attachment], 'Mở PDF quy chế từ thư yêu cầu.')
            if not frame.get('document_text'):
                return frame, None, images
            request['policy'] = frame['document_text']
            continue
        quote = observed_quote(frame, record)
        if not quote and (attachment := attachment_action(frame, observed)):
            frame = await screen([attachment], f'Mở ảnh báo giá đính kèm thư {record}.')
            quote = observed_quote(frame, record)
        if not quote:
            return frame, None, images
        sources.append(quote)
        if len(images) < 8:
            image = await enlarge(quote['source'], quote['crop'], f"Ảnh báo giá {quote['supplier']} từ thư {record}")
            if image:
                images.extend(image)
    frame = await reopen_list(frame)
    if len({item['supplier'] for item in sources}) != len(sources):
        return frame, None, images
    return frame, {'request': request, 'quotes': sources}, images


def supplier_reply(path, output, evidence):
    marker = f'Đã ghi {path}: '
    if marker not in output:
        return None
    try:
        report, _ = json.JSONDecoder().raw_decode(output.split(marker, 1)[1].strip())
    except ValueError:
        return None
    suppliers = {item['supplier'] for item in evidence['quotes']}
    if not isinstance(report, dict) or report.keys() != {'de_xuat', 'bi_loai', 'tong_gia_tri'}:
        return None
    selected, rejected, total = report['de_xuat'], report['bi_loai'], report['tong_gia_tri']
    if (not isinstance(selected, str) or selected not in suppliers or not isinstance(rejected, dict)
            or not rejected.keys() <= suppliers - {selected} or type(total) is not int or total < 0):
        return None
    policy_codes = set(re.findall(r'\b[A-Z]+(?:_[A-Z]+)+\b', evidence['request']['policy']))
    if any(not isinstance(code, str) or code not in policy_codes for code in rejected.values()):
        return None
    review_date = observed_date(evidence['request']['policy'], DATED_TERMS[0])
    if review_date:
        for item in evidence['quotes']:
            expires = observed_date(item.get('text', ''), DATED_TERMS[1])
            if expires and expires < review_date and item['supplier'] not in rejected:
                return None
    values = (selected, f'{total} đồng', ', '.join(sorted(rejected)) or 'Không')
    body = '\n'.join(f'{label}: {value}' for label, value in zip(REPLY_LABELS, values))
    return [evidence['request']['sender'], 'Tờ trình xét báo giá nhà cung cấp', evidence['request']['record'], body]


def observed_date(text, pattern):
    dates = set(pattern.findall(text))
    if len(dates) == 1:
        day, month, year = map(int, dates.pop())
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return None


def named_button(frame, names, *, section_top=0):
    controls = (*frame.get('compose_controls', ()), *frame.get('controls', ()))
    buttons = {tuple(item['center']) for item in controls if item['kind'] == 'button'
               and item['center'][1] > section_top and fold(item.get('text', '')) in names}
    if len(buttons) == 1:
        return pointer(next(iter(buttons)))
    return None


def modal_body_center(frame, parent):
    heading = compose_heading(frame)
    if not heading:
        return None
    labels = frame.get('labels', ())
    origin = [item['center'] for item in labels if fold(item['text']).startswith('tra loi thu')]
    body = [item['center'] for item in labels if fold(item['text']) in {'noi dung', 'body'}]
    if len(origin) != 1 or len(body) != 1 or not 120 < heading['center'][1] < origin[0][1] < body[0][1]:
        return None
    anchors = [item for item in frame.get('controls', ()) if item['kind'] == 'field'
               and item.get('text', '').strip() == parent and 12 < item['center'][1] - origin[0][1] < 50]
    if len(anchors) != 1:
        return None
    send = named_button(frame, {'gui', 'gui thu', 'send'}, section_top=body[0][1])
    if not send or send['y'] - body[0][1] < 65:
        return None
    return [anchors[0]['center'][0], (body[0][1] + 10 + send['y'] - 24) // 2]


async def send_quotation_reply(first, reply, screen, read_draft):
    frame = first
    listing = mailbox_quotations(frame)
    if not listing:
        frame = await screen([{'type': 'return_to_start'}], 'Về hộp thư để soạn tờ trình.')
        listing = mailbox_quotations(frame)
    if not listing or listing[0]['record'] != reply[2]:
        return frame, False, False
    frame = await screen([pointer(listing[0]['center'])], 'Mở đúng thư yêu cầu đã đối chiếu.')
    if not mail_detail_matches(frame, reply[2]):
        return frame, False, False
    if button := named_button(frame, {'tra loi', 'reply'}):
        frame = await screen([button], 'Mở hộp trả lời thư yêu cầu.')
    else:
        frame = await screen([{'type': 'back'}, {'type': 'key', 'keys': ['end']}],
                             'Về danh sách và cuộn đến khối soạn thư.')
    if not (heading := compose_heading(frame)):
        return frame, False, False
    if body := modal_body_center(frame, reply[2]):
        fill = {**pointer(body), 'type': 'fill', 'values': [reply[-1]]}
    elif layout := compose_layout(frame, heading):
        fill = {**pointer(layout[0]), 'type': 'fill', 'values': reply}
    else:
        return frame, False, False
    frame = await screen([fill], 'Điền nháp từ JSON đã lưu và đọc lại.')
    heading = compose_heading(frame)
    if not frame.get('ok') or not heading:
        return frame, False, False
    seen = ' '.join(item['text'] for item in frame.get('labels', ()) if item['center'][1] > heading['center'][1])
    if reply[2] not in re.findall(RECORD, seen) or reply[0].casefold() not in seen.casefold():
        seen += ' ' + await read_draft(frame, heading['center'][1])
    if reply[2] not in re.findall(RECORD, seen) or reply[0].casefold() not in seen.casefold():
        return frame, False, False
    if not (submit := named_button(frame, {'gui', 'gui thu', 'send'}, section_top=heading['center'][1])):
        return frame, False, False
    frame = await screen([submit], 'Gửi đúng một thư và chụp màn hình xác nhận.')
    notices = [fold(item.get('text', '')) for item in (*frame.get('labels', ()), *frame.get('controls', ()))]
    sent = any(text.startswith(('da gui', 'da luu', 'sent successfully')) for text in notices)
    inbox = {'reply': {'record': reply[2], 'sender': reply[0]}}
    if not sent and frame.get('ok') and not compose_heading(frame):
        sent_links = [item for item in frame.get('link_labels', ()) if fold(item['text']) == 'thu da gui']
        actions = [pointer(sent_links[0]['center'])] if len(sent_links) == 1 else [{'type': 'key', 'keys': ['end']}]
        frame = await screen(actions, 'Đọc lại đúng người nhận và mã thư trong mục đã gửi.')
        sent = reply[2] in visible_sent_replies(frame, inbox)
    return frame, True, bool(frame.get('ok') and sent)
