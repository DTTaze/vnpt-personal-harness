"""Read and classify task filesystem evidence before the first model turn."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_source_step

from ..log_events import log_tool
from ..log_policy import LogPolicyEvidence
from ..skills import SKILLS, tree_intent, tree_writer
from .configuration import CONFIG_PATH_INDEX_LIMIT, config_review, config_root
from .guidance import (
    CONFIGURATION_GUIDANCE,
    JOIN_GUIDANCE,
    LOG_GUIDANCE,
    MATRIX_GUIDANCE,
    indexed_sources_text,
    summary_index_guidance,
)
from .index import prepare_tree, source_roots
from .writers import prepare_directory_writer

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

CONTACT_SHEET_LIMIT = 4
INDEXED_TREE_TOOLS = {"run_shell", "view_image", "write_outputs"}
INDEX_RECOVERY_TOOLS = {"read_document", "ocr_image", "read_table"}


@dataclass(frozen=True, slots=True)
class TreeIndexEvidence:
    inventory: dict
    documents: dict[str, str]
    classification: dict


async def prepare_tree_sources(run: RunState) -> None:
    tree = run.tree
    tree.roots = source_roots(run.instruction) if run.task.tree_workflow else []
    if tree.roots:
        hint = tree_intent(run.instruction)
        if indexed := await _read_tree_index(run, hint):
            _prepare_indexed_sources(run, indexed, hint)
    _publish_tree_guidance(run)


async def _read_tree_index(run: RunState, hint: str | None) -> TreeIndexEvidence | None:
    tree = run.tree
    raw = await prepare_tree(
        run.environment, tree.roots, instruction=run.instruction, classify=hint == "classify_tree"
    )
    classification = raw.get("evidence", {})
    observed = {key: value for key, value in raw.items() if key != "evidence"}
    record_source_step(
        run,
        "Lập chỉ mục cây nguồn trong container.",
        {"source_roots": tree.roots, "inventory": observed},
    )
    tree.inventory = observed
    if not observed.get("index"):
        return None
    documents = observed.get("documents", {})
    inventory = {key: value for key, value in observed.items() if key != "documents"}
    return TreeIndexEvidence(inventory, documents, classification)


def _prepare_indexed_sources(run: RunState, indexed: TreeIndexEvidence, hint: str | None) -> None:
    _expose_indexed_evidence(run, indexed)
    route = tree_writer(hint, indexed.inventory, run.sources.directories)
    if route == "summarize_logs":
        _prepare_log_writer(run, indexed)
    _add_matrix_evidence(run, indexed.inventory)
    _prepare_configuration_review(run, indexed)
    if route and len(run.sources.directories) == 1:
        prepare_directory_writer(run, route, indexed)


def _expose_indexed_evidence(run: RunState, indexed: TreeIndexEvidence) -> None:
    inventory = indexed.inventory
    tree = run.tree
    history = run.history
    tree.inventory = inventory
    history.system_prompt += summary_index_guidance(inventory)
    if inventory.get("joins"):
        history.system_prompt += JOIN_GUIDANCE
    history.messages[1]["content"] += indexed_sources_text(inventory, indexed.documents)
    tree.contact_sheets = {
        sheet["path"]: sheet["top_to_bottom"] for sheet in inventory.get("sheets", [])[:CONTACT_SHEET_LIMIT]
    }
    allowed = INDEXED_TREE_TOOLS | INDEX_RECOVERY_TOOLS if inventory.get("errors") else INDEXED_TREE_TOOLS
    history.available_tools = [
        tool for tool in history.available_tools if tool["function"]["name"] in allowed
    ]


def _prepare_log_writer(run: RunState, indexed: TreeIndexEvidence) -> None:
    tree = run.tree
    history = run.history
    tree.copy_index = indexed.inventory["index"]
    tree.plan_writer = "summarize_logs"
    policy = LogPolicyEvidence.from_documents(indexed.documents.values())
    tree.log_policy = policy
    if policy.maintenance:
        history.system_prompt += (
            " Phụ lục bảo trì đã nhận diện (null hủy toàn bộ, danh sách "
            "là giờ cộng thêm vào lịch gốc): " + json.dumps(policy.maintenance)
        )
    if policy.conflicting_maintenance:
        history.system_prompt += (
            " Có cả ghi hủy và ghi gia hạn bảo trì cho các dịch vụ "
            + json.dumps(policy.conflicting_maintenance, ensure_ascii=False)
            + ". Đối chiếu thời điểm và phạm vi hiệu lực trong phụ lục để chọn lịch áp dụng."
        )
    history.available_tools.append(log_tool(run.task.planned_keys, policy.level))
    history.system_prompt += LOG_GUIDANCE


def _add_matrix_evidence(run: RunState, inventory: dict) -> None:
    if matrices := inventory.get("matrices"):
        run.sources.detail_images = [
            name for name, rows in matrices.items() if name in run.instruction and rows and len(rows[0]) > 1
        ]
        run.history.system_prompt += MATRIX_GUIDANCE


def _prepare_configuration_review(run: RunState, indexed: TreeIndexEvidence) -> None:
    tree = run.tree
    directories = run.sources.directories
    paths = indexed.inventory.get("text_files")
    if not (paths and directories) or tree.copy_index:
        return
    if len(directories) == 1:
        tree.config_source = config_root(tree.roots, paths, directories[0])
    config_index = indexed.inventory
    if tree.config_source:
        prefix = tree.config_source + "/"
        config_index = dict(
            indexed.inventory,
            text_files=[path for path in paths if path.startswith(prefix)],
            partial=indexed.inventory.get("partial") or len(paths) >= CONFIG_PATH_INDEX_LIMIT,
        )
    tree.config_note = config_review(config_index, indexed.documents)
    run.history.system_prompt += tree.config_note + CONFIGURATION_GUIDANCE


def _publish_tree_guidance(run: RunState) -> None:
    history = run.history
    if (writer := run.tree.plan_writer) in SKILLS:
        history.system_prompt += " " + SKILLS[writer].prepare
        run.context.metadata["operation_skill"] = writer
    history.messages[0]["content"] = history.system_prompt
