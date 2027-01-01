"""Validate web changes and persist the plan after reviewing observed mail."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from personal_harness.tools.context import ToolRequest, WebToolContext
from personal_harness.tools.output.programs.temporary_json import (
    WEB_PLAN_PREFIX,
    confirmed_temporary_json_path,
    temporary_json_command,
)
from personal_harness.tools.shell import run_shell

from ..evidence.mail_fields import (
    line_delimited_mail_fields,
    mail_field_issues,
    planned_mail_replies,
)
from .errors import WebWriteRejected
from .tool_schemas import (
    WEB_PLAN_BASIS_MAX_LENGTH,
    WEB_PLAN_KEY_MAX_LENGTH,
    WEB_PLAN_MAX_CHANGES,
    WEB_PLAN_MAX_NOTES,
    WEB_PLAN_NOTE_MAX_LENGTH,
)
from .write_programs import MAIL_REVIEW_SOURCE

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

WEB_PLAN_MAX_BYTES = 40_000
WEB_PLAN_TIMEOUT_SECONDS = 12
MAIL_REVIEW_MAX_SOURCES = 64


@dataclass(frozen=True, slots=True)
class WebPlan:
    payload: str
    change_count: int
    mail_review_command: str | None


async def save_web_plan(request: ToolRequest) -> dict:
    try:
        plan = _prepare_web_plan(request.arguments, request.context.web)
        if plan.mail_review_command:
            await _review_recent_mail(request.environment, plan.mail_review_command)
    except WebWriteRejected as error:
        return error.observation()
    return await _write_web_plan(request.environment, plan)


def _prepare_web_plan(arguments: dict, web: WebToolContext) -> WebPlan:
    changes, checks = _validate_plan_arguments(arguments)
    if labels := web.writes.mail_labels:
        changes = _normalize_planned_mail(changes, labels)
        arguments = {**arguments, "changes": changes}

    mail_day = web.writes.mail_day
    replies = planned_mail_replies(changes) if mail_day else []
    if mail_day:
        _require_mail_coverage(checks, replies, _latest_mail_by_sender(web.prefetched_batch))
    try:
        payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except ValueError as error:
        raise WebWriteRejected("Kế hoạch phải là JSON hợp lệ.") from error
    if len(payload.encode("utf-8")) > WEB_PLAN_MAX_BYTES:
        raise WebWriteRejected(f"Kế hoạch vượt {WEB_PLAN_MAX_BYTES // 1000} kB.")

    review_command = _mail_review_command(web, replies) if replies and web.helper and web.sources else None
    return WebPlan(payload, len(changes), review_command)


def _validate_plan_arguments(arguments: dict) -> tuple[list[dict], list[str]]:
    changes, checks = arguments.get("changes"), arguments.get("checks")
    pending = arguments.get("pending", [])
    if (
        arguments.keys() - {"changes", "checks", "pending"}
        or not isinstance(changes, list)
        or not 1 <= len(changes) <= WEB_PLAN_MAX_CHANGES
        or not all(_valid_plan_change(change) for change in changes)
        or not _valid_plan_notes(checks)
        or not checks
        or not _valid_plan_notes(pending)
    ):
        raise WebWriteRejected("Cần ghi thao tác, dữ liệu gửi, căn cứ và các điều kiện đã kiểm.")
    if pending:
        raise WebWriteRejected(
            "Kiểm các mục còn thiếu rồi gửi lại kế hoạch đã hoàn chỉnh trước khi ghi lên ứng dụng.",
            code="plan_incomplete",
            details={"pending": pending},
        )
    if any(not change["values"] for change in changes):
        raise WebWriteRejected(
            "Các thao tác đã lên kế hoạch phải có giá trị để gửi. Ghi mục bị loại trong checks."
        )
    identifiers = {(change["source_key"].strip(), change["action"].strip()) for change in changes}
    if len(identifiers) != len(changes):
        raise WebWriteRejected("Mỗi khóa nguồn và thao tác chỉ xuất hiện một lần.")
    return changes, checks


def _valid_plan_text(value: object, max_length: int) -> bool:
    return isinstance(value, str) and 0 < len(value.strip()) <= max_length and "\x00" not in value


def _valid_plan_notes(notes: object) -> bool:
    return (
        isinstance(notes, list)
        and len(notes) <= WEB_PLAN_MAX_NOTES
        and all(_valid_plan_text(note, WEB_PLAN_NOTE_MAX_LENGTH) for note in notes)
    )


def _valid_plan_change(change: object) -> bool:
    return (
        isinstance(change, dict)
        and change.keys() == {"source_key", "action", "values", "basis"}
        and isinstance(change["values"], dict)
        and _valid_plan_text(change["source_key"], WEB_PLAN_KEY_MAX_LENGTH)
        and _valid_plan_text(change["action"], WEB_PLAN_KEY_MAX_LENGTH)
        and _valid_plan_text(change["basis"], WEB_PLAN_BASIS_MAX_LENGTH)
    )


def _normalize_planned_mail(changes: list[dict], labels: Sequence[str]) -> list[dict]:
    normalized = [
        {**change, "values": line_delimited_mail_fields(change["values"], labels)} for change in changes
    ]
    mail_issues = [
        {"source_key": change["source_key"], **issues}
        for change in normalized
        if (issues := mail_field_issues(change["values"], labels))
    ]
    if mail_issues:
        raise WebWriteRejected(
            "Sửa thư trong kế hoạch và đặt từng nhãn bắt buộc trên một dòng riêng có giá trị.",
            code="invalid_mail_fields",
            details={"changes": mail_issues},
        )
    return normalized


def _latest_mail_by_sender(prefetched_batch: dict | None) -> dict:
    inbox = (prefetched_batch or {}).get("result", {}).get("inbox_batch", {})
    timeline = inbox.get("attachment_index", {}).get("mail_timeline", {})
    return timeline.get("latest_by_sender") or {}


def _require_mail_coverage(checks: list[str], replies: list[dict], latest_by_sender: dict) -> None:
    covered = " ".join(checks).casefold()
    recipients = {reply["recipient"].strip().casefold() for reply in replies}
    missing = []
    for sender, message in latest_by_sender.items():
        reference = re.escape(message["id"].casefold())
        if sender not in recipients and not re.search(rf"(?<![\w-]){reference}(?![\w-])", covered):
            missing.append({"sender": sender, **message})
    outdated = []
    for reply in replies:
        sender = reply["recipient"].strip().casefold()
        if latest := latest_by_sender.get(sender):
            latest_ids = latest.get("tied_ids", [latest["id"]])
            if reply["reply_to"] not in latest_ids:
                outdated.append({**reply, "later_messages": latest_ids})
    if missing:
        raise WebWriteRejected(
            "Mở các thư còn thiếu và các thư mới hơn trong outdated_replies. "
            "Thêm phản hồi cho trường hợp cần gửi, hoặc nêu mã thư mới nhất và lý do bỏ qua trong checks. "
            "Kiểm cả yêu cầu có dữ liệu ngay trong thân thư.",
            code="mail_scope_incomplete",
            details={"missing": missing, "outdated_replies": outdated},
        )
    if outdated:
        raise _outdated_mail_reply(outdated)


def _mail_review_command(web: WebToolContext, replies: list[dict]) -> str:
    paths = list(
        dict.fromkeys(
            source[key]
            for source in (web.sources or {}).values()
            for key in ("data_path", "json_path")
            if source.get(key)
        )
    )[-MAIL_REVIEW_MAX_SOURCES:]
    helper = str(PurePosixPath(web.helper) / "task_web.py")
    arguments = json.dumps([web.writes.mail_day, paths, replies])
    return shlex.join(["python3", "-X", "utf8", "-c", MAIL_REVIEW_SOURCE, helper, arguments])


async def _review_recent_mail(environment: BaseEnvironment, command: str) -> None:
    checked = await run_shell(environment, {"command": command, "timeout_sec": WEB_PLAN_TIMEOUT_SECONDS})
    if not checked.get("ok"):
        return
    try:
        outdated = json.loads(checked["stdout"])
    except (KeyError, ValueError):
        return
    if outdated:
        raise _outdated_mail_reply(outdated)


def _outdated_mail_reply(changes: list[dict]) -> WebWriteRejected:
    return WebWriteRejected(
        "Đọc thư mới hơn cùng khách, kiểm lại có yêu cầu lập đơn hay chỉ báo giá rồi sửa kế hoạch.",
        code="outdated_mail_reply",
        details={"changes": changes},
    )


async def _write_web_plan(environment: BaseEnvironment, plan: WebPlan) -> dict:
    command = temporary_json_command(plan.payload, prefix=WEB_PLAN_PREFIX)
    result = await run_shell(environment, {"command": command, "timeout_sec": WEB_PLAN_TIMEOUT_SECONDS})
    if not result.get("ok"):
        return result
    path = confirmed_temporary_json_path(result.get("stdout"), prefix=WEB_PLAN_PREFIX)
    if path is None:
        return {"ok": False, "error": "write_failed", "message": "Không tìm thấy đường dẫn kế hoạch đã lưu."}
    return {"ok": True, "path": path, "change_count": plan.change_count}
