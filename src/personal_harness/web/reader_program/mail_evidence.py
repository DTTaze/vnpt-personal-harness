"""Save attachment and inbox indexes for reconciliation."""

SOURCE = r'''def read_attachment_csv(path, directory):
    if path.suffix.casefold() not in {'.csv', '.tsv'}:
        return None
    try:
        source = path.resolve(strict=True)
        if source.parent != directory or not source.is_file():
            return None
        with source.open('rb') as stream:
            data = stream.read(16_385)
        if not data or len(data) > 16_384:
            return None
        text = data.decode('utf-8-sig')
        delimiter = '\t' if path.suffix.casefold() == '.tsv' else csv.Sniffer().sniff(text, delimiters=',;\t|').delimiter
        return list(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True))
    except (OSError, UnicodeError, csv.Error):
        return None


def save_web_attachment_index(batch_path, pdf_path, image_records=None, mail_list_path=None):
    """Join saved page-to-file links with the extracted content of their attachments."""
    batch = Path(batch_path).resolve(strict=True)
    records = json.loads(batch.read_text(encoding='utf-8'))
    pdfs = json.loads(Path(pdf_path).read_text(encoding='utf-8'))
    if batch.parent != Path(pdfs['directory']).resolve(strict=True):
        raise ValueError('Chỉ mục trang và PDF phải thuộc cùng lô tải.')
    documents = pdfs['documents']
    aliases = {name: source for source, names in pdfs.get('duplicates', {}).items() for name in names}
    linked = 0
    recognized = 0
    tabular = 0
    image_records = image_records or {}
    for record in records:
        for attachment in record.get('attachments', ()):
            file_path = attachment.get('file_path')
            if not file_path:
                continue
            if image := image_records.get(file_path):
                attachment['image_record'] = image
                recognized += 1
            source_path = Path(file_path)
            if tabular < 8 and (rows := read_attachment_csv(source_path, batch.parent)):
                attachment['table_record'] = {'rows': rows}
                tabular += 1
            filename = source_path.name
            source = aliases.get(filename, filename)
            if source not in documents:
                continue
            document = documents[source]
            attachment['pdf_record'] = {
                'file': source,
                'page_count': document['page_count'],
                'pages': [{key: page[key] for key in ('page', 'source', 'text', 'marked_rows') if key in page}
                          for page in document['pages']],
            }
            linked += 1
    output = batch.with_name('pages-with-pdfs.json')
    rows = ',\n'.join(json.dumps(record, ensure_ascii=False) for record in records)
    output.write_text(f'[\n{rows}\n]\n', encoding='utf-8')
    result = {'path': str(output), 'pages': len(records), 'indexed_attachments': linked,
              'recognized_images': recognized, 'indexed_tables': tabular,
              'format': 'Mảng JSON các trang. Mỗi trang có url và attachments, mỗi tệp có dữ liệu theo định dạng đã đọc.'}
    if mail := save_mail_timeline(mail_list_path, records, output):
        result['mail_timeline'] = mail
    return result


def save_mail_timeline(mail_list_path, scoped_pages, output):
    sources = {page['url']: page for page in scoped_pages if page.get('data_path') or page.get('json_path')}
    details = {}
    for url, source in sources.items():
        if not (filename := source.get('data_path')):
            continue
        try:
            detail = json.loads(Path(filename).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(detail, dict):
            details[url] = detail
    if mail_list_path:
        page = json.loads(Path(mail_list_path).read_text(encoding='utf-8'))
        listing = sources.get(page.get('url'), {}) if isinstance(page, dict) else {}
        rows = mail_rows(page)
    else:
        listing = {}
        rows = []
        for url, detail in details.items():
            fields = {name.casefold(): value for name, value in detail.get('definitions', ())}
            rows.append({'url': url, 'id': fields.get('số thư') or fields.get('mã thư'),
                         'from': fields.get('từ') or fields.get('người gửi'), 'receivedAt': fields.get('nhận lúc'),
                         'subject': fields.get('tiêu đề', '')})
    messages = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('from'), str):
            continue
        source = sources.get(row.get('url'))
        if source is None and listing and row.get('source_row') is not None:
            attachments = [link for link in listing.get('attachments', ()) if row['source_row'] in link.get('source_rows', ())]
            if attachments:
                source = {'url': row.get('url'), 'attachments': attachments}
        if source is None:
            continue
        timestamp = received_time(row.get('receivedAt'))
        address = parseaddr(row.get('from', ''))[1].casefold()
        if timestamp and '@' in address and isinstance(row.get('id'), str):
            message = {**source, 'id': row['id'], 'received_at': timestamp.isoformat(),
                       'subject': row.get('subject', '')}
            if len(blocks := details.get(row.get('url'), {}).get('preformatted', [])) == 1:
                message['body'] = blocks[0]
            messages.setdefault(address, []).append(message)
    if not messages:
        return {}
    for thread in messages.values():
        thread.sort(key=lambda row: row['received_at'])
    timeline = output.with_name('mail-by-sender.json')
    timeline.write_text(json.dumps(messages, ensure_ascii=False), encoding='utf-8')
    evidence = output.with_name('mail-evidence.jsonl')
    marked_preview = write_mail_evidence(evidence, messages)
    result = {'path': str(timeline), 'evidence_path': str(evidence),
              'senders': len(messages), 'messages': sum(map(len, messages.values()))}
    result['latest_by_sender'] = {
        address: {'id': thread[-1]['id'], 'subject': thread[-1]['subject'][:140]}
        for address, thread in messages.items()
    }
    for address, thread in messages.items():
        latest = thread[-1]['received_at']
        tied_ids = [message['id'] for message in thread if message['received_at'] == latest]
        if len(tied_ids) > 1:
            result['latest_by_sender'][address]['tied_ids'] = tied_ids
    if marked_preview:
        result['selected_preview'] = marked_preview
    return result


def write_mail_evidence(path, messages):
    """Keep message bodies and marked attachment rows together in reading order."""
    preview = []
    preview_chars = 0
    with path.open('w', encoding='utf-8') as stream:
        for sender, thread in messages.items():
            for message in thread:
                record = {key: message[key] for key in ('id', 'received_at', 'subject', 'body', 'data_path', 'json_path')
                          if key in message}
                record['sender'] = sender
                record['attachments'] = []
                for attachment in message.get('attachments', ()):
                    evidence = {key: attachment[key] for key in ('filename', 'file_path', 'error') if key in attachment}
                    pdf = attachment.get('pdf_record', {})
                    rows = [{'page': page['page'], 'mark': row['mark'], 'text': row['text']}
                            for page in pdf.get('pages', ()) for row in page.get('marked_rows', ())]
                    if pdf:
                        evidence['page_count'] = pdf['page_count']
                    if image := attachment.get('image_record'):
                        rows.extend({'mark': row['mark'], 'text': row['text']} for row in image.get('marked_rows', ()))
                    if rows:
                        evidence['marked_rows'] = rows
                        selected = ' / '.join(row['text'].strip() for row in rows if row['mark'] == 'selected')
                        if selected:
                            line = f"{record['id']} | {evidence.get('filename', '')} | {selected}"
                            line_chars = len(json.dumps(line, ensure_ascii=False)) + 2
                            if preview_chars + line_chars <= 2_200:
                                preview.append(line)
                                preview_chars += line_chars
                    if table := attachment.get('table_record'):
                        evidence['table_rows'] = table['rows']
                    record['attachments'].append(evidence)
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
    return preview


def read_mail_evidence(path, source_paths):
    selected = set(source_paths) - {None}
    by_path = {}
    with Path(path).open(encoding='utf-8') as stream:
        for line in stream:
            record = json.loads(line)
            source = record.get('data_path') or record.get('json_path')
            if source in selected:
                by_path[source] = record
    return [by_path[source] for source in source_paths if source in by_path]


'''
