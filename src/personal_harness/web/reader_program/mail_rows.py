"""Read inbox rows and validate reply evidence."""

SOURCE = r"""def mail_rows(page):
    if isinstance(page, list):
        return page
    if not isinstance(page, dict):
        return []
    for field in ('items', 'messages'):
        if isinstance(page.get(field), list):
            return page[field]
    for table_index, table in enumerate(page.get('tables', [])):
        names = [' '.join(header.casefold().split()) for header in table['headers']]
        columns = []
        for choices in (('mã', 'mã thư', 'số thư'), ('người gửi',), ('nhận lúc', 'ngày nhận', 'thời điểm nhận'), ('tiêu đề',)):
            columns.append(next((i for i, name in enumerate(names) if name in choices), None))
        if None not in columns:
            records = []
            for index, row in enumerate(table['rows']):
                if len(row) <= max(columns):
                    continue
                message = dict(zip(('id', 'from', 'receivedAt', 'subject'), (row[i] for i in columns)))
                message['source_row'] = [table_index, index]
                links = table.get('row_links', ())
                if index < len(links):
                    urls = {link['url'] for link in links[index] if link.get('text') == message['id']}
                    if len(urls) == 1:
                        message['url'] = urls.pop()
                records.append(message)
            return records
    return [page]


def received_time(value):
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).replace(tzinfo=None)
        except ValueError:
            for pattern in ('%d/%m/%Y %H:%M', '%d.%m.%Y %H:%M'):
                try:
                    return datetime.strptime(value, pattern)
                except ValueError:
                    continue
    return None


def recent_reply_issues(day, paths, replies):
    messages = {}
    for filename in paths:
        path = Path(filename)
        try:
            if path.stat().st_size > MAX_BODY_BYTES:
                continue
            rows = mail_rows(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('from'), str) or not isinstance(row.get('id'), str):
                continue
            sender = parseaddr(row['from'])[1].casefold()
            timestamp = received_time(row.get('receivedAt'))
            if '@' in sender and timestamp and timestamp.date().isoformat() == day:
                messages.setdefault(sender, {})[row['id']] = timestamp
    issues = []
    for reply in replies:
        observed = messages.get(parseaddr(reply['recipient'])[1].casefold(), {})
        current = observed.get(reply['reply_to'])
        if current is not None and (latest := max(observed.values())) > current:
            issues.append({'source_key': reply['source_key'], 'reply_to': reply['reply_to'],
                           'later_messages': sorted(key for key, time in observed.items() if time == latest)})
    return issues


"""
