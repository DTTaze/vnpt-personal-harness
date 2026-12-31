"""Read and normalize the mail fields of observed web writes."""

import re
import unicodedata
from collections.abc import Sequence

RECIPIENT_FIELDS = ("to", "recipient", "to_addr", "email", "den", "nguoi_nhan")
REPLY_RECIPIENT_FIELDS = ("to", "recipient", "to_addr", "den", "nguoi_nhan")
REPLY_REFERENCE_FIELDS = ("inreplyto", "in_reply_to", "tra_loi")
BODY_FIELDS = ("body", "noi_dung", "content", "message")
MAIL_ADDRESS_FIELDS = frozenset((*RECIPIENT_FIELDS, *REPLY_REFERENCE_FIELDS))


def _web_field_name(name: str) -> str:
    return re.split(r"[^\w]+", name.casefold().rstrip("]"))[-1]


def _web_field_names(fields: dict) -> dict:
    return {_web_field_name(key): value for key, value in fields.items()}


def _first_text_field(fields: dict, names: Sequence[str]) -> str | None:
    return next((fields[name] for name in names if isinstance(fields.get(name), str)), None)


def mail_field_issues(fields: dict, labels: Sequence[str]) -> dict:
    if not labels:
        return {}
    form_fields = _web_field_names(fields)
    if not form_fields.keys() & MAIL_ADDRESS_FIELDS:
        return {}
    body = _first_text_field(form_fields, BODY_FIELDS)
    if body is None:
        return {}
    recipient = next((form_fields[key] for key in RECIPIENT_FIELDS if key in form_fields), None)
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


def line_delimited_mail_fields(fields: dict, labels: Sequence[str]) -> dict:
    """Move an unambiguous literal field after a sentence onto its own line."""
    if not _web_field_names(fields).keys() & MAIL_ADDRESS_FIELDS:
        return fields
    updated = fields
    for key, body in fields.items():
        if not isinstance(body, str) or _web_field_name(key) not in BODY_FIELDS:
            continue
        original = normalized = unicodedata.normalize("NFC", body)
        for label in labels:
            literal = re.escape(unicodedata.normalize("NFC", label))
            if len(re.findall(rf"(?<!\w){literal}:", normalized, flags=re.IGNORECASE)) != 1:
                continue
            normalized = re.sub(rf"(?m)([.!?])[^\S\n]+({literal}:[^\r\n]+)$", r"\1\n\2", normalized)
        if normalized != original:
            updated = {**updated, key: normalized}
    return updated


def planned_mail_replies(changes: list[dict]) -> list[dict]:
    replies = []
    for change in changes:
        fields = _web_field_names(change["values"])
        recipient = _first_text_field(fields, REPLY_RECIPIENT_FIELDS)
        reply_to = _first_text_field(fields, REPLY_REFERENCE_FIELDS)
        if recipient and reply_to:
            replies.append({"source_key": change["source_key"], "recipient": recipient, "reply_to": reply_to})
    return replies
