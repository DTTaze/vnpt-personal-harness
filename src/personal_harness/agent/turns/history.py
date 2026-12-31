"""Bound model context while retaining references and recent evidence."""

import json
import re

from ...tools.runtime import excerpt

TOOL_CONTEXT_CHARS = 24_000


WORKBOOK_TOOL_CONTEXT_CHARS = 12_000


WEB_TOOL_CONTEXT_CHARS = 16_000


WEB_SCRIPT_CONTEXT_CHARS = 10_000


REMOTE_TOOL_CONTEXT_CHARS = 12_000


SOLVE_CONTEXT_TOOLS = {
    "read_document",
    "read_web",
    "read_text",
    "read_table",
    "ocr_image",
    "view_image",
    "record_image_text",
    "record_rules",
    "build_json",
}


WEB_READ_TOOLS = {"read_web", "read_web_rows"}


WEB_SCRIPT_ARGUMENTS = {
    "run_shell": "command",
    "build_json": "script",
    "update_web_state": "script",
}


TEMP_JSON_PATH = r"/tmp/(?:[\w-]+/)*[\w.-]+\.json"


SAVED_JSON_LINE = re.compile(
    rf"(?im)^\s*(?:đã (?:lưu|ghi)|saved(?: to)?|wrote)\s+({TEMP_JSON_PATH})(?=\s|$)"
)


JSON_WRITE_TARGET = re.compile(
    rf"""\bopen\s*\(\s*['"]({TEMP_JSON_PATH})['"]\s*,\s*(?:mode\s*=\s*)?['"][wax][bt]?['"]"""
)


def web_read_pointer(content):
    try:
        observation = json.loads(content)
        pages = observation.get("pages", ())
    except (ValueError, AttributeError):
        return content
    pointers = []
    for page in pages:
        pointer = {
            name: page[name]
            for name in (
                "url",
                "data_path",
                "json_path",
                "records",
                "file_path",
                "filename",
                "error",
            )
            if name in page
        }
        if forms := [
            form for form in page.get("forms", ()) if form.get("method") == "POST"
        ]:
            pointer["forms"] = forms[:6]
        if tables := page.get("tables"):
            pointer["tables"] = [
                {
                    key: table[key]
                    for key in ("index", "heading", "headers", "row_count")
                    if key in table
                }
                for table in tables[:6]
            ]
        for key in ("attachments", "script_files"):
            if assets := page.get(key):
                pointer[key] = [
                    {
                        name: asset[name]
                        for name in ("text", "filename", "file_path", "url", "error")
                        if name in asset
                    }
                    for asset in assets
                ]
        pointers.append(pointer)
    if not pointers:
        return content
    summary = json.dumps(
        {
            key: value
            for key, value in (
                ("helper_dir", observation.get("helper_dir")),
                ("pdf_batch", observation.get("pdf_batch")),
                ("batch_index", observation.get("batch_index")),
                ("inbox_batch", observation.get("inbox_batch")),
                ("pages", pointers),
            )
            if value is not None
        },
        ensure_ascii=False,
    )
    return min((summary, content), key=len)


def compact_web_scripts(messages):
    scripts = []
    for index, message in enumerate(messages):
        if message is None:
            continue
        for call_index, call in enumerate(message.get("tool_calls", ())):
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
                "arguments": json.dumps(
                    {**arguments, field: summary}, ensure_ascii=False
                ),
            },
        }
        messages[index] = {**messages[index], "tool_calls": calls}
        size -= len(code) - len(summary)


def bounded_messages(
    messages,
    *,
    image_limit=4,
    tool_char_limit=TOOL_CONTEXT_CHARS,
    remote=False,
    web=False,
):
    """Shorten older tool results while keeping each tool call and response paired."""
    indices = [
        index for index, message in enumerate(messages) if message["role"] == "tool"
    ]
    size = sum(len(messages[index]["content"]) for index in indices)
    compacted = list(messages)
    images_left = image_limit
    for index in range(len(messages) - 1, 1, -1):
        message = messages[index]
        if message["role"] != "user" or not isinstance(message["content"], list):
            continue
        content = []
        for part in message["content"]:
            if part["type"] == "text":
                content.append(part)
            elif images_left:
                content.append(part)
                images_left -= 1
        compacted[index] = {**message, "content": content}
        if len(content) == 1:
            compacted[index]["content"] = content[0]["text"]
        if remote and not any(part["type"] == "image_url" for part in content):
            compacted[index] = (
                None  # Older frame paths remain in their paired tool results.
            )
    count = 0
    tool_names = {
        call["id"]: call.get("function", {}).get("name")
        for message in messages
        for call in message.get("tool_calls", ())
    }
    document_views = set()
    if remote:
        snapshots = set()
        for index in reversed(indices):
            if tool_names.get(messages[index]["tool_call_id"]) != "view_remote_screen":
                continue
            try:
                view = json.loads(messages[index]["content"])
            except ValueError:
                continue
            if not isinstance(view, dict):
                continue
            for frame in [view, *view.get("checkpoints", [])]:
                if frame.get("document_label") and len(frame.get("labels", ())) >= 10:
                    stamp = frame.get("frame_sha256")
                    if stamp not in snapshots:
                        document_views.add(index)
                        snapshots.add(stamp)
            if len(document_views) >= 2:
                break

    # Keep a complete bounded document before shortening exploratory tool results.
    def is_reference(index):
        message = messages[index]
        name = tool_names.get(message["tool_call_id"])
        limit = 7000 if name == "read_document" else 4000
        return index in document_views or (
            name in {"read_document", "read_text", "record_rules"}
            and len(message["content"]) <= limit
        )

    if remote:
        for index in indices[:-2]:
            message = messages[index]
            if (
                index in document_views
                or tool_names.get(message["tool_call_id"]) != "view_remote_screen"
            ):
                continue
            try:
                full = json.loads(message["content"])
            except ValueError:
                continue
            if not isinstance(full, dict):
                continue
            brief = {
                key: full[key]
                for key in ("path", "actions_applied", "action_error", "error")
                if key in full
            }
            if frames := full.get("checkpoints"):
                brief["checkpoint_paths"] = [frame["path"] for frame in frames]
            if labels := full.get("labels"):
                brief["header"] = [
                    label["text"][:70]
                    for label in labels
                    if 82 <= label["center"][1] <= 200
                ][:3]
            summary = json.dumps(brief, ensure_ascii=False)
            if len(summary) < len(message["content"]):
                compacted[index] = {**message, "content": summary}
                size -= len(message["content"]) - len(summary)
                count += 1

    if web and size > tool_char_limit:
        for index in indices[:-3]:
            message = messages[index]
            if tool_names.get(message["tool_call_id"]) not in WEB_READ_TOOLS:
                continue
            content = message["content"]
            summary = web_read_pointer(content)
            if len(summary) < len(content):
                compacted[index] = {**message, "content": summary}
                size -= len(content) - len(summary)
                count += 1

    older = indices[:-3]
    latest = sorted(
        indices[-3:], key=lambda index: len(messages[index]["content"]), reverse=True
    )
    ordered = (
        [index for index in older if not is_reference(index)]
        + [index for index in latest if not is_reference(index)]
        + [index for index in older if is_reference(index)]
    )
    for index in ordered:
        if size <= tool_char_limit:
            break
        content = compacted[index]["content"]
        # Leave room for the omission marker added by excerpt().
        recent_minimum = 2000 if remote else 3600
        limit = (
            max(recent_minimum, len(content) - (size - tool_char_limit) - 40)
            if index in latest
            else 650
        )
        if web and tool_names.get(messages[index]["tool_call_id"]) in WEB_READ_TOOLS:
            shortened = web_read_pointer(content)
        else:
            shortened = excerpt(content, limit)
        if len(shortened) < len(content):
            compacted[index] = {**messages[index], "content": shortened}
            size -= len(content) - len(shortened)
            count += 1
    if remote or web:
        for index in sorted(
            indices, key=lambda item: (is_reference(item), item in latest, item)
        ):
            if size <= tool_char_limit:
                break
            content = compacted[index]["content"]
            if len(content) < 320:
                continue
            limit = max(240, len(content) - (size - tool_char_limit) - 50)
            shortened = excerpt(content, limit)
            compacted[index] = {**compacted[index], "content": shortened}
            size -= len(content) - len(shortened)
            count += 1
    if web:
        compact_web_scripts(compacted)
    return [message for message in compacted if message is not None], count, size


def solving_messages(messages):
    """Keep source observations and build attempts, dropping exploratory shell turns."""
    selected = list(messages[:2])
    call_ids = set()
    for message in messages[2:]:
        if message["role"] == "user":
            selected.append(message)
            continue
        calls = message.get("tool_calls", ())
        if any(call["function"]["name"] in SOLVE_CONTEXT_TOOLS for call in calls):
            selected.append(message)
            call_ids.update(call["id"] for call in calls)
        elif message.get("tool_call_id") in call_ids:
            selected.append(message)
    return selected
