"""Bound model context while retaining references and recent evidence."""

import json

from personal_harness.tools.text_output import excerpt

from .tool_history import ToolHistory, assistant_tool_calls

TOOL_CONTEXT_CHARS = 24_000
WORKBOOK_TOOL_CONTEXT_CHARS = 12_000
WEB_TOOL_CONTEXT_CHARS = 16_000
WEB_SCRIPT_CONTEXT_CHARS = 10_000
REMOTE_TOOL_CONTEXT_CHARS = 12_000
DEFAULT_HISTORY_IMAGES = 4

SOLVE_CONTEXT_TOOLS = frozenset({
    "read_document",
    "read_web",
    "read_web_rows",
    "read_text",
    "read_table",
    "ocr_image",
    "view_image",
    "index_pdfs",
    "view_pdf_matches",
    "record_image_text",
    "record_rules",
    "build_json",
})

WEB_SCRIPT_ARGUMENTS = {
    "run_shell": "command",
    "build_json": "script",
    "update_web_state": "script",
}


def bounded_messages(
    messages: list[dict],
    *,
    image_limit: int = DEFAULT_HISTORY_IMAGES,
    tool_char_limit: int = TOOL_CONTEXT_CHARS,
    remote: bool = False,
    web: bool = False,
) -> tuple[list[dict], int, int]:
    """Shorten older tool results while keeping each tool call and response paired."""
    history = ToolHistory(messages)
    history.fit(tool_char_limit, remote=remote, web=web)
    if web:
        compact_web_scripts(history.messages)
    compacted = _limit_history_images(history.messages, image_limit, remote=remote)
    return compacted, history.rewrites, history.characters


def _limit_history_images(messages: list[dict], limit: int, *, remote: bool) -> list[dict]:
    images_left = limit
    recent_first = []
    for message in reversed(messages[2:]):
        if message["role"] != "user" or not isinstance(message["content"], list):
            recent_first.append(message)
            continue
        parts = []
        initial_budget = images_left
        for part in message["content"]:
            if part["type"] != "image_url":
                parts.append(part)
            elif images_left > 0:
                parts.append(part)
                images_left -= 1
        if not parts or (remote and images_left == initial_budget):
            continue  # Older frame paths remain in their paired tool results.
        content = parts[0]["text"] if len(parts) == 1 and parts[0]["type"] == "text" else parts
        recent_first.append({**message, "content": content})
    return [*messages[:2], *reversed(recent_first)]


def compact_web_scripts(messages: list[dict]) -> None:
    scripts = []
    for index, message in enumerate(messages):
        for call_index, call in enumerate(assistant_tool_calls(message)):
            function = call.get("function", {})
            field = WEB_SCRIPT_ARGUMENTS.get(function.get("name"))
            if field is None:
                continue
            try:
                arguments = json.loads(function["arguments"])
            except (KeyError, TypeError, ValueError):
                continue
            code = arguments.get(field) if isinstance(arguments, dict) else None
            if isinstance(code, str):
                scripts.append((index, call_index, field, arguments, code))
    size = sum(len(code) for _, _, _, _, code in scripts)
    for index, call_index, field, arguments, code in scripts[:-3]:
        if size <= WEB_SCRIPT_CONTEXT_CHARS:
            break
        limit = min(1000, max(400, len(code) - (size - WEB_SCRIPT_CONTEXT_CHARS) - 40))
        summary = excerpt(code, limit)
        if len(summary) >= len(code):
            continue
        calls = list(messages[index]["tool_calls"])
        call = calls[call_index]
        calls[call_index] = {
            **call,
            "function": {
                **call["function"],
                "arguments": json.dumps({**arguments, field: summary}, ensure_ascii=False),
            },
        }
        messages[index] = {**messages[index], "tool_calls": calls}
        size -= len(code) - len(summary)


def solving_messages(messages: list[dict]) -> list[dict]:
    """Keep complete tool turns containing source observations or build attempts."""
    selected = list(messages[:2])
    pending = set()
    for message in messages[2:]:
        if message["role"] == "tool":
            call_id = message.get("tool_call_id")
            if call_id in pending:
                selected.append(message)
                pending.remove(call_id)
            continue

        pending.clear()
        if message["role"] == "user":
            selected.append(message)
            continue
        calls = assistant_tool_calls(message)
        if any(call.get("function", {}).get("name") in SOLVE_CONTEXT_TOOLS for call in calls):
            selected.append(message)
            pending.update(call["id"] for call in calls)
    return selected
