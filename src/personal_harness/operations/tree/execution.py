"""Apply and verify one scoped filesystem operation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.operations.log_events import (
    apply_maintenance,
    apply_transcribed_aliases,
    log_command,
)
from personal_harness.operations.log_plan import LogPlanError
from personal_harness.operations.skills import VerifiedPlan, complete_plan
from personal_harness.operations.tree.classification import (
    incomplete_labels,
    supplement_labels,
    validate_direct_labels,
)
from personal_harness.operations.tree.materialize import (
    IndexedTree,
    TreeDestination,
    TreeWritePlan,
    copy_command,
)
from personal_harness.operations.tree.version_selection import version_cutoff_dates

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState


@dataclass(frozen=True, slots=True)
class PreparedTreeWrite:
    arguments: dict
    command: str
    approved_aliases: dict = field(default_factory=dict)


async def execute_tree_plan(run: RunState, tool: ToolState) -> None:
    outputs = run.outputs
    tree = run.tree
    if tree.writer_choices:
        tree.plan_writer = tool.call.function.name
        run.context.metadata["operation_skill"] = tree.plan_writer

    try:
        prepared = _prepare_tree_write(run, tool.call.function.arguments)
    except LogPlanError as error:
        tool.arguments = {}
        tool.result = error.observation()
        return
    except (ValueError, TypeError):
        tool.arguments = {}
        tool.result = _invalid_plan_result(run)
        return

    tool.arguments = prepared.arguments
    writer_call = SimpleNamespace(name="write_outputs", arguments=json.dumps({"command": prepared.command}))
    _, tool.result = await run.run_tool(
        run.environment,
        writer_call,
        expected_outputs=outputs.expected_outputs,
        json_requirements=outputs.json_requirements,
    )
    if prepared.approved_aliases:
        tool.result["approved_log_aliases"] = prepared.approved_aliases
    _record_tree_write(run, tool)


def _prepare_tree_write(run: RunState, arguments_json: str) -> PreparedTreeWrite:
    arguments = json.loads(arguments_json)
    if not isinstance(arguments, dict):
        raise TypeError("Invalid plan")

    tree = run.tree
    report_path = run.outputs.json_outputs[0]
    report_keys = run.task.planned_keys
    if tree.plan_writer == "select_versions":
        _prepare_version_filters(arguments, tree.banned)
    if tree.version_groups:
        arguments["duplicates_key"] = tree.version_groups
        report = arguments.get("report")
        if not isinstance(report, dict) or any(
            not isinstance(report.get(key), list) for key in report_keys if key != tree.version_groups
        ):
            raise ValueError("Expected a report with path lists")
    if tree.plan_writer == "summarize_logs":
        return _prepare_log_write(run, arguments)

    if tree.partial_labels:
        arguments = supplement_labels(tree.partial_labels, arguments)
    if tree.direct_labels:
        validate_direct_labels(arguments)
    command = copy_command(
        TreeDestination(folder=run.sources.directories[0], report=report_path, report_keys=report_keys),
        IndexedTree(
            index_path=tree.copy_index,
            archive_manifest=tree.archive_manifest,
            denied_directories=tree.restore_denials,
        ),
        TreeWritePlan(arguments=arguments, operation=tree.plan_writer, revision_of=tree.protected_plan),
    )
    return PreparedTreeWrite(arguments, command)


def _prepare_log_write(run: RunState, arguments: dict) -> PreparedTreeWrite:
    tree = run.tree
    if tree.log_level:
        arguments["levels"] = [tree.log_level]
    apply_maintenance(arguments, tree.maintenance)
    aliases = apply_transcribed_aliases(arguments, tree.tree_transcriptions)
    command = log_command(tree.copy_index, run.outputs.json_outputs[0], arguments, run.task.planned_keys)
    return PreparedTreeWrite(arguments, command, aliases)


def _prepare_version_filters(arguments: dict, banned: list[str]) -> None:
    version_cutoff_dates(arguments.get("cutoffs"))
    if banned:
        phrases = arguments.setdefault("exclude_phrases", [])
        if not isinstance(phrases, list):
            raise ValueError("Expected a list of exclusions")
        phrases.extend(phrase for phrase in banned if phrase not in phrases)


def _invalid_plan_result(run: RunState) -> dict:
    tree = run.tree
    if tree.plan_writer == "summarize_logs":
        return LogPlanError(
            "arguments", "Truyền kế hoạch tổng hợp log dưới dạng đối tượng JSON."
        ).observation()

    result = {"ok": False, "error": "invalid_copy_plan"}
    if tree.version_groups:
        report_example = {key: [] for key in run.task.planned_keys}
        result["message"] = (
            f"report phải là đối tượng theo mẫu {report_example}. "
            f"Đặt duplicates_key={tree.version_groups}. Ghi đường dẫn thật vào danh sách nếu có."
        )
        result["message"] += " Dùng ngày chốt YYYY-MM-DD cho từng nhóm có mốc."
    elif tree.plan_writer == "select_versions":
        result["message"] = "Dùng ngày chốt YYYY-MM-DD cho từng nhóm có mốc và ghi rõ dữ kiện đối chiếu."
    elif tree.direct_labels:
        result["message"] = (
            "Chưa ghi. Dùng classify_tree với root, selected_key, excluded_key, "
            "path_key, labels_key, lookup nếu có bảng tra và visual_labels "
            "ánh xạ từng tệp còn lại tới danh sách nhãn hoặc []. Bỏ script."
        )
    return result


def _record_tree_write(run: RunState, tool: ToolState) -> None:
    tree = run.tree
    tree.plan_saved = bool(tree.protected_plan) or tool.result.get("ok", False)
    if tree.plan_saved:
        tree.writer_choices.clear()
    if complete_plan(tree.plan_writer, tree.inventory, tool.result):
        tree.partial_labels = None
        saved = {key: value for key, value in tool.arguments.items() if key != "revision_evidence"}
        tree.protected_plan = VerifiedPlan(tree.plan_writer, saved)
        tool.result["verified_plan"] = tree.plan_writer
    elif tree.plan_writer == "classify_tree" and tool.result.get("ok"):
        missing = incomplete_labels(tool.result)
        tree.partial_labels = tool.arguments if tree.direct_labels and missing else None
        run.gateway.pending_reminder = (
            "Chưa xác nhận đủ tệp. Kiểm tra unclassified, unmatched_visual_files "
            "và phần chỉ mục còn thiếu. Phân biệt tệp chưa xét với tệp loại có chủ ý."
            + (" Còn thiếu: " + ", ".join(missing) if missing else "")
        )
