"""Programs passed to the task container to collect saved pages and mail evidence."""

import zlib
from base64 import b64encode

from .reader import WEB_READER_PROGRAM

WEB_ENTRYPOINT = """
import base64
import json
import runpy
import sys
import tempfile
import zlib
from pathlib import Path

directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
helper = directory / 'task_web.py'
helper.write_bytes(zlib.decompress(base64.b64decode(sys.argv[1])))
arguments = json.loads(sys.argv[2])
try:
    reader = runpy.run_path(str(helper))
    if spec := arguments.get('stock_history'):
        result = reader['collect_stock_history'](**spec, cookie_file=arguments.get('cookie_file'), directory=directory)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)
    if spec := arguments.get('stock_snapshot'):
        result = reader['collect_stock_snapshot'](**spec, cookie_file=arguments.get('cookie_file'), directory=directory)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)
    if spec := arguments.get('stock_api'):
        result = reader['collect_api_stock_sources'](**spec, cookie_file=arguments.get('cookie_file'), directory=directory)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)
    if spec := arguments.get('stock_cutoff'):
        result = reader['collect_cutoff_stock_snapshot'](**spec, directory=directory)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0)
    table = arguments.get('table')
    source_tables = []
    if table:
        urls, listing_rows = reader['table_links'](**table, with_rows=True)
        if not urls:
            print(json.dumps({'ok': False, 'error': 'no_matching_rows', 'pages': []}))
            sys.exit(0)
    elif 'receipt_lookup' not in arguments:
        urls = arguments['urls']
        listing_rows, source_tables = reader['observed_listing_rows'](arguments.get('listing_sources', ()), urls)
    receipt_sources = {}
    for name in arguments.get('receipt_transcriptions', ()):
        path = Path(name).resolve()
        if path.parent != Path('/tmp') or not path.name.startswith('image-text-') or path.suffix != '.json':
            continue
        try:
            for source in json.loads(path.read_text(encoding='utf-8')):
                if isinstance(source, dict) and all(isinstance(source.get(key), str) for key in ('path', 'text')):
                    receipt_sources[source['path']] = source
        except (OSError, ValueError, TypeError):
            continue
    if lookup := arguments.get('receipt_lookup'):
        urls, listing_rows = reader['receipt_detail_links'](receipt_sources.values(), **lookup)
        if not urls:
            print(json.dumps({'ok': False, 'error': 'receipt_details_unobserved', 'pages': []}))
            sys.exit(0)
    result = reader['read_pages'](
        urls, arguments.get('cookie_file'), directory, arguments.get('download', False),
        arguments.get('inspect_scripts', False), arguments.get('download_attachments', False),
        compact_batch=len(urls) > 8 and not arguments.get('download', False),
        attachment_template=arguments.get('attachment_template'),
        listing_rows=listing_rows,
        inherit_listing_fields=arguments.get('inherit_listing_fields', False),
        pagination=arguments.get('pagination'),
        receipt_sources=receipt_sources.values(),
    )
    if source_tables and any(page.get('error') for page in result['pages']):
        result['listing_tables'] = source_tables[:6]
        result['listing_hint'] = 'Một số URL tải lỗi. Để đọc đủ chứng từ, chọn hàng từ bảng gốc bằng read_web_rows.'
except (OSError, ValueError, KeyError) as error:
    result = {'ok': False, 'error': 'invalid_arguments', 'message': str(error)}
print(json.dumps(result, ensure_ascii=False))
"""

WEB_READER_PAYLOAD = b64encode(zlib.compress(WEB_READER_PROGRAM.encode("utf-8"))).decode("ascii")

MAIL_EVIDENCE_QUERY = (
    "import json, sys; sys.path.insert(0, sys.argv[1]); "
    "from task_web import read_mail_evidence; "
    "print(json.dumps(read_mail_evidence(sys.argv[2], json.loads(sys.argv[3])), ensure_ascii=False))"
)

ATTACHMENT_INDEX_PROGRAM = (
    "import json,sys; sys.path.insert(0,sys.argv[1]); "
    "from task_web import save_web_attachment_index; "
    "print(json.dumps(save_web_attachment_index(*sys.argv[2:4], json.loads(sys.argv[4]), sys.argv[5]), ensure_ascii=False))"
)
