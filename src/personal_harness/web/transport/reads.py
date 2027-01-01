"""Read web pages and validate observations returned by the task container."""

import json
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.context import ToolRequest, WebToolContext
from personal_harness.tools.output.programs.web_reconciliation import (
    JSON_RECONCILIATION_READS,
)
from personal_harness.tools.parameters import invalid_arguments, valid_field
from personal_harness.web.transport.tool_schemas import WEB_PAGINATION

from .origins import observed_cookie, sources_at_origin, web_origin
from .read_programs import MAIL_EVIDENCE_QUERY, WEB_ENTRYPOINT, WEB_READER_PAYLOAD

_PAGE_READ_TIMEOUT_SECONDS = 60
_RECONCILIATION_READ_TIMEOUT_SECONDS = 45
_MAIL_EVIDENCE_TIMEOUT_SECONDS = 8
_MAX_MAIL_EVIDENCE_CHARS = 16_000


async def read_task_web(request: ToolRequest) -> tuple[dict, dict]:
    web = request.context.web
    arguments = normalize_web_read(request.arguments, web.sources)
    if rejection := _page_read_rejection(arguments):
        return arguments, rejection

    result = await collect_page_batch(request.environment, _page_read_arguments(arguments, web))
    if result.get("ok") and (hint := _page_read_hint(arguments, result["helper_dir"])):
        return arguments, {**result, "python_usage": hint}
    return arguments, result


def _page_read_rejection(arguments: dict) -> dict | None:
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
        or any(not isinstance(url, str) or len(url) > 2000 or "\x00" in url for url in urls)
        or not isinstance(cookie_file, str)
        or len(cookie_file) > 1024
        or "\x00" in cookie_file
    ):
        return invalid_arguments(f"Cần 1–{url_limit} URL HTTP(S) và cookie_file tùy chọn.")
    if "pagination" in arguments and (
        not valid_field(pagination, WEB_PAGINATION)
        or len(urls) != 1
        or arguments.get("download", False)
        or attachment_batch
    ):
        return invalid_arguments(
            "pagination cần một danh sách JSON, cùng rows_key, next_key và cursor_key đã quan sát."
        )
    if len(urls) > 8:
        try:
            origins = {web_origin(url) for url in urls}
        except ValueError as error:
            return invalid_arguments(str(error))
        if len(origins) != 1:
            return {
                "ok": False,
                "error": "mixed_origins",
                "message": "Lô trên 8 URL phải thuộc cùng origin.",
            }
    return None


def _page_read_arguments(arguments: dict, web: WebToolContext) -> dict:
    if arguments.get("download"):
        return arguments
    options = arguments.copy()
    if web.inherit_listing_fields:
        listing_sources = [
            source["data_path"]
            for source in (web.sources or {}).values()
            if source.get("tables") and source.get("data_path")
        ][:32]
        if listing_sources:
            options.update(listing_sources=listing_sources, inherit_listing_fields=True)
    if web.receipt_transcriptions:
        options["receipt_transcriptions"] = web.receipt_transcriptions
    return options


def normalize_web_read(arguments: dict, sources: dict | None) -> dict:
    urls = arguments.get("urls")
    if isinstance(urls, str) and len(urls) <= 65_536:
        try:
            decoded = json.loads(urls)
        except ValueError:
            decoded = None
        if isinstance(decoded, list):
            arguments = {**arguments, "urls": decoded}
            urls = decoded
    if "cookie_file" in arguments or not sources or not isinstance(urls, list) or not 1 <= len(urls) <= 32:
        return arguments
    if not all(isinstance(url, str) for url in urls):
        return arguments
    try:
        origins = {web_origin(url) for url in urls}
    except ValueError:
        return arguments
    if len(origins) != 1:
        return arguments
    (origin,) = origins
    candidates = sources_at_origin(sources, origin)
    cookies = {cookie_file for source in candidates.values() if (cookie_file := observed_cookie(source))}
    if len(cookies) == 1:
        return {**arguments, "cookie_file": cookies.pop()}
    return arguments


async def selected_mail_evidence(environment, result):
    timeline = result.get("inbox_batch", {}).get("attachment_index", {}).get("mail_timeline", {})
    path = timeline.get("evidence_path")
    pages = result["pages"]
    if not path or not 1 <= len(pages) <= 8:
        return []
    sources = [page.get("data_path") or page.get("json_path") for page in pages]
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            MAIL_EVIDENCE_QUERY,
            result["helper_dir"],
            path,
            json.dumps(sources),
        ]
    )
    try:
        loaded = await exec_in_container(environment, command, _MAIL_EVIDENCE_TIMEOUT_SECONDS)
    except TimeoutError:
        return []
    if loaded.stdout and len(loaded.stdout) <= _MAX_MAIL_EVIDENCE_CHARS:
        records = _decoded_read_result(loaded)
        if isinstance(records, list):
            return records
    return []


async def collect_page_batch(environment, arguments: dict) -> dict:
    return _checked_page_batch(await collect_web_pages(environment, arguments))


async def collect_web_pages(environment, arguments: dict) -> dict:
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
        result = await exec_in_container(environment, command, _PAGE_READ_TIMEOUT_SECONDS)
    except TimeoutError:
        return {
            "ok": False,
            "error": "timeout",
            "message": "GET hết giờ. Thử ít trang hơn mỗi lượt.",
        }
    observation = _decoded_read_result(result)
    if isinstance(observation, dict):
        return observation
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
        result = await exec_in_container(environment, command, _RECONCILIATION_READ_TIMEOUT_SECONDS)
    except TimeoutError:
        return []
    observations = _decoded_read_result(result)
    if isinstance(observations, list):
        return [_checked_page_batch(batch) for batch in observations if isinstance(batch, dict)]
    return []


def _decoded_read_result(result):
    if result.return_code == 0 and result.stdout:
        try:
            return json.loads(result.stdout)
        except ValueError:
            pass
    return None


def _checked_page_batch(result: dict) -> dict:
    if result.get("ok") is False:
        return result
    pages = result.get("pages")
    if (
        result.get("ok") is True
        and isinstance(result.get("helper_dir"), str)
        and result["helper_dir"]
        and isinstance(pages, list)
        and all(isinstance(page, dict) and isinstance(page.get("url"), str) for page in pages)
    ):
        return result
    return {
        "ok": False,
        "error": "read_failed",
        "message": "Kết quả đọc thiếu thư mục hỗ trợ hoặc danh sách trang hợp lệ.",
    }


def _page_read_hint(arguments: dict, helper_dir: str) -> str | None:
    if arguments.get("pagination"):
        return "Dùng json.load để đọc mảng bản ghi đầy đủ từ pages[0].records.path."
    if not arguments.get("download"):
        cookie_file = arguments.get("cookie_file")
        return (
            f"import sys; sys.path.insert(0, {helper_dir!r}); from task_web import fetch_page, fetch_json, fetch_json_pages, load_web_batch, load_web_records, read_pages, submit_form\n"
            f"page = fetch_page(url, cookie_file={cookie_file!r})\n"
            "# page là dict giống JSON tại data_path. Dùng page['text'], page['forms'] hoặc page['tables'].\n"
            "# batch = read_pages(urls, cookie_file=...) tự lưu lô vào thư mục tạm. Kiểm batch['pages'] "
            "để tìm URL lỗi, rồi dùng load_web_batch(batch['batch_index']['path']) cho các trang đã lưu. "
            "Đặt download_attachments=True khi cần tải tệp cùng origin.\n"
            f"page = fetch_page(form_url, cookie_file={cookie_file!r}, method='POST', data=fields)\n"
            "# fields là dict hoặc danh sách cặp (tên trường, giá trị). Đọc lại trạng thái với GET trước khi gửi lại.\n"
            "# submit_form(page_url, fields, form_url=form_url, cookie_file=...) giữ trường ẩn của form POST đã chọn.\n"
            "# capture_forms=True giữ form trả về. Nếu có bước xác nhận, đọc page['forms'] rồi gọi submit_form("
            "page['url'], fields, form_url=action, captured_page=page['captured_page'], cookie_file=...).\n"
            "# POST giống hệt có phản hồi trước được dùng lại. Chỉ đặt allow_repeat=True khi đã kiểm tra "
            "trạng thái và quy trình cần gửi thao tác đó thêm một lần.\n"
            f"data = fetch_json(api_url, cookie_file={cookie_file!r})\n"
            "# fetch_json_pages(api_url, cookie_file=..., rows_key='items', next_key='nextOffset', cursor_key='offset') đọc hết các trang.\n"
            "# Gửi JSON theo giao diện đã kiểm tra với fetch_json(api_url, cookie_file=..., method='POST', body=payload)."
        )
    return None
