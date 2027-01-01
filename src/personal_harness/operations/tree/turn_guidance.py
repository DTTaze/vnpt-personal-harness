"""Guide model turns that write and review filesystem outputs."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import add_step

from ..skills import SKILLS
from .configuration import check_config_assignments, check_config_changes
from .overlap import check_report_overlap
from .turn_policy import GENERIC_TREE_WRITERS, required_tree_writer

if TYPE_CHECKING:
    from personal_harness.agent.model_request import ModelPrompt
    from personal_harness.agent.run_state import RunState, TurnState

TREE_READBACK_RESERVE_SECONDS = 45


async def add_tree_guidance(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    tree = run.tree
    turn.tree_writer_required = required_tree_writer(tree, turn)
    _add_written_tree_guidance(run, turn, prompt)
    _guide_tree_writes(run, turn, prompt)

    specialized_review = (
        tree.protected_plan is not None
        or tree.plan_writer == "summarize_logs"
        or tree.archive_manifest is not None
    )
    turn.general_review = turn.review_now and not specialized_review
    if run.task.tree_workflow:
        await _read_version_overlap(run, turn)
        await _review_config(run, turn)
    _add_configuration_candidates(run, turn)
    if run.task.tree_workflow and turn.general_review:
        turn.reminders.append(
            "Kiểm tra độc lập trên đĩa: so tập đường dẫn thực với kế hoạch theo cả hai chiều, "
            "đối soát số liệu trong JSON với từng nguồn và kiểm tra các ngoại lệ theo phụ lục."
        )


def _add_written_tree_guidance(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    tree = run.tree
    if not (tree.plan_saved and turn.verified_outputs):
        return
    if tree.archive_manifest:
        turn.reminders.append(
            "Đã kiểm hash toàn cây sau khi khôi phục. Đối chiếu cutoff, blocked, "
            "directories và report. Nếu đúng thì kết thúc, chỉ gọi lại restore_layers "
            "khi có bằng chứng tham số sai."
        )
    if tree.plan_writer == "summarize_logs":
        prompt.tools = [
            tool for tool in run.history.available_tools if tool["function"]["name"] == tree.plan_writer
        ]
        turn.reminders.append(
            "Công cụ đã đối chiếu JSON trên đĩa. Kiểm lại tham số với tài liệu, audit liệt kê "
            "giờ trống thô trước miễn trừ. Nếu đúng thì kết thúc, chỉ gọi lại khi có bằng chứng "
            "cần đổi quy tắc. Không chạy parser khác."
        )


def _guide_tree_writes(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    tree = run.tree
    protected = tree.protected_plan
    writer = turn.tree_writer_required
    if writer:
        prompt.tools = [
            tool for tool in prompt.tools if tool["function"]["name"] not in GENERIC_TREE_WRITERS
        ]
    can_use_shell = any(tool["function"]["name"] == "run_shell" for tool in prompt.tools)
    if turn.repeated_root:
        _add_repeated_root_reminder(turn, can_use_shell, writer)
    if can_use_shell and run.task.tree_workflow and turn.index in (4, 7) and not turn.verified_outputs:
        turn.reminders.append(
            "Nếu còn nhiều tệp cùng mẫu, xử lý cả nhóm bằng một script Python lưu ở /tmp. "
            "Ghi ngay phần đã xác minh vào đích, in số lượng theo định dạng và danh sách "
            "chưa xử lý để bổ sung. Dành lượt xem ảnh cho dấu và dòng không đọc chắc."
        )
    if tree.partial_labels:
        turn.reminders.append(
            "Bổ sung visual_labels cho các tệp chưa xét bằng classify_tree. "
            "Nhãn trước được giữ tự động, dùng [] cho tệp đã xét cần loại."
        )
    if protected:
        prompt.tools = protected.tools(prompt.tools)
        turn.reminders.append(
            "Đã đọc lại và xác minh đầu ra trên đĩa. "
            + SKILLS[protected.writer].review
            + " Nếu đúng thì kết thúc. Chỉ sửa qua "
            + protected.writer
            + " khi có revision_evidence nêu nguồn, sai lệch và thay đổi. Không viết lại bằng script."
        )


def _add_repeated_root_reminder(turn: TurnState, can_use_shell: bool, writer: str | None) -> None:
    if can_use_shell:
        turn.reminders.append(
            "Chỉ có một thư mục con trùng tên thư mục đích. Kiểm tra ngay bằng run_shell. "
            "Nếu lồng thừa một cấp, chuyển nội dung lên đúng cấp và bỏ thư mục con rỗng, "
            "giữ nguyên các bản đã chọn."
        )
    elif writer:
        turn.reminders.append(
            "Có thư mục con trùng tên thư mục đích. Đối chiếu vị trí thực với đề. "
            f"Nếu lồng thừa một cấp, sửa kế hoạch bằng {writer} với đường dẫn đúng "
            "và giữ các bản đã chọn."
        )


async def _read_version_overlap(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    if (
        turn.review_now
        and tree.plan_writer == "select_versions"
        and turn.planned_seconds_left > TREE_READBACK_RESERVE_SECONDS
    ):
        overlap = await check_report_overlap(
            run.environment,
            tree.copy_index,
            tree.roots,
            run.sources.directories[0],
            run.outputs.json_outputs[0],
        )
        if overlap:
            turn.reminders.append(overlap)
            add_step(run.history.trajectory, "system", overlap)


async def _review_config(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    if not tree.config_note:
        return
    if not (turn.general_review or (turn.config_written and turn.verified_outputs)):
        return
    if tree.config_source and turn.planned_seconds_left > TREE_READBACK_RESERVE_SECONDS:
        await _read_config_evidence(run, turn)
    if turn.general_review:
        turn.reminders.append(tree.config_note)


async def _read_config_evidence(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    folder = run.sources.directories[0]
    difference = await check_config_changes(
        run.environment, tree.config_source, folder, tree.inventory["text_files"]
    )
    if difference and difference != tree.last_config_diff:
        turn.reminders.append(difference)
        add_step(run.history.trajectory, "system", difference)
    tree.last_config_diff = difference
    if not tree.config_candidates:
        return
    pending = await check_config_assignments(run.environment, folder, tree.config_candidates)
    if pending is not None:
        tree.config_pending = pending
        add_step(
            run.history.trajectory,
            "system",
            "Đối chiếu khóa và giá trị từ phụ lục với cấu hình đích.",
            extra={"config_assignment_pending": pending},
        )


def _add_configuration_candidates(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    candidates = tree.config_pending or (tree.config_candidates if not turn.verified_outputs else None)
    if candidates:
        turn.reminders.append(
            "Đối chiếu các ứng viên cập nhật có dấu tích dưới đây. Xác minh quyền người ký, "
            "hiệu lực và quy tắc an toàn, rồi ghi đúng khóa và giá trị khi đủ điều kiện. "
            "Nếu đã lưu cây đích, danh sách chỉ gồm các hàng chưa khớp đọc lại. "
            + json.dumps(candidates, ensure_ascii=False)
        )
