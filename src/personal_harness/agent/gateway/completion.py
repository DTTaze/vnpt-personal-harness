"""Reserve gateway capacity and submit a bounded model request."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    RateLimitError,
)

from personal_harness.agent.run_state import LoopAction

from ..deadline import align_wall_deadline
from ..settings import THINKING_MODELS
from ..trajectory import add_step, record_usage, write_trajectory
from .budget import estimate_tokens

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


async def request_completion(run: RunState, turn: TurnState) -> LoopAction | None:
    gateway = run.gateway
    history = run.history
    timing = run.time
    queued = timing.clock()
    estimate = estimate_tokens(turn.request_messages, turn.request_tools, turn.max_tokens)
    families = tuple(name.rsplit("/", 1)[-1] for name in turn.model_order)
    timing.deadline = align_wall_deadline(timing.timeout, timing.wall_deadline)
    reserved = await gateway.budget.acquire(families, estimate, timing.deadline - 15)
    if reserved is None:
        run.context.metadata["stop_reason"] = "gateway_budget"
        add_step(
            history.trajectory,
            "system",
            "Không còn ngân sách gateway cho yêu cầu này.",
            extra={
                "model": turn.request_model,
                "model_route": turn.route_reason,
                "estimated_tokens": estimate,
                "quota_wait_ms": round((timing.clock() - queued) * 1000),
            },
        )
        return LoopAction.BREAK
    family = reserved.model
    allocated_model = turn.model_order[families.index(family)]
    preferred_model = turn.request_model
    if turn.request_model != allocated_model:
        turn.request_model, turn.route_reason = allocated_model, "shared_model_quota_fallback"
    thinking = turn.thinking_allowed and family in THINKING_MODELS
    reasoning_effort = None
    if thinking:
        turn.completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
    if turn.thinking_allowed and family == "v-pro":
        reasoning_effort = (
            "low"
            if turn.local_build or turn.service_report_due or timing.deadline - timing.clock() <= 100
            else "medium"
        )
        turn.completion_options["reasoning_effort"] = reasoning_effort
    timing.deadline = align_wall_deadline(timing.timeout, timing.wall_deadline)
    turn.completion_options["timeout"] = min(
        turn.request_timeout, max(1, int(timing.deadline - timing.clock()) - 15)
    )
    turn.started = timing.clock()
    request_trace = {
        "model_route": turn.route_reason,
        "quota_wait_ms": round((turn.started - queued) * 1000),
        "estimated_tokens": estimate,
        "preferred_model": preferred_model,
        "quota_admitted_monotonic_ms": round(reserved.started * 1000),
        "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
        "quota_total_tokens_reserved": reserved.total_tokens_at_admission,
    }
    if turn.saved_checkpoints:
        request_trace["desktop_checkpoint_chars"] = len(turn.saved_checkpoints["content"])
    if turn.credit_request_for:
        request_trace["credit_ledger_customer"] = turn.credit_request_for
    if turn.report_images and turn.completion_options.get("tool_choice") == {
        "type": "function",
        "function": {"name": "build_json"},
    }:
        request_trace["correspondence_certificate_images"] = len(turn.report_images) // 2
    run.context.metadata["model_requests"] += 1
    requests_by_model = run.context.metadata["requests_by_model"]
    requests_by_model[turn.request_model] = requests_by_model.get(turn.request_model, 0) + 1
    try:
        response = await gateway.client.chat.completions.create(
            model=turn.request_model,
            messages=turn.request_messages,
            tools=turn.request_tools,
            stream=False,
            parallel_tool_calls=not (turn.reviewing_expansion or turn.resolve_payers),
            temperature=0.7 if thinking else 0,
            max_tokens=turn.max_tokens,
            **turn.completion_options,
        )
    except (APIConnectionError, InternalServerError, RateLimitError) as error:
        delay = retry_delay(error)
        if isinstance(error, RateLimitError):
            gateway.budget.defer(delay)
        retry = (
            not run.outputs.expansion_review
            and turn.remaining > 0
            and gateway.consecutive_gateway_errors < run.agent.options.gateway_retries
            and timing.clock() + delay + 10 < timing.deadline
        )
        add_step(
            history.trajectory,
            "system",
            "Lỗi gọi model.",
            extra={
                "request": turn.index,
                "model": turn.request_model,
                "phase": turn.phase,
                "error_type": type(error).__name__,
                "retry_in_sec": delay if retry else None,
                "model_duration_ms": round((timing.clock() - turn.started) * 1000),
                "image_limit": turn.image_limit,
                "seconds_left": turn.seconds_left,
                **request_trace,
            },
        )
        if not retry:
            run.context.metadata["stop_reason"] = "gateway_error"
            if (
                run.outputs.expansion_review
                or turn.verified_outputs
                or run.desktop.remote_view
                or run.desktop.x11_view
                or (run.task.web_task.enabled and run.web.sources)
            ):
                return (
                    LoopAction.BREAK
                )  # Harbor can collect saved application state even when the report is missing.
            raise  # Let Harbor handle gateway failures after local retries are exhausted.
        if isinstance(error, APITimeoutError):
            gateway.recovering_timeout = True
            gateway.timed_out_models.add(turn.request_model)
            gateway.local_execution_without_reasoning |= turn.local_build
            gateway.pending_reminder = (
                "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
                "đầu ra ngay với các dữ liệu đã đọc. Khi thiếu chi tiết ảnh cũ, mở lại đúng vùng cần đọc."
            )
        run.context.metadata["gateway_retries"] += 1
        gateway.consecutive_gateway_errors += 1
        write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
        await asyncio.sleep(delay)
        return LoopAction.CONTINUE
    reserved.record_usage(response.usage)
    gateway.consecutive_gateway_errors = 0
    gateway.pending_reminder = ""
    run.desktop.x11_require_action = False
    run.desktop.x11_plan_batch_requested |= bool(turn.x11_batch_due)
    if turn.review_now:
        run.outputs.output_review_used = True
        run.context.metadata["output_review_requested"] = True
    if turn.service_report_due and turn.batch_report_due:
        history.batch_report_requested = True
        run.context.metadata["report_requested_after_batch_write"] = True
    if turn.mail_plan_due and turn.required_tool == "record_web_plan":
        run.context.metadata["mail_plan_requested_before_reserve"] = True
    if turn.repair_mail_plan and turn.required_tool == "record_web_plan":
        run.context.metadata["mail_plan_repair_requested"] = True
    if turn.web_record_build_due and turn.required_tool == "build_json":
        run.context.metadata["web_record_build_requested"] = True
    if turn.planned_web_build and turn.required_tool == "build_json":
        run.context.metadata["planned_web_build_requested"] = True
    turn.choice = response.choices[0] if response.choices else None
    turn.content = (turn.choice.message.content or "") if turn.choice else ""
    turn.finish_reason = turn.choice.finish_reason if turn.choice else None
    turn.step = add_step(
        history.trajectory,
        "agent",
        turn.content,
        model_name=turn.request_model,
        llm_call_count=1,
        metrics=record_usage(run.context, turn.request_model, response.usage),
        extra={
            "response_id": response.id,
            "finish_reason": turn.finish_reason,
            "request": turn.index,
            "compacted_tool_results": turn.compacted,
            "tool_context_chars": turn.tool_chars,
            "excluded_messages": len(history.messages) - len(turn.request_history),
            "output_review": turn.review_now,
            "app_state_pending": turn.app_state_pending,
            "phase": turn.phase,
            "model_duration_ms": round((timing.clock() - turn.started) * 1000),
            "reasoning_effort": reasoning_effort,
            "length_recovery": gateway.recovering_length,
            "timeout_recovery": gateway.recovering_timeout,
            "execution_without_reasoning": turn.execution_mode,
            "image_limit": turn.image_limit,
            "seconds_left": turn.seconds_left,
            **request_trace,
        },
    )
    write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)


def retry_delay(error):
    default = 60 if isinstance(error, RateLimitError) else 5
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if not header:
        return default
    try:
        seconds = float(header)
        if 0 <= seconds < float("inf"):
            return seconds
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
        except (OverflowError, TypeError, ValueError):
            pass
    return default
