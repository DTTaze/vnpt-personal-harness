"""Apply a reviewed plan and match selected rows to evidence."""

SOURCE = r'''def stock_movements(index_paths):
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


def apply_reviewed_forms(entries, pages, invoices, mail_labels, rejection_value):
    """Execute a checked report through observed decision and reply forms."""
    prepared, reply_form = {}, None
    records = entries
    has_rejections = any(entry['reason_code'] for entry in records.values())
    for page_url, page in pages.items():
        identifiers = {
            value for label, value in page.get('definitions', ())
            if label.casefold() in {'số phiếu', 'số chứng từ'} and value in records
        }
        for form in page.get('forms', ()):
            if form['method'] != 'POST' or origin(page_url) != origin(form['url']):
                continue
            names = {field['name'] for field in form['fields']
                     if field['type'].casefold() not in {'submit', 'button'}}
            if has_rejections and names == {'nguoi_nhan', 'tieu_de', 'tra_loi', 'noi_dung'}:
                candidate = (page_url, form['url'])
                if reply_form and reply_form != candidate:
                    raise ValueError('Có nhiều form trả lời thư.')
                reply_form = candidate
            if len(identifiers) == 1 and names in ({'ma'}, {'ma', 'ma_ly_do'}):
                identifier, = identifiers
                key = (identifier, 'ma_ly_do' in names)
                candidate = (page_url, form['url'])
                if key in prepared and prepared[key] != candidate:
                    raise ValueError(f'{identifier}: có nhiều form cho một quyết định.')
                prepared[key] = candidate

    if has_rejections and (not reply_form or len(mail_labels) != 3 or not rejection_value):
        raise ValueError('Chưa xác minh được form và nội dung thư trả lời.')
    actions = []
    for identifier, entry in records.items():
        reason = entry['reason_code']
        if (identifier, bool(reason)) not in prepared:
            raise ValueError(f'{identifier}: chưa thấy form phù hợp.')
        page_url, endpoint = prepared[identifier, bool(reason)]
        reply = None
        if reason:
            fields = dict(pages[page_url]['definitions'])
            description = fields.get('Nội dung', '')
            tokens = set(re.findall(r'[\w-]+', description))
            messages = {
                (i['message_url'], i['message_fields'].get('Số thư'),
                 parseaddr(i['message_fields'].get('Từ') or i['message_fields'].get('Người gửi') or '')[1])
                for i in invoices if i['header'].get('sopo') in tokens and i['header'].get('shdon') in tokens
            }
            if len(messages) != 1:
                raise ValueError(f'{identifier}: không ghép được duy nhất thư gốc.')
            mail_url, original_id, recipient = messages.pop()
            if not original_id or '@' not in recipient or origin(mail_url) != origin(reply_form[0]):
                raise ValueError(f'{identifier}: chưa xác minh được địa chỉ hoặc mã thư gốc.')
            subject = f'Phản hồi đối chiếu {identifier}'
            values = (rejection_value, reason, identifier)
            body = '\n'.join(f'{label.rstrip(":")}: {value}' for label, value in zip(mail_labels, values))
            reply = {'nguoi_nhan': recipient, 'tieu_de': subject, 'tra_loi': original_id, 'noi_dung': body}
        actions.append((identifier, entry, page_url, endpoint, reply))

    def state(page):
        fields = dict(page.get('definitions', ()))
        return {'status': fields.get('Tình trạng'), 'reason_code': fields.get('Mã lý do') or None}

    def sent_count(page, reply):
        recipient, subject = reply['nguoi_nhan'], reply['tieu_de']
        return sum(recipient in row and subject in row for table in page['tables']
                   if (table.get('heading', '').strip().casefold() == 'thư đã gửi'
                       or {'người nhận', 'tiêu đề'} <= {label.strip().casefold() for label in table['headers']})
                   for row in table['rows'])

    verified = {}
    for identifier, entry, page_url, endpoint, reply in actions:
        expected = {key: entry[key] for key in ('status', 'reason_code')}
        current = state(fetch_page(page_url))
        if current != expected:
            if current['status'] != 'Chờ duyệt':
                raise ValueError(f'{identifier}: trạng thái đã lưu khác báo cáo.')
            data = {'ma': identifier}
            if entry['reason_code']:
                data['ma_ly_do'] = entry['reason_code']
            submit_checked_form(page_url, data, form_url=endpoint,
                                expected_preview={CONFIRM_FIELD_LABELS[k].capitalize(): v for k, v in data.items()},
                                operation_key=f'review:{identifier}')
            current = state(fetch_page(page_url))
            if current != expected:
                raise ValueError(f'{identifier}: kết quả đọc lại khác báo cáo.')
        verified[identifier] = current
    unverified_replies = []
    for identifier, _, _, _, reply in actions:
        if not reply:
            continue
        mail_page, mail_endpoint = reply_form
        seen = sent_count(fetch_page(mail_page), reply)
        if not seen:
            submit_checked_form(
                mail_page, reply, form_url=mail_endpoint,
                expected_preview={CONFIRM_FIELD_LABELS[k].capitalize(): ' '.join(v.split()) for k, v in reply.items()},
                operation_key=f'reply:{identifier}',
            )
        if sent_count(fetch_page(mail_page), reply) != 1:
            unverified_replies.append(identifier)
    if unverified_replies:
        raise ValueError(f'Cần đọc lại đúng một thư trả lời cho {", ".join(unverified_replies)}.')
    return verified


def apply_reviewed_json_approvals(entries, listing_url, routes):
    """Approve the checked records when the API's approval action was observed."""
    if not entries or any(entry['reason_code'] or entry['status'] != 'Đã duyệt' for entry in entries.values()):
        raise ValueError('Cần xử lý riêng các quyết định có thư trả lời qua API.')
    path = urlsplit(listing_url).path.rstrip('/')
    template = re.compile(re.escape(path) + r'/\$\{[^/{}]+\}/approve\Z')
    if not any(template.fullmatch(route) for route in routes):
        raise ValueError('Chưa thấy endpoint duyệt ở script giao diện.')
    actions = {identifier: listing_url.rstrip('/') + '/' + quote(identifier, safe='') for identifier in entries}
    for identifier, detail in actions.items():
        current = fetch_json(detail)
        if current['id'] != identifier or current['status'] not in {'Chờ duyệt', 'Đã duyệt'} or current['reasonCode']:
            raise ValueError(f'{identifier}: trạng thái hiện tại khác dự kiến.')
    verified = {}
    for identifier, detail in actions.items():
        current = fetch_json(detail)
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
