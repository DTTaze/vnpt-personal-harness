"""Validate and apply web writes using previously observed forms or routes."""

import json
import re
import shlex
import unicodedata
from collections.abc import KeysView
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.context import ToolRequest, WebToolContext
from personal_harness.tools.output.writes import SAVE_IMAGE_TEXT
from personal_harness.tools.shell import (
    run_shell,
    web_write_evidence,
    web_write_receipts,
    with_stock_write_scope,
)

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


class InvalidWebSubmission(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_arguments", details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = {} if details is None else details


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


def web_field_names(fields):
    return {re.split(r"[^\w]+", key.casefold().rstrip("]"))[-1]: value for key, value in fields.items()}


def mail_field_issues(fields, labels):
    if not labels:
        return {}
    form_fields = web_field_names(fields)
    recipient_keys = ("to", "recipient", "to_addr", "email", "den", "nguoi_nhan")
    if not form_fields.keys() & {
        *recipient_keys,
        "inreplyto",
        "in_reply_to",
        "tra_loi",
    }:
        return {}
    body = next(
        (
            form_fields[key]
            for key in ("body", "noi_dung", "content", "message")
            if isinstance(form_fields.get(key), str)
        ),
        None,
    )
    if body is None:
        return {}
    recipient = next((form_fields[key] for key in recipient_keys if key in form_fields), None)
    issues = {}
    if isinstance(recipient, str) and "@" not in recipient:
        issues["recipient"] = "Dùng địa chỉ thư điện tử của người nhận đã xác minh từ thư gốc."
    lines = {}
    for line in unicodedata.normalize("NFC", body).splitlines():
        label, separator, value = line.partition(":")
        if separator:
            lines.setdefault(label.strip().casefold(), []).append(bool(value.strip()))
    if missing := [
        label for label in labels if lines.get(unicodedata.normalize("NFC", label).casefold()) != [True]
    ]:
        issues["labels"] = missing
    return issues


def line_delimited_mail_fields(fields, labels):
    """Move an unambiguous literal field after a sentence onto its own line."""
    if not web_field_names(fields).keys() & {
        "to",
        "recipient",
        "to_addr",
        "email",
        "den",
        "nguoi_nhan",
        "inreplyto",
        "in_reply_to",
        "tra_loi",
    }:
        return fields
    updated = fields
    for key, body in fields.items():
        if not isinstance(body, str) or not web_field_names({key: body}).keys() & {
            "body",
            "noi_dung",
            "content",
            "message",
        }:
            continue
        normalized = unicodedata.normalize("NFC", body)
        for label in labels:
            literal = re.escape(unicodedata.normalize("NFC", label))
            if len(re.findall(rf"(?<!\w){literal}:", normalized, flags=re.IGNORECASE)) != 1:
                continue
            normalized = re.sub(rf"(?m)([.!?])[^\S\n]+({literal}:[^\r\n]+)$", r"\1\n\2", normalized)
        if normalized != unicodedata.normalize("NFC", body):
            updated = {**updated, key: normalized}
    return updated


async def submit_web(request: ToolRequest) -> dict:
    try:
        submission = _prepare_web_submission(request)
    except InvalidWebSubmission as error:
        return {"ok": False, "error": error.code, **error.details, "message": str(error)}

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
            raise InvalidWebSubmission("Cần URL và nội dung JSON của thao tác đã thấy.")
        page_url, fields, form_url = arguments["url"], arguments["body"], None
    else:
        fields = _validated_form_fields(arguments)
        page_url, form_url = arguments["page_url"], arguments["form_url"]

    _validate_submission_strings(arguments)
    if issues := mail_field_issues(fields, web.writes.mail_labels):
        raise InvalidWebSubmission(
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
        raise InvalidWebSubmission(str(error)) from error
    captured_page = arguments.get("captured_page")
    observed = action is None or page_url in sources or captured_page
    if not (web.helper and candidates and observed):
        raise InvalidWebSubmission(
            "Dùng read_web mở trang liên quan của ứng dụng trước.", code="unobserved_form"
        )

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
        raise InvalidWebSubmission("Dữ liệu phải biểu diễn được bằng JSON hợp lệ.") from error
    if len(payload.encode("utf-8")) > WEB_SUBMIT_MAX_BYTES:
        raise InvalidWebSubmission(f"Dữ liệu form vượt {WEB_SUBMIT_MAX_BYTES // 1000} kB.")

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
        raise InvalidWebSubmission("Cần URL trang, action và các trường form đã thấy.")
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
        raise InvalidWebSubmission("URL hoặc đường dẫn form không hợp lệ.")
    operation_key = arguments.get("operation_key")
    if operation_key is not None and (
        not operation_key.strip() or len(operation_key) > WEB_OPERATION_KEY_MAX_LENGTH
    ):
        raise InvalidWebSubmission(f"Cần mã thao tác ổn định, tối đa {WEB_OPERATION_KEY_MAX_LENGTH} ký tự.")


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


async def save_web_plan(request: ToolRequest) -> dict:
    arguments = request.arguments
    web = request.context.web
    mail_labels = web.writes.mail_labels
    mail_day = web.writes.mail_day
    changes, checks = arguments.get("changes"), arguments.get("checks")
    pending = arguments.get("pending", [])

    def has_text(value, max_length):
        return isinstance(value, str) and 0 < len(value.strip()) <= max_length and "\x00" not in value

    keys = {"source_key", "action", "values", "basis"}
    if (
        arguments.keys() - {"changes", "checks", "pending"}
        or not isinstance(changes, list)
        or not 1 <= len(changes) <= 64
        or not isinstance(checks, list)
        or not 1 <= len(checks) <= 16
        or not all(has_text(check, 600) for check in checks)
        or not isinstance(pending, list)
        or len(pending) > 16
        or not all(has_text(item, 600) for item in pending)
        or any(
            not isinstance(change, dict)
            or change.keys() != keys
            or not isinstance(change["values"], dict)
            or not has_text(change["source_key"], 160)
            or not has_text(change["action"], 160)
            or not has_text(change["basis"], 1200)
            for change in changes
        )
    ):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Cần ghi thao tác, dữ liệu gửi, căn cứ và các điều kiện đã kiểm.",
        }
    if pending:
        return {
            "ok": False,
            "error": "plan_incomplete",
            "pending": pending,
            "message": "Kiểm các mục còn thiếu rồi gửi lại kế hoạch đã hoàn chỉnh trước khi ghi lên ứng dụng.",
        }
    if any(not change["values"] for change in changes):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Các thao tác đã lên kế hoạch phải có giá trị để gửi. Ghi mục bị loại trong checks.",
        }
    identifiers = {(change["source_key"].strip(), change["action"].strip()) for change in changes}
    if len(identifiers) != len(changes):
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Mỗi khóa nguồn và thao tác chỉ xuất hiện một lần.",
        }
    if mail_labels:
        changes = [
            {
                **change,
                "values": line_delimited_mail_fields(change["values"], mail_labels),
            }
            for change in changes
        ]
        arguments = {**arguments, "changes": changes}
    mail_issues = [
        {"source_key": change["source_key"], **issues}
        for change in changes
        if (issues := mail_field_issues(change["values"], mail_labels))
    ]
    if mail_issues:
        return {
            "ok": False,
            "error": "invalid_mail_fields",
            "changes": mail_issues,
            "message": "Sửa thư trong kế hoạch và đặt từng nhãn bắt buộc trên một dòng riêng có giá trị.",
        }
    replies = []
    if mail_day:
        for change in changes:
            fields = web_field_names(change["values"])
            recipient = next(
                (
                    fields[key]
                    for key in ("to", "recipient", "to_addr", "den", "nguoi_nhan")
                    if isinstance(fields.get(key), str)
                ),
                None,
            )
            reply_to = next(
                (
                    fields[key]
                    for key in ("inreplyto", "in_reply_to", "tra_loi")
                    if isinstance(fields.get(key), str)
                ),
                None,
            )
            if recipient and reply_to:
                replies.append(
                    {
                        "source_key": change["source_key"],
                        "recipient": recipient,
                        "reply_to": reply_to,
                    }
                )
    inbox_batch = (web.prefetched_batch or {}).get("result", {}).get("inbox_batch", {})
    latest_by_sender = (
        inbox_batch.get("attachment_index", {}).get("mail_timeline", {}).get("latest_by_sender")
        if mail_day
        else None
    )
    missing = []
    if latest_by_sender:
        covered = " ".join(checks).casefold()
        recipients = {reply["recipient"].strip().casefold() for reply in replies}
        for sender, message in latest_by_sender.items():
            reference = re.escape(message["id"].casefold())
            if sender not in recipients and not re.search(rf"(?<![\w-]){reference}(?![\w-])", covered):
                missing.append({"sender": sender, **message})
        if missing:
            outdated = []
            for reply in replies:
                sender = reply["recipient"].strip().casefold()
                latest = latest_by_sender.get(sender)
                if latest and reply["reply_to"] not in latest.get("tied_ids", [latest["id"]]):
                    outdated.append(
                        {
                            **reply,
                            "later_messages": latest.get("tied_ids", [latest["id"]]),
                        }
                    )
            return {
                "ok": False,
                "error": "mail_scope_incomplete",
                "missing": missing,
                "outdated_replies": outdated,
                "message": "Mở các thư còn thiếu và các thư mới hơn trong outdated_replies. "
                "Thêm phản hồi cho trường hợp cần gửi, hoặc nêu mã thư mới nhất và lý do bỏ qua trong checks. "
                "Kiểm cả yêu cầu có dữ liệu ngay trong thân thư.",
            }
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except ValueError:
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Kế hoạch phải là JSON hợp lệ.",
        }
    if len(payload.encode("utf-8")) > 40_000:
        return {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Kế hoạch vượt 40 kB.",
        }
    if replies and web.helper and web.sources:
        paths = list(
            dict.fromkeys(
                source[key]
                for source in web.sources.values()
                for key in ("data_path", "json_path")
                if source.get(key)
            )
        )[-64:]
        helper = str(PurePosixPath(web.helper) / "task_web.py")
        program = (
            "import json,runpy,sys\n"
            "check = runpy.run_path(sys.argv[1])['recent_reply_issues']\n"
            "print(json.dumps(check(*json.loads(sys.argv[2]))[:8], ensure_ascii=False))"
        )
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                program,
                helper,
                json.dumps([mail_day, paths, replies]),
            ]
        )
        checked = await run_shell(request.environment, {"command": command, "timeout_sec": 12})
        if checked.get("ok"):
            try:
                outdated = json.loads(checked["stdout"])
            except (KeyError, ValueError):
                outdated = None
            if outdated:
                return {
                    "ok": False,
                    "error": "outdated_mail_reply",
                    "changes": outdated,
                    "message": "Đọc thư mới hơn cùng khách, kiểm lại có yêu cầu lập đơn hay chỉ báo giá rồi sửa kế hoạch.",
                }
    command = shlex.join(["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, payload, "web-plan-"])
    result = await run_shell(request.environment, {"command": command, "timeout_sec": 12})
    if result.get("ok"):
        try:
            return {
                "ok": True,
                "path": json.loads(result["stdout"])["path"],
                "change_count": len(changes),
            }
        except (ValueError, TypeError, KeyError):
            return {
                "ok": False,
                "error": "write_failed",
                "message": "Không tìm thấy đường dẫn kế hoạch đã lưu.",
            }
    return result
