"""Select workbook tools for scoped writes and note review."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.turns.tool_choice import ToolChoice

from .review import EXPANSION_NOTE_FIELDS
from .tool_schemas import output_writer_tool_for

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState
    from personal_harness.agent.turns.tool_choice import ToolRequirement

EXPANSION_REVIEW_TIMEOUT_SECONDS = 30
WORKBOOK_PLAN_TURNS = 4


def select_workbook_tool(run: RunState, turn: TurnState) -> ToolRequirement:
    outputs = run.outputs
    task = run.task
    if (
        task.workbook.monthly_maxima
        and outputs.maxima_notes_complete
        and turn.index == 1
        and not turn.verified_outputs
    ):
        turn.request_tools = [
            output_writer_tool_for(outputs.expected_outputs, workbook_plan="monthly_maxima")
        ]
        turn.request_messages = [
            *turn.request_messages,
            {
                "role": "user",
                "content": (
                    "Danh sách ghi chú nguyên văn trong text_profiles đã bao phủ toàn bộ vùng cần tính. "
                    "Dùng overview để chọn cột và phạm vi các bảng tham chiếu. Phân loại trực tiếp các ghi chú "
                    "rồi gọi write_outputs với monthly_maxima để đọc và tính từ bảng nguồn."
                ),
            },
        ]
        return "write_outputs"
    if task.workbook.plan and turn.index <= WORKBOOK_PLAN_TURNS and not turn.verified_outputs:
        turn.request_tools = [
            entry for entry in turn.request_tools if entry["function"]["name"] == "read_table"
        ]
        turn.request_tools.append(
            output_writer_tool_for(outputs.expected_outputs, workbook_plan=task.workbook.plan)
        )
        return ToolChoice.REQUIRED
    return None


def request_expansion_review(run: RunState, turn: TurnState) -> str:
    outputs = run.outputs
    notes = outputs.expansion_review.notes
    writer = output_writer_tool_for(outputs.expected_outputs, workbook_plan="numeric_expansion")
    parameters = writer["function"]["parameters"]
    plan = parameters["properties"]["numeric_expansion"]
    parameters["properties"]["numeric_expansion"] = {
        **plan,
        "properties": {field: plan["properties"][field] for field in EXPANSION_NOTE_FIELDS},
        "required": list(EXPANSION_NOTE_FIELDS),
    }
    turn.request_tools = [writer]
    turn.request_timeout = min(turn.request_timeout, EXPANSION_REVIEW_TIMEOUT_SECONDS)
    turn.request_messages = [
        {
            "role": "system",
            "content": (
                "Phân loại ghi chú của mỗi mục theo tiêu chí loại trừ trong đề. "
                "Phân biệt kết quả hủy hoặc dừng với dự định hủy bị bác, câu phủ định "
                "và việc hủy thuộc một phần khác của mục. Khi khách đổi quyết định và không có "
                "dữ kiện cho thấy đơn cũ vẫn được giữ hoặc đã hoàn tất, xét đơn cũ là không thành. "
                "Công cụ dùng lại bố cục đã kiểm. "
                "Sao chép mỗi ghi chú nguyên văn vào đúng một trong hai danh sách keep_notes "
                "hoặc exclude_notes. Gọi write_outputs một lần với toàn bộ phân loại."
            ),
        },
        {
            "role": "user",
            "content": run.instruction + "\n" + json.dumps({"source_notes": notes}, ensure_ascii=False),
        },
    ]
    return writer["function"]["name"]
