"""Admit a model request, send it, and hand its response to the turn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from openai import APIError

from ..run_state import LoopAction
from ..settings import (
    MIN_MODEL_REQUEST_SECONDS,
    REQUEST_COMPLETION_RESERVE_SECONDS,
    THINKING_MODELS,
)
from ..trajectory import add_step, persist_trajectory, record_system_step
from .budget import estimate_tokens
from .retry import recover_gateway_failure
from .usage import record_usage

if TYPE_CHECKING:
    from openai.types.chat import ChatCompletion

    from ..run_state import RunState, TurnState
    from .budget import Reservation

LOW_REASONING_RESERVE_SECONDS = 100
THINKING_TEMPERATURE = 0.7


@dataclass(frozen=True, slots=True)
class _AdmittedRequest:
    reservation: Reservation
    parameters: dict
    trace: dict


async def request_completion(run: RunState, turn: TurnState) -> LoopAction | None:
    request = await _admit_request(run, turn)
    if request is None:
        return LoopAction.BREAK
    _count_request(run, turn.request_model)
    try:
        response = await run.gateway.client.chat.completions.create(**request.parameters)
    except APIError as error:
        action = await recover_gateway_failure(run, turn, error, request.trace)
        if action is None:
            raise
        return action
    run.gateway.budget.record_usage(request.reservation, response.usage)
    _record_completion(run, turn, response, request)
    return None


async def _admit_request(run: RunState, turn: TurnState) -> _AdmittedRequest | None:
    timing = run.time
    queued = timing.clock()
    estimate = estimate_tokens(turn.request_messages, turn.request_tools, turn.max_tokens)
    families = tuple(name.rsplit("/", 1)[-1] for name in turn.model_order)
    timing.synchronize()
    reserved = await run.gateway.budget.acquire(
        families, estimate, timing.deadline - REQUEST_COMPLETION_RESERVE_SECONDS
    )
    if reserved is None:
        _record_denied_request(run, turn, estimate, queued)
        return None

    timing.synchronize()
    turn.started = timing.clock()
    seconds_left = timing.deadline - turn.started
    timeout = min(turn.request_timeout, int(seconds_left) - REQUEST_COMPLETION_RESERVE_SECONDS)
    if timeout < MIN_MODEL_REQUEST_SECONDS:
        run.gateway.budget.release_unsent(reserved)
        _record_denied_request(run, turn, estimate, queued)
        return None

    preferred = turn.request_model
    allocated = turn.model_order[families.index(reserved.model)]
    if preferred != allocated:
        turn.request_model, turn.route_reason = allocated, "shared_model_quota_fallback"
    parameters = _request_parameters(turn, reserved.model, timeout=timeout, seconds_left=seconds_left)
    trace = _admission_trace(
        turn,
        reserved,
        {
            "quota_wait_ms": round((turn.started - queued) * 1000),
            "estimated_tokens": estimate,
            "preferred_model": preferred,
        },
    )
    return _AdmittedRequest(reserved, parameters, trace)


def _record_denied_request(run: RunState, turn: TurnState, estimate: int, queued: float) -> None:
    run.context.metadata["stop_reason"] = "gateway_budget"
    record_system_step(
        run,
        "Không còn ngân sách gateway cho yêu cầu này.",
        {
            "model": turn.request_model,
            "model_route": turn.route_reason,
            "estimated_tokens": estimate,
            "quota_wait_ms": round((run.time.clock() - queued) * 1000),
        },
    )


def _request_parameters(turn: TurnState, family: str, *, timeout: int, seconds_left: float) -> dict:
    options = {**turn.completion_options, "timeout": timeout}
    thinking = turn.thinking_allowed and family in THINKING_MODELS
    if thinking:
        options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
    if turn.thinking_allowed and family == "v-pro":
        low_effort = (
            turn.local_build
            or turn.service_report_due
            or seconds_left <= LOW_REASONING_RESERVE_SECONDS
        )
        options["reasoning_effort"] = "low" if low_effort else "medium"
    return dict(
        model=turn.request_model,
        messages=turn.request_messages,
        tools=turn.request_tools,
        stream=False,
        parallel_tool_calls=not (turn.reviewing_expansion or turn.resolve_payers),
        temperature=THINKING_TEMPERATURE if thinking else 0,
        max_tokens=turn.max_tokens,
        **options,
    )


def _admission_trace(turn: TurnState, reserved: Reservation, admission: dict) -> dict:
    trace = {
        "model_route": turn.route_reason,
        **admission,
        "quota_admitted_monotonic_ms": round(reserved.started * 1000),
        "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
        "quota_total_tokens_reserved": reserved.total_tokens_at_admission,
    }
    if turn.saved_checkpoints:
        trace["desktop_checkpoint_chars"] = len(turn.saved_checkpoints["content"])
    if turn.credit_request_for:
        trace["credit_ledger_customer"] = turn.credit_request_for
    if turn.report_images and turn.completion_options.get("tool_choice") == {
        "type": "function",
        "function": {"name": "build_json"},
    }:
        trace["correspondence_certificate_images"] = len(turn.report_images) // 2
    return trace


def _count_request(run: RunState, model: str) -> None:
    metadata = run.context.metadata
    metadata["model_requests"] += 1
    requests_by_model = metadata["requests_by_model"]
    requests_by_model[model] = requests_by_model.get(model, 0) + 1


def _record_completion(
    run: RunState, turn: TurnState, response: ChatCompletion, request: _AdmittedRequest
) -> None:
    _remember_completed_request(run, turn)
    turn.choice = response.choices[0] if response.choices else None
    turn.content = (turn.choice.message.content or "") if turn.choice else ""
    turn.finish_reason = turn.choice.finish_reason if turn.choice else None
    turn.step = add_step(
        run.history.trajectory,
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
            "excluded_messages": len(run.history.messages) - len(turn.request_history),
            "output_review": turn.review_now,
            "app_state_pending": turn.app_state_pending,
            "phase": turn.phase,
            "model_duration_ms": round((run.time.clock() - turn.started) * 1000),
            "reasoning_effort": request.parameters.get("reasoning_effort"),
            "length_recovery": run.gateway.recovering_length,
            "timeout_recovery": run.gateway.recovering_timeout,
            "execution_without_reasoning": turn.execution_mode,
            "image_limit": turn.image_limit,
            "seconds_left": turn.seconds_left,
            **request.trace,
        },
    )
    persist_trajectory(run)


def _remember_completed_request(run: RunState, turn: TurnState) -> None:
    metadata = run.context.metadata
    run.gateway.consecutive_gateway_errors = 0
    run.gateway.pending_reminder = ""
    run.desktop.x11_require_action = False
    run.desktop.x11_plan_batch_requested |= bool(turn.x11_batch_due)
    if turn.review_now:
        run.outputs.output_review_used = True
        metadata["output_review_requested"] = True
    if turn.service_report_due and turn.batch_report_due:
        run.history.batch_report_requested = True
        metadata["report_requested_after_batch_write"] = True
    _remember_required_web_request(metadata, turn)


def _remember_required_web_request(metadata: dict, turn: TurnState) -> None:
    if turn.required_tool == "record_web_plan":
        if turn.mail_plan_due:
            metadata["mail_plan_requested_before_reserve"] = True
        if turn.repair_mail_plan:
            metadata["mail_plan_repair_requested"] = True
    elif turn.required_tool == "build_json":
        if turn.web_record_build_due:
            metadata["web_record_build_requested"] = True
        if turn.planned_web_build:
            metadata["planned_web_build_requested"] = True
