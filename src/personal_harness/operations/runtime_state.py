"""Filesystem evidence and verification state for one task."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .skills import VerifiedPlan
    from .tree.archive_manifest import ArchiveManifest


@dataclass(slots=True, repr=False)
class TreeEvidence:
    archive_manifest: ArchiveManifest | None = None
    banned: list[str] = field(default_factory=list)
    config_candidates: list = field(default_factory=list)
    config_note: str = ""
    config_pending: list = field(default_factory=list)
    config_review_retried: bool = False
    config_source: str | None = None
    contact_sheets: dict = field(default_factory=dict)
    copy_index: str | None = None
    direct_labels: bool = False
    inventory: dict = field(default_factory=dict)
    last_config_diff: str = ""
    log_level: str | None = None
    maintenance: dict = field(default_factory=dict)
    observed_tree_sources: set[str] = field(default_factory=set)
    partial_labels: dict | None = None
    plan_saved: bool = False
    plan_writer: str | None = None
    protected_plan: VerifiedPlan | None = None
    restore_denials: list[str] = field(default_factory=list)
    roots: list[str] = field(default_factory=list)
    tree_transcriptions: dict = field(default_factory=dict)
    version_groups: str | None = None
    writer_choices: set[str] = field(default_factory=set)
