"""Configure the available tree writer from observed sources and policy."""

from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from ..skills import duplicate_field
from .archive_manifest import (
    RESTORE_DENIAL_KEYS,
    observed_archive_manifest,
    temporary_restore_denials,
)
from .classification import classification_tool
from .guidance import (
    ARCHIVE_GUIDANCE,
    CLASSIFICATION_GUIDANCE,
    COPY_CHOICE_GUIDANCE,
    COPY_GUIDANCE,
    RESTORE_GUIDANCE,
    VERSION_GUIDANCE,
    classification_sources_text,
)
from .materialize import copy_tool, restore_layers_tool, restore_manifest_tool
from .version_selection import forbidden_statuses, version_tool

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

    from .preparation import TreeIndexEvidence

DIRECT_CLASSIFICATION_LIMIT = 80
CONTACT_SHEET_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


def prepare_directory_writer(run: RunState, route: str, indexed: TreeIndexEvidence) -> None:
    run.tree.copy_index = indexed.inventory["index"]
    prepare_writer = _DIRECTORY_WRITERS[route]
    prepare_writer(run, indexed)


def _prepare_classification(run: RunState, indexed: TreeIndexEvidence) -> None:
    tree = run.tree
    inventory = indexed.inventory
    tree.direct_labels = bool(
        indexed.classification
        and 0 < inventory.get("count", 0) <= DIRECT_CLASSIFICATION_LIMIT
        and not inventory.get("partial")
        and not inventory.get("errors")
    )
    tool = classification_tool(
        run.sources.directories[0],
        run.task.planned_keys,
        joins=bool(inventory.get("joins")),
        direct=tree.direct_labels,
    )
    _publish_writer(run, tool)
    detail_images = [
        source
        for panels in tree.contact_sheets.values()
        for source, _ in panels
        if PurePosixPath(source).suffix.casefold() in CONTACT_SHEET_IMAGE_SUFFIXES
    ]
    run.sources.detail_images = list(dict.fromkeys([*detail_images, *run.sources.detail_images]))
    run.history.messages[1]["content"] += classification_sources_text(
        indexed.classification, inventory.get("visual_identifier_labels")
    )
    run.history.system_prompt += CLASSIFICATION_GUIDANCE


def _prepare_version_selection(run: RunState, indexed: TreeIndexEvidence) -> None:
    tree = run.tree
    keys = run.task.planned_keys
    tree.version_groups = duplicate_field(run.instruction, keys)
    tool = version_tool(run.sources.directories[0], keys, tree.version_groups)
    tree.banned = forbidden_statuses(indexed.documents)
    if tree.banned:
        run.history.system_prompt += (
            f" Khi chọn phiên bản, công cụ tự loại trạng thái bị cấm theo tài liệu: {tree.banned}. "
        )
    _publish_writer(run, tool)
    run.history.system_prompt += VERSION_GUIDANCE


def _prepare_copy(run: RunState, _indexed: TreeIndexEvidence) -> None:
    _publish_writer(
        run, copy_tool(run.sources.directories[0], run.outputs.json_outputs[0], run.task.planned_keys)
    )
    run.history.system_prompt += COPY_GUIDANCE


def _prepare_copy_choice(run: RunState, indexed: TreeIndexEvidence) -> None:
    folder = run.sources.directories[0]
    keys = run.task.planned_keys
    tree = run.tree
    run.history.available_tools.extend(
        [
            copy_tool(folder, run.outputs.json_outputs[0], keys),
            version_tool(folder, keys),
            classification_tool(folder, keys, joins=bool(indexed.inventory.get("joins"))),
        ]
    )
    tree.banned = forbidden_statuses(indexed.documents)
    tree.writer_choices = {"save_copies", "select_versions", "classify_tree"}
    tree.plan_writer = None
    run.history.system_prompt += COPY_CHOICE_GUIDANCE


def _prepare_archive_restore(run: RunState, indexed: TreeIndexEvidence) -> None:
    tree = run.tree
    keys = run.task.planned_keys
    history = run.history
    if any(key.casefold() in RESTORE_DENIAL_KEYS for key in keys):
        tree.restore_denials = temporary_restore_denials(indexed.documents)
        if tree.restore_denials:
            history.system_prompt += (
                " Phụ lục ghi rõ thu hồi quyền tại ngày yêu cầu với thư mục "
                + json.dumps(tree.restore_denials, ensure_ascii=False)
                + ". Ghi các mục này vào danh sách từ chối theo đúng mẫu và loại khỏi directories."
            )

    manifest = observed_archive_manifest(indexed.inventory, indexed.documents)
    tree.archive_manifest = manifest
    if manifest and manifest.holds:
        history.system_prompt += (
            " Dấu chéo cột lưu hành đã tìm thấy trên các trang nguồn: "
            + json.dumps(manifest.holds, ensure_ascii=False)
            + ". Công cụ loại các gói này khi chọn chuỗi. "
            "Dùng blocked để bổ sung gói đình chỉ đã kiểm trên ảnh."
        )
    build_tool = restore_manifest_tool if manifest else restore_layers_tool
    _publish_writer(run, build_tool(run.sources.directories[0], run.outputs.json_outputs[0], keys))
    history.system_prompt += RESTORE_GUIDANCE
    if manifest:
        history.system_prompt += ARCHIVE_GUIDANCE


def _publish_writer(run: RunState, tool: dict) -> None:
    run.tree.plan_writer = tool["function"]["name"]
    run.history.available_tools.append(tool)


_DIRECTORY_WRITERS = {
    "classify_tree": _prepare_classification,
    "select_versions": _prepare_version_selection,
    "save_copies": _prepare_copy,
    "choose_copy": _prepare_copy_choice,
    "restore_layers": _prepare_archive_restore,
}
