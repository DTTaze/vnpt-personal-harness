"""Read JSON, download attachments and inspect client-side routes."""

SOURCE = r'''def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
    """Read a documented task UI endpoint or send its JSON payload."""
    content, _, _ = request(url, cookie_file, method=method, json_body=body, allow_repeat=allow_repeat,
                            operation_key=operation_key)
    return json.loads(content)


def fetch_json_pages(url, cookie_file=None, *, rows_key='items', next_key='nextOffset', cursor_key='offset',
                     max_pages=200, initial_page=None, max_bytes=None):
    """Read every page of a JSON endpoint with an explicit next cursor."""
    start = urlsplit(url)
    parameters = [(key, value) for key, value in parse_qsl(start.query, keep_blank_values=True) if key != cursor_key]
    visited = set()
    rows = []
    bytes_read = 0
    for page_number in range(max_pages):
        if url in visited:
            raise ValueError('Phân trang lặp lại con trỏ. Kiểm tra tên tham số theo giao diện.')
        visited.add(url)
        response = initial_page if page_number == 0 and initial_page is not None else fetch_json(url, cookie_file)
        batch = response.get(rows_key) if isinstance(response, dict) else None
        if not isinstance(batch, list):
            raise ValueError(f'Phản hồi không chứa danh sách {rows_key}.')
        if max_bytes is not None:
            bytes_read += len(json.dumps(batch, ensure_ascii=False).encode('utf-8'))
            if bytes_read > max_bytes:
                raise ValueError('Lô JSON vượt giới hạn lưu tệp. Dùng bộ lọc của giao diện để giới hạn phạm vi đọc.')
        rows.extend(batch)
        total = response.get('total')
        if type(total) is int and len(rows) == total:
            return rows
        if type(total) is int and len(rows) > total:
            raise ValueError('Phân trang trả dữ liệu lặp hoặc thay đổi tổng số bản ghi.')
        cursor = response.get(next_key)
        if cursor is None:
            if type(total) is int and total != len(rows):
                raise ValueError(f'Đã đọc {len(rows)} trong {total} bản ghi. Kiểm tra tên trường phân trang.')
            return rows
        url = start._replace(query=urlencode([*parameters, (cursor_key, cursor)])).geturl()
    raise ValueError('Đã đạt giới hạn số trang trước khi đọc hết bản ghi.')


def download_file(url, cookie_file, directory, index, *, suggested_name='', preserve_filename=False):
    body, final_url, headers = get(url, cookie_file)
    mime = headers.get_content_type()
    if mime in ('text/html', 'application/xhtml+xml') or not body:
        raise ValueError('URL trả HTML hoặc dữ liệu rỗng. Kiểm tra link và cookie phiên.')
    filename = headers.get_filename() or suggested_name or Path(urlsplit(final_url).path).name
    suffix = Path(filename).suffix.lower()
    if not (1 < len(suffix) <= 10 and suffix[1:].isalnum()):
        suffix = guess_extension(mime) or '.bin'
    if (suffix == '.pdf' or mime == 'application/pdf') and not body.startswith(b'%PDF-'):
        raise ValueError('Tệp tải về không có tiêu đề PDF hợp lệ.')
    if mime == 'application/pdf':
        suffix = '.pdf'
    basename = Path(filename.replace('\\', '/')).name
    path = directory / f'attachment-{index}{suffix}'
    if preserve_filename:
        candidates = [path]
        if (suffix in ATTACHMENT_TYPES and Path(basename).suffix.casefold() == suffix
                and not basename.startswith('.') and re.fullmatch(r'[\w .()\-]{1,180}', basename)):
            candidates.insert(0, directory / basename)
        for candidate in candidates:
            try:
                with candidate.open('xb') as output:
                    output.write(body)
            except FileExistsError:
                continue
            path = candidate
            break
        else:
            with tempfile.NamedTemporaryFile(prefix=f'attachment-{index}-', suffix=suffix, dir=directory,
                                             delete=False) as output:
                output.write(body)
                path = Path(output.name)
    else:
        path.write_bytes(body)
    result = {'url': final_url, 'file_path': str(path), 'content_type': mime, 'bytes': len(body)}
    if filename:
        result['filename'] = basename
    if suffix == '.xml' and (invoice := electronic_invoice(body)) is not None:
        result['invoice'] = invoice
    if suffix in ('.js', '.mjs') or mime in ('application/javascript', 'text/javascript'):
        source = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
        result['routes'] = javascript_routes(source)
        if actions := javascript_actions(source):
            result['actions'] = actions
    return result


def electronic_invoice(body):
    """Read the labeled sections of a Vietnamese electronic invoice, preserving text values."""
    if len(body) > 64_000:
        return None  # Keep the saved XML available for larger invoices.
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return None

    def local_name(tag):
        return tag.rsplit('}', 1)[-1]

    def child(node, name):
        if node is None:
            return None
        return next((element for element in node if local_name(element.tag).casefold() == name), None)

    def leaf_fields(node):
        if node is None:
            return {}
        return {local_name(field.tag).casefold(): (field.text or '').strip() for field in node if not len(field)}

    invoice = root if local_name(root.tag).casefold() == 'dlhdon' else child(root, 'dlhdon')
    header = leaf_fields(child(invoice, 'ttchung'))
    contents = child(invoice, 'ndhdon')
    seller = leaf_fields(child(contents, 'nban'))
    payment = leaf_fields(child(contents, 'ttoan'))
    details = child(contents, 'dshhdvu')
    if not header or not seller or not payment or details is None:
        return None
    return {'header': header, 'seller': seller, 'payment': payment,
            'lines': [leaf_fields(row) for row in details if local_name(row.tag).casefold() == 'hhdvu']}


def javascript_routes(source):
    hints = {}
    for number, line in enumerate(source.splitlines(), 1):
        for match in JAVASCRIPT_ROUTE.finditer(line):
            route = match[2]
            if any(ch.isspace() for ch in route):
                continue
            tail = line[match.end():match.end() + 90]
            method = JAVASCRIPT_METHOD.search(tail)
            hint = {'line': number, 'route': route}
            if method:
                hint['source'] = line[max(0, match.start() - 20):match.end() + method.end()].strip()
            hints.setdefault((route, method[1] if method else None), hint)
            if len(hints) >= 96:
                return list(hints.values())
    return list(hints.values())


def javascript_block(source, start, opener, closer, limit):
    depth = 1
    for token in JAVASCRIPT_CALL_TOKEN.finditer(source, start, min(len(source), start + limit)):
        depth += (token[0] == opener) - (token[0] == closer)
        if not depth:
            return source[start:token.start()]
    return ''


def javascript_json_helpers(source):
    helpers = {}
    seen_names = set()
    for helper in re.finditer(r'\bfunction\s+([\w$]+)\s*\(\s*([\w$]+)\s*,\s*([\w$]+)\s*\)\s*\{', source):
        name, path, body = helper.groups()
        if name in seen_names:
            helpers.pop(name, None)
            continue
        seen_names.add(name)
        code = javascript_block(source, helper.end(), '{', '}', 1800)
        conditional = re.search(rf'\bif\s*\(\s*{re.escape(body)}\s*!==\s*undefined\s*\)\s*\{{([^{{}}]+)\}}', code)
        if not conditional:
            continue
        method = re.search(r"\b([\w$]+)\.method\s*=\s*(['\"])(POST|PUT|PATCH|DELETE)\2", conditional[1])
        if not method:
            continue
        options = re.escape(method[1])
        uses_json = re.search(rf'\b{options}\.body\s*=\s*JSON\.stringify\(\s*{re.escape(body)}\s*\)', conditional[1])
        uses_fetch = re.search(rf'\bfetch\(\s*{re.escape(path)}\s*,\s*{options}\s*\)', code[conditional.end():])
        if uses_json and uses_fetch:
            helpers[name] = (method[3], source.count('\n', 0, helper.start()) + 1)
    return helpers


def javascript_actions(source):
    actions = []
    helpers = javascript_json_helpers(source)
    for match in JAVASCRIPT_DIALOG.finditer(source):
        call = javascript_block(source, match.end(), '(', ')', 3000)
        route_matches = list(JAVASCRIPT_ROUTE.finditer(call))
        if not route_matches:
            continue
        routes = list(dict.fromkeys(route[2] for route in route_matches))
        fields = [field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(call)]
        conditional_fields = []
        context = source[max(0, match.start() - 2200):match.start()]
        if arg := re.match(r'\s*,\s*([\w$]+)\s*,', call):
            identifier = re.escape(arg[1])
            declarations = list(re.finditer(rf'\b(?:const|let|var)\s+{identifier}\s*=\s*\[', context))
            if declarations:
                declaration = declarations[-1]
                array = javascript_block(context, declaration.end(), '[', ']', 900)
                fields.extend(field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(array))
                tail = context[declaration.end() + len(array) + 1:]
                for pushed in re.finditer(rf'\b{identifier}\.push\s*\(', tail):
                    added = javascript_block(tail, pushed.end(), '(', ')', 400)
                    conditional_fields.extend(field[2] for field in JAVASCRIPT_DIALOG_FIELD.finditer(added))
        if not fields:
            continue
        action = {'label': match[2], 'line': source.count('\n', 0, match.start()) + 1,
                  'routes': routes[:6], 'dialog_fields': list(dict.fromkeys(fields))[:16]}
        if conditional_fields:
            action['conditional_dialog_fields'] = list(dict.fromkeys(conditional_fields))[:12]
        writes = []
        for route in route_matches:
            prefix = call[max(0, route.start() - 90):route.start()]
            callee = re.search(r'\b([\w$]+)\s*\(\s*$', prefix)
            suffix = call[route.end():].lstrip()
            if callee and callee[1] in helpers and re.match(r',\s*[^\s)]', suffix):
                method, line = helpers[callee[1]]
                write = {'route': route[2], 'method': method, 'helper_line': line}
                if body := re.match(r',\s*\{([^{}]+)\}\s*\)', suffix):
                    properties = [re.fullmatch(r'\s*([\w$]+)(?:\s*:\s*[\w$.]+)?\s*', part)
                                  for part in body[1].split(',')]
                    if all(properties):
                        write['body_fields'] = [part[1] for part in properties]
                writes.append(write)
        if writes:
            action['json_writes'] = writes[:6]
            bindings = {}
            for template in (write['route'] for write in writes[:6]):
                for name in re.findall(r'\$\{([\w$]+)\}', template):
                    expressions = set(re.findall(rf'\b(?:const|let|var)\s+{re.escape(name)}\s*=\s*([^;\r\n]{{1,120}});',
                                                 context))
                    if len(expressions) == 1:
                        bindings[name] = expressions.pop().strip()
            if bindings:
                action['route_values'] = bindings
        actions.append(action)
        if len(actions) == 30:
            break
    return actions


def attachment_links(page):
    candidates = [(link, None) for link in page['links']]
    candidates.extend((link, [table_index, row_index])
                      for table_index, table in enumerate(page['tables'])
                      for row_index, row in enumerate(table['row_links']) for link in row)
    links = {}
    page_origin = origin(page['url'])
    for link, row in candidates:
        url, label = link['url'], link['text']
        suffix = Path(urlsplit(url).path).suffix.casefold()
        if not (link.get('download') or suffix in ATTACHMENT_TYPES or Path(label).suffix.casefold() in ATTACHMENT_TYPES):
            continue
        try:
            same_origin = origin(url) == page_origin
        except ValueError:
            same_origin = False
        if same_origin:
            attachment = links.setdefault(url, dict(link))
            if row is not None and row not in attachment.setdefault('source_rows', []):
                attachment['source_rows'].append(row)
    return list(links.values())


def json_attachment_links(content, url, template):
    if not isinstance(content, dict):
        return []
    attachments = content.get('attachments', content.get('attachment'))
    items = attachments if isinstance(attachments, list) else [attachments]
    links = {}
    for item in items:
        href = item.get('url') if isinstance(item, dict) else None
        name = item.get('name') if isinstance(item, dict) else item
        if not isinstance(name, str) or '\x00' in name:
            name = ''
        if href is None and name.startswith(('/', 'http://', 'https://')):
            href, name = name, ''
        if not isinstance(href, str) or not href:
            if not template or Path(name).suffix.casefold() not in ATTACHMENT_TYPES or '/' in name or '\\' in name:
                continue
            href = template.replace('{filename}', quote(name, safe=''))
        target = urljoin(url, href)
        try:
            same_origin = origin(target) == origin(url)
        except ValueError:
            same_origin = False
        if same_origin:
            links.setdefault(target, {'url': target, 'text': name})
    return list(links.values())


'''
