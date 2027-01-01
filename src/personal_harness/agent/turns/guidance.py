"""Assemble the model's turn-specific evidence, tools and output guidance."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.turn_evidence import (
    add_credit_calculation_reminders,
    add_desktop_output_reminders,
    add_screen_evidence_reminders,
    desktop_evidence_messages,
)
from personal_harness.documents.tool_schema import IMAGE_TEXT_TOOL
from personal_harness.web.output_guidance import (
    add_stock_write_reminder,
    add_web_output_reminders,
)
from personal_harness.web.transport.tool_schemas import WEB_STATE_TOOL
from personal_harness.web.turn_guidance import pending_web_update_prompt

from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from .prompts import DOCUMENT_REVIEW, OUTPUT_REVIEW, WORKBOOK_REVIEW

if TYPE_CHECKING:
    from personal_harness.agent.model_request import ModelPrompt
    from personal_harness.agent.run_state import RunState, TaskProfile, TurnState


def add_workflow_evidence(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    for message in desktop_evidence_messages(run):
        prompt.messages.insert(2, message)
    add_screen_evidence_reminders(run.desktop, turn.reminders)
    prompt.tools = _workflow_tools(run, turn)
    if run.gateway.pending_reminder:
        turn.reminders.append(run.gateway.pending_reminder)
    add_stock_write_reminder(turn)
    add_credit_calculation_reminders(run.credit, turn)


def _workflow_tools(run: RunState, turn: TurnState) -> list[dict]:
    tools = list(run.history.available_tools)
    if turn.web_state_update:
        tools.append(WEB_STATE_TOOL)
    if run.task.image_transcription and run.documents.image_observed:
        tools.append(IMAGE_TEXT_TOOL)
    return tools


def add_output_guidance(run: RunState, turn: TurnState) -> None:
    if turn.general_review:
        _add_review_reminders(run, turn)
    _add_missing_output_reminder(run, turn)
    add_desktop_output_reminders(run, turn)
    _add_deadline_reminders(run, turn)
    add_web_output_reminders(run, turn)


def _add_review_reminders(run: RunState, turn: TurnState) -> None:
    task = run.task
    turn.reminders.append(_output_review_prompt(task))
    if turn.web_write_review:
        turn.reminders.append(
            "Gọi công cụ để đọc lại trạng thái đã cam kết qua giao diện. Đối chiếu từng thao tác "
            "bắt buộc với trạng thái thật, kể cả khi báo cáo đã đúng. Thực thi phần còn thiếu đã có "
            "đủ căn cứ và cập nhật lại báo cáo nếu cần."
        )
    if task.document_task.handwritten:
        turn.reminders.append(
            "Mở vùng có họ tên và đọc lại từng tiếng, dấu và nét cuối. Đối chiếu riêng dãy chữ số "
            "của mã và từng từ trong lý do đã lưu với chính ảnh nguồn. Mở vùng có nhãn tương ứng "
            "nếu một từ khiến lý do khó hiểu hoặc thiếu nghĩa. "
            "Chép đủ cả cụm theo ảnh và sửa tệp nếu lệch."
        )
    if task.remote_desktop:
        turn.reminders.append(
            "Kiểm cả giao diện desktop. So từng thao tác đề yêu cầu với giá trị đã lưu hoặc thư đã gửi. "
            "Hoàn tất phần còn thiếu trước khi kết thúc."
        )
    if task.app_write and not run.context.metadata.get("service_write_responses"):
        turn.reminders.append(
            "Tiện ích web chưa ghi nhận phản hồi HTTP cho thao tác ghi. Dùng GET đọc lại các bản ghi "
            "trong phạm vi đề và đối chiếu với kế hoạch. Áp dụng phần thay đổi còn thiếu nếu có. "
            "Nếu nguồn dẫn tới không có thay đổi hợp lệ, kiểm lại từng bản ghi làm căn cứ."
        )


def _output_review_prompt(task: TaskProfile) -> str:
    if task.workbook.reads:
        return WORKBOOK_REVIEW
    if task.document_task.enabled:
        return DOCUMENT_REVIEW
    return OUTPUT_REVIEW


def _add_missing_output_reminder(run: RunState, turn: TurnState) -> None:
    if (
        run.outputs.expected_outputs
        and not turn.verified_outputs
        and (turn.index in {4, max(2, run.agent.max_turns // 2)} or turn.local_build and turn.index >= 6)
    ):
        turn.reminders.append(
            _output_creation_reminder(run.outputs.expected_outputs, turn.tree_writer_required)
        )


def _output_creation_reminder(paths: list[str], writer: str | None) -> str:
    remaining_sources = "Với nguồn còn thiếu, lấy các nguồn còn lại cùng lượt."
    if writer:
        instruction = f"Nếu đã có dữ liệu và quy tắc, dùng {writer} để ghi đầu ra rồi đối chiếu kết quả. "
    else:
        instruction = (
            "Nếu đã có dữ liệu và quy tắc, chuyển sang script thực thi ngay. Script phải ghi tệp, "
            "mở lại để kiểm tra và in số liệu đối soát. "
        )
    return "Tệp đích cần tạo: " + ", ".join(paths) + ". " + instruction + remaining_sources


def _add_deadline_reminders(run: RunState, turn: TurnState) -> None:
    if turn.remaining <= 2 or turn.planned_seconds_left <= 75:
        turn.reminders.append(
            f"Còn {turn.remaining + 1} lượt gọi model kể cả lượt này và khoảng {turn.planned_seconds_left} giây. "
            "Ưu tiên lưu và kiểm tra kết quả đã xác minh."
        )
    if run.task.remote_desktop and (turn.remaining <= 6 or turn.planned_seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
        turn.reminders.append(
            "Ưu tiên dùng các lượt còn lại để lưu, đọc lại trạng thái và ghi báo cáo cho các kết quả đã "
            "xác minh. Với form hoặc thư nhiều ô, gộp các thao tác nhập đã biết trong một lô, rồi kiểm "
            "nội dung trước khi bấm nút ghi hoặc gửi."
        )
    if turn.remaining <= 2 and run.outputs.output_issues:
        turn.reminders.append(
            "Kiểm tra tệp đầu ra phát hiện "
            + json.dumps(run.outputs.output_issues, ensure_ascii=False)
            + ". Tính, ghi và kiểm tra tệp cần thiết ngay trong lượt gọi kế tiếp."
        )


def install_turn_system_prompt(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    _add_build_reminders(run, turn)
    base = pending_web_update_prompt(run, turn) if turn.app_state_pending else run.history.system_prompt
    if turn.app_state_pending or turn.reminders:
        prompt.messages[0] = {"role": "system", "content": " ".join([base, *turn.reminders])}


def _add_build_reminders(run: RunState, turn: TurnState) -> None:
    task = run.task
    if turn.build_now:
        turn.reminders.append(
            f"Đã có mẫu các bảng. Hoàn thành {run.outputs.json_outputs[0]} bằng build_json ngay lượt này. "
            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
        )
        if task.planned_keys:
            turn.reminders.append(f"result phải chứa các khóa {list(task.planned_keys)}.")
    if turn.plan_now:
        turn.reminders.append(
            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
        )
    if run.gateway.truncation_streak >= 2:
        turn.reminders.append(
            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
        )
