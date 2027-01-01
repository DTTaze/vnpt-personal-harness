"""Mask credentials in the copy of a trajectory written to disk."""

import re

_REDACTED = "[redacted]"
_TOKEN_CHARACTERS = r"[A-Za-z0-9._~+/%=-]+"
_LITERAL_FIELDS = r"session|sessionid|vnptai_api_key|openai_api_key|x-api-key"
_AUTHORIZATION_HEADERS = r"authorization|proxy-authorization"
_COOKIE_HEADERS = r"cookie|set-cookie"
_CREDENTIAL_FIELDS = frozenset(f"{_LITERAL_FIELDS}|{_AUTHORIZATION_HEADERS}|{_COOKIE_HEADERS}".split("|"))
_TOKEN_PATTERNS = (
    re.compile(rf"(?i)(\b(?:{_LITERAL_FIELDS})\s*=\s*(?:\\?['\"])?){_TOKEN_CHARACTERS}"),
    re.compile(rf"(?i)(\b(?:{_LITERAL_FIELDS})\\?['\"]\s*:\s*\\?['\"]){_TOKEN_CHARACTERS}"),
    re.compile(
        rf"(?i)(\b(?:{_AUTHORIZATION_HEADERS})(?:\\?['\"])?[ \t]*:[ \t]*(?:\\?['\"])?"
        rf"(?:Basic|Bearer|Token)[ \t]+){_TOKEN_CHARACTERS}"
    ),
    re.compile(rf"(?i)(\bX-API-Key[ \t]*:[ \t]*){_TOKEN_CHARACTERS}"),
    re.compile(rf"(?im)^([ \t]*(?:{_COOKIE_HEADERS})[ \t]*:[ \t]*)[^\r\n]+"),
    re.compile(rf"(?i)(\bBearer[ \t]+){_TOKEN_CHARACTERS}"),
)


def redact_secrets(value, api_key: str):
    if isinstance(value, dict):
        return {
            redact_secrets(key, api_key): (
                _REDACTED if isinstance(key, str) and key.casefold() in _CREDENTIAL_FIELDS and item
                else redact_secrets(item, api_key)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_secrets(item, api_key) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_secrets(item, api_key) for item in value)
    if isinstance(value, str):
        if api_key:
            value = value.replace(api_key, _REDACTED)
        for pattern in _TOKEN_PATTERNS:
            value = pattern.sub(r"\1" + _REDACTED, value)
    return value
