"""Account for writes acknowledged by a task service."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

WRITE_SUBMISSION_TOOLS = frozenset({"submit_web_json", "submit_web_form"})
REPAIRABLE_MAIL_PLAN_ERRORS = frozenset(
    {"invalid_mail_fields", "mail_scope_incomplete", "outdated_mail_reply"}
)


def observe_write_requirements(run: RunState, result: dict) -> None:
    if result.get("error") == "web_plan_required":
        run.web.write_blocked_by_plan = True
    if result.get("error") == "web_report_required":
        run.web.record_build_attempted = False


def remember_web_tool_attempt(run: RunState, turn: TurnState, name: str) -> None:
    if name != turn.required_tool:
        return
    web = run.web
    if name == "record_web_plan":
        web.mail_plan_attempted |= bool(turn.mail_plan_due)
        if turn.repair_mail_plan:
            web.mail_plan_repair_attempted = True
            web.mail_plan_needs_repair = False
    elif name == "build_json":
        web.record_build_attempted |= bool(turn.web_record_build_due)
        web.planned_web_build_attempted |= bool(turn.planned_web_build)
    elif name == "update_web_state":
        web.state_update_attempted = True


def observe_web_plan(run: RunState, tool: ToolState) -> None:
    if tool.call.function.name != "record_web_plan":
        return
    metadata = run.context.metadata
    if tool.result.get("ok"):
        run.web.plan_path = tool.result["path"]
        run.web.mail_plan_needs_repair = False
        metadata["web_plan_recorded"] = True
    elif (
        run.task.web_task.mail_plan_day
        and not run.web.mail_plan_repair_attempted
        and tool.result.get("error") in REPAIRABLE_MAIL_PLAN_ERRORS
    ):
        run.web.mail_plan_needs_repair = True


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
