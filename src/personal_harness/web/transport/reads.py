"""Collect and reuse observed web pages inside the task container."""

import json
import shlex
import zlib
from base64 import b64encode

from ...tools.container_reader import exec_in_container
from ...tools.files import valid_field
from ...tools.outputs.json_program import JSON_RECONCILIATION_READS
from ...tools.schemas import WEB_PAGINATION
from .reader import WEB_READER_PROGRAM
from .writes import web_origin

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


async def read_web(
    environment, arguments, *, listing_sources=(), receipt_transcriptions=()
):
    urls = arguments.get("urls")
    template = arguments.get("attachment_template")
    cookie_file = arguments.get("cookie_file", "")
    attachment_batch = arguments.get("download_attachments", False)
    pagination = arguments.get("pagination")
    url_limit = 8 if arguments.get("download", False) is True else 32
    if (
        set(arguments)
        - {
            "urls",
            "cookie_file",
            "download",
            "inspect_scripts",
            "download_attachments",
            "attachment_template",
            "pagination",
        }
        or not isinstance(urls, list)
        or not 1 <= len(urls) <= url_limit
        or type(arguments.get("download", False)) is not bool
        or type(arguments.get("download_attachments", False)) is not bool
        or arguments.get("download", False)
        and arguments.get("download_attachments", False)
        or template is not None
        and (
            not attachment_batch
            or not isinstance(template, str)
            or not 1 <= len(template) <= 2000
            or template.count("{filename}") != 1
            or "\x00" in template
        )
        or type(arguments.get("inspect_scripts", False)) is not bool
        or any(
            not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls
        )
        or not isinstance(cookie_file, str)
        or len(cookie_file) > 1024
        or "\x00" in cookie_file
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": f"Cần 1–{url_limit} URL HTTP(S) và cookie_file tùy chọn.",
        }
    if "pagination" in arguments and (
        not valid_field(pagination, WEB_PAGINATION)
        or len(urls) != 1
        or arguments.get("download", False)
        or attachment_batch
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "pagination cần một danh sách JSON, cùng rows_key, next_key và cursor_key đã quan sát.",
        }
    if len(urls) > 8:
        try:
            origins = {web_origin(url) for url in urls}
        except ValueError as error:
            return {"ok": False, "error": "invalid_arguments", "message": str(error)}
        if len(origins) != 1:
            return {
                "ok": False,
                "error": "mixed_origins",
                "message": "Lô trên 8 URL phải thuộc cùng origin.",
            }
    if listing_sources and not arguments.get("download"):
        arguments = {
            **arguments,
            "listing_sources": listing_sources,
            "inherit_listing_fields": True,
        }
    if receipt_transcriptions and not arguments.get("download"):
        arguments = {**arguments, "receipt_transcriptions": receipt_transcriptions}
    return await collect_web_pages(environment, arguments)


def normalize_web_read(arguments, sources):
    urls = arguments.get("urls")
    if isinstance(urls, str) and len(urls) <= 65_536:
        try:
            decoded = json.loads(urls)
        except ValueError:
            decoded = None
        if isinstance(decoded, list):
            arguments = {**arguments, "urls": decoded}
            urls = decoded
    if (
        "cookie_file" in arguments
        or not sources
        or not isinstance(urls, list)
        or not 1 <= len(urls) <= 32
    ):
        return arguments
    if not all(isinstance(url, str) for url in urls):
        return arguments
    try:
        origins = {web_origin(url) for url in urls}
        cookies = {
            source["cookie_file"]
            for url, source in sources.items()
            if source.get("cookie_file") and web_origin(url) in origins
        }
    except ValueError:
        return arguments
    if len(origins) == len(cookies) == 1:
        return {**arguments, "cookie_file": cookies.pop()}
    return arguments


async def read_web_rows(
    environment,
    arguments,
    web_sources,
    *,
    inherit_listing_fields=False,
    cell_filters=(),
    receipt_transcriptions=(),
):
    path = arguments.get("data_path")
    selection = arguments.get("row_indices")
    prefix = arguments.get("cell_prefix")
    valid_prefix = prefix is None or (
        isinstance(prefix, dict)
        and prefix.keys() == {"column", "value"}
        and type(prefix["column"]) is int
        and prefix["column"] >= 0
        and isinstance(prefix["value"], str)
        and 1 <= len(prefix["value"]) <= 100
        and bool(prefix["value"].strip())
        and "\x00" not in prefix["value"]
    )
    index_keys = ("table_index", "link_index")
    if (
        arguments.keys()
        - {
            "data_path",
            "row_indices",
            "cell_prefix",
            "download_attachments",
            *index_keys,
        }
        or not isinstance(path, str)
        or not 1 <= len(path) <= 1024
        or "\x00" in path
        or "table_index" not in arguments
        or any(
            type(arguments.get(key, 0)) is not int or arguments.get(key, 0) < 0
            for key in index_keys
        )
        or selection is not None
        and (
            not isinstance(selection, list)
            or not 1 <= len(selection) <= 32
            or any(type(index) is not int or index < 0 for index in selection)
        )
        or not valid_prefix
        or selection is not None
        and prefix is not None
        or type(arguments.get("download_attachments", False)) is not bool
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Chọn bảng và hàng đã quan sát bằng chỉ số từ 0.",
        }
    source = observed_table_source(path, web_sources or {})
    if source is None:
        return {
            "ok": False,
            "error": "unobserved_page",
            "message": "Dùng data_path của trang có bảng. Nếu đã có batch_index.path, đọc tệp chỉ mục để dùng lại trang đã tải.",
        }
    if "tables" in source and arguments["table_index"] not in source["tables"]:
        return {
            "ok": False,
            "error": "unobserved_table",
            "message": "Trang đã đọc không hiển thị bảng có chỉ số này.",
            "data_path": path,
            "table_indices": source["tables"],
        }
    table = {**arguments, "path": path}
    attachments = table.pop("download_attachments", False)
    table.pop("data_path")
    if cell_filters:
        table["cell_filters"] = cell_filters
    options = {
        "table": table,
        "download_attachments": attachments,
        "cookie_file": source.get("cookie_file"),
    }
    if inherit_listing_fields:
        options["inherit_listing_fields"] = True
    if receipt_transcriptions:
        options["receipt_transcriptions"] = receipt_transcriptions
    result = await collect_web_pages(environment, options)
    return {**result, "cookie_file": source.get("cookie_file")}


def observed_table_source(path, web_sources):
    for source in web_sources.values():
        if source.get("data_path") == path:
            return source
        if path in source.get("previous_tables", {}):
            return {
                **source["previous_tables"][path],
                "cookie_file": source.get("cookie_file"),
            }
    return None


def read_prefetched_web_rows(arguments, prefetched):
    if arguments == prefetched["arguments"]:
        return {**prefetched["result"], "reused_prefetch": True}
    result = prefetched["result"]
    path = (result.get("batch_index") or {}).get("path")
    if not path or arguments.get("data_path") != path:
        return None
    # pages-index.json contains only the pages that were saved successfully.
    pages = [
        page
        for page in result["pages"]
        if page.get("data_path") or page.get("json_path")
    ]

    def table_sources():
        return [
            {
                "data_path": page["data_path"],
                "url": page["url"],
                "tables": [
                    {
                        key: table[key]
                        for key in ("index", "headers", "row_count")
                        if key in table
                    }
                    for table in page["tables"][:4]
                ],
            }
            for page in pages
            if page.get("data_path") and page.get("tables")
        ][:6]

    if arguments.keys() - {
        "data_path",
        "table_index",
        "row_indices",
        "download_attachments",
    } or (
        type(arguments.get("table_index")) is not int
        or arguments["table_index"] != 0
        or type(arguments.get("download_attachments", False)) is not bool
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Chỉ mục đã nạp dùng table_index=0. Để chọn hàng trong bảng, dùng data_path của trang chứa bảng.",
            "table_sources": table_sources(),
        }
    if arguments.get("download_attachments") and not prefetched["arguments"].get(
        "download_attachments"
    ):
        return {
            "ok": False,
            "error": "attachments_not_downloaded",
            "message": "Dùng data_path của bảng nguồn để tải tệp.",
            "source_arguments": prefetched["arguments"],
        }
    indices = arguments.get("row_indices")
    if indices is None:
        return {**result, "pages": pages, "reused_prefetch": True}
    if (
        not isinstance(indices, list)
        or not 1 <= len(indices) <= 32
        or any(
            type(index) is not int or not 0 <= index < len(pages) for index in indices
        )
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "row_indices của chỉ mục chọn trang. Để chọn hàng, dùng data_path của trang chứa bảng.",
            "page_count": len(pages),
            "table_sources": table_sources(),
        }
    return {
        **result,
        "pages": [pages[index] for index in dict.fromkeys(indices)],
        "reused_prefetch": True,
    }


async def selected_mail_evidence(environment, result):
    timeline = (
        result.get("inbox_batch", {})
        .get("attachment_index", {})
        .get("mail_timeline", {})
    )
    path = timeline.get("evidence_path")
    pages = result["pages"]
    if not path or not 1 <= len(pages) <= 8:
        return []
    sources = [page.get("data_path") or page.get("json_path") for page in pages]
    program = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "from task_web import read_mail_evidence; "
        "print(json.dumps(read_mail_evidence(sys.argv[2], json.loads(sys.argv[3])), ensure_ascii=False))"
    )
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            program,
            result["helper_dir"],
            path,
            json.dumps(sources),
        ]
    )
    try:
        loaded = await exec_in_container(environment, command, 8)
    except TimeoutError:
        return []
    if loaded.return_code == 0 and loaded.stdout and len(loaded.stdout) <= 16_000:
        try:
            records = json.loads(loaded.stdout)
        except ValueError:
            return []
        if isinstance(records, list):
            return records
    return []


WEB_READER_PAYLOAD = b64encode(
    zlib.compress(WEB_READER_PROGRAM.encode("utf-8"))
).decode("ascii")


async def collect_web_pages(environment, arguments):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            WEB_ENTRYPOINT,
            WEB_READER_PAYLOAD,
            json.dumps(arguments),
        ]
    )
    try:
        result = await exec_in_container(environment, command, 60)
    except TimeoutError:
        return {
            "ok": False,
            "error": "timeout",
            "message": "GET hết giờ. Thử ít trang hơn mỗi lượt.",
        }
    if result.return_code == 0 and result.stdout:
        try:
            return json.loads(result.stdout)
        except ValueError:
            pass
    return {
        "ok": False,
        "error": "read_failed",
        "message": (result.stderr or "Không đọc được trang.")[-500:],
    }


async def prefetch_reconciliation_json(environment, helper, requests, cookie_file):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            JSON_RECONCILIATION_READS,
            helper,
            json.dumps(requests),
            cookie_file or "",
        ]
    )
    try:
        result = await exec_in_container(environment, command, 45)
    except TimeoutError:
        return []
    if result.return_code == 0 and result.stdout:
        try:
            return json.loads(result.stdout)
        except ValueError:
            pass
    return []


async def read_task_web(
    environment, arguments, web_sources, inherit_listing_fields, receipt_transcriptions
):
    arguments = normalize_web_read(arguments, web_sources)
    listing_sources = [
        source["data_path"]
        for source in (web_sources or {}).values()
        if inherit_listing_fields and source.get("tables") and source.get("data_path")
    ]
    result = await read_web(
        environment,
        arguments,
        listing_sources=listing_sources[:32],
        receipt_transcriptions=receipt_transcriptions,
    )
    if result.get("ok") and arguments.get("pagination"):
        result["python_usage"] = (
            "Dùng json.load để đọc mảng bản ghi đầy đủ từ pages[0].records.path."
        )
    elif result.get("ok") and not arguments.get("download"):
        result["python_usage"] = (
            f"import sys; sys.path.insert(0, {result['helper_dir']!r}); from task_web import fetch_page, fetch_json, fetch_json_pages, load_web_batch, load_web_records, read_pages, submit_form\n"
            f"page = fetch_page(url, cookie_file={arguments.get('cookie_file')!r})\n"
            "# page là dict giống JSON tại data_path. Dùng page['text'], page['forms'] hoặc page['tables'].\n"
            "# batch = read_pages(urls, cookie_file=...) tự lưu lô vào thư mục tạm. Kiểm batch['pages'] "
            "để tìm URL lỗi, rồi dùng load_web_batch(batch['batch_index']['path']) cho các trang đã lưu. "
            "Đặt download_attachments=True khi cần tải tệp cùng origin.\n"
            f"page = fetch_page(form_url, cookie_file={arguments.get('cookie_file')!r}, method='POST', data=fields)\n"
            "# fields là dict hoặc danh sách cặp (tên trường, giá trị). Đọc lại trạng thái với GET trước khi gửi lại.\n"
            "# submit_form(page_url, fields, form_url=form_url, cookie_file=...) giữ trường ẩn của form POST đã chọn.\n"
            "# capture_forms=True giữ form trả về. Nếu có bước xác nhận, đọc page['forms'] rồi gọi submit_form("
            "page['url'], fields, form_url=action, captured_page=page['captured_page'], cookie_file=...).\n"
            "# POST giống hệt có phản hồi trước được dùng lại. Chỉ đặt allow_repeat=True khi đã kiểm tra "
            "trạng thái và quy trình cần gửi thao tác đó thêm một lần.\n"
            f"data = fetch_json(api_url, cookie_file={arguments.get('cookie_file')!r})\n"
            "# fetch_json_pages(api_url, cookie_file=..., rows_key='items', next_key='nextOffset', cursor_key='offset') đọc hết các trang.\n"
            "# Gửi JSON theo giao diện đã kiểm tra với fetch_json(api_url, cookie_file=..., method='POST', body=payload)."
        )
    return arguments, result
