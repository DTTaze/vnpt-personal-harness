"""Resolve log policy evidence into proposed changes without editing the input plan."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

_ALIAS_COLUMNS = (
    ("tên phụ trong log", "tên phụ"),
    ("tên chuẩn báo cáo", "tên chuẩn"),
    ("hiệu lực", "áp dụng", "đã duyệt"),
)
_APPROVAL_MARKS = frozenset("✓✔☑✅")
_REJECTION_MARKS = frozenset("✗✕✖☒❌")
_MARKS = re.compile(r"[✓✔☑✅✗✕✖☒❌]")
_IDENTIFIER = re.compile(r"[\w.-]{1,80}")
_ROW_PREFIX = re.compile(r"^(?:hàng|dòng|row)\s*\d+\s*:\s*", re.IGNORECASE)
_COLUMN_PREFIX = re.compile(r"^(?:\[[^\]]+\]\s*|cột\s*:\s*)")
_TABLE_SEPARATOR = re.compile(r":?-{2,}:?")
_CANCEL_MAINTENANCE = re.compile(
    r"(?im)^\s*Hủy bảo trì dịch vụ ([\w.-]+):\s*Toàn bộ khung giờ bảo trì\b"
    r"[^.;]{0,120}?\bđối với \1 bị hủy\b"
)
_EXTEND_MAINTENANCE = re.compile(
    r"(?im)^\s*Gia hạn bảo trì dịch vụ ([\w.-]+):[^.;]{0,120}?\b\1 được gia hạn bảo trì "
    r"thêm khung giờ ([01]?\d|2[0-3]):00(?=\s*[(.;]|\s*$)"
)
_EXCLUSIVE_LEVEL = re.compile(
    r"(?i:\bchỉ\s+(?:tính|đếm)\s+(?:các\s+)?(?:bản ghi|dòng log)\s+có\s+"
    r"mức(?: độ)?(?: chính)?\s+(?:là\s+)?)`?([A-Z][A-Z0-9_]{1,20})`?"
    r"(?=\s*(?:[.;]|\(không tính\b|$))"
)


@dataclass(frozen=True, slots=True)
class ReviewedLogPlan:
    arguments: dict
    observations: dict


@dataclass(frozen=True, slots=True)
class LogPolicyEvidence:
    level: str | None = None
    maintenance: dict[str, list[int] | None] = field(default_factory=dict)
    conflicting_maintenance: tuple[str, ...] = ()

    @classmethod
    def from_documents(cls, documents: Iterable[str]) -> LogPolicyEvidence:
        levels: set[str] = set()
        cancelled: set[str] = set()
        extended: dict[str, set[int]] = defaultdict(set)
        for text in documents:
            levels.update(match[1] for match in _EXCLUSIVE_LEVEL.finditer(" ".join(text.split())))
            cancelled.update(match[1] for match in _CANCEL_MAINTENANCE.finditer(text))
            for match in _EXTEND_MAINTENANCE.finditer(text):
                extended[match[1]].add(int(match[2]))
        conflicts = tuple(sorted(cancelled & extended.keys()))
        unambiguous_services = cancelled ^ extended.keys()
        updates = {
            service: None if service in cancelled else sorted(extended[service])
            for service in sorted(unambiguous_services)
        }
        return cls(
            level=levels.pop() if len(levels) == 1 else None,
            maintenance=updates,
            conflicting_maintenance=conflicts,
        )

    def reconcile_plan(self, plan: dict, transcriptions: Iterable[str]) -> ReviewedLogPlan:
        arguments = plan.copy()
        observations = {}
        if self.level:
            arguments["levels"] = [self.level]
        if self.maintenance and isinstance(hours := plan.get("exempt"), dict):
            arguments["exempt"] = _amended_maintenance(hours, self.maintenance)
        if self.conflicting_maintenance:
            observations["conflicting_log_maintenance"] = list(self.conflicting_maintenance)

        if isinstance(aliases := plan.get("aliases"), dict):
            approved, conflicting = _review_transcribed_aliases(aliases, transcriptions)
            if approved:
                arguments["aliases"] = {
                    **aliases,
                    **{alias: row["approved"] for alias, row in approved.items()},
                }
                observations["approved_log_aliases"] = approved
            if conflicting:
                observations["conflicting_log_aliases"] = conflicting
        return ReviewedLogPlan(arguments, observations)


def _amended_maintenance(hours: dict, updates: dict[str, list[int] | None]) -> dict:
    amended = hours.copy()
    for service, added in updates.items():
        if added is None:
            amended[service] = []
        elif isinstance(original := hours.get(service, []), list):
            amended[service] = [*original, *(hour for hour in added if hour not in original)]
    return amended


def _review_transcribed_aliases(aliases: dict, transcriptions: Iterable[str]) -> tuple[dict, dict]:
    approved: dict[str, set[str]] = defaultdict(set)
    rejected: dict[str, set[str]] = defaultdict(set)
    for text in transcriptions:
        for alias, target, marks in _transcribed_alias_rows(text):
            if marks & _APPROVAL_MARKS:
                approved[alias].add(target)
            if marks & _REJECTION_MARKS:
                rejected[alias].add(target)

    corrections, conflicts = {}, {}
    for alias, targets in approved.items():
        blocked = rejected.get(alias, set())
        if len(targets) != 1 or targets & blocked:
            conflicts[alias] = {"approved": sorted(targets), "rejected": sorted(blocked)}
            continue
        (target,) = targets
        previous = aliases.get(alias)
        if previous != target:
            corrections[alias] = {"previous": previous, "approved": target}
    return corrections, conflicts


def _transcribed_alias_rows(text: str) -> Iterator[tuple[str, str, set[str]]]:
    columns = None
    for line in text.splitlines():
        cells = [cell.strip().strip("`*").strip() for cell in line.strip().strip("|").split("|")]
        cells[0] = _ROW_PREFIX.sub("", cells[0]).strip("`* ")
        if header := _alias_column_order(cells):
            columns = header
            continue
        if columns is None or all(_TABLE_SEPARATOR.fullmatch(cell) for cell in cells):
            continue
        if len(cells) != len(columns):
            columns = None
            continue

        alias, target, status = (cells[index] for index in columns)
        if not (_IDENTIFIER.fullmatch(alias) and _IDENTIFIER.fullmatch(target)):
            columns = None
            continue
        if _MARKS.match(status):
            yield alias, target, set(_MARKS.findall(status))


def _alias_column_order(cells: list[str]) -> tuple[int, ...]:
    if len(cells) != len(_ALIAS_COLUMNS):
        return ()
    headings = [
        _COLUMN_PREFIX.sub("", " ".join(unicodedata.normalize("NFC", cell).casefold().split()))
        for cell in cells
    ]
    matches = [
        [index for index, heading in enumerate(headings) if heading in names] for names in _ALIAS_COLUMNS
    ]
    if all(len(indices) == 1 for indices in matches):
        return tuple(indices[0] for indices in matches)
    return ()
