"""Account for writes acknowledged by a task service."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

WRITE_SUBMISSION_TOOLS = frozenset({"submit_web_json", "submit_web_form"})


def observe_service_writes(run: RunState, tool: ToolState) -> None:
    result = tool.result
    metadata = run.context.metadata
    if run.task.web_task.service_write and (responses := result.get("http_write_responses")):
        metadata["service_write_responses"] = metadata.get("service_write_responses", 0) + responses["total"]
        if result.get("ok") and metadata.get("source_document_batch_size", 0) > 1:
            run.history.batch_write_confirmed = True
        elif not result.get("ok"):
            run.gateway.pending_reminder = (
                "Script vừa lỗi sau khi ít nhất một yêu cầu ghi đã nhận HTTP 2xx. Đọc lại trạng thái "
                "đích theo từng bản ghi trước khi gửi thêm. Áp dụng chỉ các thay đổi còn thiếu từ kế hoạch "
                "và tạo báo cáo từ kết quả đã đối soát."
            )
    if (
        tool.call.function.name in WRITE_SUBMISSION_TOOLS
        and result.get("ok")
        and not result.get("captured_page")
        and not result.get("http_write_responses")
        and not result.get("http_write_replays")
    ):
        metadata["service_write_responses"] = metadata.get("service_write_responses", 0) + 1
