"""Apply and verify one scoped filesystem operation."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.operations.log_events import (
    apply_maintenance,
    apply_transcribed_aliases,
    log_command,
)
from personal_harness.operations.skills import VerifiedPlan, complete_plan
from personal_harness.operations.tree.classification import (
    incomplete_labels,
    supplement_labels,
    validate_direct_labels,
)
from personal_harness.operations.tree.materialize import copy_command

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def execute_tree_plan(run: RunState, turn: TurnState, tool: ToolState) -> None:
    outputs = run.outputs
    task = run.task
    tree = run.tree
    if tree.writer_choices:
        tree.plan_writer = tool.call.function.name
        run.context.metadata["operation_skill"] = tree.plan_writer
    alias_corrections = {}
    try:
        tool.arguments = json.loads(tool.call.function.arguments)
        if not isinstance(tool.arguments, dict):
            raise TypeError("Invalid plan")
        if tree.plan_writer == "select_versions" and tree.banned:
            phrases = tool.arguments.setdefault("exclude_phrases", [])
            if not isinstance(phrases, list):
                raise ValueError("Expected a list of exclusions")
            phrases.extend(s for s in tree.banned if s not in phrases)
        if tree.version_groups:
            tool.arguments["duplicates_key"] = tree.version_groups
            tool.report = tool.arguments.get("report")
            if not isinstance(tool.report, dict) or any(
                not isinstance(tool.report.get(k), list)
                for k in task.planned_keys
                if k != tree.version_groups
            ):
                raise ValueError("Expected a JSON object")
        if tree.plan_writer == "summarize_logs":
            if tree.log_level:
                tool.arguments["levels"] = [tree.log_level]
            apply_maintenance(tool.arguments, tree.maintenance)
            alias_corrections = apply_transcribed_aliases(tool.arguments, tree.tree_transcriptions)
            command = log_command(tree.copy_index, outputs.json_outputs[0], tool.arguments, task.planned_keys)
        else:
            if tree.partial_labels:
                tool.arguments = supplement_labels(tree.partial_labels, tool.arguments)
            if tree.direct_labels:
                validate_direct_labels(tool.arguments)
            command = copy_command(
                tree.copy_index,
                run.sources.directories[0],
                outputs.json_outputs[0],
                tool.arguments,
                task.planned_keys,
                operation=tree.plan_writer,
                manifest=tree.archive_manifest,
                protected=bool(tree.protected_plan),
                required_denials=tree.restore_denials,
            )
    except (ValueError, TypeError):
        tool.arguments = {}
        tool.result = {"ok": False, "error": "invalid_copy_plan"}
        report_example = {key: [] for key in task.planned_keys}
        if tree.direct_labels:
            tool.result["message"] = (
                "Chưa ghi. Dùng classify_tree với root, selected_key, excluded_key, "
                "path_key, labels_key, lookup nếu có bảng tra và visual_labels "
                "ánh xạ từng tệp còn lại tới danh sách nhãn hoặc []. Bỏ script."
            )
        if tree.version_groups:
            tool.result["message"] = (
                f"report phải là đối tượng theo mẫu {report_example}. "
                f"Đặt duplicates_key={tree.version_groups}. Ghi đường dẫn thật vào danh sách nếu có."
            )
    else:
        writer_call = SimpleNamespace(name="write_outputs", arguments=json.dumps({"command": command}))
        _, tool.result = await run.run_tool(
            run.environment,
            writer_call,
            expected_outputs=outputs.expected_outputs,
            json_requirements=outputs.json_requirements,
        )
        if alias_corrections:
            tool.result["approved_log_aliases"] = alias_corrections
        tree.plan_saved = bool(tree.protected_plan) or tool.result.get("ok", False)
        if tree.plan_saved:
            tree.writer_choices.clear()
        if complete_plan(tree.plan_writer, tree.inventory, tool.result):
            tree.partial_labels = None
            saved = {k: v for k, v in tool.arguments.items() if k != "revision_evidence"}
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
