"""Run and validate agent operations inside the Harbor task container."""

import ast
from base64 import b64encode
import json
import re
import shlex
import unicodedata
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit
import zlib

from .container_reader import EXCEL_DEPENDENCIES, exec_in_container
from .file_tools import FILE_TOOL_PARAMETERS, FILE_TOOLS, run_file_tool, valid_field
from .remote_desktop import run_remote_screen
from .web_reader import WEB_READER_PROGRAM


SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": (
            "Chạy Bash hoặc script nhiều dòng (ví dụ Python qua heredoc) trong container. "
            "Với HTML, JSON hoặc bảng lớn, lưu dữ liệu thô ở /tmp hoặc parse ngay trong script. "
            "Chỉ in tên cột, số bản ghi, vài mẫu ngắn hoặc kết quả đối soát. "
            "Có thể lọc, tổng hợp, ghi tệp đích và mở lại kiểm tra trong một lần gọi."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 120},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}
WEB_PAGINATION = {
    "type": "object",
    "description": "Đọc đủ một danh sách JSON theo con trỏ đã quan sát và lưu vào records.path, một mảng các bản ghi.",
    "properties": {
        "rows_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "next_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "cursor_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "max_pages": {"type": "integer", "minimum": 1, "maximum": 150},
        "allow_array": {"type": "boolean", "description": "Chấp nhận mảng JSON trực tiếp khi giao diện dùng cả hai dạng danh sách."},
    },
    "required": ["rows_key", "next_key", "cursor_key"],
    "additionalProperties": False,
}
WEB_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web",
        "description": (
            "GET tối đa 32 URL của nhiệm vụ; trả văn bản, link, form (URL, phương thức, tên trường) và mẫu bảng. "
            "Với hơn 8 trang cùng origin, dùng batch_index.path để lấy toàn bộ ánh xạ URL và tệp dữ liệu. "
            "Nếu URL trả JSON, đọc mẫu và dùng json_path để xử lý toàn bộ dữ liệu trong container. "
            "Truyền cookie_file của đề. Dùng download=true để lưu tối đa 8 URL tệp rồi đọc từng file_path. "
            "Dùng download_attachments=true để mở tối đa 32 trang có tệp đính kèm cùng origin. "
            "Nếu API JSON chỉ trả tên tệp, thêm attachment_template là URL tải đã thấy trong mã giao diện, "
            "dùng {filename} cho phần tên tệp. "
            "Các tệp tải vào cùng helper_dir và giữ ánh xạ với từng trang. "
            "Toàn bộ trang đã parse lưu tại data_path; mỗi bảng có headers, rows và row_links thẳng hàng. "
            "Nếu trang chia bảng theo tiêu đề, heading giữ tiêu đề đứng trước bảng để lọc đúng phạm vi. "
            "HTML gốc để đọc action và giá trị form nằm tại html_path trong container. "
            "Cột bảng có ô nhập liệu trả giá trị đang hiển thị. Nếu ứng dụng tải dữ liệu qua JavaScript, "
            "scripts liệt kê tài nguyên cùng origin được trang sử dụng. inspect_scripts=true đọc tối đa hai script "
            "trong trang động, trả dòng chứa đường dẫn yêu cầu và actions với nhãn hộp thoại, route, trường nhập."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 32},
                "cookie_file": {"type": "string", "description": "Đường dẫn tệp chứa Cookie nếu đề cung cấp."},
                "pagination": WEB_PAGINATION,
                "download": {"type": "boolean", "description": "Lưu tệp đính kèm vào /tmp và trả file_path."},
                "download_attachments": {"type": "boolean", "description": "Tải liên kết tệp từ HTML hoặc JSON đã đọc."},
                "attachment_template": {"type": "string", "maxLength": 2000,
                                        "description": "Mẫu URL tải cùng origin, chứa đúng một {filename}."},
                "inspect_scripts": {"type": "boolean", "description": "Tóm tắt các đường dẫn trong JavaScript cùng origin của trang động."},
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
}
WEB_ROWS_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web_rows",
        "description": (
            "Mở liên kết chi tiết của tối đa 32 hàng trong bảng do read_web đã lưu. Chỉ số bắt đầu từ 0. "
            "Dùng data_path và table_index từ trang danh sách. Bỏ row_indices khi toàn bảng thuộc phạm vi. "
            "Dùng cell_prefix thay row_indices để lọc theo tiền tố cột đã thấy, ví dụ ngày nhận có kèm giờ. "
            "Nếu cần, chọn link_index từ row_links. Tải tệp đính kèm vào cùng helper_dir khi download_attachments=true."
            " Trang đã tải giữ các cột của hàng nguồn trong listing_rows[].fields."
            " Với batch_index.path của hộp thư đã nạp, đặt table_index=0 và chọn các vị trí trong lô bằng row_indices. "
            "Công cụ đọc lại dữ liệu đã lưu trong trường hợp này."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "data_path": {"type": "string", "maxLength": 1024},
                "table_index": {"type": "integer", "minimum": 0},
                "row_indices": {"type": "array", "items": {"type": "integer", "minimum": 0},
                                "minItems": 1, "maxItems": 32},
                "cell_prefix": {"type": "object", "properties": {
                    "column": {"type": "integer", "minimum": 0},
                    "value": {"type": "string", "minLength": 1, "maxLength": 100},
                }, "required": ["column", "value"], "additionalProperties": False},
                "link_index": {"type": "integer", "minimum": 0},
                "download_attachments": {"type": "boolean"},
            },
            "required": ["data_path", "table_index"],
            "additionalProperties": False,
        },
    },
}
RECONCILIATION_RULES_TOOL = {
    "type": "function",
    "function": {
        "name": "build_reconciliation_report",
        "description": "Lưu báo cáo từ nguồn đã ghép. Truyền bốn điều kiện theo thứ tự quy chế cùng mã từ chối nguyên văn.",
        "parameters": {
            "type": "object",
            "properties": {
                "rules": {"type": "array", "minItems": 4, "maxItems": 4, "items": {
                    "type": "object", "properties": {
                        "condition": {"type": "string", "enum": [
                            "seller_mismatch", "zero_remaining", "quantity_mismatch", "amount_mismatch",
                        ]},
                        "code": {"type": "string"},
                    }, "required": ["condition", "code"], "additionalProperties": False,
                }},
            },
            "required": ["rules"],
            "additionalProperties": False,
        },
    },
}


def reconciliation_rules_tool(visual_order_files):
    if not visual_order_files:
        return RECONCILIATION_RULES_TOOL
    function = RECONCILIATION_RULES_TOOL['function']
    parameters = function['parameters']
    rows = {'type': 'array', 'minItems': 1, 'maxItems': 32,
            'items': {'type': 'string', 'minLength': 1, 'maxLength': 240}}
    visual = {'type': 'object', 'description': ('Chỉ chép các dòng dấu ✓ trong PDF được liệt kê. '
              'Dòng người bán ghi MST và mã số thuế. Dòng hàng gồm mã, số lượng, đơn giá và thành tiền.'),
              'properties': {name: rows for name in visual_order_files}, 'required': list(visual_order_files),
              'additionalProperties': False}
    return {'type': 'function', 'function': {**function, 'parameters': {**parameters,
            'properties': {**parameters['properties'], 'visual_order_rows': visual},
            'required': [*parameters['required'], 'visual_order_rows']}}}


WEB_FORM_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_form",
        "description": (
            "Gửi một form POST đã thấy qua read_web hoặc phản hồi POST, giữ cookie phiên và các trường ẩn của form. "
            "Chọn form_url theo action và giá trị trường chọn theo options của chính bản ghi. "
            "Kiểm tra báo cáo và phạm vi thao tác trước khi gửi. "
            "Nếu phản hồi có confirmation, kiểm tra preview rồi dùng page_url, form_url, captured_page và fields "
            "của confirmation để gửi tiếp, với operation_key riêng. Giữ fields={} khi form chỉ có trường ẩn. "
            "Đối chiếu bảng trong phản hồi với dữ liệu đã gửi. Dùng read_web nếu cần xác minh thêm. "
            "http_write_replays là lượt trả phản hồi cũ. Đọc lại trạng thái hiện tại trước khi tiếp tục."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "page_url": {"type": "string", "maxLength": 2000},
                "form_url": {"type": "string", "maxLength": 2000},
                "fields": {"type": "object", "additionalProperties": {"type": "string"}},
                "captured_page": {"type": "string", "maxLength": 1024,
                                  "description": "Đường dẫn phản hồi xác nhận nếu có. Bỏ trường này ở bước đầu."},
                "operation_key": {"type": "string", "maxLength": 160,
                                  "description": "Mã nghiệp vụ ổn định gồm bản ghi và bước. Bước xác nhận dùng mã riêng."},
            },
            "required": ["page_url", "form_url", "fields", "operation_key"],
            "additionalProperties": False,
        },
    },
}
WEB_JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_json",
        "description": (
            "Gửi đúng một POST JSON đến URL cùng origin của dịch vụ đã đọc. Dùng URL và lược đồ body "
            "đã xác nhận từ lời gọi trong mã JavaScript của giao diện. Trả JSON phản hồi để lấy mã bản ghi "
            "và làm bước liên quan. Dùng GET đọc lại trạng thái, và chỉ gửi lần nữa khi đã kiểm kết quả lần trước."
        ),
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "maxLength": 2000}, "body": {"type": "object"},
                           "operation_key": {"type": "string", "maxLength": 160,
                                             "description": "Mã nghiệp vụ ổn định của thao tác, giữ nguyên khi chạy lại."}},
            "required": ["url", "body", "operation_key"],
            "additionalProperties": False,
        },
    },
}
WEB_PLAN_TOOL = {
    'type': 'function',
    'function': {
        'name': 'record_web_plan',
        'description': (
            'Lưu kế hoạch đã tính trước khi ghi vào ứng dụng. Mỗi mục cần khóa bản ghi hoặc dòng nguồn, thao tác, '
            'giá trị sẽ gửi và căn cứ đối chiếu. Có thể dùng một mục cho nhiều dòng của cùng chứng từ. '
            'checks lưu các ràng buộc đã kiểm, kể cả các mục bị loại. Dùng pending để ghi căn cứ còn thiếu. '
            'Công cụ chỉ cho phép dùng kế hoạch để ghi khi pending trống.'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'changes': {'type': 'array', 'minItems': 1, 'maxItems': 64, 'items': {
                    'type': 'object',
                    'properties': {
                        'source_key': {'type': 'string', 'maxLength': 160},
                        'action': {'type': 'string', 'maxLength': 160},
                        'values': {'type': 'object'},
                        'basis': {'type': 'string', 'maxLength': 1200},
                    },
                    'required': ['source_key', 'action', 'values', 'basis'],
                    'additionalProperties': False,
                }},
                'checks': {'type': 'array', 'minItems': 1, 'maxItems': 16,
                           'items': {'type': 'string', 'maxLength': 600}},
                'pending': {'type': 'array', 'maxItems': 16, 'items': {'type': 'string', 'maxLength': 600}},
            },
            'required': ['changes', 'checks'],
            'additionalProperties': False,
        },
    },
}
JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "build_json",
        "description": (
            "Nộp tệp JSON theo đề. Truyền Python thuần, không thêm lệnh Bash, dấu hàng rào mã hay dòng EOF. "
            "Gán đối tượng JSON hoàn chỉnh vào biến result để công cụ ghi và kiểm tra tệp đích. "
            "Dùng run_shell nếu chỉ đang thăm dò hoặc chưa có giá trị để gán cho result. "
            "Sau read_web, có thể gọi load_page(url) để dùng bảng đã tải hoặc lấy trang chi tiết với cookie "
            "cùng origin. Kết quả có definitions cho các cặp nhãn–giá trị và tables có headers, rows, row_links. Với API JSON dùng "
            "load_json(url) cho dữ liệu đã tải và fetch_json(url) cho trạng thái hiện tại. "
            "load_web_records(batch_index.path hoặc data_path) trả dict theo URL với nhãn HTML và toàn bộ tables. "
            "Dùng một script cho toàn bộ kết quả, gồm lọc, nối và kiểm tra số liệu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "maxLength": 30000},
                "path": {"type": "string", "description": "Tệp JSON đích được ghi rõ trong đề."},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 90},
            },
            "required": ["script", "path"],
            "additionalProperties": False,
        },
    },
}

STOCK_REPORT_ROWS = {
    'type': 'array', 'minItems': 1, 'maxItems': 160,
    'items': {'type': 'object', 'additionalProperties': False,
              'required': ['line', 'sku', 'count', 'held_for_customer'], 'properties': {
        'line': {'type': 'integer', 'minimum': 1},
        'sku': {'type': 'string', 'minLength': 1, 'maxLength': 80},
        'count': {'type': 'integer', 'minimum': 0},
        'held_for_customer': {'type': 'boolean'},
    }},
}
STOCK_REPORT_TOOL = {'type': 'function', 'function': {
    'name': 'build_json',
    'description': 'Chép toàn bộ biên bản kiểm kê theo từng dòng, gồm cả hàng giữ hộ và mã cần loại. '
                   'Công cụ tính báo cáo từ số đếm và tồn ngày chốt giữ trước khi ghi.',
    'parameters': {'type': 'object', 'additionalProperties': False, 'required': ['rows'],
                   'properties': {'rows': STOCK_REPORT_ROWS}},
}}
WEB_STATE_TOOL = {
    'type': 'function',
    'function': {
        'name': 'update_web_state',
        'description': (
            'Dùng báo cáo JSON đã lưu để hoàn tất các thay đổi đã kiểm. Truyền Python thuần với report là báo cáo '
            'đã đọc. Dùng load_web_records, load_page hoặc load_json cho dữ liệu nguồn, submit_form hoặc '
            'fetch_json(method="POST", body=...) cho thao tác đã quan sát. Dùng GET kiểm giá trị đã lưu theo từng '
            'bản ghi và in số lượng đã lưu. Nếu cần xác minh dữ liệu trước khi thao tác, dùng GET và in mục còn thiếu. '
            'timeout_sec tối đa 90.'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'script': {'type': 'string', 'maxLength': 30000},
                'timeout_sec': {'type': 'integer', 'minimum': 1, 'maximum': 90},
            },
            'required': ['script'],
            'additionalProperties': False,
        },
    },
}
IMAGE_TEXT_TOOL = {
    "type": "function",
    "function": {
        "name": "record_image_text",
        "description": (
            "Lưu dữ liệu vừa đọc từ ảnh thành tệp JSON tạm trong container. Ghi riêng mỗi ảnh, các cột và các dòng "
            "theo thứ tự, kể cả ô rỗng và ghi chú cần kiểm tra. Đánh dấu chỗ chưa đọc rõ."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sources": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1, "maxLength": 1024},
                    "text": {"type": "string", "minLength": 1, "maxLength": 6000},
                },
                "required": ["path", "text"], "additionalProperties": False,
            }}},
            "required": ["sources"], "additionalProperties": False,
        },
    },
}
TOOLS = [SHELL_TOOL, WEB_TOOL, *FILE_TOOLS]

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

WEB_WRITE_ENTRYPOINT = r"""
import json
import os
import re
import runpy
import sys
from urllib.error import HTTPError

reader = runpy.run_path(sys.argv[1])
arguments = json.loads(sys.argv[2])
confirm_price = arguments.pop('confirm_price', False)
try:
    if 'body' in arguments:
        response = reader['fetch_json'](**arguments, method='POST')
        rejected = isinstance(response, dict) and response.get('ok') is False
        result = {'ok': not rejected, 'url': arguments['url'], 'response': response}
    else:
        page = reader['submit_form'](**arguments, capture_forms=True)
        confirmation = reader['price_form_confirmation'](page.get('confirmation'), arguments) if confirm_price else None
        if confirmation:
            page = reader['submit_form'](**confirmation, capture_forms=True)
        result = {'ok': True, 'url': page['url'], 'text': page['text'][:1800], 'forms': page['forms'][:6],
                  'links': page['links'][:12]}
        if confirmation and not page.get('confirmation'):
            result['price_confirmation_sent'] = True
        if tables := page.get('tables'):
            result['tables'] = [reader['summarize_table'](index, table) for index, table in enumerate(tables[:2])]
        if page.get('captured_page'):
            result['captured_page'] = page['captured_page']
        if page.get('confirmation'):
            result['confirmation'] = page['confirmation']
        if (os.environ.get('VNPT_HARNESS_STOCK_SCOPE') and 'MOI[SO_BB]' in arguments['fields']
                and not page.get('confirmation')):
            adjustments = reader['stock_adjustments_in_request'](arguments['fields'])
            if adjustments and re.search(rf'(?<!\w)Đã lưu {len(adjustments)} thay đổi\.', page['text']):
                result['stock_saved_adjustments'] = adjustments
except HTTPError as error:
    detail = reader['write_error_message'](error)
    result = {'ok': False, 'error': 'HTTPError', 'message': (str(error) + ' ' + detail)[:600]}
except (OSError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
"""

JSON_RECONCILIATION_READS = """
import json
import runpy
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

reader = runpy.run_path(sys.argv[1])
read_pages = reader['read_pages']
requests, cookie = json.loads(sys.argv[2]), sys.argv[3]
output = []
for role, url, detail_template, attachment_template in requests:
    directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
    listing = read_pages([url], cookie, directory)
    output.append(listing)
    if not listing['ok'] or not detail_template or not listing['pages'][0].get('json_path'):
        continue
    data = json.loads(Path(listing['pages'][0]['json_path']).read_text(encoding='utf-8'))
    rows = data.get('items')
    if (not isinstance(rows, list) or data.get('nextOffset') is not None
            or data.get('total') != len(rows) or not 1 <= len(rows) <= 32):
        continue
    urls = []
    for row in rows:
        if role == 'attachments' and not str(row.get('attachment', '')).lower().endswith('.xml'):
            continue
        if not isinstance(identifier := row.get('id'), str) or not identifier:
            continue
        urls.append(detail_template.replace('{id}', quote(identifier, safe='')))
    if urls:
        directory = Path(tempfile.mkdtemp(prefix='harness-web-', dir='/tmp'))
        output.append(read_pages(urls, cookie, directory, download_attachments=role == 'attachments',
                                 compact_batch=len(urls) > 8, attachment_template=attachment_template))
print(json.dumps(output, ensure_ascii=False))
"""

JSON_OUTPUT_CHECK = """
import csv
import json
import re
from datetime import date

def valid_iso_date(value, nullable):
    if value is None:
        return nullable
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False

def ledger_rows_through_cutoff(rule):
    cutoff = date.fromisoformat(rule['cutoff'])
    with open(rule['path'], encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream, delimiter=rule['delimiter']):
            try:
                posted = date.fromisoformat(row[rule['date_column']])
            except (TypeError, ValueError):
                continue
            if posted <= cutoff:
                yield row

def dated_references(records, rule):
    eligible = {row[rule['reference_column']] for row in ledger_rows_through_cutoff(rule)}
    invalid = {}
    for key, entry in records.items():
        values = entry[rule['field']]
        unknown = [value for value in values if not isinstance(value, str) or value not in eligible]
        if unknown or len(set(value for value in values if isinstance(value, str))) != len(values):
            invalid[key] = unknown[:8]
    return invalid

def observed_record_rows(rule, *, named=False):
    with open(rule['path'], encoding='utf-8') as stream:
        source = json.load(stream)
    if rule.get('format') == 'json_items':
        rows = source['items']
        if source.get('nextOffset') is not None or source['total'] != len(rows):
            return {}
        records = {}
        for row in rows:
            identifier = row['id']
            if (isinstance(identifier, str) and identifier.startswith(rule['key_prefix'])
                    and row['department'].strip().casefold() == rule['scope_value']
                    and row['status'].strip().casefold() == rule['state']):
                fields = {'nội dung': row['purpose'], 'số tiền': str(row['amount'])}
                records[identifier] = fields if named else list(fields.values())
        return records
    tables = source['tables']
    table = tables[rule['table_index']]
    headers = [header.strip().casefold() for header in table['headers']]
    scope_col = headers.index(rule['scope_column'])
    state_col = headers.index(rule['state_column'])
    records = {}
    for row in table['rows']:
        if len(row) != len(headers):
            continue
        if row[scope_col].strip().casefold() != rule['scope_value'] or row[state_col].strip().casefold() != rule['state']:
            continue
        matches = [cell.strip() for cell in row if cell.strip().startswith(rule['key_prefix'])
                   and len(cell.split()) == 1]
        if len(matches) == 1:
            records[matches[0]] = dict(zip(headers, row)) if named else row
    return records

def invoice_identity(invoice):
    header = invoice['header']
    return (invoice['seller'].get('mst'), header.get('khhdon'), header.get('shdon')), header.get('sopo')

def row_tokens(cells):
    return set(re.findall(r'[\\w-]+', ' '.join(cells)))

def invoice_matches(cells, invoices):
    tokens = row_tokens(cells)
    for invoice in invoices:
        key, order = invoice_identity(invoice)
        if all(key) and order in tokens and key[-1] in tokens:
            yield invoice

def voucher_settlements(rule):
    if not {'listing_scope', 'dated_references', 'invoice_indexes'} <= rule.keys():
        return {}
    ledger = rule['dated_references']
    if not ledger.get('electronic_invoice_keys'):
        return {}
    columns = ('mst_ban', 'ky_hieu', 'so_hoa_don')
    required = {*columns, 'trang_thai', 'loai', 'so_tien'}
    totals = {}
    for row in ledger_rows_through_cutoff(ledger):
        if not required <= row.keys():
            return {}
        if row['trang_thai'] != 'DA_GHI_SO' or row['loai'] not in {'CHI', 'DAO'}:
            continue
        key = tuple(row[column] for column in columns)
        total, refs = totals.setdefault(key, [0, []])
        try:
            totals[key][0] = total + (1 if row['loai'] == 'CHI' else -1) * int(row['so_tien'])
        except (TypeError, ValueError):
            return {}
        refs.append(row[ledger['reference_column']])
    invoices = {}
    for index in rule['invoice_indexes']:
        with open(index, encoding='utf-8') as stream:
            pages = json.load(stream)
        for page in pages:
            for asset in page.get('attachments', ()):
                if not (invoice := asset.get('invoice')):
                    continue
                header = invoice['header']
                key = (invoice['seller'].get('mst'), header.get('khhdon'), header.get('shdon'))
                order = header.get('sopo')
                if all(key) and order:
                    invoices[page['url'], asset['url']] = invoice
    result = {}
    for record, row in observed_record_rows(rule['listing_scope']).items():
        matches = {(invoice_identity(i)[0], i['payment'].get('tgtttbso')) for i in invoice_matches(row, invoices.values())}
        if len(matches) != 1:
            continue
        key, amount = matches.pop()
        total, refs = totals.get(key, (0, []))
        try:
            result[record] = {'remaining': int(amount) - total, 'references': refs}
        except (TypeError, ValueError):
            continue
    return result

def output_shape(content, required):
    if isinstance(required, dict) and 'key_prefix' in required:
        container = required.get('container_key')
        if container is not None:
            root_keys = set(required.get('root_keys', [container]))
            missing = sorted(root_keys - (content.keys() if isinstance(content, dict) else set()))
            if missing:
                return {'status': 'missing_keys', 'missing_keys': missing}
            if unexpected := sorted(content.keys() - root_keys, key=str):
                return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
            if invalid_lists := [key for key in required.get('root_lists', ()) if not isinstance(content[key], list)]:
                return {'status': 'invalid_lists', 'fields': invalid_lists}
            content = content[container]
        prefix, fields = required['key_prefix'], set(required['entry_fields'])
        if not isinstance(content, dict):
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields)}
        enums = required.get('entry_enums', {})
        dates = required.get('entry_dates', {})
        integers = required.get('entry_integers', ())
        arrays = required.get('entry_lists', ())
        invalid = [str(key) for key, value in content.items()
                   if not isinstance(key, str) or not key.startswith(prefix) or len(key) == len(prefix)
                   or key == prefix + '...' or not isinstance(value, dict) or value.keys() != fields
                   or any(not any(type(value[field]) is type(option) and value[field] == option for option in options)
                          for field, options in enums.items())
                   or any(not valid_iso_date(value[field], nullable) for field, nullable in dates.items())
                   or any(type(value[field]) is not int for field in integers)
                   or any(not isinstance(value[field], list) for field in arrays)]
        if invalid:
            return {'status': 'invalid_entries', 'key_prefix': prefix, 'entry_fields': sorted(fields),
                    'invalid_keys': invalid[:12]}
        if (scope := required.get('listing_scope')) and (missing := observed_record_rows(scope).keys() - content.keys()):
            return {'status': 'missing_observed_records', 'missing': sorted(missing)[:32]}
        if (rule := required.get('dated_references')) and (invalid_references := dated_references(content, rule)):
            return {'status': 'invalid_ledger_references', 'field': rule['field'], 'cutoff': rule['cutoff'],
                    'invalid_references': dict(list(invalid_references.items())[:12])}
        if len(integers) == 1 and 'dated_references' in required:
            amount_field, = integers
            refs_field = required['dated_references']['field']
            invalid = [key for key, values in voucher_settlements(required).items() if key in content
                       and (content[key][amount_field] != values['remaining']
                            or sorted(content[key][refs_field]) != sorted(values['references']))]
            if invalid:
                return {'status': 'invalid_ledger_totals', 'invalid_keys': invalid[:32]}
        return {'status': 'ok', 'entry_count': len(content)} if container else {'status': 'ok'}
    keys = required['root_keys'] if isinstance(required, dict) else required
    missing = [key for key in keys if not isinstance(content, dict) or key not in content]
    if missing:
        return {'status': 'missing_keys', 'missing_keys': missing}
    if keys and (unexpected := sorted(set(content) - set(keys), key=str)):
        return {'status': 'unexpected_keys', 'unexpected_keys': unexpected}
    if isinstance(required, dict):
        codes = set(required.get('catalog_codes', ()))
        def valid_code(code):
            if not isinstance(code, str) or not code.strip():
                return False
            if codes:
                return code in codes
            return (code.strip().casefold() not in {'không', 'none'}
                    and not code.casefold().endswith(('.pdf', '.docx', '.xlsx', '.csv', '.png', '.jpg', '.jpeg', '.zip')))

        invalid = [key for key in required['catalog_fields'] if not isinstance(content.get(key), list)
                   or any(not valid_code(code) for code in content[key])]
        if invalid:
            return {'status': 'invalid_catalog_codes', 'fields': invalid, 'catalog_codes': sorted(codes)}
    return {'status': 'ok'}
"""


WEB_SCRIPT_SETUP = """
import sys
import tempfile
from pathlib import Path

path = Path(sys.argv[1])
if not path.resolve().is_relative_to(Path('/app/output').resolve()):
    raise ValueError('Đường dẫn phải nằm trong /app/output.')
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp',
                                 prefix='harness-python-', suffix='.py', delete=False) as stream:
    stream.write(sys.argv[3])
    script_path = stream.name
print(f'HARNESS_PYTHON_SCRIPT={script_path}', flush=True)
namespace = {'__name__': '__main__'}
if len(sys.argv) > 6 and sys.argv[6]:
    namespace['plan'] = json.loads(Path(sys.argv[6]).read_text(encoding='utf-8'))
if sys.argv[2]:
    sys.path.insert(0, sys.argv[2])
    from task_web import fetch_json as _fetch_json, fetch_json_pages as _fetch_json_pages, fetch_page as _fetch_page, origin
    from task_web import DEFAULT_COOKIE_FILES, calendar_expiry, load_web_batch, load_web_records
    from task_web import submit_checked_form, submit_form as _submit_form
    from task_web import selected_pdf_rows, signed_totals
    sources = json.loads(sys.argv[4])
    cookies = {origin(url): source['cookie_file'] for url, source in sources.items() if source['cookie_file']}
    DEFAULT_COOKIE_FILES.update(cookies)

    def fetch_page(url, cookie_file=None, *, method='GET', data=None, allow_repeat=False):
        return _fetch_page(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, data=data, allow_repeat=allow_repeat)

    def load_page(url):
        saved = sources.get(url, {}).get('data_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_page(url)

    def fetch_json(url, cookie_file=None, *, method='GET', body=None, allow_repeat=False, operation_key=None):
        options = {'operation_key': operation_key} if operation_key is not None else {}
        return _fetch_json(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)),
                           method=method, body=body, allow_repeat=allow_repeat, **options)

    def load_json(url):
        saved = sources.get(url, {}).get('json_path')
        return json.loads(Path(saved).read_text(encoding='utf-8')) if saved else fetch_json(url)

    def fetch_json_pages(url, cookie_file=None, **kwargs):
        return _fetch_json_pages(url, cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(url)), **kwargs)

    def submit_form(page_url, fields, *, form_url=None, cookie_file=None, allow_repeat=False,
                    capture_forms=False, captured_page=None, operation_key=None):
        options = {}
        if capture_forms:
            options['capture_forms'] = True
        if captured_page:
            options['captured_page'] = captured_page
        if operation_key is not None:
            options['operation_key'] = operation_key
        return _submit_form(page_url, fields, form_url=form_url,
                            cookie_file=cookie_file if cookie_file is not None else cookies.get(origin(page_url)),
                            allow_repeat=allow_repeat, **options)

    namespace['fetch_page'] = fetch_page
    namespace['load_page'] = load_page
    namespace['load_web_batch'] = load_web_batch
    namespace['load_web_records'] = load_web_records
    namespace['calendar_expiry'] = calendar_expiry
    namespace['fetch_json'] = fetch_json
    namespace['fetch_json_pages'] = fetch_json_pages
    namespace['load_json'] = load_json
    namespace['submit_form'] = submit_form
    namespace['submit_checked_form'] = submit_checked_form
    namespace['selected_pdf_rows'] = selected_pdf_rows
    namespace['signed_totals'] = signed_totals
    if len(sys.argv) > 7:
        from task_web import load_invoice_attachments, purchase_order_rows, stock_movements
        reconciliation_sources = json.loads(sys.argv[7])
        source_data = {}
        if invoice_batches := reconciliation_sources.get('invoice_batches'):
            source_data['invoices'] = load_invoice_attachments(invoice_batches)
        if pdf_index := reconciliation_sources.get('pdf_index'):
            options = {'visual_rows': reconciliation_sources['visual_order_rows']} if 'visual_order_rows' in reconciliation_sources else {}
            source_data['purchase_orders'] = purchase_order_rows(pdf_index, active_label='Áp dụng', **options)
        if stock_batches := reconciliation_sources.get('stock_batches'):
            movements = source_data['stock_movements'] = stock_movements(stock_batches)
            stock_complete = True
            if stock_listing := reconciliation_sources.get('stock_listing'):
                listing = json.loads(Path(stock_listing).read_text(encoding='utf-8'))
                items = listing['items']
                stock_complete = (listing.get('nextOffset') is None and listing.get('total') == len(items)
                                  and {row['document'] for row in movements} == {item['id'] for item in items})
            if not stock_complete:
                source_data['stock_totals_error'] = 'Chưa tải đủ chi tiết chứng từ trong danh sách.'
            elif all(row['document'] and row['url'] for row in movements):
                try:
                    source_data['stock_totals'] = signed_totals(
                        movements, ('order', 'product'), sign_field='kind', value_field='quantity',
                        signs={'Nhập kho': 1, 'Xuất trả': -1}, reference_field='document',
                    )
                except ValueError as error:
                    source_data['stock_totals_error'] = str(error)
        requirements = json.loads(sys.argv[5])
        if isinstance(requirements, dict) and (ledger := requirements.get('dated_references')):
            source_data['ledger_rows'] = list(ledger_rows_through_cutoff(ledger))
            source_data['settlements'] = voucher_settlements(requirements)
        namespace['source_data'] = source_data
"""

RECONCILIATION_FACTS = """
def reconciliation_facts(sources, requirements):
    scope = requirements['listing_scope']
    records = observed_record_rows(scope, named=True)
    if not records:
        raise ValueError('Chưa xác minh được các phiếu đang chờ trong phạm vi.')
    facts = {}
    for record, row in records.items():
        matches = list(invoice_matches(row.values(), sources['invoices']))
        if len(matches) != 1 or record not in sources['settlements']:
            raise ValueError(f'{record}: cần một hóa đơn ghép duy nhất và số dư đã đối chiếu.')
        invoice, = matches
        key, order = invoice_identity(invoice)
        selected = sources['purchase_orders'].get(order + '.pdf')
        if (not selected or selected['unparsed_rows'] or len(selected['sellers']) != 1
                or not selected['items'] or not invoice['lines']):
            raise ValueError(f'{record}: cần đủ các dòng hiệu lực của đơn {order}.')
        invoice_items = {}
        for line in invoice['lines']:
            code = line['mhhdvu']
            if not code or code in invoice_items:
                raise ValueError(f'{record}: mã hàng hóa đơn thiếu hoặc trùng.')
            invoice_items[code] = (int(line['sluong']), int(line['dgia']))
        stock = {sku: data['total'] for (parent, sku), data in sources['stock_totals'].items() if parent == order}
        order_items = {}
        for line in selected['items']:
            codes = set(line['codes'])
            corroborated = codes & (invoice_items.keys() | stock.keys())
            if len(corroborated) > 1 or len(codes) > 1 and not corroborated:
                raise ValueError(f'{record}: mã hàng OCR còn mơ hồ.')
            code = next(iter(corroborated or codes))
            if code in order_items:
                raise ValueError(f'{record}: mã hàng đơn mua trùng.')
            order_items[code] = (line['quantity'], line['unit_price'])
        settlement = sources['settlements'][record]
        proposed = row.get('số tiền', '')
        if not re.fullmatch(r'[0-9]+(?:[.][0-9]{3})* *(?:đ|VND)?', proposed, re.I):
            raise ValueError(f'{record}: không đọc được số tiền phiếu.')
        voucher_amount = int(re.match(r'[0-9.]+', proposed)[0].replace('.', ''))
        order_quantity = {code: value[0] for code, value in order_items.items()}
        invoice_quantity = {code: value[0] for code, value in invoice_items.items()}
        stock_quantity = {code: qty for code, qty in stock.items() if qty}
        facts[record] = {**settlement, 'invoice_number': key[-1],
            'seller_mismatch': key[0] != selected['sellers'][0]['tax_id'],
            'zero_remaining': settlement['remaining'] == 0,
            'quantity_mismatch': stock_quantity != order_quantity or stock_quantity != invoice_quantity,
            'amount_mismatch': (
                any(invoice_items[code][1] != item[1] for code, item in order_items.items() if code in invoice_items)
                or sum(line['line_total'] for line in selected['items']) != int(invoice['payment']['tgtttbso'])
                or voucher_amount != settlement['remaining']
            )}
    return facts

def apply_reconciliation_rules(facts, rules, requirements):
    conditions = {'seller_mismatch', 'zero_remaining', 'quantity_mismatch', 'amount_mismatch'}
    if {rule['condition'] for rule in rules} != conditions or len(rules) != len(conditions):
        raise ValueError('Cần đủ bốn điều kiện và đúng thứ tự ưu tiên trong quy chế.')
    if any(not re.fullmatch('[A-Z][A-Z0-9_]+', rule['code']) for rule in rules):
        raise ValueError('Mã lý do phải lấy nguyên văn từ quy chế.')
    if len({rule['code'] for rule in rules}) != len(rules):
        raise ValueError('Các điều kiện phải có mã lý do phân biệt.')
    amount_field, = requirements['entry_integers']
    rejected_field, = requirements['root_lists']
    references_field = requirements['dated_references']['field']
    if set(requirements['entry_fields']) != {'status', 'reason_code', amount_field, references_field}:
        raise ValueError('Lược đồ báo cáo cần trạng thái, lý do, số dư và bút toán.')
    entries, rejected = {}, []
    for record, fact in facts.items():
        reason = next((rule['code'] for rule in rules if fact[rule['condition']]), None)
        if reason:
            rejected.append(fact['invoice_number'])
        elif fact['remaining'] <= 0:
            raise ValueError(f'{record}: quy chế không cho duyệt số dư không dương.')
        entries[record] = {'status': 'Từ chối' if reason else 'Đã duyệt', 'reason_code': reason,
                           amount_field: fact['remaining'], references_field: fact['references']}
    return {requirements['container_key']: entries, rejected_field: rejected}
"""


BUILD_JSON = JSON_OUTPUT_CHECK + WEB_SCRIPT_SETUP + RECONCILIATION_FACTS + """
def output_file_identity(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


requirements = json.loads(sys.argv[5])
if isinstance(requirements, dict) and 'listing_scope' in requirements and 'source_data' in namespace:
    source_data = namespace['source_data']
    if {'invoices', 'purchase_orders', 'settlements', 'stock_totals'} <= source_data.keys():
        try:
            source_data['facts'] = reconciliation_facts(source_data, requirements)
        except (KeyError, TypeError, ValueError) as error:
            source_data['facts_error'] = str(error)
            print(f'Không thể ghép đầy đủ nguồn đối chiếu. {error}')
        else:
            namespace['apply_reconciliation_rules'] = lambda rules: apply_reconciliation_rules(
                source_data['facts'], rules, requirements,
            )
before = output_file_identity(path)
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
result = namespace.get('result')
shape = output_shape(result, requirements)
if 'result' in namespace and shape['status'] == 'ok':
    content = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_text(content + '\\n', encoding='utf-8')
        temporary.replace(path)
    print(f'Đã ghi {path}: {content[:2000]}')
elif (path.resolve().is_relative_to(Path('/app/output').resolve()) and path.is_file()
      and output_file_identity(path) != before):
    saved = json.loads(path.read_text(encoding='utf-8-sig'))
    shape = output_shape(saved, requirements)
    if shape['status'] != 'ok':
        raise ValueError(f'Tệp vừa ghi sai cấu trúc JSON của đề: {shape}')
    content = json.dumps(saved, ensure_ascii=False, allow_nan=False, indent=2)
    print(f'Đã đọc lại {path}: {content[:2000]}')
elif 'result' not in namespace:
    raise ValueError('Script phải gán toàn bộ kết quả vào biến result.')
else:
    raise ValueError(f'Kết quả sai cấu trúc JSON của đề: {shape}')
"""

UPDATE_WEB_STATE = JSON_OUTPUT_CHECK + WEB_SCRIPT_SETUP + """
original = path.read_text(encoding='utf-8')
report = json.loads(original)
requirements = json.loads(sys.argv[5])
shape = output_shape(report, requirements)
if shape['status'] != 'ok':
    raise ValueError(f'Báo cáo sai cấu trúc JSON của đề: {shape}')
namespace['report'] = report
if sys.argv[2] and len(sys.argv) > 7:
    from task_web import AUTO_CONFIRM_POSTS
    for source_url, source in sources.items():
        for form in source.get('forms', ()):
            if form['method'] == 'POST' and origin(form['url']) == origin(source_url):
                fields = {field['name'] for field in form['fields']
                          if field.get('type', '').lower() not in {'button', 'submit'}}
                if fields:
                    AUTO_CONFIRM_POSTS.setdefault(form['url'], []).append(fields)
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
verified = namespace.get('verified_records')
if isinstance(verified, dict) and isinstance(requirements, dict) and (container := requirements.get('container_key')):
    entries = report[container]
    fields = set(requirements.get('entry_enums', ()))
    fields.update(field for field in requirements['entry_fields'] if field in {'reason_code', 'ma_ly_do'})
    if (entries and fields and verified.keys() == entries.keys() and all(
        isinstance(saved, dict) and saved == {field: entries[key][field] for field in fields}
        for key, saved in verified.items()
    ) and path.read_text(encoding='utf-8') == original):
        print(f'HARNESS_VERIFIED_RECORDS={len(verified)}', flush=True)
"""

SAVE_IMAGE_TEXT = """
import json
import sys
import tempfile

prefix = sys.argv[2] if len(sys.argv) > 2 else 'image-text-'
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix=prefix,
                                 suffix='.json', delete=False) as stream:
    stream.write(sys.argv[1])
print(json.dumps({'ok': True, 'path': stream.name}))
"""


# Only concrete file paths in the task's output directory are checked automatically.
OUTPUT_PATH = re.compile(r"`(/app/output/[^`\r\n]+)`|(/app/output/[^\s`'\"<>|,;()]+)")
PACKAGE_PATH = re.compile(r"`(/app/output/[^`<>\r\n]+/)<[^`<>\r\n]+>`")
PACKAGE_HEADER = re.compile(r'\btên\s+(?:tệp|file)\s+(?:nộp\s+)?bắt buộc\b|\brequired\s+(?:file\s+name|filename)\b', re.I)
PACKAGE_ROW = re.compile(r'^[ \t]*([A-Z0-9][A-Z0-9_.-]{1,30})[ \t]{2,}.*?[ \t]{2,}([^\s/\\]+\.[a-zA-Z0-9]{2,5})[ \t]*$')
KEY_LIST = re.compile(r"(?:\bkhóa|\bkeys?)\s*\(\s*(`[^`\r\n]+`(?:\s*,\s*`[^`\r\n]+`)+)\s*\)", re.IGNORECASE)
JSON_FENCE = re.compile(r"^[ \t]*```json[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.IGNORECASE | re.MULTILINE | re.DOTALL)
JSON_TEMPLATE_VALUE = r'"(?:\\.|[^"\\])*"|<[^<>\r\n]+>|\b(?:null|true|false)\b'
JSON_TEMPLATE_TOKEN = re.compile(
    rf'(?P<value>{JSON_TEMPLATE_VALUE})(?P<choices>(?:[ \t]*\|[ \t]*(?:{JSON_TEMPLATE_VALUE}))+)?'
    r'|(?P<ellipsis>,\s*\.\.\.(?=\s*[}\]]))'
)
WORKBOOK_OUTPUT_SHAPE = """
import sys
from copy import copy
from pathlib import Path
from xml.etree.ElementTree import ParseError, fromstring
from zipfile import BadZipFile, ZipFile

def workbook_sheets(path):
    with ZipFile(path) as archive:
        root = fromstring(archive.read('xl/workbook.xml'))
    return [sheet.attrib['name'] for sheet in root.findall('./{*}sheets/{*}sheet')]

def same_workbook_cell(left, right):
    if left is None or right is None:
        cell = left if right is None else right
        return cell is None or (cell.value is None and not cell.has_style
                                and cell.comment is None and cell.hyperlink is None)
    return (left.value == right.value and left.data_type == right.data_type
            and left.number_format == right.number_format and left.comment == right.comment
            and left.hyperlink == right.hyperlink
            and all(copy(getattr(left, attr)) == copy(getattr(right, attr))
                    for attr in ('font', 'fill', 'border', 'alignment', 'protection')))

def same_sheet(original, result):
    if (original.sheet_state != result.sheet_state
            or original.max_row != result.max_row or original.max_column != result.max_column
            or set(original.merged_cells.ranges) != set(result.merged_cells.ranges)):
        return False
    return all(same_workbook_cell(original._cells.get(key), result._cells.get(key))
               for key in original._cells.keys() | result._cells.keys())

def workbook_range_changes(original, result, edits):
    from openpyxl.utils.cell import get_column_letter, range_boundaries

    permitted = {}
    for edit in edits:
        sheet, cells = edit['sheet'], edit['cells'].upper()
        if sheet not in original.sheetnames or sheet not in result.sheetnames:
            return {'status': 'workbook_edit_sheet_missing', 'sheet': sheet}
        left, top, right, bottom = range_boundaries(cells)
        if not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576):
            return {'status': 'workbook_invalid_edit_range', 'sheet': sheet, 'cells': cells}
        permitted.setdefault(sheet, []).append((left, top, right, bottom))

    changes = []
    for before in original.worksheets:
        after = result[before.title]
        ranges = permitted.get(before.title, ())
        if before.sheet_state != after.sheet_state:
            return {'status': 'workbook_sheet_visibility_changed', 'sheet': before.title}
        for merged in set(before.merged_cells.ranges) ^ set(after.merged_cells.ranges):
            if not any(left <= merged.min_col <= merged.max_col <= right
                       and top <= merged.min_row <= merged.max_row <= bottom for left, top, right, bottom in ranges):
                return {'status': 'workbook_merges_outside_edit_ranges', 'sheet': before.title, 'cells': str(merged)}
        # Normal-mode openpyxl sheets store populated or styled cells sparsely.
        for row, column in sorted(before._cells.keys() | after._cells.keys()):
            if any(left <= column <= right and top <= row <= bottom for left, top, right, bottom in ranges):
                continue
            if not same_workbook_cell(before._cells.get((row, column)), after._cells.get((row, column))):
                changes.append({'sheet': before.title, 'cell': f'{get_column_letter(column)}{row}'})
                if len(changes) == 12:
                    return {'status': 'workbook_cells_outside_edit_ranges', 'cells': changes}
    return {'status': 'workbook_cells_outside_edit_ranges', 'cells': changes} if changes else {}

def workbook_shape(path, shape):
    source = Path(shape['workbook_source'])
    try:
        names = workbook_sheets(path)
        source_names = workbook_sheets(source)
    except (OSError, BadZipFile, KeyError, ParseError):
        return {'status': 'invalid_workbook'}
    if shape['same_sheets'] and names != source_names:
        return {'status': 'workbook_sheet_order_changed', 'source_sheets': source_names, 'output_sheets': names}
    protected = [name for name in shape['protected_sheets'] if name in source_names]
    if missing := [name for name in protected if name not in names]:
        return {'status': 'workbook_protected_sheets_missing', 'sheets': missing}
    if protected or shape.get('workbook_edit_ranges'):
        sys.path.append('__EXCEL_DEPENDENCIES__')
        try:
            from openpyxl import load_workbook
        except ImportError:
            return {'status': 'check_unavailable'}
        try:
            original = load_workbook(source)
            result = load_workbook(path)
            changed = [name for name in protected if not same_sheet(original[name], result[name])]
            if not changed and shape.get('workbook_edit_ranges'):
                if differences := workbook_range_changes(original, result, shape['workbook_edit_ranges']):
                    return differences
        except (OSError, BadZipFile, KeyError, ParseError, ValueError):
            return {'status': 'invalid_workbook'}
        if changed:
            return {'status': 'workbook_protected_sheets_changed', 'sheets': changed}
    return {'status': 'ok', 'sheets': names, 'preserved_sheets': protected,
            **({'edit_ranges_checked': shape['workbook_edit_ranges']} if shape.get('workbook_edit_ranges') else {})}
""".replace('__EXCEL_DEPENDENCIES__', EXCEL_DEPENDENCIES)

WRITE_SCOPED_WORKBOOK = WORKBOOK_OUTPUT_SHAPE + """
import json
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from tempfile import TemporaryDirectory
import openpyxl
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import range_boundaries


def workbook_note_key(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().split())


def workbook_note_decisions(classifications):
    decisions = {}
    for text, classification in classifications.items():
        normalized = workbook_note_key(text)
        if normalized in decisions and decisions[normalized] != classification:
            raise ValueError(f'Ghi chú {text!r} có hai cách phân loại.')
        decisions[normalized] = classification
    return decisions


def workbook_note_groups(groups):
    decisions = {}
    for category, notes in groups.items():
        for text in notes:
            if decisions.setdefault(text, category) != category:
                raise ValueError(f'Ghi chú {text!r} có hai cách phân loại.')
    return decisions


def classify_workbook_notes(sheet, classifications, *, column, first_row, last_row):
    decisions = workbook_note_decisions(classifications)
    result, unknown = {}, {}
    for row_number, (value,) in enumerate(sheet.iter_rows(
        min_row=first_row, max_row=last_row, min_col=column, max_col=column, values_only=True
    ), first_row):
        normalized = workbook_note_key(str(value)) if value is not None else ''
        if not normalized:
            continue
        if normalized not in decisions:
            unknown.setdefault(normalized, (row_number, str(value)))
        else:
            result[row_number] = decisions[normalized]
    if unknown:
        sample = [(row, text[:160]) for row, text in list(unknown.values())[:12]]
        raise ValueError(f'Còn {len(unknown)} ghi chú chưa phân loại, gồm các cặp dòng và ghi chú: {sample!r}.')
    return result


def workbook_record_key(value):
    if value is None:
        return ''
    text = unicodedata.normalize('NFKC', str(value)).casefold()
    return re.sub(r'[\\s\\-‐‑‒–—]+', '', text)


def workbook_cancelled_ids(identifiers, cancellation_notes):
    '''Resolve each already classified cancellation note against the source identifiers.'''
    known = sorted({key for value in identifiers if (key := workbook_record_key(value))},
                   key=lambda key: (-len(key), key))
    if not cancellation_notes:
        return set()
    patterns = []
    for key in known:
        parts = filter(None, re.split(r'(\\d+)', key))
        patterns.append(r'[ \\t\\-‐‑‒–—]*'.join(map(re.escape, parts)))
    matcher = re.compile(r'(?<!\\w)(?:' + '|'.join(patterns) + r')(?!\\w)') if patterns else None
    cancelled, unresolved = set(), []
    for row, note in cancellation_notes.items():
        text = workbook_note_key(unicodedata.normalize('NFKC', str(note)))
        matches = {workbook_record_key(match.group()) for match in matcher.finditer(text)} if matcher else set()
        if len(matches) == 1:
            cancelled.update(matches)
        else:
            unresolved.append((row, sorted(matches)))
    if unresolved:
        raise ValueError(f'Cần đối chiếu mã chứng từ trong các dòng hủy: {unresolved[:12]!r}.')
    return cancelled


def ledger_date(value, order):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parts = re.fullmatch(r'([0-9]{1,4})[-/.]([0-9]{1,2})[-/.]([0-9]{1,4})', str(value).strip())
    if not parts:
        raise ValueError(f'Ngày không hợp lệ: {value!r}.')
    fields = dict(zip('ymd' if len(parts[1]) == 4 else order, map(int, parts.groups())))
    try:
        return date(fields['y'], fields['m'], fields['d'])
    except ValueError:
        raise ValueError(f'Không đọc được ngày {value!r} theo thứ tự {order}.') from None


def reviewed_date_order(source, plan):
    order = plan['date_order']
    if order != 'ymd':
        return order
    trailing_year = []
    for (value,) in source.iter_rows(min_row=plan['source_first_row'], min_col=plan['source_date_column'],
                                     max_col=plan['source_date_column'], values_only=True):
        if isinstance(value, str) and (match := re.fullmatch(r'(\\d{1,2})[-/.](\\d{1,2})[-/.]\\d{4}', value.strip())):
            trailing_year.append(tuple(map(int, match.groups())))
    if not trailing_year:
        return order
    candidates = {'dmy' for day, _ in trailing_year if day > 12} | {'mdy' for _, day in trailing_year if day > 12}
    if len(candidates) != 1:
        raise ValueError('Cột ngày phiếu có năm ở cuối. Cần chỉ rõ date_order là dmy hoặc mdy theo dữ liệu.')
    return candidates.pop()


def workbook_cell_value(cell):
    value = cell.value
    if value == '':
        return None
    if cell.data_type == 'f' and not isinstance(value, str):
        return type(value).__name__, vars(value)
    if isinstance(value, datetime) and value == datetime.combine(value.date(), datetime.min.time()):
        return value.date()
    return value


def workbook_values(book):
    return {(sheet.title, cell.coordinate): value for sheet in book.worksheets for cell in sheet._cells.values()
            if (value := workbook_cell_value(cell)) is not None}


def workbook_merged_column(sheet, column):
    labels = {}
    for region in sheet.merged_cells.ranges:
        if region.min_col <= column <= region.max_col:
            value = sheet.cell(region.min_row, region.min_col).value
            labels.update(dict.fromkeys(range(region.min_row, region.max_row + 1), value))
    return labels


def write_reviewed_updates(plan):
    source = workbook[plan['source_sheet']]
    target = workbook[plan['target_sheet']]
    status = classify_workbook_notes(source, workbook_note_groups(plan['status_groups']),
                                     column=plan['status_column'], first_row=plan['source_first_row'],
                                     last_row=source.max_row)
    date_order = reviewed_date_order(source, plan)
    reviews = defaultdict(list)
    for row, classification in status.items():
        if classification != 'apply':
            continue
        identifier = source.cell(row, plan['source_id_column']).value
        key = workbook_note_key(str(identifier)) if identifier is not None else ''
        value = source.cell(row, plan['source_value_column']).value
        if not key or value is None:
            raise ValueError(f'Phiếu được áp dụng ở dòng {row} thiếu mã hoặc giá trị.')
        when = ledger_date(source.cell(row, plan['source_date_column']).value, date_order)
        reviews[key].append((when, row, value))
    target_rows = defaultdict(list)
    for row in range(plan['target_first_row'], target.max_row + 1):
        identifier = target.cell(row, plan['target_id_column']).value
        key = workbook_note_key(str(identifier)) if identifier is not None else ''
        if key in reviews:
            target_rows[key].append(row)
    updates = []
    for key, entries in reviews.items():
        if len(target_rows[key]) != 1:
            raise ValueError(f'Cần đúng một dòng đích cho mã {key!r}.')
        latest = max(when for when, _, _ in entries)
        choices = [(row, value) for when, row, value in entries if when == latest]
        row, value = choices[0]
        if any(other != value for _, other in choices[1:]):
            raise ValueError(f'Nhiều phiếu cùng ngày với kết quả khác nhau tại các dòng {[r for r, _ in choices]!r}.')
        cell = target.cell(target_rows[key][0], plan['target_value_column'])
        updates.append((cell, value, row))
    for cell, value, _ in updates:
        cell.value = value
    print(json.dumps({'review_rows_applied': [row for _, _, row in updates],
                      'cells_updated': [cell.coordinate for cell, _, _ in updates]}))
    return target.title, {cell.coordinate: value for cell, value, _ in updates}


def ledger_amount(value, grouping, decimal, suffixes):
    if value is None:
        return Decimal(0)
    text = re.sub(r'\\s+', '', str(value))
    if isinstance(value, str):
        normalized_suffixes = {re.sub(r'\\s+', '', suffix) for suffix in suffixes} - {''}
        for suffix in sorted(normalized_suffixes, key=len, reverse=True):
            if text.casefold().endswith(suffix.casefold()):
                text = text[:-len(suffix)]
                break
        if text in ('', '-'):
            return Decimal(0)
        if grouping:
            text = text.replace(grouping, '')
        if decimal and decimal != '.':
            text = text.replace(decimal, '.')
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f'Số tiền không hợp lệ: {value!r}.') from None
    if not amount.is_finite():
        raise ValueError(f'Số tiền không hữu hạn: {value!r}.')
    return amount


def write_period_ledger(ledger, edit):
    sheet = workbook[edit['sheet']]
    left, top, right, bottom = range_boundaries(edit['cells'])
    first, last = requirements.get('workbook_journal_rows', ledger['journal_rows'])
    date_col, id_col, note_col, end_col = (ledger[key] for key in
                                          ('date_column', 'id_column', 'note_column', 'period_end_column'))
    amount_columns = ledger['amount_columns']
    grouping, decimal = ledger['group_separator'], ledger['decimal_separator']
    input_columns = {date_col, id_col, note_col, *amount_columns}
    if (first > last or last > sheet.max_row or last - first >= 50000
            or first <= bottom and last >= top and any(left <= column <= right for column in input_columns)
            or len(amount_columns) != right - left + 1
            or len(input_columns) != 3 + len(amount_columns)
            or max(date_col, id_col, note_col, end_col, *amount_columns) > sheet.max_column
            or left <= end_col <= right or grouping and grouping == decimal):
        raise ValueError('Kiểm lại phạm vi nhật ký, cột nguồn, cột chốt kỳ và định dạng số.')

    note_actions = classify_workbook_notes(sheet, workbook_note_groups(ledger['note_groups']),
                                           column=note_col, first_row=first, last_row=last)
    exclude_proxy = requirements.get('workbook_excludes_proxy_payments')
    exclude_unsettled = requirements.get('workbook_excludes_unsettled_advances')
    if exclude_proxy or exclude_unsettled:
        for row, action in note_actions.items():
            if action != 'keep':
                continue
            note = workbook_note_key(str(sheet.cell(row, note_col).value))
            explicit_proxy = (
                exclude_proxy and re.fullmatch(r'(?:chi|trả|thanh toán) hộ(?: [^\\W\\d_]+){1,8}', note)
                and not re.search(r'\\b(?:không|chưa|đã|hoàn|quyết toán|tất toán|hủy|huỷ|trước đây|sau khi)\\b', note)
            )
            explicit_unsettled = (
                exclude_unsettled and re.match(r'(?:khoản )?(?:tạm ứng|ứng trước)\\b', note)
                and re.search(r'\\b(?:chưa|chờ) (?:được )?(?:hoàn ứng|quyết toán|tất toán)\\b', note)
                and not re.search(r'\\b(?:không|đã|trước đây|sau khi)\\b', note)
            )
            if explicit_proxy or explicit_unsettled:
                note_actions[row] = 'exclude'
    ids = {row: workbook_record_key(sheet.cell(row, id_col).value) for row in range(first, last + 1)}
    cancelled = workbook_cancelled_ids(ids.values(), {
        row: sheet.cell(row, note_col).value for row, action in note_actions.items() if action == 'cancel'
    })
    excluded = cancelled | {ids[row] for row, action in note_actions.items() if action == 'exclude' and ids[row]}

    order = ledger['date_order']
    closing_day = requirements.get('workbook_monthly_closing_day')
    starts = None if closing_day else date.fromisoformat(ledger['first_period_start'])
    periods = []
    for row in range(top, bottom + 1):
        ends = ledger_date(sheet.cell(row, end_col).value, order)
        if closing_day:
            if ends.day != closing_day:
                raise ValueError(f'Ngày chốt tại dòng {row} khác ngày {closing_day} đã nêu trong đề.')
            previous_month_end = ends.replace(day=1) - timedelta(days=1)
            starts = previous_month_end.replace(day=closing_day) + timedelta(days=1)
        if ends < starts or periods and starts <= periods[-1][1]:
            raise ValueError(f'Kiểm ngày chốt và thứ tự các kỳ tại dòng {row}.')
        periods.append((starts, ends))
        starts = ends + timedelta(days=1)

    totals = [[Decimal(0) for _ in amount_columns] for _ in periods]
    seen = {}
    for row, identifier in ids.items():
        if not identifier or identifier in excluded or note_actions.get(row) == 'cancel':
            continue
        day = ledger_date(sheet.cell(row, date_col).value, order)
        period = next((index for index, (start, end) in enumerate(periods) if start <= day <= end), None)
        amounts = tuple(ledger_amount(sheet.cell(row, column).value, grouping, decimal, ledger['currency_suffixes'])
                        for column in amount_columns) if period is not None else ()
        record = period, amounts
        if identifier in seen:
            if record != seen[identifier]:
                raise ValueError(f'Các bản ghi trùng {identifier!r} có kỳ hoặc số tiền khác nhau, gồm dòng {row}.')
            continue
        seen[identifier] = record
        if period is not None:
            totals[period] = [total + amount for total, amount in zip(totals[period], amounts)]

    rows = [[int(value) if value == value.to_integral_value() else float(value) for value in period] for period in totals]
    for row, values in enumerate(rows, top):
        for column, value in enumerate(values, left):
            sheet.cell(row, column).value = value
    print(json.dumps({'cancelled_ids': sorted(cancelled), 'excluded_ids': sorted(excluded - cancelled),
                      'counted_ids': sum(period is not None for period, _ in seen.values()),
                      'totals': rows}, ensure_ascii=False))
    return rows


def split_workbook_items(text, separators):
    start = depth = 0
    for index, char in enumerate(text):
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth < 0:
                raise ValueError(f'Dấu ngoặc không khớp trong ô {text[:160]!r}.')
        elif char in separators and depth == 0:
            yield text[start:index].strip()
            start = index + 1
    if depth:
        raise ValueError(f'Dấu ngoặc không khớp trong ô {text[:160]!r}.')
    yield text[start:].strip()


def expand_workbook_items(rows, parse_item, include_notes, *, separators=',;\\n', note_examples=None):
    decisions = workbook_note_decisions(include_notes)
    if any(type(decision) is not bool for decision in decisions.values()):
        raise ValueError('Mỗi ghi chú cần giá trị True để giữ hoặc False để bỏ.')
    groups, unknown = {}, {}
    for group, cell in rows:
        items = groups.setdefault(group, {})
        if cell is None:
            continue
        for item in split_workbook_items(str(cell), separators):
            if not item:
                continue
            label, marker, note = item.partition('(')
            if marker and not note.endswith(')'):
                raise ValueError(f'Ghi chú phải nằm sau giá trị trong mục {item[:160]!r}.')
            raw_note = note[:-1].strip()
            if note := workbook_note_key(raw_note):
                if note_examples is not None and len(note_examples) <= 24:
                    note_examples.setdefault(note, raw_note)
                if note not in decisions:
                    unknown.setdefault(note, (group, item[:160]))
                    continue
                if not decisions[note]:
                    continue
            identifier = parse_item(label.strip())
            if identifier is None:
                raise ValueError(f'Chưa đọc được giá trị trong mục {label.strip()[:160]!r}.')
            items.setdefault(identifier, None)
    if unknown:
        raise ValueError(f'Còn ghi chú chưa phân loại trong các mục: {list(unknown.values())[:12]!r}.')
    return [(group, item) for group, items in groups.items() for item in (items or (None,))]


def write_numeric_expansion(plan):
    source = workbook[plan['source_sheet']]
    target = workbook[plan['target_sheet']]
    first, last = plan['source_rows']
    group_col, item_col = plan['group_column'], plan['item_column']
    if (source is target or first > last or last > source.max_row or last - first >= 50000
            or group_col == item_col or max(group_col, item_col) > source.max_column
            or target.merged_cells.ranges):
        raise ValueError('Kiểm lại sheet, cột, phạm vi nguồn và vùng gộp trên sheet đích.')
    prefixes = sorted({unicodedata.normalize('NFKC', item).casefold() for item in plan['prefixes']}, key=len, reverse=True)
    optional_prefix = '(?:(?:' + '|'.join(map(re.escape, prefixes)) + r')\\s*)?' if prefixes else ''
    item_pattern = re.compile(optional_prefix + r'-?\\s*([0-9]+)')

    def parse_item(text):
        match = item_pattern.fullmatch(unicodedata.normalize('NFKC', text).casefold())
        return int(match[1]) if match else None

    decisions = workbook_note_decisions({note: True for note in plan['keep_notes']})
    for note in plan['exclude_notes']:
        normalized = workbook_note_key(note)
        if decisions.get(normalized) is True:
            raise ValueError(f'Ghi chú {note!r} có hai cách phân loại.')
        decisions[normalized] = False
    sources = []
    for row in range(first, last + 1):
        group, items = source.cell(row, group_col).value, source.cell(row, item_col).value
        if group is None or isinstance(group, str) and not group.strip():
            if items is not None:
                raise ValueError(f'Mục ở dòng {row} thiếu khóa nhóm.')
            continue
        sources.append((group, items))
    notes = {}
    rows = [plan['headers'], *(list(row) for row in expand_workbook_items(
        sources, parse_item, decisions, note_examples=notes))]
    for cell in target._cells.values():
        cell.value = None
    for number, row in enumerate(rows, 1):
        for column, value in enumerate(row, 1):
            target.cell(number, column).value = value
    review_notes = list(notes.values()) if len(notes) <= 24 and all(len(note) <= 150 for note in notes.values()) else []
    print(json.dumps({'groups': len(dict.fromkeys(group for group, _ in sources)),
                      'result_rows': len(rows) - 1, 'note_examples': review_notes}, ensure_ascii=False))
    return {'sheet': target.title, 'cells': f'A1:B{len(rows)}'}, rows


def monthly_group_maxima(rows, transfers=()):
    '''Sum monthly adjustments, apply dated transfers, and pick the first maximum per group.'''
    base = {}
    totals = defaultdict(int)
    for row, group, period, kind, amount in rows:
        if kind == 'skip':
            continue
        key = (group, period)
        if kind == 'base':
            if key in base:
                raise ValueError(f'Có nhiều dòng gốc cho nhóm và kỳ {key!r}.')
            base[key] = row
        elif kind != 'adjustment':
            raise ValueError(f'Loại dòng không hợp lệ tại dòng {row}: {kind!r}.')
        totals[key] += amount
    if missing := totals.keys() - base.keys():
        raise ValueError(f'Không thấy dòng gốc cho nhóm và kỳ: {sorted(missing)!r}.')
    migrations = defaultdict(dict)
    for source, target, start in transfers:
        if start in migrations[source] and migrations[source][start] != target:
            raise ValueError(f'Có nhiều nhóm nhận cho {source!r} từ kỳ {start!r}.')
        migrations[source][start] = target

    combined = defaultdict(int)
    for (group, period), amount in totals.items():
        target = group
        seen = set()
        while target in migrations:
            active = [start for start in migrations[target] if start <= period]
            if not active:
                break
            if target in seen:
                raise ValueError(f'Chuyển nhóm thành vòng lặp tại {group!r}, kỳ {period!r}.')
            seen.add(target)
            target = migrations[target][max(active)]
        if (target, period) not in base:
            raise ValueError(f'Không thấy dòng gốc của nhóm nhận {target!r} tại kỳ {period!r}.')
        combined[target, period] += amount

    maxima = {}
    for key, amount in combined.items():
        group, _ = key
        row = base[key]
        previous = maxima.get(group)
        if previous is None or (-amount, row) < (-previous['total'], previous['row']):
            maxima[group] = {'row': row, 'total': amount}
    return maxima


def workbook_month(value):
    if isinstance(value, date):
        return value.year, value.month
    text = str(value).strip()
    if match := re.fullmatch(r'([0-9]{4})[-/.]([0-9]{1,2})', text):
        year, month = map(int, match.groups())
    elif match := re.fullmatch(r'[^0-9]*([0-9]{1,2})\\s*[-/.]\\s*([0-9]{4})', text):
        month, year = map(int, match.groups())
    else:
        raise ValueError(f'Tháng không hợp lệ: {value!r}.')
    if not (1 <= year <= 9999 and 1 <= month <= 12):
        raise ValueError(f'Tháng không hợp lệ: {value!r}.')
    return year, month


def workbook_reference_rows(spec, columns):
    sheet = workbook[spec['sheet']]
    first = spec['first_row']
    last = spec.get('last_row', sheet.max_row)
    positions = [spec[key] for key in columns]
    if (first > last or last > sheet.max_row or last - first >= 50000
            or max(positions) > sheet.max_column or len(set(positions)) != len(positions)):
        raise ValueError(f'Kiểm lại phạm vi và cột nguồn của sheet {sheet.title!r}.')
    for row in range(first, last + 1):
        values = tuple(sheet.cell(row, column).value for column in positions)
        if all(value is None for value in values):
            continue
        if any(value is None for value in values):
            raise ValueError(f'Thiếu giá trị tham chiếu ở sheet {sheet.title!r}, dòng {row}.')
        yield values


def write_monthly_maxima(plan, edit):
    sheet = workbook[edit['sheet']]
    left, top, right, bottom = range_boundaries(edit['cells'])
    group, month, revenue, note = (plan[key] for key in ('group_column', 'month_column', 'amount_column', 'note_column'))
    grouping, decimal, suffixes = (plan[key] for key in ('group_separator', 'decimal_separator', 'currency_suffixes'))
    if (left != right or bottom > sheet.max_row or bottom - top >= 50000 or max(group, month, revenue, note) > sheet.max_column
            or len({left, group, month, revenue, note}) != 5 or grouping and grouping == decimal):
        raise ValueError('Kiểm lại cột và phạm vi ghi cực đại.')
    kinds = classify_workbook_notes(sheet, workbook_note_groups(plan['note_groups']),
                                    column=note, first_row=top, last_row=bottom)

    transfers = []
    if transfer_table := plan.get('transfers'):
        for origin, target, start in workbook_reference_rows(transfer_table, ('old_column', 'new_column', 'month_column')):
            old, new = workbook_record_key(origin), workbook_record_key(target)
            if not old or not new or old == new:
                raise ValueError(f'Ánh xạ chuyển nhóm không hợp lệ: {origin!r}, {target!r}.')
            transfers.append((old, new, workbook_month(start)))

    rates = {}
    exchange = plan.get('exchange_rates')
    foreign_suffix = exchange['currency_suffix'].casefold() if exchange else ''
    if exchange:
        for period_text, value in workbook_reference_rows(exchange, ('month_column', 'rate_column')):
            period = workbook_month(period_text)
            rate = ledger_amount(value, grouping, decimal, ())
            if rate <= 0 or rates.setdefault(period, rate) != rate:
                raise ValueError(f'Tỷ giá không hợp lệ hoặc mâu thuẫn tại tháng {period!r}.')

    rows = []
    for row in range(top, bottom + 1):
        kind = kinds.get(row, 'base')
        if kind == 'skip':
            continue
        label = workbook_record_key(sheet.cell(row, group).value)
        value = sheet.cell(row, revenue).value
        period_text = sheet.cell(row, month).value
        if not label and value is None and period_text is None:
            continue
        if not label or value is None:
            raise ValueError(f'Thiếu mã nhóm hoặc giá trị ở dòng {row}.')
        period = workbook_month(period_text)
        foreign = foreign_suffix and isinstance(value, str) and value.strip().casefold().endswith(foreign_suffix)
        if foreign and period not in rates:
            raise ValueError(f'Thiếu tỷ giá ở dòng {row} cho tháng {period!r}.')
        amount = ledger_amount(value, grouping, decimal, (foreign_suffix,) if foreign else suffixes)
        rows.append((row, label, period, kind, amount * rates[period] if foreign else amount))
    maxima = monthly_group_maxima(rows, transfers)
    by_row = {entry['row']: entry['total'] for entry in maxima.values()}
    values = []
    for row in range(top, bottom + 1):
        amount = by_row.get(row)
        number = None if amount is None else int(amount) if amount == amount.to_integral_value() else float(amount)
        sheet.cell(row, left).value = number
        values.append([number])
    print(json.dumps({'maximum_rows': sorted(by_row), 'transfers': len(transfers), 'exchange_periods': len(rates)}))
    return edit, values


output = Path(sys.argv[1])
requirements = json.loads(sys.argv[2])
source = Path(requirements['workbook_source'])
workbook = load_workbook(source, keep_vba=source.suffix.lower() == '.xlsm')
review_plan = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
original_values = workbook_values(workbook) if review_plan else None
namespace = {'__name__': '__main__', 'workbook': workbook, 'source_path': source,
             'classify_workbook_notes': classify_workbook_notes, 'monthly_group_maxima': monthly_group_maxima,
             'expand_workbook_items': expand_workbook_items, 'workbook_record_key': workbook_record_key,
             'workbook_cancelled_ids': workbook_cancelled_ids, 'write_period_ledger': write_period_ledger,
             'write_numeric_expansion': write_numeric_expansion, 'write_monthly_maxima': write_monthly_maxima,
             'write_reviewed_updates': write_reviewed_updates, 'workbook_merged_column': workbook_merged_column}
output.parent.mkdir(parents=True, exist_ok=True)
with TemporaryDirectory(dir=output.parent, prefix='.harness-workbook-') as directory:
    staged = Path(directory) / output.name
    target_path = output.resolve()
    saved_by_script = None
    save_workbook = Workbook.save

    def is_output(filename):
        return isinstance(filename, (str, os.PathLike)) and Path(filename).resolve() == target_path

    def stage_save(book, filename):
        global saved_by_script
        if is_output(filename):
            save_workbook(book, staged)
            saved_by_script = book
        else:
            save_workbook(book, filename)

    def load_staged(filename, *args, **kwargs):
        return load_workbook(staged if is_output(filename) and staged.exists() else filename, *args, **kwargs)

    Workbook.save = stage_save
    openpyxl.load_workbook = load_staged
    try:
        exec(compile(sys.argv[3], '<workbook_script>', 'exec'), namespace)
    finally:
        Workbook.save = save_workbook
        openpyxl.load_workbook = load_workbook
    if saved_by_script is not None:
        workbook = (load_workbook(staged, keep_vba=source.suffix.lower() == '.xlsm')
                    if saved_by_script.write_only else saved_by_script)
    if review_plan:
        earlier_values = workbook_values(workbook)
        earlier_changes = {key for key in earlier_values.keys() | original_values.keys()
                           if earlier_values.get(key) != original_values.get(key)}
        reviewed_sheet, reviewed_values = write_reviewed_updates(review_plan)
        expected_values = {(reviewed_sheet, address): workbook_cell_value(workbook[reviewed_sheet][address])
                           for address in reviewed_values}
        for key in earlier_changes - expected_values.keys():
            expected_values[key] = earlier_values.get(key)
    workbook.save(staged)
    check = workbook_shape(staged, requirements)
    if check['status'] == 'ok' and (expected_table := namespace.get('expected_workbook_table')) is not None:
        edit, values = expected_table
        left, top, right, bottom = range_boundaries(edit['cells'])
        with staged.open('rb') as stream:
            saved = load_workbook(stream, data_only=True, read_only=True)
            actual = [list(row) for row in saved[edit['sheet']].iter_rows(
                min_row=top, max_row=bottom, min_col=left, max_col=right, values_only=True)]
            saved.close()
        if actual == values:
            check['workbook_values_verified'] = True
        else:
            check['status'] = 'workbook_readback_mismatch'
    if check['status'] == 'ok' and review_plan:
        with staged.open('rb') as stream:
            saved = load_workbook(stream)
            try:
                actual_values = workbook_values(saved)
            finally:
                saved.close()
        mismatches = [{'sheet': sheet, 'cell': address} for (sheet, address), value in sorted(expected_values.items())
                      if actual_values.get((sheet, address)) != value]
        if mismatches:
            check.update(status='workbook_readback_mismatch', cells=mismatches[:12])
        else:
            check['reviewed_updates_verified'] = len(reviewed_values)
            check['earlier_workbook_changes_verified'] = len(earlier_changes)
            # A transaction with only one phase changed needs further review in the agent loop.
            if earlier_changes and reviewed_values:
                check['workbook_values_verified'] = True
    if check['status'] == 'ok':
        staged.replace(output)
print('\\nHARNESS_WORKBOOK_CHECK=' + json.dumps({'path': str(output), **check}, ensure_ascii=False))
"""

CHECK_OUTPUTS = JSON_OUTPUT_CHECK + WORKBOOK_OUTPUT_SHAPE + """
import csv
import hashlib


def csv_shape(path):
    try:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = csv.reader(stream, strict=True)
            header = next(rows, None)
            if not header:
                return {'status': 'empty_file'}
            for number, row in enumerate(rows, 2):
                if len(row) != len(header):
                    return {'status': 'csv_column_count', 'row': number,
                            'expected_columns': len(header), 'actual_columns': len(row)}
    except (csv.Error, UnicodeDecodeError):
        return {'status': 'invalid_csv'}
    return {'status': 'ok'}


results = []
requirements = json.loads(sys.argv[1])
for name in sys.argv[2:]:
    path = Path(name)
    record = {'path': name, 'status': 'ok'}
    shape = requirements.get(name, [])
    try:
        if isinstance(shape, dict) and ('allowed_filenames' in shape or shape.get('unique_contents')):
            if path.exists() and not path.is_dir():
                record['status'] = 'invalid_directory'
            elif path.is_dir():
                allowed = shape.get('allowed_filenames')
                children = sorted(path.iterdir())
                unexpected = [child.name for child in children if not child.is_file() or child.is_symlink()
                              or allowed is not None and child.name not in allowed]
                if unexpected:
                    record.update(status='unexpected_filenames', unexpected_filenames=unexpected[:20],
                                  allowed_filenames=sorted(allowed or ()))
                if shape.get('unique_contents'):
                    by_hash = {}
                    for child in children:
                        if child.is_file() and not child.is_symlink():
                            with child.open('rb') as stream:
                                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                            by_hash.setdefault(digest, []).append(child.name)
                    duplicates = [names for names in by_hash.values() if len(names) > 1]
                    if duplicates:
                        if record['status'] == 'ok':
                            record['status'] = 'duplicate_contents'
                        record['duplicate_contents'] = duplicates[:20]
        elif name.endswith('/'):
            if path.is_symlink() or not path.is_dir():
                record['status'] = 'missing_directory'
            elif not any(path.iterdir()):
                record['status'] = 'empty_directory'
            elif (path / path.name).is_dir() and all(item.name == path.name for item in path.iterdir()):
                record['status'] = 'possible_repeated_directory'
        elif not path.is_file():
            record['status'] = 'missing_file'
        elif path.suffix.lower() == '.json':
            with path.open(encoding='utf-8-sig') as stream:
                record.update(output_shape(json.load(stream), shape))
        elif isinstance(shape, dict) and 'workbook_source' in shape:
            record.update(workbook_shape(path, shape))
        elif isinstance(shape, dict) and shape.get('standard_csv'):
            record.update(csv_shape(path))
        else:
            with path.open('rb') as stream:
                if not stream.read(1):
                    record['status'] = 'empty_file'
    except ValueError:
        record['status'] = 'invalid_json'
    except OSError:
        record['status'] = 'unreadable_file'
    results.append(record)
print(json.dumps(results, ensure_ascii=False))
"""


def excerpt(value, limit):
    if len(value) <= limit:
        return value
    tail = limit // 4
    head = limit - tail
    return f"{value[:head]}\n[… đã lược {len(value) - limit} ký tự …]\n{value[-tail:]}"


def web_write_receipts(value):
    writes, replays, remaining = [], [], []
    for line in value.splitlines(keepends=True):
        prefix, _, detail = line.partition('=')
        if prefix == 'HARNESS_WEB_WRITE':
            writes.append(detail.strip()[:300])
        elif prefix == 'HARNESS_WEB_REPLAY':
            replays.append(detail.strip()[:300])
        else:
            remaining.append(line)
    return ''.join(remaining), writes, replays


def add_web_write_evidence(result, writes, replays):
    if writes:
        result['http_write_responses'] = {'total': len(writes), 'sample': writes[:8]}
    if replays:
        result['http_write_replays'] = {'total': len(replays), 'sample': replays[:8]}
        result['state_check'] = (
            'Các POST trong http_write_replays đã dùng phản hồi cũ. '
            'Đọc lại trạng thái hiện tại của từng bản ghi đó trước khi tiếp tục.'
        )


def with_stock_write_scope(command, scope):
    if scope:
        return f'export VNPT_HARNESS_STOCK_SCOPE={shlex.quote(json.dumps(scope, ensure_ascii=False))}\n{command}'
    return command


async def run_shell(environment, arguments, *, save_script=False, python_source=False, web_helper="",
                    workbook_output=False, stock_write_scope=None):
    command = arguments.get("command")
    timeout_sec = arguments.get("timeout_sec", 60)
    if (not isinstance(command, str) or not command.strip() or "\x00" in command
            or set(arguments) - {"command", "timeout_sec"}):
        return {"ok": False, "error": "invalid_arguments", "message": "command phải là script Bash hợp lệ."}
    if type(timeout_sec) is not int or not 1 <= timeout_sec <= 120:
        return {"ok": False, "error": "invalid_arguments", "message": "timeout_sec phải từ 1 đến 120."}
    if save_script:
        command = (
            'script=$(mktemp /tmp/harness-write-XXXXXXXX.sh) || exit 1\n'
            f"printf '%s\\n' {shlex.quote(command)} > \"$script\" || exit 1\n"
            'printf "HARNESS_SCRIPT=%s\\n" "$script"\n'
            'bash "$script"'
        )
    # Reuse the copy installed by read_table in the same container.
    command = (
        f'if [ -d {shlex.quote(EXCEL_DEPENDENCIES)} ]; then\n'
        f'  export PYTHONPATH="{EXCEL_DEPENDENCIES}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'fi\n{command}'
    )
    if re.fullmatch(r"/tmp/harness-web-[a-zA-Z0-9_-]+", web_helper):
        command = f'export PYTHONPATH="{web_helper}${{PYTHONPATH:+:$PYTHONPATH}}"\n{command}'
    try:
        result = await exec_in_container(environment, with_stock_write_scope(command, stock_write_scope), timeout_sec)
    except TimeoutError:
        return {
            "ok": False,
            "exit_code": None,
            "error": "timeout",
            "message": "Lệnh hết thời gian chờ. Nếu lệnh có thể đã ghi dữ liệu, kiểm tra trạng thái trước khi thử lại.",
        }

    output = {"ok": result.return_code == 0, "exit_code": result.return_code}
    truncated = []
    writes, replays = [], []
    for field, limit in (("stdout", 4000), ("stderr", 1600)):
        value, field_writes, field_replays = web_write_receipts(getattr(result, field) or '')
        writes.extend(field_writes)
        replays.extend(field_replays)
        if save_script and field == "stdout":
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(r"HARNESS_SCRIPT=/tmp/harness-write-[a-zA-Z0-9]+\.sh", marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        if python_source and field == "stdout":
            marker, separator, rest = value.partition("\n")
            if separator and re.fullmatch(r"HARNESS_PYTHON_SCRIPT=/tmp/harness-python-[\w-]+\.py", marker):
                output["script_path"] = marker.split("=", 1)[1]
                value = rest
        if workbook_output and field == "stdout":
            stdout, separator, record = value.rstrip().rpartition("\nHARNESS_WORKBOOK_CHECK=")
            if separator:
                try:
                    output["workbook_check"] = json.loads(record)
                except ValueError:
                    pass
                value = stdout
        output[field] = excerpt(value, limit)
        output[f"{field}_chars"] = len(value)
        if len(value) > limit:
            truncated.append(field)
    add_web_write_evidence(output, writes, replays)
    if truncated:
        output["truncated"] = truncated
        output["hint"] = "Parse trong container và chỉ in các trường cần dùng. Với HTML một dòng, head theo dòng vẫn trả cả bảng."
    return output


async def read_web(environment, arguments, *, listing_sources=(), receipt_transcriptions=()):
    urls = arguments.get("urls")
    template = arguments.get('attachment_template')
    cookie_file = arguments.get("cookie_file", "")
    attachment_batch = arguments.get("download_attachments", False)
    pagination = arguments.get("pagination")
    url_limit = 8 if arguments.get('download', False) is True else 32
    if (
        set(arguments) - {"urls", "cookie_file", "download", "inspect_scripts", "download_attachments", "attachment_template",
                          "pagination"}
        or not isinstance(urls, list) or not 1 <= len(urls) <= url_limit
        or type(arguments.get("download", False)) is not bool
        or type(arguments.get("download_attachments", False)) is not bool
        or arguments.get("download", False) and arguments.get("download_attachments", False)
        or template is not None and (not attachment_batch or not isinstance(template, str) or not 1 <= len(template) <= 2000
                                     or template.count('{filename}') != 1 or '\x00' in template)
        or type(arguments.get("inspect_scripts", False)) is not bool
        or any(not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls)
        or not isinstance(cookie_file, str) or len(cookie_file) > 1024 or "\x00" in cookie_file
    ):
        return {"ok": False, "error": "invalid_arguments", "message": f"Cần 1–{url_limit} URL HTTP(S) và cookie_file tùy chọn."}
    if "pagination" in arguments and (
        not valid_field(pagination, WEB_PAGINATION) or len(urls) != 1
        or arguments.get("download", False) or attachment_batch
    ):
        return {"ok": False, "error": "invalid_arguments",
                "message": "pagination cần một danh sách JSON, cùng rows_key, next_key và cursor_key đã quan sát."}
    if len(urls) > 8:
        try:
            origins = {web_origin(url) for url in urls}
        except ValueError as error:
            return {"ok": False, "error": "invalid_arguments", "message": str(error)}
        if len(origins) != 1:
            return {"ok": False, "error": "mixed_origins", "message": "Lô trên 8 URL phải thuộc cùng origin."}
    if listing_sources and not arguments.get('download'):
        arguments = {**arguments, 'listing_sources': listing_sources, 'inherit_listing_fields': True}
    if receipt_transcriptions and not arguments.get('download'):
        arguments = {**arguments, 'receipt_transcriptions': receipt_transcriptions}
    return await collect_web_pages(environment, arguments)


def normalize_web_read(arguments, sources):
    urls = arguments.get('urls')
    if isinstance(urls, str) and len(urls) <= 65_536:
        try:
            decoded = json.loads(urls)
        except ValueError:
            decoded = None
        if isinstance(decoded, list):
            arguments = {**arguments, 'urls': decoded}
            urls = decoded
    if 'cookie_file' in arguments or not sources or not isinstance(urls, list) or not 1 <= len(urls) <= 32:
        return arguments
    if not all(isinstance(url, str) for url in urls):
        return arguments
    try:
        origins = {web_origin(url) for url in urls}
        cookies = {source['cookie_file'] for url, source in sources.items()
                   if source.get('cookie_file') and web_origin(url) in origins}
    except ValueError:
        return arguments
    if len(origins) == len(cookies) == 1:
        return {**arguments, 'cookie_file': cookies.pop()}
    return arguments


async def read_web_rows(environment, arguments, web_sources, *, inherit_listing_fields=False, cell_filters=(),
                        receipt_transcriptions=()):
    path = arguments.get('data_path')
    selection = arguments.get('row_indices')
    prefix = arguments.get('cell_prefix')
    valid_prefix = prefix is None or (
        isinstance(prefix, dict) and prefix.keys() == {'column', 'value'}
        and type(prefix['column']) is int and prefix['column'] >= 0
        and isinstance(prefix['value'], str) and 1 <= len(prefix['value']) <= 100 and bool(prefix['value'].strip())
        and '\x00' not in prefix['value']
    )
    index_keys = ('table_index', 'link_index')
    if (arguments.keys() - {'data_path', 'row_indices', 'cell_prefix', 'download_attachments', *index_keys}
            or not isinstance(path, str) or not 1 <= len(path) <= 1024 or '\x00' in path
            or 'table_index' not in arguments
            or any(type(arguments.get(key, 0)) is not int or arguments.get(key, 0) < 0 for key in index_keys)
            or selection is not None and (not isinstance(selection, list) or not 1 <= len(selection) <= 32
                                         or any(type(index) is not int or index < 0 for index in selection))
            or not valid_prefix or selection is not None and prefix is not None
            or type(arguments.get('download_attachments', False)) is not bool):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Chọn bảng và hàng đã quan sát bằng chỉ số từ 0.'}
    source = observed_table_source(path, web_sources or {})
    if source is None:
        return {
            'ok': False, 'error': 'unobserved_page',
            'message': 'Dùng data_path của trang có bảng. Nếu đã có batch_index.path, đọc tệp chỉ mục để dùng lại trang đã tải.',
        }
    if 'tables' in source and arguments['table_index'] not in source['tables']:
        return {'ok': False, 'error': 'unobserved_table', 'message': 'Trang đã đọc không hiển thị bảng có chỉ số này.',
                'data_path': path, 'table_indices': source['tables']}
    table = {**arguments, 'path': path}
    attachments = table.pop('download_attachments', False)
    table.pop('data_path')
    if cell_filters:
        table['cell_filters'] = cell_filters
    options = {'table': table, 'download_attachments': attachments, 'cookie_file': source.get('cookie_file')}
    if inherit_listing_fields:
        options['inherit_listing_fields'] = True
    if receipt_transcriptions:
        options['receipt_transcriptions'] = receipt_transcriptions
    result = await collect_web_pages(environment, options)
    return {**result, 'cookie_file': source.get('cookie_file')}


def observed_table_source(path, web_sources):
    for source in web_sources.values():
        if source.get('data_path') == path:
            return source
        if path in source.get('previous_tables', {}):
            return {**source['previous_tables'][path], 'cookie_file': source.get('cookie_file')}
    return None


def read_prefetched_web_rows(arguments, prefetched):
    if arguments == prefetched['arguments']:
        return {**prefetched['result'], 'reused_prefetch': True}
    result = prefetched['result']
    path = (result.get('batch_index') or {}).get('path')
    if not path or arguments.get('data_path') != path:
        return None
    # pages-index.json contains only the pages that were saved successfully.
    pages = [page for page in result['pages'] if page.get('data_path') or page.get('json_path')]

    def table_sources():
        return [{'data_path': page['data_path'], 'url': page['url'], 'tables': [
            {key: table[key] for key in ('index', 'headers', 'row_count') if key in table}
            for table in page['tables'][:4]
        ]} for page in pages if page.get('data_path') and page.get('tables')][:6]

    if arguments.keys() - {'data_path', 'table_index', 'row_indices', 'download_attachments'} or (
        type(arguments.get('table_index')) is not int or arguments['table_index'] != 0
        or type(arguments.get('download_attachments', False)) is not bool
    ):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Chỉ mục đã nạp dùng table_index=0. Để chọn hàng trong bảng, dùng data_path của trang chứa bảng.',
                'table_sources': table_sources()}
    if arguments.get('download_attachments') and not prefetched['arguments'].get('download_attachments'):
        return {'ok': False, 'error': 'attachments_not_downloaded',
                'message': 'Dùng data_path của bảng nguồn để tải tệp.', 'source_arguments': prefetched['arguments']}
    indices = arguments.get('row_indices')
    if indices is None:
        return {**result, 'pages': pages, 'reused_prefetch': True}
    if not isinstance(indices, list) or not 1 <= len(indices) <= 32 or any(
        type(index) is not int or not 0 <= index < len(pages) for index in indices
    ):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'row_indices của chỉ mục chọn trang. Để chọn hàng, dùng data_path của trang chứa bảng.',
                'page_count': len(pages), 'table_sources': table_sources()}
    return {**result, 'pages': [pages[index] for index in dict.fromkeys(indices)], 'reused_prefetch': True}


async def selected_mail_evidence(environment, result):
    timeline = result.get('inbox_batch', {}).get('attachment_index', {}).get('mail_timeline', {})
    path = timeline.get('evidence_path')
    pages = result['pages']
    if not path or not 1 <= len(pages) <= 8:
        return []
    sources = [page.get('data_path') or page.get('json_path') for page in pages]
    program = (
        'import json, sys; sys.path.insert(0, sys.argv[1]); '
        'from task_web import read_mail_evidence; '
        'print(json.dumps(read_mail_evidence(sys.argv[2], json.loads(sys.argv[3])), ensure_ascii=False))'
    )
    command = shlex.join(['python3', '-X', 'utf8', '-c', program, result['helper_dir'], path, json.dumps(sources)])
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


WEB_READER_PAYLOAD = b64encode(zlib.compress(WEB_READER_PROGRAM.encode('utf-8'))).decode('ascii')


async def collect_web_pages(environment, arguments):
    command = shlex.join(["python3", "-X", "utf8", "-c", WEB_ENTRYPOINT, WEB_READER_PAYLOAD, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, 60)
    except TimeoutError:
        return {"ok": False, "error": "timeout", "message": "GET hết giờ. Thử ít trang hơn mỗi lượt."}
    if result.return_code == 0 and result.stdout:
        try:
            return json.loads(result.stdout)
        except ValueError:
            pass
    return {"ok": False, "error": "read_failed", "message": (result.stderr or "Không đọc được trang.")[-500:]}


async def prefetch_reconciliation_json(environment, helper, requests, cookie_file):
    command = shlex.join(["python3", "-X", "utf8", "-c", JSON_RECONCILIATION_READS, helper,
                          json.dumps(requests), cookie_file or ''])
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


def web_origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('Cần URL HTTP(S) tuyệt đối của ứng dụng.')
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)


def web_field_names(fields):
    return {re.split(r'[^\w]+', key.casefold().rstrip(']'))[-1]: value for key, value in fields.items()}


def mail_field_issues(fields, labels):
    if not labels:
        return {}
    form_fields = web_field_names(fields)
    recipient_keys = ('to', 'recipient', 'to_addr', 'email', 'den', 'nguoi_nhan')
    if not form_fields.keys() & {*recipient_keys, 'inreplyto', 'in_reply_to', 'tra_loi'}:
        return {}
    body = next((form_fields[key] for key in ('body', 'noi_dung', 'content', 'message')
                 if isinstance(form_fields.get(key), str)), None)
    if body is None:
        return {}
    recipient = next((form_fields[key] for key in recipient_keys if key in form_fields), None)
    issues = {}
    if isinstance(recipient, str) and '@' not in recipient:
        issues['recipient'] = 'Dùng địa chỉ thư điện tử của người nhận đã xác minh từ thư gốc.'
    lines = {}
    for line in unicodedata.normalize('NFC', body).splitlines():
        label, separator, value = line.partition(':')
        if separator:
            lines.setdefault(label.strip().casefold(), []).append(bool(value.strip()))
    if missing := [label for label in labels if lines.get(unicodedata.normalize('NFC', label).casefold()) != [True]]:
        issues['labels'] = missing
    return issues


def line_delimited_mail_fields(fields, labels):
    """Move an unambiguous literal field after a sentence onto its own line."""
    if not web_field_names(fields).keys() & {'to', 'recipient', 'to_addr', 'email', 'den', 'nguoi_nhan',
                                           'inreplyto', 'in_reply_to', 'tra_loi'}:
        return fields
    updated = fields
    for key, body in fields.items():
        if not isinstance(body, str) or not web_field_names({key: body}).keys() & {'body', 'noi_dung', 'content', 'message'}:
            continue
        normalized = unicodedata.normalize('NFC', body)
        for label in labels:
            literal = re.escape(unicodedata.normalize('NFC', label))
            if len(re.findall(rf'(?<!\w){literal}:', normalized, flags=re.IGNORECASE)) != 1:
                continue
            normalized = re.sub(rf'(?m)([.!?])[^\S\n]+({literal}:[^\r\n]+)$', r'\1\n\2', normalized)
        if normalized != unicodedata.normalize('NFC', body):
            updated = {**updated, key: normalized}
    return updated


async def submit_web(environment, name, arguments, web_helper, web_sources, *, mail_labels=(), stock_write_scope=None,
                     confirm_price=False):
    json_request = name == 'submit_web_json'
    if json_request:
        if arguments.keys() - {'operation_key'} != {'url', 'body'} or not isinstance(arguments['body'], dict):
            return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần URL và nội dung JSON của thao tác đã thấy.'}
        page_url = arguments['url']
    else:
        fields = arguments.get('fields')
        if (arguments.keys() - {'page_url', 'form_url', 'fields', 'captured_page', 'operation_key'}
                or not {'page_url', 'form_url', 'fields'} <= arguments.keys()
                or not isinstance(fields, dict) or len(fields) > 100
                or any(not key or len(key) > 200 or not isinstance(value, str) or len(value) > 10_000
                       or '\x00' in key or '\x00' in value for key, value in fields.items())):
            return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần URL trang, action và các trường form đã thấy.'}
        page_url = arguments['page_url']
    if any(not isinstance(value, str) or (not value and key != 'captured_page') or len(value) > 2000 or '\x00' in value
           for key, value in arguments.items() if key not in ('fields', 'body')):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'URL hoặc đường dẫn form không hợp lệ.'}
    if 'operation_key' in arguments and (not arguments['operation_key'].strip() or len(arguments['operation_key']) > 160):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần mã thao tác ổn định, tối đa 160 ký tự.'}
    if issues := mail_field_issues(arguments['body'] if json_request else fields, mail_labels):
        return {'ok': False, 'error': 'invalid_mail_fields', **issues,
                'message': 'Kiểm địa chỉ người nhận và dùng đúng một dòng có giá trị cho mỗi nhãn. Thư chưa được gửi.'}
    try:
        origin = web_origin(page_url)
        candidates = {url: source for url, source in (web_sources or {}).items() if web_origin(url) == origin}
        if not json_request and web_origin(urljoin(page_url, arguments['form_url'])) != origin:
            raise ValueError('Action của form phải cùng origin với trang đã đọc.')
    except ValueError as error:
        return {'ok': False, 'error': 'invalid_arguments', 'message': str(error)}
    if not web_helper or not candidates or not (json_request or page_url in web_sources or arguments.get('captured_page')):
        return {'ok': False, 'error': 'unobserved_form', 'message': 'Dùng read_web mở trang liên quan của ứng dụng trước.'}
    if not json_request and not arguments.get('captured_page'):
        action = urljoin(page_url, arguments['form_url'])
        matching = [url for url, source in candidates.items() for form in source.get('forms', ())
                    if form['url'] == action and form['method'] == 'POST'
                    and fields.keys() <= {field['name'] for field in form['fields']}]
        if len(set(matching)) == 1 and page_url not in matching:
            page_url = matching[0]
            arguments = {**arguments, 'page_url': page_url, 'form_url': action}
    preferred = candidates.get(page_url, {})
    cookie_file = preferred.get('cookie_file') or next((item['cookie_file'] for item in candidates.values()
                                                        if item.get('cookie_file')), None)
    params = {**arguments, 'cookie_file': cookie_file}
    if confirm_price and not json_request and not arguments.get('captured_page'):
        params['confirm_price'] = True
    try:
        payload = json.dumps(params, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Dữ liệu phải biểu diễn được bằng JSON hợp lệ.'}
    if len(payload.encode('utf-8')) > 48_000:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Dữ liệu form vượt 48 kB.'}
    helper = str(PurePosixPath(web_helper) / 'task_web.py')
    command = shlex.join(['python3', '-X', 'utf8', '-c', WEB_WRITE_ENTRYPOINT, helper, payload])
    try:
        result = await exec_in_container(environment, with_stock_write_scope(command, stock_write_scope), 35)
    except TimeoutError:
        return {'ok': False, 'error': 'timeout', 'message': 'Đọc lại trạng thái đã lưu trước khi thử lại thao tác.'}
    stdout, writes, replays = web_write_receipts(getattr(result, 'stdout', '') or '')
    stderr, error_writes, error_replays = web_write_receipts(getattr(result, 'stderr', '') or '')
    parsed = {'ok': False, 'error': 'write_failed',
              'message': (stderr or stdout or 'Đọc lại trạng thái ứng dụng.')[-500:]}
    if result.return_code == 0 and stdout:
        try:
            reported = json.loads(stdout)
        except ValueError:
            pass
        else:
            if isinstance(reported, dict):
                parsed = reported
    add_web_write_evidence(parsed, writes + error_writes, replays + error_replays)
    if not stock_write_scope or not (writes or error_writes) or replays or error_replays:
        parsed.pop('stock_saved_adjustments', None)
    if (not json_request and parsed.get('ok') and parsed.get('forms') and web_sources is not None
            and not parsed.get('http_write_replays')):
        final_url = parsed.get('url', '')
        try:
            same_origin = web_origin(final_url) == origin
        except (TypeError, ValueError):
            same_origin = False
        if same_origin:
            web_sources[final_url] = {**web_sources.get(final_url, {}), 'cookie_file': cookie_file,
                                      'forms': parsed['forms']}
    return parsed


def json_tool_for(outputs, requirements=None):
    if len(outputs) != 1:
        return JSON_TOOL
    function = JSON_TOOL["function"]
    parameters = function["parameters"]
    shape = (requirements or {}).get(outputs[0], ())
    contract = ''
    if isinstance(shape, dict):
        mapping = f"result[{shape['container_key']!r}]" if 'container_key' in shape else 'result'
        contract = (f" {mapping} lấy mã thực tế với tiền tố {shape['key_prefix']!r} làm khóa, "
                    f"mỗi giá trị có các trường {shape['entry_fields']}.")
        if integers := shape.get('entry_integers'):
            contract += f" Điền số nguyên cho từng trường {integers} ở mọi bản ghi."
        if shape.get('root_keys'):
            contract += f" Các trường cấp gốc là {shape['root_keys']}."
            if values := shape.get('entry_enums'):
                contract += f" Giá trị bắt buộc theo từng trường: {values}."
    elif shape:
        contract = f" result là đối tượng có các khóa {list(shape)}."
    return {"type": "function", "function": {
        **function, "description": f"Ghi tệp đích {outputs[0]}. " + function["description"] + contract,
        "parameters": {**parameters, "properties": {name: schema for name, schema in parameters["properties"].items()
                                                    if name != "path"},
                       "required": ["script"]},
    }}


WORKBOOK_EDIT_RANGES = {
    "type": "array", "minItems": 1, "maxItems": 16,
    "description": "Vùng được đề cho sửa của workbook nguồn. Dùng tên sheet nguyên văn và địa chỉ ô hoặc vùng A1 hữu hạn.",
    "items": {
        "type": "object", "required": ["sheet", "cells"], "additionalProperties": False,
        "properties": {
            "sheet": {"type": "string", "minLength": 1, "maxLength": 31},
            "cells": {"type": "string", "minLength": 2, "maxLength": 26},
        },
    },
}
WORKBOOK_RANGE = re.compile(r"\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}(?::\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})?", re.I)
WORKBOOK_COLUMN = {"type": "integer", "minimum": 1, "maximum": 16384}
LEDGER_NOTE_GROUP = {"type": "array", "minItems": 0, "maxItems": 100,
                     "items": {"type": "string", "minLength": 1, "maxLength": 1024}}
PERIOD_LEDGER_FIELDS = {
    "journal_rows": {"type": "array", "minItems": 2, "maxItems": 2,
                     "items": {"type": "integer", "minimum": 1, "maximum": 1048576},
                     "description": "Dòng dữ liệu đầu và cuối của nhật ký, không gồm tiêu đề."},
    "date_column": {**WORKBOOK_COLUMN, "description": "Cột ngày của nhật ký, đếm từ 1."},
    "id_column": {**WORKBOOK_COLUMN, "description": "Cột mã chứng từ, đếm từ 1."},
    "note_column": {**WORKBOOK_COLUMN, "description": "Cột ghi chú của nhật ký, đếm từ 1."},
    "period_end_column": {**WORKBOOK_COLUMN, "description": "Cột ngày chốt nằm cạnh vùng tổng hợp, đếm từ 1."},
    "amount_columns": {"type": "array", "minItems": 1, "maxItems": 64, "items": WORKBOOK_COLUMN,
                       "description": "Các cột tiền nguồn theo thứ tự cột đích, đếm từ 1."},
    "first_period_start": {"type": "string", "minLength": 10, "maxLength": 10,
                           "description": "Ngày đầu tiên tính vào kỳ đầu, dạng YYYY-MM-DD. Suy từ quy định chốt kỳ."},
    "date_order": {"type": "string", "enum": ["dmy", "mdy", "ymd"],
                   "description": "Thứ tự ngày, tháng, năm ở ô ngày dạng chữ. Dạng ISO năm trước luôn được nhận."},
    "group_separator": {"type": "string", "enum": ["", ".", ",", " "],
                        "description": "Ký tự nhóm hàng nghìn trong ô tiền dạng chữ, rỗng nếu không có."},
    "decimal_separator": {"type": "string", "enum": ["", ".", ","],
                          "description": "Ký tự thập phân trong ô tiền dạng chữ, rỗng nếu không có."},
    "currency_suffixes": {"type": "array", "minItems": 0, "maxItems": 12,
                          "items": {"type": "string", "minLength": 1, "maxLength": 16}},
    "note_groups": {"type": "object", "additionalProperties": False, "required": ["keep", "exclude", "cancel"],
                    "properties": {
                        "keep": {**LEDGER_NOTE_GROUP, "description": "Ghi chú giữ hoặc trung tính, kể cả phủ định loại trừ."},
                        "exclude": {**LEDGER_NOTE_GROUP, "description": "Ghi chú loại giao dịch theo quy định."},
                        "cancel": {**LEDGER_NOTE_GROUP, "description": "Ghi chú tham chiếu chứng từ bị hủy."},
                    }, "description": "Phân loại nguyên văn mọi ghi chú khác rỗng theo quy định, gồm cả ghi chú trung tính."},
}
PERIOD_LEDGER = {"type": "object", "properties": PERIOD_LEDGER_FIELDS,
                 "required": list(PERIOD_LEDGER_FIELDS), "additionalProperties": False}
NUMERIC_EXPANSION_FIELDS = {
    "source_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "target_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "source_rows": {**PERIOD_LEDGER_FIELDS['journal_rows'], "description": "Dòng dữ liệu đầu và cuối của sheet nguồn."},
    "group_column": WORKBOOK_COLUMN,
    "item_column": WORKBOOK_COLUMN,
    "headers": {"type": "array", "minItems": 2, "maxItems": 2,
                "items": {"type": "string", "minLength": 1, "maxLength": 150}},
    "prefixes": {"type": "array", "minItems": 0, "maxItems": 16,
                 "items": {"type": "string", "minLength": 1, "maxLength": 16}},
    "keep_notes": {**LEDGER_NOTE_GROUP, "description": "Ghi chú nguyên văn khi mục được giữ."},
    "exclude_notes": {**LEDGER_NOTE_GROUP, "description": "Ghi chú nguyên văn khi mục bị loại."},
}
NUMERIC_EXPANSION = {"type": "object", "properties": NUMERIC_EXPANSION_FIELDS,
                     "required": list(NUMERIC_EXPANSION_FIELDS), "additionalProperties": False}
WORKBOOK_REFERENCE_FIELDS = {
    'sheet': NUMERIC_EXPANSION_FIELDS['source_sheet'],
    'first_row': {"type": "integer", "minimum": 1, "maximum": 1048576},
    'last_row': {"type": "integer", "minimum": 1, "maximum": 1048576},
    'month_column': WORKBOOK_COLUMN,
}
MONTHLY_MAXIMA_FIELDS = {
    'group_column': WORKBOOK_COLUMN, 'month_column': WORKBOOK_COLUMN,
    'amount_column': WORKBOOK_COLUMN, 'note_column': WORKBOOK_COLUMN,
    'group_separator': PERIOD_LEDGER_FIELDS['group_separator'],
    'decimal_separator': PERIOD_LEDGER_FIELDS['decimal_separator'],
    'currency_suffixes': PERIOD_LEDGER_FIELDS['currency_suffixes'],
    'note_groups': {"type": "object", "additionalProperties": False, "required": ["base", "adjustment", "skip"],
                    "properties": {
                        'base': {**LEDGER_NOTE_GROUP, 'description': 'Dòng gốc hoặc ghi chú trung tính.'},
                        'adjustment': {**LEDGER_NOTE_GROUP, 'description': 'Cộng vào dòng gốc cùng nhóm và tháng.'},
                        'skip': {**LEDGER_NOTE_GROUP, 'description': 'Dòng không tham gia tính.'},
                    }},
    'transfers': {"type": "object", "additionalProperties": False,
                  "required": ['sheet', 'first_row', 'old_column', 'new_column', 'month_column'],
                  'properties': {**WORKBOOK_REFERENCE_FIELDS, 'old_column': WORKBOOK_COLUMN, 'new_column': WORKBOOK_COLUMN},
                  'description': 'Bảng chuyển nhóm theo tháng hiệu lực, nếu đề có.'},
    'exchange_rates': {"type": "object", "additionalProperties": False,
                       "required": ['sheet', 'first_row', 'month_column', 'rate_column', 'currency_suffix'],
                       'properties': {**WORKBOOK_REFERENCE_FIELDS, 'rate_column': WORKBOOK_COLUMN,
                                      'currency_suffix': {'type': 'string', 'minLength': 1, 'maxLength': 16}},
                       'description': 'Bảng tỷ giá và hậu tố ngoại tệ cần quy đổi, nếu đề có.'},
}
MONTHLY_MAXIMA = {"type": "object", "properties": MONTHLY_MAXIMA_FIELDS, "additionalProperties": False,
                 "required": [key for key in MONTHLY_MAXIMA_FIELDS if key not in {'transfers', 'exchange_rates'}]}
REVIEWED_UPDATES_FIELDS = {
    'source_sheet': {'type': 'string', 'minLength': 1, 'maxLength': 31},
    'target_sheet': {'type': 'string', 'minLength': 1, 'maxLength': 31},
    'source_first_row': {'type': 'integer', 'minimum': 1, 'maximum': 1048576},
    'target_first_row': {'type': 'integer', 'minimum': 1, 'maximum': 1048576},
    'source_id_column': WORKBOOK_COLUMN, 'source_date_column': WORKBOOK_COLUMN, 'status_column': WORKBOOK_COLUMN,
    'source_value_column': WORKBOOK_COLUMN, 'target_id_column': WORKBOOK_COLUMN, 'target_value_column': WORKBOOK_COLUMN,
    'date_order': PERIOD_LEDGER_FIELDS['date_order'],
    'status_groups': {
        'type': 'object', 'properties': {'apply': LEDGER_NOTE_GROUP, 'ignore': LEDGER_NOTE_GROUP},
        'required': ['apply', 'ignore'], 'additionalProperties': False,
        'description': 'Xếp mọi trạng thái nguyên văn theo nghĩa của cả câu, gồm cả cụm phủ định hoặc quyết định sau cùng.',
    },
}
REVIEWED_UPDATES = {'type': 'object', 'properties': REVIEWED_UPDATES_FIELDS, 'additionalProperties': False,
                    'required': list(REVIEWED_UPDATES_FIELDS)}
WORKBOOK_PLANS = {
    'period_ledger': (PERIOD_LEDGER, "Đọc nhật ký, loại chứng từ hủy và trùng, cộng theo kỳ rồi lưu vùng đích."),
    'numeric_expansion': (NUMERIC_EXPANSION,
                          "Phân loại nguyên văn ghi chú trong ngoặc. Tách mỗi mục thành một dòng có khóa nhóm và số hiệu."),
    'monthly_maxima': (MONTHLY_MAXIMA,
                       "Quy đổi theo tháng, cộng điều chỉnh, áp sáp nhập và ghi cực đại ở dòng gốc."),
    'reviewed_updates': (REVIEWED_UPDATES,
                         "Áp dụng phiếu được duyệt có ngày muộn nhất cho từng mã sau các bước trong workbook_script."),
}
WORKBOOK_SCRIPT_FIELD = {"type": "string", "minLength": 1, "maxLength": 30000}


def output_writer_tool_for(outputs, *, workbook_edits=False, workbook_plan=None):
    parameters = SHELL_TOOL["function"]["parameters"]
    workbook_instructions = ""
    if workbook_edits:
        parameters = {**parameters, "required": [], "properties": {
            **parameters["properties"], "workbook_edit_ranges": WORKBOOK_EDIT_RANGES,
            "workbook_script": WORKBOOK_SCRIPT_FIELD,
        }}
        workbook_instructions = (" Với workbook giữ nguyên sheet, truyền workbook_script thay cho command. "
                                 "Python có sẵn workbook và source_path. Chỉ sửa workbook trong bộ nhớ. "
                                 "Công cụ kiểm phạm vi rồi lưu vào đích.")
    if workbook_plan:
        plan_schema, description = WORKBOOK_PLANS[workbook_plan]
        if workbook_edits and workbook_plan == 'monthly_maxima':
            parameters['properties'][workbook_plan] = plan_schema
            description = f" Có thể truyền {workbook_plan}. {description}"
            workbook_instructions += description
        else:
            properties = {workbook_plan: plan_schema, "timeout_sec": parameters["properties"]["timeout_sec"]}
            required = [workbook_plan]
            if workbook_plan == 'reviewed_updates':
                properties.update(workbook_script=WORKBOOK_SCRIPT_FIELD, workbook_edit_ranges=WORKBOOK_EDIT_RANGES)
                required.append('workbook_script')
            parameters = {**parameters, "required": required, "properties": properties}
            workbook_instructions = f" Truyền {workbook_plan}. {description}"
    return {
        "type": "function",
        "function": {
            **SHELL_TOOL["function"],
            "name": "write_outputs",
            "parameters": parameters,
            "description": (
                f"Chạy Bash hoặc Python để ghi các tệp đích {list(outputs)} từ dữ liệu đã kiểm tra. "
                "Triển khai quy tắc còn lại, lưu kết quả thực, sau đó mở lại kiểm tra định dạng và số bản ghi. "
                "Công cụ trả lỗi nếu tệp bắt buộc còn thiếu. Nếu script lỗi, sửa và chạy lại script_path "
                "sau khi xác nhận thao tác nào đã thành công." + workbook_instructions
            ),
        },
    }


def rules_tool_for(keys):
    return {
        "type": "function",
        "function": {
            "name": "record_rules",
            "description": (
                "Lập đặc tả thực thi ngắn từ đề và tài liệu đã đọc. Với từng khóa đích, liệt kê nguồn, "
                "công thức và những trường hợp biên cần áp dụng. Ghi riêng các bộ lọc của từng khóa; "
                "với quy tắc có nhiều nhánh, mô tả hành vi ở từng nhánh."
            ),
            "parameters": {
                "type": "object",
                "properties": {key: {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 8}
                               for key in keys},
                "required": list(keys),
                "additionalProperties": False,
            },
        },
    }


def is_web_write_attempt(name, arguments):
    if name in {'submit_web_form', 'submit_web_json', 'update_web_state'}:
        return True
    code = arguments.get('script' if name == 'build_json' else 'command')
    if name not in {'run_shell', 'write_outputs', 'build_json'} or not isinstance(code, str):
        return False
    code = code.replace('\\\n', ' ')
    calls_web_helper = re.search(r'\b(?:fetch_json|fetch_page|Request)\s*\(', code)
    sets_write_method = re.search(r'\bmethod\s*=\s*["\'](?:POST|PUT|PATCH|DELETE)["\']', code, re.I)
    return bool(calls_web_helper and sets_write_method or re.search(
        r'''\bcurl\b[^\n;&|]*?(?:(?:-X\s*|--request[=\s]+)["']?(?:POST|PUT|PATCH|DELETE)\b|'''
        r'''\s(?:-d|--data(?:-raw|-binary|-urlencode)?|--json|-F|--form)(?:[=\s]|["']))'''
        r'''|\bsubmit_(?:checked_)?form\s*\(|\b(?:requests|client|session)\.(?:post|put|patch|delete)\s*\(''',
        code, re.IGNORECASE,
    ))


async def save_web_plan(environment, arguments, *, mail_labels=(), mail_day=None, mail_scope=None,
                        web_helper='', web_sources=None):
    changes, checks = arguments.get('changes'), arguments.get('checks')
    pending = arguments.get('pending', [])

    def has_text(value, max_length):
        return isinstance(value, str) and 0 < len(value.strip()) <= max_length and '\x00' not in value

    keys = {'source_key', 'action', 'values', 'basis'}
    if (arguments.keys() - {'changes', 'checks', 'pending'} or not isinstance(changes, list) or not 1 <= len(changes) <= 64
            or not isinstance(checks, list) or not 1 <= len(checks) <= 16 or not all(has_text(check, 600) for check in checks)
            or not isinstance(pending, list) or len(pending) > 16 or not all(has_text(item, 600) for item in pending)
            or any(not isinstance(change, dict) or change.keys() != keys or not isinstance(change['values'], dict)
                   or not has_text(change['source_key'], 160)
                   or not has_text(change['action'], 160) or not has_text(change['basis'], 1200) for change in changes)):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần ghi thao tác, dữ liệu gửi, căn cứ và các điều kiện đã kiểm.'}
    if pending:
        return {'ok': False, 'error': 'plan_incomplete', 'pending': pending,
                'message': 'Kiểm các mục còn thiếu rồi gửi lại kế hoạch đã hoàn chỉnh trước khi ghi lên ứng dụng.'}
    if any(not change['values'] for change in changes):
        return {'ok': False, 'error': 'invalid_arguments',
                'message': 'Các thao tác đã lên kế hoạch phải có giá trị để gửi. Ghi mục bị loại trong checks.'}
    identifiers = {(change['source_key'].strip(), change['action'].strip()) for change in changes}
    if len(identifiers) != len(changes):
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Mỗi khóa nguồn và thao tác chỉ xuất hiện một lần.'}
    if mail_labels:
        changes = [{**change, 'values': line_delimited_mail_fields(change['values'], mail_labels)} for change in changes]
        arguments = {**arguments, 'changes': changes}
    mail_issues = [{'source_key': change['source_key'], **issues} for change in changes
                   if (issues := mail_field_issues(change['values'], mail_labels))]
    if mail_issues:
        return {
            'ok': False, 'error': 'invalid_mail_fields', 'changes': mail_issues,
            'message': 'Sửa thư trong kế hoạch và đặt từng nhãn bắt buộc trên một dòng riêng có giá trị.',
        }
    replies = []
    if mail_day:
        for change in changes:
            fields = web_field_names(change['values'])
            recipient = next((fields[key] for key in ('to', 'recipient', 'to_addr', 'den', 'nguoi_nhan')
                              if isinstance(fields.get(key), str)), None)
            reply_to = next((fields[key] for key in ('inreplyto', 'in_reply_to', 'tra_loi')
                             if isinstance(fields.get(key), str)), None)
            if recipient and reply_to:
                replies.append({'source_key': change['source_key'], 'recipient': recipient, 'reply_to': reply_to})
    missing = []
    if mail_scope:
        covered = ' '.join(checks).casefold()
        recipients = {reply['recipient'].strip().casefold() for reply in replies}
        for sender, message in mail_scope.items():
            reference = re.escape(message['id'].casefold())
            if sender not in recipients and not re.search(rf'(?<![\w-]){reference}(?![\w-])', covered):
                missing.append({'sender': sender, **message})
        if missing:
            outdated = []
            for reply in replies:
                sender = reply['recipient'].strip().casefold()
                latest = mail_scope.get(sender)
                if latest and reply['reply_to'] not in latest.get('tied_ids', [latest['id']]):
                    outdated.append({**reply, 'later_messages': latest.get('tied_ids', [latest['id']])})
            return {
                'ok': False, 'error': 'mail_scope_incomplete', 'missing': missing, 'outdated_replies': outdated,
                'message': 'Mở các thư còn thiếu và các thư mới hơn trong outdated_replies. '
                           'Thêm phản hồi cho trường hợp cần gửi, hoặc nêu mã thư mới nhất và lý do bỏ qua trong checks. '
                           'Kiểm cả yêu cầu có dữ liệu ngay trong thân thư.',
            }
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Kế hoạch phải là JSON hợp lệ.'}
    if len(payload.encode('utf-8')) > 40_000:
        return {'ok': False, 'error': 'invalid_arguments', 'message': 'Kế hoạch vượt 40 kB.'}
    if replies and web_helper and web_sources:
        paths = list(dict.fromkeys(source[key] for source in web_sources.values()
                                   for key in ('data_path', 'json_path') if source.get(key)))[-64:]
        helper = str(PurePosixPath(web_helper) / 'task_web.py')
        program = (
            "import json,runpy,sys\n"
            "check = runpy.run_path(sys.argv[1])['recent_reply_issues']\n"
            "print(json.dumps(check(*json.loads(sys.argv[2]))[:8], ensure_ascii=False))"
        )
        command = shlex.join(['python3', '-X', 'utf8', '-c', program, helper, json.dumps([mail_day, paths, replies])])
        checked = await run_shell(environment, {'command': command, 'timeout_sec': 12})
        if checked.get('ok'):
            try:
                outdated = json.loads(checked['stdout'])
            except (KeyError, ValueError):
                outdated = None
            if outdated:
                return {
                    'ok': False, 'error': 'outdated_mail_reply', 'changes': outdated,
                    'message': 'Đọc thư mới hơn cùng khách, kiểm lại có yêu cầu lập đơn hay chỉ báo giá rồi sửa kế hoạch.',
                }
    command = shlex.join(['python3', '-X', 'utf8', '-c', SAVE_IMAGE_TEXT, payload, 'web-plan-'])
    result = await run_shell(environment, {'command': command, 'timeout_sec': 12})
    if result.get('ok'):
        try:
            return {'ok': True, 'path': json.loads(result['stdout'])['path'], 'change_count': len(changes)}
        except (ValueError, TypeError, KeyError):
            return {'ok': False, 'error': 'write_failed', 'message': 'Không tìm thấy đường dẫn kế hoạch đã lưu.'}
    return result


def strip_shell_terminator(script):
    body, separator, last_line = script.rstrip().rpartition('\n')
    if not separator or last_line != 'EOF':
        return script
    try:
        tree = ast.parse(script)
    except SyntaxError:
        return script
    last = tree.body[-1]
    if (isinstance(last, ast.Expr) and isinstance(last.value, ast.Name) and last.value.id == 'EOF'
            and sum(isinstance(node, ast.Name) and node.id == 'EOF' for node in ast.walk(tree)) == 1):
        return body + '\n'
    return script


def workbook_python_command(command):
    if not isinstance(command, str) or not command.strip() or len(command) > 30_000 or '\x00' in command:
        return None
    first, *remaining = command.strip().splitlines()
    # A Bash heredoc with a quoted delimiter can parse as a Python shift expression.
    heredoc = re.search(r'''<<-?\s*(['"]?)([A-Za-z_]\w*)\1\s*(?:#.*)?$''', first)
    if heredoc and any(line.lstrip('\t') == heredoc[2] for line in remaining):
        return None
    script = strip_shell_terminator(command)
    try:
        parsed = ast.parse(script)
    except SyntaxError:
        return None
    for node in parsed.body:
        if isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] == 'openpyxl':
            return shlex.join(['python3', '-X', 'utf8', '-c', script])
        if isinstance(node, ast.Import) and any(alias.name.split('.')[0] == 'openpyxl' for alias in node.names):
            return shlex.join(['python3', '-X', 'utf8', '-c', script])
    return None


async def run_tool(environment, function, *, expected_outputs=(), json_outputs=(), json_requirements=None,
                   web_helper="", web_sources=None, remote_desktop=None, observed_image_paths=None, mail_labels=(),
                   web_plan_required=False, web_plan_path=None, mail_plan_day=None, prefetched_web_batch=None,
                   observed_web_batches=None, inherit_listing_fields=False, reconciliation_sources=None,
                   web_report_required=False, receipt_transcriptions=(), stock_write_scope=None, stock_report_sources=None,
                   receipt_rejections=None, confirm_price=False, receipt_image_coordinates=False):
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {"ok": False, "error": "invalid_arguments", "message": "Tham số phải là đối tượng JSON hợp lệ."}
    if web_report_required and is_web_write_attempt(function.name, arguments):
        return arguments, {'ok': False, 'error': 'web_report_required',
                           'message': 'Chưa ghi ứng dụng. Gọi build_json để lưu báo cáo dùng dữ liệu đã đối chiếu. '
                                      'Báo cáo phải qua kiểm tra cấu trúc và dòng sổ trước thao tác ghi.'}
    if web_plan_required and is_web_write_attempt(function.name, arguments):
        return arguments, {'ok': False, 'error': 'web_plan_required',
                           'message': 'Chưa gửi thao tác. Tính và gọi record_web_plan trước, rồi dùng kế hoạch ở lượt sau.'}
    if function.name == 'record_web_plan':
        batch = (prefetched_web_batch or {}).get('result', {}).get('inbox_batch', {})
        mail_scope = (batch.get('attachment_index', {}).get('mail_timeline', {}).get('latest_by_sender')
                      if mail_plan_day else None)
        return arguments, await save_web_plan(environment, arguments, mail_labels=mail_labels, mail_day=mail_plan_day,
                                              mail_scope=mail_scope, web_helper=web_helper, web_sources=web_sources)
    if function.name == "run_shell":
        return arguments, await run_shell(environment, arguments, web_helper=web_helper, stock_write_scope=stock_write_scope)
    if function.name in ('submit_web_form', 'submit_web_json'):
        return arguments, await submit_web(environment, function.name, arguments, web_helper, web_sources,
                                           mail_labels=mail_labels, stock_write_scope=stock_write_scope,
                                           confirm_price=confirm_price)
    if function.name == 'read_web_rows':
        if prefetched_web_batch and (saved := read_prefetched_web_rows(arguments, prefetched_web_batch)) is not None:
            if saved.get('ok') and arguments.get('row_indices'):
                if evidence := await selected_mail_evidence(environment, saved):
                    saved['mail_evidence'] = evidence
            return arguments, saved
        path = arguments.get('data_path')
        if isinstance(path, str) and (batch := (observed_web_batches or {}).get(path)):
            saved = read_prefetched_web_rows(arguments, batch)
            if saved is not None:
                return arguments, saved
        return arguments, await read_web_rows(environment, arguments, web_sources,
                                              inherit_listing_fields=inherit_listing_fields,
                                              receipt_transcriptions=receipt_transcriptions)
    if function.name == "view_remote_screen" and remote_desktop:
        return arguments, await run_remote_screen(environment, remote_desktop, arguments)
    if function.name == "inspect_visible_links" and remote_desktop:
        return arguments, {"ok": False, "error": "invalid_arguments",
                           "message": "Truyền 1–3 mã trong labels và nhãn danh sách trong list_label. "
                                      "Với scroll_detail=true, chỉ truyền một mã để chụp đầu và cuối trang."}
    if function.name == "record_image_text":
        sources = arguments.get("sources")
        if (set(arguments) != {"sources"} or not isinstance(sources, list) or not 1 <= len(sources) <= 4
                or any(not isinstance(source, dict) or set(source) != {"path", "text"}
                       or not isinstance(source["path"], str) or not 1 <= len(source["path"]) <= 1024
                       or not isinstance(source["text"], str) or len(source["text"]) > 6000 or not source["text"].strip()
                       for source in sources)):
            return arguments, {"ok": False, "error": "invalid_arguments", "message": "Cần 1–4 ảnh có đường dẫn và nội dung."}
        if observed_image_paths is not None:
            unseen = [source["path"] for source in sources if source["path"] not in observed_image_paths]
            if unseen:
                return arguments, {"ok": False, "error": "unobserved_source", "paths": unseen,
                                   "message": "Dùng view_image mở nguồn này trước khi lưu bản chép."}
        command = shlex.join(["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, json.dumps(sources)])
        result = await run_shell(environment, {"command": command, "timeout_sec": 20})
        if result["ok"]:
            try:
                result["path"] = json.loads(result["stdout"])["path"]
            except (ValueError, TypeError, KeyError):
                result.update(ok=False, error="write_failed", message="Không xác nhận được tệp ghi nhận ảnh.")
        return arguments, result
    if function.name == "write_outputs" and expected_outputs:
        uses_workbook_script = "workbook_script" in arguments
        scoped_workbooks = [(path, shape) for path, shape in (json_requirements or {}).items()
                            if path in expected_outputs and isinstance(shape, dict) and shape.get("same_sheets")
                            and shape.get("workbook_source")]
        workbook_target = scoped_workbooks[0] if len(expected_outputs) == len(scoped_workbooks) == 1 else None
        workbook_plan = next((name for name in WORKBOOK_PLANS if name in arguments), None)
        reviewed_updates = workbook_plan == 'reviewed_updates'
        if workbook_plan:
            plan = arguments[workbook_plan]
            allowed = {workbook_plan, 'timeout_sec'}
            if reviewed_updates:
                allowed.update(('workbook_script', 'workbook_edit_ranges'))
            if (not workbook_target or set(arguments) - allowed
                    or not valid_field(plan, WORKBOOK_PLANS[workbook_plan][0])):
                return arguments, {"ok": False, "error": "invalid_arguments",
                                   "message": f"Truyền {workbook_plan} đủ trường cho đúng workbook đích."}
            scope = workbook_target[1]
            areas = scope.get('workbook_edit_ranges', ())
            if reviewed_updates:
                if (not uses_workbook_script or plan['target_sheet'] == plan['source_sheet']
                        or plan['target_sheet'] in scope['protected_sheets']
                        or plan['target_id_column'] == plan['target_value_column']):
                    return arguments, {'ok': False, 'error': 'invalid_arguments',
                                       'message': 'Cần workbook_script và sheet phiếu riêng với cột giá trị ở sheet đích.'}
            elif workbook_plan == 'numeric_expansion':
                if not scope['protected_sheets'] or areas or plan['target_sheet'] in scope['protected_sheets']:
                    return arguments, {"ok": False, "error": "invalid_arguments",
                                       "message": "Chọn sheet kết quả ngoài các sheet giữ nguyên."}
                script = f"expected_workbook_table = write_numeric_expansion({plan!r})"
            elif not scope.get('workbook_edit_ranges_explicit') or len(areas) != 1:
                return arguments, {"ok": False, "error": "invalid_arguments", "message": "Cần một vùng đích A1 đã xác định."}
            elif workbook_plan == 'period_ledger':
                script = f"expected_workbook_table = ({areas[0]!r}, write_period_ledger({plan!r}, {areas[0]!r}))"
            else:
                script = f"expected_workbook_table = write_monthly_maxima({plan!r}, {areas[0]!r})"
        if "workbook_edit_ranges" in arguments:
            edits = arguments["workbook_edit_ranges"]
            if (not workbook_target or not valid_field(edits, WORKBOOK_EDIT_RANGES)
                    or any(not WORKBOOK_RANGE.fullmatch(edit["cells"])
                           or edit["sheet"] in workbook_target[1]["protected_sheets"]
                           for edit in edits)):
                return arguments, {"ok": False, "error": "invalid_arguments",
                                   "message": "Khai báo đúng vùng ô A1 được phép sửa trong workbook giữ nguyên các sheet."}
        if uses_workbook_script:
            script = arguments["workbook_script"]
            allowed = {"workbook_script", "workbook_edit_ranges", "timeout_sec"}
            if reviewed_updates:
                allowed.add('reviewed_updates')
            if (not workbook_target or not isinstance(script, str) or not script.strip()
                    or len(script) > 30_000 or "\x00" in script
                    or set(arguments) - allowed):
                return arguments, {"ok": False, "error": "invalid_arguments",
                                   "message": "Truyền workbook_script hợp lệ cho một workbook nguồn giữ nguyên các sheet."}
        if uses_workbook_script or workbook_plan:
            shape = dict(workbook_target[1])
            if reviewed_updates:
                shape['protected_sheets'] = list(dict.fromkeys([*shape['protected_sheets'], plan['source_sheet']]))
            if "workbook_edit_ranges" in arguments and not shape.get("workbook_edit_ranges_explicit"):
                shape["workbook_edit_ranges"] = edits
            command_args = ["python3", "-X", "utf8", "-c", WRITE_SCOPED_WORKBOOK, workbook_target[0],
                            json.dumps(shape), strip_shell_terminator(script)]
            if reviewed_updates:
                command_args.append(json.dumps(plan))
            command = shlex.join(command_args)
            result = await run_shell(environment, {"command": command, "timeout_sec": arguments.get("timeout_sec", 60)},
                                     save_script=True, workbook_output=True)
            if result["ok"]:
                check = result.pop("workbook_check", {"path": workbook_target[0], "status": "check_unavailable"})
                result["output_checks"] = [check]
                if check["status"] == "ok":
                    workbook_target[1].update(shape)
                else:
                    result.update(ok=False, error="output_incomplete",
                                  message="Sửa phạm vi hoặc nội dung workbook rồi chạy lại script.")
            return arguments, result
        if "workbook_edit_ranges" in arguments and not workbook_target[1].get("workbook_edit_ranges_explicit"):
            workbook_target[1]["workbook_edit_ranges"] = edits
        command_options = {key: value for key, value in arguments.items() if key != "workbook_edit_ranges"}
        if workbook_target and (python_command := workbook_python_command(command_options.get("command"))):
            command_options["command"] = python_command
        result = await run_shell(environment, command_options, save_script=True, web_helper=web_helper,
                                 stock_write_scope=stock_write_scope)
        if result["ok"]:
            output_checks = await check_outputs(environment, expected_outputs, json_requirements)
            result["output_checks"] = output_checks
            if any(entry["status"] != "ok" for entry in output_checks):
                result.update(ok=False, error="output_incomplete",
                              message="Đọc kiểm tra từng tệp đích và sửa nguyên nhân, kể cả các ô đổi ngoài phạm vi.")
        return arguments, result
    if function.name == "record_rules" and len(json_outputs) == 1:
        keys = (json_requirements or {}).get(json_outputs[0], ())
        if isinstance(keys, dict):
            keys = ()
        normalized = {key: [rules] if isinstance(rules, str) else rules for key, rules in arguments.items()}
        if keys and set(arguments) == set(keys) and all(
            isinstance(rules, list) and 1 <= len(rules) <= 8
            and all(isinstance(rule, str) and 0 < len(rule.strip()) <= 700 for rule in rules)
            for rules in normalized.values()
        ):
            return arguments, {"ok": True, "rules": normalized}
        return arguments, {"ok": False, "error": "invalid_arguments", "message": f"Nêu quy tắc cho từng khóa {list(keys)}."}
    if function.name in {"build_json", "update_web_state", "build_reconciliation_report"}:
        updating = function.name == "update_web_state"
        using_rules = function.name == 'build_reconciliation_report'
        stock_basis = None
        if function.name == 'build_json' and stock_report_sources and 'rows' in arguments:
            if arguments.keys() != {'rows'} or not valid_field(arguments['rows'], STOCK_REPORT_ROWS):
                return arguments, {'ok': False, 'error': 'invalid_arguments',
                                   'message': 'Chép mỗi dòng với số thứ tự, mã, số đếm và có giữ hộ hay không.'}
            stock_basis = str(PurePosixPath(stock_report_sources['cutoff_path']).with_name('stock-report-plan.json'))
            stock_script = (
                'import json\nimport tempfile\nfrom pathlib import Path\nfrom task_web import build_stock_count_report\n'
                f'result = build_stock_count_report({arguments["rows"]!r}, {stock_report_sources!r})\n'
                f'basis = Path({stock_basis!r})\n'
                'with tempfile.TemporaryDirectory(dir=basis.parent) as directory:\n'
                '    temporary = Path(directory) / basis.name\n'
                '    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")\n'
                '    temporary.replace(basis)\n'
                "print('HARNESS_STOCK_ADJUSTMENTS=' + json.dumps({"
                "entry['ma_hang']: entry['so_luong'] for entry in result['dieu_chinh']}, ensure_ascii=False))\n"
            )
            arguments = {**arguments, 'script': stock_script}
        if using_rules:
            rules = arguments.get('rules')
            if (arguments.keys() - {'rules', 'visual_order_rows'} or not isinstance(rules, list) or len(rules) != 4
                    or any(not isinstance(rule, dict) or rule.keys() != {'condition', 'code'}
                           or any(not isinstance(value, str) or not 1 <= len(value) <= 80 for value in rule.values())
                           for rule in rules)):
                return arguments, {'ok': False, 'error': 'invalid_arguments', 'message': 'Cần bốn điều kiện và mã đúng quy chế.'}
            sources = reconciliation_sources or {}
            visual_orders = set(sources.get('visual_order_files', ()))
            indexed_orders = set(sources.get('indexed_order_files', ()))
            submitted_rows = arguments.get('visual_order_rows', {})
            if (not isinstance(submitted_rows, dict) or not visual_orders <= submitted_rows.keys()
                    or submitted_rows.keys() - (visual_orders | indexed_orders)):
                return arguments, {'ok': False, 'error': 'invalid_arguments',
                                   'message': 'Chép các dòng có dấu ✓ cho đúng các PDF được yêu cầu.',
                                   'visual_order_files': sorted(visual_orders)}
            visual_rows = {name: rows for name, rows in submitted_rows.items() if name in visual_orders}
            if any(not isinstance(rows, list) or not 1 <= len(rows) <= 32
                   or any(not isinstance(row, str) or not 1 <= len(row.strip()) <= 240 for row in rows)
                   for rows in visual_rows.values()):
                return arguments, {'ok': False, 'error': 'invalid_arguments',
                                   'message': 'Thiếu dòng có dấu ✓ hoặc bản chép sai định dạng.',
                                   'visual_order_files': sorted(visual_orders)}
            if visual_rows:
                reconciliation_sources = {**sources, 'visual_order_rows': visual_rows}
        if updating and (not web_helper or len(json_outputs) != 1 or "path" in arguments):
            return arguments, {"ok": False, "error": "invalid_arguments",
                               "message": "Cần báo cáo JSON duy nhất đã lưu và nguồn ứng dụng đã đọc."}
        if updating and "report" in arguments:
            # Some completions pass the preloaded variable as a tool argument.
            # The validated file in the container is the only source for it.
            arguments = {key: value for key, value in arguments.items() if key != "report"}
        path = arguments.get("path", json_outputs[0] if len(json_outputs) == 1 else None)
        script = ('if "apply_reconciliation_rules" not in globals():\n'
                  '    evidence = globals().get("source_data", {})\n'
                  '    raise ValueError(evidence.get("facts_error") or evidence.get("stock_totals_error") '
                  'or "Chưa đủ dữ liệu nguồn đã ghép để lập báo cáo.")\n'
                  f'result = apply_reconciliation_rules({rules!r})' if using_rules else arguments.get("script"))
        seconds = arguments.get("timeout_sec", 90)
        if updating and type(seconds) is int and seconds > 90:
            seconds = 90
            arguments = {**arguments, "timeout_sec": seconds}
        if (path not in json_outputs or not isinstance(script, str) or not script.strip()
                or len(script) > 30_000 or "\x00" in script
                or not using_rules and set(arguments) - ({'rows'} if stock_basis else set()) - {"path", "script", "timeout_sec"}):
            return arguments, {
                "ok": False, "error": "invalid_arguments",
                "message": ("Truyền script Python. Biến report được đọc từ tệp đã lưu trước khi chạy."
                            if updating else f"Cần script hợp lệ gán biến result cho tệp đích trong {list(json_outputs)}."),
            }
        if type(seconds) is not int or not 1 <= seconds <= 90:
            return arguments, {"ok": False, "error": "invalid_arguments", "message": "timeout_sec phải từ 1 đến 90."}
        keys = (json_requirements or {}).get(path, ())
        program = UPDATE_WEB_STATE if updating else BUILD_JSON
        python_source = strip_shell_terminator(script)
        removed_terminator = python_source != script
        if function.name == 'build_json' and receipt_rejections and web_helper:
            python_source += ('\nfrom task_web import merge_receipt_rejections\n'
                              f'result = merge_receipt_rejections(result, {receipt_rejections!r})\n')
        command_args = ["python3", "-X", "utf8", "-c", program, path, web_helper, python_source,
                        json.dumps(web_sources or {}), json.dumps(keys)]
        if web_plan_path or reconciliation_sources:
            command_args.append(web_plan_path or '')
        if reconciliation_sources:
            command_args.append(json.dumps(reconciliation_sources))
        command = shlex.join(command_args)
        result = await run_shell(environment, {"command": command, "timeout_sec": seconds}, python_source=True,
                                 stock_write_scope=stock_write_scope)
        if stock_basis:
            arguments.pop('script')
            if result.get('ok'):
                result['stock_basis_path'] = stock_basis
                if match := re.search(r'^HARNESS_STOCK_ADJUSTMENTS=(\{[^\n]*\})$', result.get('stdout', ''), re.M):
                    result['stock_adjustments'] = json.loads(match[1])
        if removed_terminator:
            result['removed_shell_terminator'] = True
        if updating and result.get('ok') and (
            match := re.search(r'^HARNESS_VERIFIED_RECORDS=([1-9]\d*)$', result.get('stdout', ''), re.M)
        ):
            result['verified_report_records'] = int(match[1])
        return arguments, result
    if function.name == "read_web":
        arguments = normalize_web_read(arguments, web_sources)
        listing_sources = [source['data_path'] for source in (web_sources or {}).values()
                           if inherit_listing_fields and source.get('tables') and source.get('data_path')]
        result = await read_web(environment, arguments, listing_sources=listing_sources[:32],
                                receipt_transcriptions=receipt_transcriptions)
        if result.get("ok") and arguments.get("pagination"):
            result["python_usage"] = (
                "Dùng json.load trên records.path rồi lặp trực tiếp các hàng trong danh sách. "
                "json_path là phản hồi gốc của trang đầu và có thể có vỏ items."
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
    if function.name in FILE_TOOL_PARAMETERS:
        if (receipt_image_coordinates and function.name == 'view_image'
                and not arguments.get('region') and not arguments.get('section')):
            arguments.setdefault('coordinates', True)
        result = await run_file_tool(environment, function.name, arguments)
        try:
            observation = json.loads(result)
        except ValueError:
            return arguments, {"ok": False, "error": "read_failed", "message": "Công cụ đọc trả dữ liệu JSON không hợp lệ."}
        if function.name == "read_table" and observation.get("sheets"):
            observation["python_usage"] = (
                "Khi đọc sheet thành công, có thể dùng openpyxl ngay với python3 trong run_shell hoặc build_json."
            )
        return arguments, observation
    return arguments, {"ok": False, "error": "unknown_tool", "message": "Công cụ không được hỗ trợ."}


def output_paths(instruction):
    files = []
    for match in OUTPUT_PATH.finditer(instruction):
        quoted, bare = match.groups()
        name = quoted or bare.rstrip(".?!:")
        if name.endswith("/") or any(char in name for char in "*?[]{}\\`\x00"):
            continue
        path = PurePosixPath(name)
        if path.suffix and ".." not in path.parts:
            files.append(str(path))
    return list(dict.fromkeys(files))


def output_directories(instruction):
    """Only explicit, quoted destinations, including relative path templates."""
    directories = []
    for name in re.findall(r"`(/app/output/[^`\r\n]+)`", instruction):
        prefix, marker, _ = name.partition("/<")
        if not marker and not prefix.endswith("/"):
            continue
        path = PurePosixPath(prefix)
        if len(path.parts) > 3 and ".." not in path.parts and not re.search(r"[<>*?{}\[\]\\\x00]", prefix):
            directories.append(str(path) + "/")
    return list(dict.fromkeys(directories))


def package_output_path(instruction):
    paths = {str(PurePosixPath(match[1])) for match in PACKAGE_PATH.finditer(instruction)
             if not set(PurePosixPath(match[1]).parts) & {'..', '.'}}
    return paths.pop() if len(paths) == 1 else None


def document_package_catalog(result):
    if result.get('format') != 'pdf' or result.get('ocr'):
        return {}
    if result.get('page', 1) != 1 or result.get('next_page') or result.get('next_line'):
        return {}
    lines = result.get('lines', [])
    for index, line in enumerate(lines):
        if PACKAGE_HEADER.search(line):
            rows = (PACKAGE_ROW.fullmatch(candidate) for candidate in lines[index + 1:index + 65])
            catalog = {match[1]: match[2] for match in rows if match}
            return catalog if len(catalog) >= 2 else {}
    return {}


def package_report_code_fields(instruction, path):
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(r'\r?\n[ \t]*\r?\n', instruction[:match.start()].rstrip())[-1]
        if path in preceding:
            return re.findall(r'"([\w]+)"\s*:\s*\[\s*"<mã(?: loại)?>"\s*(?:,\s*\.\.\.)?\s*\]',
                              match[1], flags=re.I)
    return []


def template_entry_types(template, fields, *, with_sibling_fields=False):
    enums = {}
    dates = {}
    integers = []
    arrays = [field for field, value in fields.items() if isinstance(value, list)] if with_sibling_fields else []
    for field, example in fields.items():
        if with_sibling_fields and type(example) is int:
            integers.append(field)
            continue
        start = re.search(rf'"{re.escape(field)}"\s*:\s*', template)
        if start is None:
            continue
        token = JSON_TEMPLATE_TOKEN.match(template, start.end())
        if token is None:
            continue
        value = token['value']
        if (with_sibling_fields and value.startswith('<') and not token['choices']
                and re.search(r'\bsố(?:\s+đồng)?\s+nguyên\b', value, re.I)):
            integers.append(field)
            continue
        try:
            options = [json.loads(value) for value in re.findall(JSON_TEMPLATE_VALUE, token[0])]
        except ValueError:
            continue
        if 'YYYY-MM-DD' in options and all(value is None or value == 'YYYY-MM-DD' for value in options):
            dates[field] = None in options
        elif token['choices'] and (not with_sibling_fields or not any(
            isinstance(option, str) and ('...' in option or option.startswith('<')) for option in options
        )):
            enums[field] = options
    return {name: values for name, values in (('entry_enums', enums), ('entry_dates', dates),
                                             ('entry_integers', integers), ('entry_lists', arrays)) if values}


def dynamic_record_requirement(schema, template):
    maps = [(None, schema)] if len(schema) == 1 else []
    maps.extend((name, value) for name, value in schema.items()
                if '...' not in name and isinstance(value, dict) and len(value) == 1)
    candidates = []
    for container, entries in maps:
        key, example = next(iter(entries.items()))
        marker = re.fullmatch(r'([A-Z][A-Z0-9_-]*-)\.\.\.', key)
        if not marker or not isinstance(example, dict) or not example or not all(
            re.fullmatch(r'[a-zA-Z_]\w*', field) for field in example
        ):
            continue
        types = template_entry_types(template, example, with_sibling_fields=len(schema) > 1)
        requirement = {'key_prefix': marker[1], 'entry_fields': list(example), **types}
        if container is not None:
            requirement['container_key'] = container
            if len(schema) > 1:
                requirement['root_keys'] = list(schema)
                requirement['root_lists'] = [name for name, value in schema.items() if isinstance(value, list)]
        candidates.append(requirement)
    return candidates[0] if len(candidates) == 1 else None


def json_output_requirements(instruction, outputs, *, allow_examples=False, dynamic_maps=False):
    """Recognize an explicit key list or an adjacent fenced JSON template."""
    requirements = {}
    for paragraph in re.split(r"\r?\n\s*\r?\n", instruction):
        paths = [path for path in outputs if path in paragraph]
        matches = KEY_LIST.findall(paragraph)
        if len(paths) == len(matches) == 1:
            requirements[paths[0]] = tuple(re.findall(r"`([^`]+)`", matches[0]))
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(r"\r?\n[ \t]*\r?\n", instruction[:match.start()].rstrip())[-1]
        paths = [path for path in outputs if path in preceding]
        if len(paths) != 1 or paths[0] in requirements:
            continue
        def json_token(token):
            if token['ellipsis']:
                if not (allow_examples or dynamic_maps) and output_directories(instruction):
                    return token[0]
                return ''
            return 'null' if token['choices'] or token['value'].startswith('<') else token['value']

        template = JSON_TEMPLATE_TOKEN.sub(json_token, match[1])
        if allow_examples:
            # Ignore collection continuation and alternative string values outside quoted text.
            template = re.sub(
                r'"(?:\\.|[^"\\])*"|,\s*\.\.\.(?=\s*[\]}])|\|\s*"(?:\\.|[^"\\])*"',
                lambda m: m[0] if m[0].startswith('"') else "", template,
            )
        try:
            schema = json.loads(template)
        except ValueError:
            continue
        if not isinstance(schema, dict) or not schema:
            continue
        if dynamic_maps and (requirement := dynamic_record_requirement(schema, match[1])):
            requirements[paths[0]] = requirement
            continue
        if all('...' not in key and not key.startswith('<') for key in schema):
            requirements[paths[0]] = tuple(schema)
    return requirements


def declared_workbook_edit_ranges(instruction):
    if not re.search(r"\b(?:không\s+(?:được\s+)?(?:đổi|sửa|thay đổi)\s+(?:ô nào khác|các ô khác)"
                     r"|do not (?:change|edit) (?:any )?other cells)\b", instruction, re.I):
        return []
    sheets = list(dict.fromkeys(re.findall(r"\b(?:sheet|trang tính)\s+`([^`\r\n]+)`", instruction, re.I)))
    cells = list(dict.fromkeys(re.findall(
        rf"^[ \t]*(?:[-*][ \t]+)?(?:điền|cập nhật|fill|update)\s+(?:vùng\s+)?`?({WORKBOOK_RANGE.pattern})"
        r"`?(?=[\s:.,;]|$)", instruction, re.I | re.M,
    )))
    if len(sheets) == 1 and cells:
        return [{"sheet": sheets[0], "cells": area.upper()} for area in cells]
    tables = re.findall(
        r"\b(?:bảng|table)\s+(?:ở|trong|in|on)\s+(?:sheet|trang tính)\s+`([^`\r\n]+)`"
        r"\s*\([^()\r\n]{0,100}?\bdữ liệu\s+(?:ở|từ)\s+dòng\s+(\d+)\s+(?:tới|đến)\s+(\d+)\)",
        instruction, re.I,
    )
    columns = re.findall(
        r"^[ \t]*(?:[-*][ \t]+)?(?:ở|tại|trong)\s+cột\s+`?([A-Z]{1,3})`?\b[^\r\n]{0,120}\b(?:ghi|điền)\b",
        instruction, re.I | re.M,
    )
    if len(tables) == len(columns) == 1:
        sheet, first, last = tables[0]
        column = columns[0].upper()
        area = f"{column}{first}:{column}{last}"
        if WORKBOOK_RANGE.fullmatch(area) and int(first) <= int(last):
            return [{"sheet": sheet, "cells": area}]
    return []


def workbook_output_requirements(instruction, outputs, sources):
    same_sheets = bool(re.search(r"\b(?:không|do not)\s+(?:được\s+)?(?:thêm|add)\s+(?:sheet|trang tính)\b",
                                 instruction, re.I))
    protected = re.findall(r"\b(?:không\s+(?:đổi|sửa)|giữ nguyên)\s+(?:sheet|trang tính)\s+`([^`\r\n]+)`"
                           r"|\b(?:sheet|trang tính)\s+`([^`\r\n]+)`\s+(?:giữ nguyên|không đổi)",
                           instruction, re.I)
    if not (same_sheets or protected):
        return {}
    edits = declared_workbook_edit_ranges(instruction) if same_sheets else []
    closing = re.search(r"\bchốt\s+sổ\s+ngày\s+(\d{1,2})\b", instruction, re.I)
    interval = re.search(r"\btừ\s+ngày\s+(\d{1,2})\s+của\s+tháng\s+(?:liền\s+)?trước\s+"
                         r"(?:đến|tới)\s+hết\s+ngày\s+(\d{1,2})\b", instruction, re.I)
    closing_day = int(closing[1]) if closing else 0
    monthly_closing = 1 <= closing_day <= 28 and interval and tuple(map(int, interval.groups())) == (
        closing_day + 1, closing_day,
    )
    journal_rows = None
    if monthly_closing and len(edits) == 1:
        ranges = re.findall(
            r"(?im)^\s*(?:[-*][ \t]+)?(?:\*\*)?(?:nhật ký|sổ nhật ký|journal)\b[^\r\n]{0,65}?"
            r"(?:tiêu đề (?:ở )?dòng|header (?:at |on )?row)\s+(\d{1,7})\b[^\r\n]{0,1000}?"
            r"\b(?:dòng|rows?)\s+(\d{1,7})\s+(?:tới|đến|through|to)\s+(\d{1,7})\b", instruction,
        )
        if len(ranges) == 1:
            header, first, last = map(int, ranges[0])
            if 0 < header < first <= last <= 1048576 and last - first < 50000:
                journal_rows = [first, last]
    requirements = {}
    for output in outputs:
        matches = [source for source in sources
                   if PurePosixPath(source).name.casefold() == PurePosixPath(output).name.casefold()]
        if len(matches) == 1:
            requirements[output] = {"workbook_source": matches[0], "same_sheets": same_sheets,
                                    "protected_sheets": list(dict.fromkeys(left or right for left, right in protected))}
            if edits:
                requirements[output].update(workbook_edit_ranges=edits, workbook_edit_ranges_explicit=True)
            if monthly_closing:
                requirements[output]['workbook_monthly_closing_day'] = closing_day
                if journal_rows:
                    requirements[output]['workbook_journal_rows'] = journal_rows
                if (
                    re.search(r"\b(?:ghi chú|chứng từ)\b[^\r\n.]{0,160}\bchi hộ\b[^\r\n.]{0,160}\bkhông cộng\b",
                              instruction, re.I)
                    and re.search(r"\bkhông phải chi hộ\b[^\r\n.]{0,60}\b(?:vẫn cộng|vẫn tính|được cộng)\b",
                                  instruction, re.I)
                ):
                    requirements[output]['workbook_excludes_proxy_payments'] = True
                if re.search(
                    r"\b(?:ghi chú|chứng từ)\b[^\r\n.]{0,160}\b(?:tạm ứng|ứng trước)\s+chưa\s+"
                    r"(?:hoàn ứng|quyết toán|tất toán)\b[^\r\n.]{0,160}\bkhông\s+(?:cộng|tính)\b",
                    instruction, re.I,
                ):
                    requirements[output]['workbook_excludes_unsettled_advances'] = True
    return requirements


async def check_outputs(environment, paths, requirements=None):
    try:
        command = shlex.join(["python3", "-X", "utf8", "-c", CHECK_OUTPUTS, json.dumps(requirements or {}), *paths])
        result = await exec_in_container(environment, command, 8)
        if result.return_code == 0:
            return json.loads(result.stdout)
    except (TimeoutError, ValueError):
        pass
    return [{"path": path, "status": "check_unavailable"} for path in paths]
