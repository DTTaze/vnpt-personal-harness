"""Filesystem evidence and verification state for one task."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True, repr=False)
class TreeEvidence:
    archive_manifest: list | None = field(init=False)
    banned: list = field(init=False)
    config_candidates: list = field(init=False)
    config_note: str = field(init=False)
    config_pending: list = field(init=False)
    config_review_retried: bool = field(init=False)
    config_source: Any = field(init=False)
    contact_sheets: dict = field(init=False)
    copy_index: Any = field(init=False)
    direct_labels: bool = field(init=False)
    inventory: Any = field(init=False)
    last_config_diff: str = field(init=False)
    log_level: Any = field(init=False)
    maintenance: dict = field(init=False)
    observed_tree_sources: set = field(init=False)
    partial_labels: Any = field(init=False)
    plan_saved: bool = field(init=False)
    plan_writer: str | None = field(init=False)
    protected_plan: Any = field(init=False)
    restore_denials: list = field(init=False)
    roots: Any = field(init=False)
    tree_transcriptions: dict = field(init=False)
    version_groups: Any = field(init=False)
    writer_choices: set = field(init=False)
