"""Collect page evidence and prepare a compact summary."""

SOURCE = r"""def summarize_table(index, table):
    rows = table['rows']
    shown = 8 if len(rows) <= 8 and len(table['headers']) <= 10 else 2
    summary = {'index': index, 'headers': [value[:120] for value in table['headers'][:16]],
               'row_count': table['row_count'],
               'sample_rows': [[value[:110] for value in row[:16]] for row in rows[:shown]],
               'first_row_links': table['row_links'][0][:3] if rows else [],
               'sample_row_links': [links[:3] for links in table['row_links'][:shown]]}
    if table.get('heading'):
        summary['heading'] = table['heading'][:120]
    return summary


def summarize(page, path, html_path):
    summary = {
        'url': page['url'], 'data_path': str(path), 'html_path': str(html_path), 'text': page['text'][:1000],
        'links': [{'url': link['url'][:250], 'text': link['text'][:100]} for link in page['links'][:12]],
        'scripts': [url[:250] for url in page['scripts'][:8]],
        'forms': [{**form, 'fields': form['fields'][:16]} for form in page['forms'][:6]],
        'tables': [summarize_table(index, table) for index, table in enumerate(page['tables'][:6])],
    }
    if page.get('attachments'):
        summary['attachments'] = page['attachments']
    if page.get('definitions'):
        summary['definitions'] = [[label[:120], value[:250]] for label, value in page['definitions'][:16]]
    if page.get('listing_rows'):
        summary['listing_rows'] = page['listing_rows'][:2]
    return summary


def read_pages(urls, cookie_file=None, directory=None, download=False, inspect_scripts=False, download_attachments=False,
               compact_batch=False, attachment_template=None, listing_rows=None, inherit_listing_fields=False,
               pagination=None, receipt_sources=()):
    if cookie_file and len({origin(url) for url in urls}) != 1:
        raise ValueError('Nhóm URL có cookie_file phải cùng origin.')
    if attachment_template:
        for url in urls:
            target = urljoin(url, attachment_template.replace('{filename}', 'attachment.pdf'))
            if origin(target) != origin(url):
                raise ValueError('Mẫu URL tải tệp phải cùng origin với trang chứa tệp.')
    directory = Path(directory) if directory is not None else Path(tempfile.mkdtemp(prefix='harness-web-'))
    directory.mkdir(parents=True, exist_ok=True)
    pages = []
    index_rows = []
    script_urls = set()
    attachment_files = {}
    attachment_reads = 0
    receipt_plans, receipt_rejections = [], []
    compact_batch = compact_batch or download_attachments and len(urls) > 8
    index_batch = not download and (len(urls) > 1 or download_attachments)

    def download_links(links):
        nonlocal attachment_reads
        for link in links:
            target = urlsplit(link['url'])._replace(fragment='').geturl()
            if target in attachment_files:
                link.update(attachment_files[target])
                continue
            if attachment_reads >= 32:
                link['error'] = 'Đã đạt giới hạn tải 32 tệp mỗi lô.'
                continue
            attachment_reads += 1
            try:
                downloaded = download_file(target, cookie_file, directory, f'linked-{attachment_reads}',
                                           suggested_name=link['text'], preserve_filename=True)
            except (OSError, ValueError, LookupError) as error:
                link['error'] = str(error)[:250]
            else:
                attachment_files[target] = downloaded
                link.update(downloaded)

    for index, url in enumerate(urls, 1):
        try:
            if download:
                pages.append(download_file(url, cookie_file, directory, index))
            else:
                body, final_url, headers = get(url, cookie_file)
                mime = headers.get_content_type()
                if mime == 'application/json' or mime.endswith('+json'):
                    content = json.loads(body)
                    path = directory / f'page-{index}.json'
                    path.write_text(json.dumps(content, ensure_ascii=False), encoding='utf-8')
                    if receipt_sources and isinstance(content, dict) and 'lines' in content:
                        plans, rejected = receipt_decisions_from_transcriptions(receipt_sources, [{**content, 'url': final_url}])
                        receipt_plans.extend(plans)
                        receipt_rejections.extend(rejected)
                    if isinstance(content, dict):
                        preview = {key: (value[:2] if isinstance(value, list) else value) for key, value in content.items()}
                    else:
                        preview = content[:2] if isinstance(content, list) else content
                    summary = {'url': final_url, 'json_path': str(path), 'content_type': mime}
                    if pagination:
                        options = {'max_pages': 100, **pagination}
                        if options.pop('allow_array', False) and isinstance(content, list):
                            total = headers.get('X-Total-Count')
                            links = ', '.join(headers.get_all('Link', ()))
                            if (re.search(r'\brel\s*=\s*[\"\']?next\b', links, re.IGNORECASE)
                                    or (total is not None and total.strip() != str(len(content)))):
                                raise ValueError('Mảng JSON có dấu hiệu còn trang khác. Đọc theo cách phân trang của giao diện.')
                            rows, records = content, path
                        else:
                            rows = fetch_json_pages(final_url, cookie_file, initial_page=content,
                                                   max_bytes=MAX_BODY_BYTES, **options)
                            records = directory / f'records-{index}.json'
                            records.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
                        summary['records'] = {'path': str(records), 'count': len(rows)}
                        if rows and isinstance(rows[0], dict):
                            summary['records']['fields'] = list(rows[0])[:30]
                    if not compact_batch or index == 1:
                        summary['sample'] = json.dumps(preview, ensure_ascii=False)[:1800]
                    if download_attachments:
                        links = json_attachment_links(content, final_url, attachment_template)
                        download_links(links)
                        summary['attachments'] = links
                    pages.append(summary)
                    if index_batch:
                        index_rows.append({**summary, 'sample': json.dumps(preview, ensure_ascii=False)[:1800]})
                    continue
                if pagination:
                    raise ValueError('URL không trả danh sách JSON. Kiểm tra URL đọc trong giao diện.')
                if mime not in ('text/html', 'application/xhtml+xml', 'text/plain'):
                    raise ValueError('Phản hồi là tệp. Dùng read_web với download=true để lưu tệp.')
                html = body.decode(headers.get_content_charset() or 'utf-8', errors='replace')
                page = parse_page(html, final_url)
                if receipt_sources:
                    plans, rejected = receipt_decisions_from_transcriptions(receipt_sources, [page])
                    receipt_plans.extend(plans)
                    receipt_rejections.extend(rejected)
                if listing_rows and (rows := listing_rows.get(url)):
                    page['listing_rows'] = rows
                    if inherit_listing_fields and final_url == url and len(rows) == 1:
                        definitions = page.get('definitions', [])
                        detail_labels = {label for label, _ in definitions}
                        inherited = [[label, value] for label, value in rows[0]['fields'].items()
                                     if label and value and label not in detail_labels]
                        if inherited:
                            page['definitions'] = [*definitions, *inherited]
                page['attachments'] = attachment_links(page)
                if download_attachments:
                    download_links(page['attachments'])
                html_path = directory / f'page-{index}.html'
                html_path.write_text(html, encoding='utf-8')
                path = directory / f'page-{index}.json'
                path.write_text(json.dumps(page, ensure_ascii=False), encoding='utf-8')
                if compact_batch and index > 1:
                    summary = {'url': final_url, 'data_path': str(path), 'html_path': str(html_path),
                               'attachments': page['attachments']}
                else:
                    summary = summarize(page, path, html_path)
                pages.append(summary)
                if index_batch:
                    index_row = {'url': final_url, 'data_path': str(path), 'text': page['text'][:1800],
                                 'attachments': page['attachments']}
                    if page.get('definitions'):
                        index_row['definitions'] = page['definitions']
                    if page.get('listing_rows'):
                        index_row['listing_rows'] = page['listing_rows']
                    index_rows.append(index_row)
                if inspect_scripts:
                    for script_url in (url for url in page['scripts'] if url not in script_urls):
                        if len(script_urls) >= 2:
                            break
                        script_urls.add(script_url)
                        try:
                            script = download_file(script_url, cookie_file, directory, f'script-{len(script_urls)}')
                        except (OSError, ValueError, LookupError):
                            continue
                        summary.setdefault('script_files', []).append(script)
        except (OSError, ValueError, LookupError) as error:
            pages.append({'url': url, 'error': type(error).__name__, 'message': str(error)[:500]})
    report = {'ok': any({'data_path', 'file_path', 'json_path'}.intersection(page) for page in pages),
              'pages': pages, 'helper_dir': str(directory)}
    if receipt_plans:
        report['receipt_plans'] = receipt_plans
    if receipt_rejections:
        report['receipt_rejections'] = receipt_rejections
    pdfs = {item['file_path'] for page in pages for item in (page, *page.get('attachments', ()))
            if item.get('file_path', '').casefold().endswith('.pdf')}
    if pdfs:
        report['pdf_batch'] = {'directory': str(directory), 'count': len(pdfs)}
    if index_rows:
        index = directory / 'pages-index.json'
        rows = ',\n'.join(json.dumps(row, ensure_ascii=False) for row in index_rows)
        index.write_text(f'[\n{rows}\n]\n', encoding='utf-8')
        labels = list(dict.fromkeys(label for row in index_rows for label, _ in row.get('definitions', ())))
        report['batch_index'] = {'path': str(index), 'count': len(index_rows),
                                 'definition_labels': labels[:16],
                                 'format': 'Mảng JSON các mục theo vị trí từ 0, dùng trực tiếp qua json.load.',
                                 'fields': ['url', 'data_path hoặc json_path', 'text hoặc sample', 'attachments',
                                            'definitions khi trang có cặp nhãn và giá trị']}
        if listing_rows:
            report['batch_index']['listing_fields'] = list(dict.fromkeys(
                field for rows in listing_rows.values() for row in rows for field in row['fields']
            ))[:16]
    return report
"""
