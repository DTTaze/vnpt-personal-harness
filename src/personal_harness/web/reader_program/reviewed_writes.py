"""Apply a reviewed plan and match selected rows to evidence."""

SOURCE = r'''from contextlib import contextmanager
from typing import NamedTuple


def stock_movements(index_paths):
    """Flatten receipt and return rows from saved inventory document pages."""
    by_url = {}
    for index_path in index_paths:
        by_url.update(load_web_records(index_path))
    movements = []
    for url, page in by_url.items():
        if not isinstance(page, dict):
            continue
        if (page.get('type') in {'Nhập kho', 'Xuất trả'} and isinstance(page.get('lines'), list)
                and 'orderId' in page and 'id' in page):
            movements.extend({'order': page['orderId'], 'product': row.get('sku'), 'quantity': row.get('quantity'),
                              'kind': page['type'], 'document': page['id'], 'url': url} for row in page['lines'])
            continue
        if not isinstance(page.get('fields'), dict):
            continue
        fields = page['fields']
        kind = fields.get('Loại')
        if kind not in {'Nhập kho', 'Xuất trả'}:
            continue
        for table in page.get('tables', ()):
            headers = table['headers']
            if not {'Mã hàng', 'Số lượng'} <= set(headers):
                continue
            for row in table['rows']:
                values = dict(zip(headers, row))
                movements.append({'order': fields.get('Đơn bán'), 'product': values.get('Mã hàng'),
                                  'quantity': values.get('Số lượng'), 'kind': kind,
                                  'document': fields.get('Số chứng từ'), 'url': url})
    return movements


class ReviewedFormAction(NamedTuple):
    identifier: str
    form: tuple[str, str]
    decision: dict
    reply: dict | None


@contextmanager
def _observe_review_progress():
    verified, replies = {}, []
    try:
        yield verified, replies
    except (OSError, ValueError, LookupError, TypeError) as error:
        if verified:
            decisions = ', '.join(list(verified)[:6])
            mail = ', '.join(replies[:6]) or 'chưa có'
            error.add_note(f'Đã đọc lại {len(verified)} quyết định ({decisions}) và {len(replies)} thư ({mail}).')
        raise


def apply_reviewed_forms(entries, pages, invoices, mail_labels, rejection_value):
    """Apply observed forms and verify every required decision and reply."""
    actions, reply_form = _planned_review_actions(entries, pages, invoices, (mail_labels, rejection_value))
    with _observe_review_progress() as (verified, replies):
        for action in actions:
            verified[action.identifier] = _apply_reviewed_form_decision(action)
        needs_readback = []
        for action in actions:
            if not action.reply:
                continue
            if _send_and_verify_reviewed_reply(action, reply_form):
                replies.append(action.identifier)
            else:
                needs_readback.append(action.identifier)
        if needs_readback:
            raise ValueError(f'Cần đọc lại đúng một thư khớp phản hồi cho {", ".join(needs_readback)}.')
    return verified


def _planned_review_actions(entries, pages, invoices, reply_template):
    mail_labels, rejection_value = reply_template
    rejected = {identifier for identifier, entry in entries.items() if entry['reason_code']}
    decisions, reply_form = _find_review_forms(entries, pages, rejected)
    if rejected and (not reply_form or len(mail_labels) != 3 or not rejection_value):
        raise ValueError('Chưa xác minh được form và nội dung thư trả lời.')
    actions = []
    for identifier, entry in entries.items():
        if not (form := decisions.get((identifier, identifier in rejected))):
            raise ValueError(f'{identifier}: chưa thấy form phù hợp.')
        decision = {key: entry[key] for key in ('status', 'reason_code')}
        reply = None
        if identifier in rejected:
            fields = dict(pages[form[0]]['definitions'])
            recipient, original_id = _review_reply_address(identifier, fields, invoices, reply_form[0])
            values = (rejection_value, decision['reason_code'], identifier)
            body = '\n'.join(f'{label.rstrip(":")}: {value}' for label, value in zip(mail_labels, values, strict=True))
            reply = {'nguoi_nhan': recipient, 'tieu_de': f'Phản hồi đối chiếu {identifier}',
                     'tra_loi': original_id, 'noi_dung': body}
        actions.append(ReviewedFormAction(identifier, form, decision, reply))
    return actions, reply_form


def _find_review_forms(entries, pages, rejected):
    prepared, reply_form = {}, None
    for page_url, page in pages.items():
        identifiers = {
            value for label, value in page.get('definitions', ())
            if label.casefold() in {'số phiếu', 'số chứng từ'} and value in entries
        }
        for form in page.get('forms', ()):
            if form['method'] != 'POST' or origin(page_url) != origin(form['url']):
                continue
            names = {field['name'] for field in form['fields']
                     if field['type'].casefold() not in {'submit', 'button'}}
            candidate = (page_url, form['url'])
            if rejected and names == {'nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung'}:
                if reply_form and reply_form != candidate:
                    raise ValueError('Có nhiều form trả lời thư.')
                reply_form = candidate
            if len(identifiers) == 1 and names in ({'ma'}, {'ma', 'ma_ly_do'}):
                identifier, = identifiers
                key = identifier, 'ma_ly_do' in names
                if key in prepared and prepared[key] != candidate:
                    raise ValueError(f'{identifier}: có nhiều form cho một quyết định.')
                prepared[key] = candidate
    return prepared, reply_form


def _review_reply_address(identifier, fields, invoices, inbox_url):
    tokens = set(re.findall(r'[\w-]+', fields.get('Nội dung', '')))
    messages = {
        (invoice['message_url'], invoice['message_fields'].get('Số thư'),
         parseaddr(invoice['message_fields'].get('Từ') or invoice['message_fields'].get('Người gửi') or '')[1])
        for invoice in invoices if invoice['header'].get('sopo') in tokens and invoice['header'].get('shdon') in tokens
    }
    if len(messages) != 1:
        raise ValueError(f'{identifier}: không ghép được duy nhất thư gốc.')
    mail_url, original_id, recipient = messages.pop()
    if not original_id or '@' not in recipient or origin(mail_url) != origin(inbox_url):
        raise ValueError(f'{identifier}: chưa xác minh được địa chỉ hoặc mã thư gốc.')
    return recipient, original_id


def _apply_reviewed_form_decision(action):
    page_url, endpoint = action.form
    current = _read_reviewed_form_state(page_url)
    if current == action.decision:
        return current
    if current['status'] != 'Chờ duyệt':
        raise ValueError(f'{action.identifier}: trạng thái đã lưu khác báo cáo.')
    data = {'ma': action.identifier}
    if reason := action.decision['reason_code']:
        data['ma_ly_do'] = reason
    submit_checked_form(page_url, data, form_url=endpoint,
                        expected_preview={CONFIRM_FIELD_LABELS[key].capitalize(): value for key, value in data.items()},
                        operation_key=f'review:{action.identifier}')
    current = _read_reviewed_form_state(page_url)
    if current != action.decision:
        raise ValueError(f'{action.identifier}: kết quả đọc lại khác báo cáo.')
    return current


def _read_reviewed_form_state(url):
    fields = dict(fetch_page(url).get('definitions', ()))
    return {'status': fields.get('Tình trạng'), 'reason_code': fields.get('Mã lý do') or None}


def _send_and_verify_reviewed_reply(action, form):
    page, endpoint = form
    reply = action.reply
    existing = _reviewed_reply_matches(fetch_page(page), reply)
    if not existing:
        preview = {CONFIRM_FIELD_LABELS[key].capitalize(): ' '.join(value.split()) for key, value in reply.items()}
        submit_checked_form(page, reply, form_url=endpoint, expected_preview=preview,
                            operation_key=f'reply:{action.identifier}')
        existing = _reviewed_reply_matches(fetch_page(page), reply)
    return existing == [True]


def _reviewed_reply_matches(page, reply):
    candidates = []
    for table in page.get('tables', ()):
        headings = [label.strip().casefold() for label in table['headers']]
        named_outbox = table.get('heading', '').strip().casefold() == 'thư đã gửi'
        if not named_outbox and not {'người nhận', 'tiêu đề'} <= set(headings):
            continue
        columns = {
            key: [index for index, label in enumerate(headings) if label in aliases]
            for key, aliases in _REVIEWED_OUTBOX_COLUMNS.items()
        }
        for row in table['rows']:
            if reply['nguoi_nhan'] in row and reply['tieu_de'] in row:
                candidates.append(_matches_reviewed_mail_columns(row, columns, reply))
    return candidates


def _matches_reviewed_mail_columns(row, columns, reply):
    for key, positions in columns.items():
        if not positions:
            continue
        if len(positions) != 1 or positions[0] >= len(row):
            return False
        if row[positions[0]].split() != reply[key].split():
            return False
    return True


_REVIEWED_OUTBOX_COLUMNS = {
    'nguoi_nhan': {'người nhận', 'đến'},
    'tieu_de': {'tiêu đề'},
    'tra_loi': {'trả lời', 'trả lời thư', 'trả lời thư số', 'mã thư gốc', 'số thư gốc', 'inreplyto'},
    'noi_dung': {'nội dung', 'thân thư', 'body'},
}


def apply_reviewed_json_approvals(entries, listing_url, routes):
    """Approve and verify the checked records through an observed API action."""
    if not entries or any(entry['reason_code'] or entry['status'] != 'Đã duyệt' for entry in entries.values()):
        raise ValueError('Cần xử lý riêng các quyết định có thư trả lời qua API.')
    path = urlsplit(listing_url).path.rstrip('/')
    template = re.compile(re.escape(path) + r'/\$\{[^/{}]+\}/approve\Z')
    if not any(template.fullmatch(route) for route in routes):
        raise ValueError('Chưa thấy endpoint duyệt ở script giao diện.')
    actions = {identifier: listing_url.rstrip('/') + '/' + quote(identifier, safe='') for identifier in entries}
    for identifier, detail in actions.items():
        _read_reviewed_json_record(identifier, detail)

    with _observe_review_progress() as (verified, _):
        for identifier, detail in actions.items():
            current = _read_reviewed_json_record(identifier, detail)
            if current['status'] == 'Chờ duyệt':
                response = fetch_json(detail + '/approve', method='POST', body={},
                                      operation_key=f'review:{identifier}')
                if isinstance(response, dict) and response.get('ok') is False:
                    raise ValueError(f'{identifier}: API từ chối thao tác.')
                current = fetch_json(detail)
            if current['id'] != identifier or current['status'] != 'Đã duyệt' or current['reasonCode'] is not None:
                raise ValueError(f'{identifier}: kết quả đọc lại khác báo cáo.')
            verified[identifier] = {'status': current['status'], 'reason_code': current['reasonCode']}
    return verified


def _read_reviewed_json_record(identifier, detail):
    current = fetch_json(detail)
    if current['id'] != identifier or current['status'] not in {'Chờ duyệt', 'Đã duyệt'} or current['reasonCode']:
        raise ValueError(f'{identifier}: trạng thái hiện tại khác dự kiến.')
    return current

def indexed_selected_rows(index_path, active_label, *, visual_rows=None):
    indexed = json.loads(Path(index_path).read_text(encoding='utf-8'))

    def normalized(text):
        characters = unicodedata.normalize('NFD', text.casefold())
        return ' '.join(''.join(char for char in characters if not unicodedata.combining(char)).split())

    suffix = ' ' + normalized(active_label) if active_label else None
    results = {}
    for filename, document in indexed['documents'].items():
        selected = []
        if visual_rows and filename in visual_rows:
            unread = [page for page in document['pages'] if page['source'] == 'unread']
            transcription = visual_rows[filename]
            if (len(unread) != 1 or not unread[0].get('visual_marks')
                    or len(transcription) != sum(mark['mark'] == 'selected' for mark in unread[0]['visual_marks'])
                    or len(set(transcription)) != len(transcription)):
                raise ValueError(f'{filename}: kiểm số dòng có dấu tích trên trang PDF chưa đọc được.')
            selected.extend({'text': text} for text in transcription)
        for page in document['pages']:
            if rows := page.get('marked_rows'):
                selected.extend(row for row in rows if row['mark'] == 'selected')
            elif suffix:
                for line in page['text'].splitlines():
                    if normalized(line).endswith(suffix):
                        selected.append({'text': line.strip()})
        results[filename] = selected
        for duplicate in indexed.get('duplicates', {}).get(filename, []):
            results[duplicate] = list(selected)
    return results


def selected_pdf_rows(index_path, *, active_label=None):
    """Group visibly selected PDF rows by original filename, with the cropped OCR when available."""
    return {filename: [row.get('row_ocr') or row['text'] for row in rows]
            for filename, rows in indexed_selected_rows(index_path, active_label).items()}


'''
