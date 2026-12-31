"""Validate and apply web writes using previously observed forms or routes."""

import json
import re
import shlex
from collections.abc import KeysView
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.context import ToolRequest, WebToolContext
from personal_harness.tools.shell import (
    web_write_evidence,
    web_write_receipts,
    with_stock_write_scope,
)

from ..evidence.mail_fields import mail_field_issues
from .errors import WebWriteRejected
from .tool_schemas import WEB_OPERATION_KEY_MAX_LENGTH, WEB_URL_MAX_LENGTH

WEB_FORM_MAX_FIELDS = 100
WEB_FORM_MAX_FIELD_NAME = 200
WEB_FORM_MAX_FIELD_VALUE = 10_000
WEB_SUBMIT_MAX_BYTES = 48_000
WEB_SUBMIT_TIMEOUT_SECONDS = 35

type WebOrigin = tuple[str, str, int]


@dataclass(frozen=True, slots=True)
class PreparedWebSubmission:
    command: str
    cookie_file: str | None
    form_origin: WebOrigin | None


WEB_WRITE_ENTRYPOINT = r"""
import json
import os
import re
import runpy
import sys
from urllib.error import HTTPError

reader = runpy.run_path(sys.argv[1])
arguments = json.loads(sys.argv[2])
try:
    if 'body' in arguments:
        response = reader['fetch_json'](**arguments, method='POST')
        rejected = isinstance(response, dict) and response.get('ok') is False
        result = {'ok': not rejected, 'url': arguments['url'], 'response': response}
    else:
        page = reader['submit_form'](**arguments, capture_forms=True)
        result = {'ok': True, 'url': page['url'], 'text': page['text'][:1800], 'forms': page['forms'][:6],
                  'links': page['links'][:12]}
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


def web_origin(url: str) -> WebOrigin:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("Cần URL HTTP(S) tuyệt đối của ứng dụng.")
    return (
        parsed.scheme,
        parsed.hostname,
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )


async def submit_web(request: ToolRequest) -> dict:
    try:
        submission = _prepare_web_submission(request)
    except WebWriteRejected as error:
        return error.observation()

    web = request.context.web
    stock_scope = web.writes.stock_scope
    try:
        result = await exec_in_container(
            request.environment,
            with_stock_write_scope(submission.command, stock_scope),
            WEB_SUBMIT_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        return {
            "ok": False,
            "error": "timeout",
            "message": "Đọc lại trạng thái đã lưu trước khi thử lại thao tác.",
        }

    observation = _parse_submission_result(result, stock_scope)
    if submission.form_origin is not None:
        _remember_response_form(web, submission, observation)
    return observation


def _prepare_web_submission(request: ToolRequest) -> PreparedWebSubmission:
    arguments = request.arguments
    web = request.context.web
    if request.name == "submit_web_json":
        if arguments.keys() - {"operation_key"} != {"url", "body"} or not isinstance(arguments["body"], dict):
            raise WebWriteRejected("Cần URL và nội dung JSON của thao tác đã thấy.")
        page_url, fields, form_url = arguments["url"], arguments["body"], None
    else:
        fields = _validated_form_fields(arguments)
        page_url, form_url = arguments["page_url"], arguments["form_url"]

    _validate_submission_strings(arguments)
    if issues := mail_field_issues(fields, web.writes.mail_labels):
        raise WebWriteRejected(
            "Kiểm địa chỉ người nhận và dùng đúng một dòng có giá trị cho mỗi nhãn. Thư chưa được gửi.",
            code="invalid_mail_fields",
            details=issues,
        )

    sources = web.sources or {}
    try:
        origin = web_origin(page_url)
        candidates = {url: source for url, source in sources.items() if web_origin(url) == origin}
        action = urljoin(page_url, form_url) if form_url is not None else None
        if action is not None and web_origin(action) != origin:
            raise ValueError("Action của form phải cùng origin với trang đã đọc.")
    except ValueError as error:
        raise WebWriteRejected(str(error)) from error
    captured_page = arguments.get("captured_page")
    observed = action is None or page_url in sources or captured_page
    if not (web.helper and candidates and observed):
        raise WebWriteRejected("Dùng read_web mở trang liên quan của ứng dụng trước.", code="unobserved_form")

    if action is not None and not captured_page:
        observed_page = _page_with_matching_form(action, fields.keys(), candidates)
        if observed_page is not None and observed_page != page_url:
            page_url = observed_page
            arguments = {**arguments, "page_url": page_url, "form_url": action}
    preferred = candidates.get(page_url, {})
    cookie_file = preferred.get("cookie_file") or next(
        (item["cookie_file"] for item in candidates.values() if item.get("cookie_file")),
        None,
    )
    try:
        payload = json.dumps({**arguments, "cookie_file": cookie_file}, ensure_ascii=False, allow_nan=False)
    except ValueError as error:
        raise WebWriteRejected("Dữ liệu phải biểu diễn được bằng JSON hợp lệ.") from error
    if len(payload.encode("utf-8")) > WEB_SUBMIT_MAX_BYTES:
        raise WebWriteRejected(f"Dữ liệu form vượt {WEB_SUBMIT_MAX_BYTES // 1000} kB.")

    helper = str(PurePosixPath(web.helper) / "task_web.py")
    command = shlex.join(["python3", "-X", "utf8", "-c", WEB_WRITE_ENTRYPOINT, helper, payload])
    return PreparedWebSubmission(command, cookie_file, origin if action is not None else None)


def _validated_form_fields(arguments: dict) -> dict:
    fields = arguments.get("fields")
    if (
        arguments.keys() - {"page_url", "form_url", "fields", "captured_page", "operation_key"}
        or not {"page_url", "form_url", "fields"} <= arguments.keys()
        or not isinstance(fields, dict)
        or len(fields) > WEB_FORM_MAX_FIELDS
        or any(
            not key
            or len(key) > WEB_FORM_MAX_FIELD_NAME
            or not isinstance(value, str)
            or len(value) > WEB_FORM_MAX_FIELD_VALUE
            or "\x00" in key
            or "\x00" in value
            for key, value in fields.items()
        )
    ):
        raise WebWriteRejected("Cần URL trang, action và các trường form đã thấy.")
    return fields


def _validate_submission_strings(arguments: dict) -> None:
    if any(
        not isinstance(value, str)
        or (not value and key != "captured_page")
        or len(value) > WEB_URL_MAX_LENGTH
        or "\x00" in value
        for key, value in arguments.items()
        if key not in ("fields", "body")
    ):
        raise WebWriteRejected("URL hoặc đường dẫn form không hợp lệ.")
    operation_key = arguments.get("operation_key")
    if operation_key is not None and (
        not operation_key.strip() or len(operation_key) > WEB_OPERATION_KEY_MAX_LENGTH
    ):
        raise WebWriteRejected(f"Cần mã thao tác ổn định, tối đa {WEB_OPERATION_KEY_MAX_LENGTH} ký tự.")


def _page_with_matching_form(action: str, fields: KeysView[str], candidates: dict) -> str | None:
    matching = {
        url
        for url, source in candidates.items()
        for form in source.get("forms", ())
        if form["url"] == action
        and form["method"] == "POST"
        and fields <= {field["name"] for field in form["fields"]}
    }
    return matching.pop() if len(matching) == 1 else None


def _parse_submission_result(result, stock_scope: dict | None) -> dict:
    stdout, writes, replays = web_write_receipts(getattr(result, "stdout", "") or "")
    stderr, error_writes, error_replays = web_write_receipts(getattr(result, "stderr", "") or "")
    parsed = {
        "ok": False,
        "error": "write_failed",
        "message": (stderr or stdout or "Đọc lại trạng thái ứng dụng.")[-500:],
    }
    if result.return_code == 0 and stdout:
        try:
            reported = json.loads(stdout)
        except ValueError:
            pass
        else:
            if isinstance(reported, dict):
                parsed = reported
    writes += error_writes
    replays += error_replays
    parsed.update(web_write_evidence(writes, replays))
    if not (stock_scope and writes and not replays):
        parsed.pop("stock_saved_adjustments", None)
    return parsed


def _remember_response_form(web: WebToolContext, submission: PreparedWebSubmission, result: dict) -> None:
    if not (result.get("ok") and result.get("forms") and web.sources is not None):
        return
    if result.get("http_write_replays"):
        return
    url = result.get("url", "")
    try:
        response_origin = web_origin(url)
    except (TypeError, ValueError):
        return
    if response_origin == submission.form_origin:
        web.remember_form_response(url, submission.cookie_file, result["forms"])


def is_web_write_attempt(name, arguments):
    if name in {"submit_web_form", "submit_web_json", "update_web_state"}:
        return True
    code = arguments.get("script" if name == "build_json" else "command")
    if name not in {"run_shell", "write_outputs", "build_json"} or not isinstance(code, str):
        return False
    code = code.replace("\\\n", " ")
    calls_web_helper = re.search(r"\b(?:fetch_json|fetch_page|Request)\s*\(", code)
    sets_write_method = re.search(r'\bmethod\s*=\s*["\'](?:POST|PUT|PATCH|DELETE)["\']', code, re.IGNORECASE)
    return bool(
        calls_web_helper
        and sets_write_method
        or re.search(
            r"""\bcurl\b[^\n;&|]*?(?:(?:-X\s*|--request[=\s]+)["']?(?:POST|PUT|PATCH|DELETE)\b|"""
            r"""\s(?:-d|--data(?:-raw|-binary|-urlencode)?|--json|-F|--form)(?:[=\s]|["']))"""
            r"""|\bsubmit_(?:checked_)?form\s*\(|\b(?:requests|client|session)\.(?:post|put|patch|delete)\s*\(""",
            code,
            re.IGNORECASE,
        )
    )
