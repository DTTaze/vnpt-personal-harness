"""Reduce tool results in model history while retaining source references."""

import json

from personal_harness.tools.text_output import excerpt
from personal_harness.web.evidence.compaction import (
    WEB_READ_TOOLS,
    compact_web_reply,
    web_reply_references,
)

RECENT_TOOL_RESULTS = 3
RECENT_REMOTE_VIEWS = 2
REMOTE_DOCUMENT_VIEWS = 2
DOCUMENT_REFERENCE_CHARS = 7000
SHORT_REFERENCE_CHARS = 4000
OLDER_TOOL_RESULT_CHARS = 650
RECENT_TOOL_RESULT_CHARS = 3600
RECENT_REMOTE_RESULT_CHARS = 2000
EMERGENCY_MINIMUM_CHARS = 240
EMERGENCY_UNCHANGED_CHARS = 320
REFERENCE_TOOLS = frozenset({"read_document", "read_text", "record_rules"})


def assistant_tool_calls(message: dict) -> list[dict]:
    calls = message.get("tool_calls")
    return calls if message["role"] == "assistant" and isinstance(calls, list) else []


class ToolHistory:
    """Track shortening and character counts for the request copy of history."""

    def __init__(self, messages: list[dict]) -> None:
        self.messages = list(messages)
        self._names = _tool_reply_names(messages)
        self._indices = list(self._names)
        self._older = self._indices[:-RECENT_TOOL_RESULTS]
        self._recent = sorted(self._indices[-RECENT_TOOL_RESULTS:], key=self._content_length, reverse=True)
        self._references = {
            index for index, name in self._names.items()
            if name in REFERENCE_TOOLS and self._content_length(index) <= _reference_limit(name)
        }
        self.characters = sum(self._content_length(index) for index in self._indices)
        self.rewrites = 0

    def _compact_remote_views(self) -> None:
        views = {
            index: view for index, name in self._names.items()
            if name == "view_remote_screen" and (view := _desktop_view(self.messages[index]["content"])) is not None
        }
        self._references.update(_document_views(views))
        for index in self._indices[:-RECENT_REMOTE_VIEWS]:
            if index in views and index not in self._references:
                brief = _remote_view_pointer(views[index])
                self._shorten(index, json.dumps(brief, ensure_ascii=False))

    def _compact_web_reads(self, budget: int) -> None:
        if self.characters <= budget:
            return
        for index in self._older:
            if self._names[index] in WEB_READ_TOOLS:
                self._shorten(index, compact_web_reply(self.messages[index]["content"]))

    def fit(self, budget: int, *, remote: bool, web: bool) -> None:
        if remote:
            self._compact_remote_views()
        if web:
            self._compact_web_reads(budget)
        if self.characters <= budget:
            return
        # Keep complete policy reads until exploratory results have been shortened.
        order = (
            [index for index in self._older if index not in self._references]
            + [index for index in self._recent if index not in self._references]
            + [index for index in self._older if index in self._references]
        )
        recent_minimum = RECENT_REMOTE_RESULT_CHARS if remote else RECENT_TOOL_RESULT_CHARS
        for index in order:
            if self.characters <= budget:
                break
            content = self.messages[index]["content"]
            if web and self._names[index] in WEB_READ_TOOLS:
                shortened = compact_web_reply(content)
            else:
                target = (
                    self._excerpt_limit(index, budget, recent_minimum)
                    if index in self._recent else OLDER_TOOL_RESULT_CHARS
                )
                shortened = excerpt(content, target)
            self._shorten(index, shortened)
        if remote or web:
            self._fit_remaining(budget, web=web)

    def _fit_remaining(self, budget: int, *, web: bool) -> None:
        order = sorted(self._indices, key=lambda index: (index in self._references, index in self._recent, index))
        for index in order:
            if self.characters <= budget:
                break
            content = self.messages[index]["content"]
            if len(content) < EMERGENCY_UNCHANGED_CHARS:
                continue
            if web and self._names[index] in WEB_READ_TOOLS and (references := web_reply_references(content)) is not None:
                self._shorten(index, references)
                continue
            target = self._excerpt_limit(index, budget, EMERGENCY_MINIMUM_CHARS, marker_chars=50)
            self._shorten(index, excerpt(content, target))

    def _excerpt_limit(self, index: int, budget: int, minimum: int, *, marker_chars: int = 40) -> int:
        return max(minimum, self._content_length(index) - (self.characters - budget) - marker_chars)

    def _content_length(self, index: int) -> int:
        return len(self.messages[index]["content"])

    def _shorten(self, index: int, content: str) -> None:
        removed_chars = self._content_length(index) - len(content)
        if removed_chars > 0:
            self.messages[index] = {**self.messages[index], "content": content}
            self.characters -= removed_chars
            self.rewrites += 1


def _reference_limit(name: str | None) -> int:
    return DOCUMENT_REFERENCE_CHARS if name == "read_document" else SHORT_REFERENCE_CHARS


def _tool_reply_names(messages: list[dict]) -> dict[int, str | None]:
    names = {}
    pending = {}
    for index, message in enumerate(messages):
        if message["role"] == "tool":
            names[index] = pending.pop(message.get("tool_call_id"), None)
        else:
            pending = {
                call["id"]: call.get("function", {}).get("name")
                for call in assistant_tool_calls(message)
            }
    return names


def _desktop_view(content: str) -> dict | None:
    try:
        view = json.loads(content)
    except ValueError:
        return None
    return view if isinstance(view, dict) else None


def _frames(view: dict) -> list[dict]:
    checkpoints = view.get("checkpoints")
    return [frame for frame in checkpoints if isinstance(frame, dict)] if isinstance(checkpoints, list) else []


def _document_views(views: dict[int, dict]) -> set[int]:
    documents = set()
    snapshots = set()
    for index in reversed(views):
        view = views[index]
        for frame in [view, *_frames(view)]:
            labels, stamp = frame.get("labels"), frame.get("frame_sha256")
            if (
                frame.get("document_label") and isinstance(labels, list) and len(labels) >= 10
                and (stamp is None or isinstance(stamp, str)) and stamp not in snapshots
            ):
                documents.add(index)
                snapshots.add(stamp)
        if len(documents) >= REMOTE_DOCUMENT_VIEWS:
            break
    return documents


def _remote_view_pointer(view: dict) -> dict:
    pointer = {key: view[key] for key in ("path", "actions_applied", "action_error", "error") if key in view}
    if paths := [frame["path"] for frame in _frames(view) if isinstance(frame.get("path"), str)]:
        pointer["checkpoint_paths"] = paths
    if (labels := view.get("labels")) and isinstance(labels, list):
        pointer["header"] = [label["text"][:70] for label in labels if _is_header_label(label)][:3]
    return pointer


def _is_header_label(label: object) -> bool:
    if not isinstance(label, dict) or not isinstance(label.get("text"), str):
        return False
    center = label.get("center")
    return isinstance(center, list) and len(center) >= 2 and isinstance(center[1], (int, float)) and 82 <= center[1] <= 200
