"""Admit a model request, send it, and hand its response to the turn."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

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
    from openai.types.chat import ChatCompletion, ChatCompletionMessageToolCallUnion

    from ..model_request import ModelRequest
    from ..run_state import RunState, TurnState
    from .budget import Reservation
    from .routing import ModelRoute

LOW_REASONING_RESERVE_SECONDS = 100
THINKING_TEMPERATURE = 0.7


@dataclass(frozen=True, slots=True)
class ModelReply:
    content: str
    finish_reason: str
    tool_calls: tuple[ChatCompletionMessageToolCallUnion, ...]


@dataclass(frozen=True, slots=True, repr=False)
class AdmittedRequest:
    reservation: Reservation
    model: str
    started: float
    parameters: dict
    trace: dict
    history_trace: dict[str, int | bool]

    def elapsed_ms(self, now: float) -> int:
        return round((now - self.started) * 1000)


async def request_completion(run: RunState, turn: TurnState, prepared: ModelRequest) -> ModelReply | LoopAction | None:
    request = await _admit_request(run, turn, prepared)
    if request is None:
        return LoopAction.BREAK
    _count_request(run, request.model)
    try:
        response = await run.gateway.client.chat.completions.create(**request.parameters)
    except APIError as error:
        action = await recover_gateway_failure(run, turn, request, error)
        if action is None:
            raise
        return action
    run.gateway.budget.record_usage(request.reservation, response.usage)
    return _record_completion(run, turn, response, request)


async def _admit_request(run: RunState, turn: TurnState, prepared: ModelRequest) -> AdmittedRequest | None:
    timing = run.time
    queued = timing.clock()
    route = prepared.route
    estimate = estimate_tokens(prepared.messages, prepared.tools, prepared.max_tokens)
    families = tuple(name.rsplit("/", 1)[-1] for name in route.order)
    timing.synchronize()
    reserved = await run.gateway.budget.acquire(
        families, estimate, timing.deadline - REQUEST_COMPLETION_RESERVE_SECONDS
    )
    if reserved is None:
        _record_denied_request(run, route, estimate, queued)
        return None

    timing.synchronize()
    started = timing.clock()
    seconds_left = timing.remaining_seconds(at=started)
    timeout = min(prepared.timeout_limit, int(seconds_left) - REQUEST_COMPLETION_RESERVE_SECONDS)
    if timeout < MIN_MODEL_REQUEST_SECONDS:
        run.gateway.budget.release_unsent(reserved)
        _record_denied_request(run, route, estimate, queued)
        return None

    model = route.order[families.index(reserved.model)]
    low_effort = turn.local_build or turn.service_report_due or seconds_left <= LOW_REASONING_RESERVE_SECONDS
    parameters = _request_parameters(
        prepared, model, timeout=timeout, reasoning_effort="low" if low_effort else "medium"
    )
    trace = _admission_trace(
        turn,
        reserved,
        {
            "model_route": route.reason if model == route.model else "shared_model_quota_fallback",
            "quota_wait_ms": round((started - queued) * 1000),
            "estimated_tokens": estimate,
            "preferred_model": route.model,
            "image_limit": prepared.image_limit,
        },
    )
    if prepared.desktop_checkpoint_chars is not None:
        trace["desktop_checkpoint_chars"] = prepared.desktop_checkpoint_chars
    return AdmittedRequest(
        reservation=reserved,
        model=model,
        started=started,
        parameters=parameters,
        trace=trace,
        history_trace=prepared.history_trace,
    )


def _record_denied_request(run: RunState, route: ModelRoute, estimate: int, queued: float) -> None:
    run.context.metadata["stop_reason"] = "gateway_budget"
    record_system_step(
        run,
        "Không còn ngân sách gateway cho yêu cầu này.",
        {
            "model": route.model,
            "model_route": route.reason,
            "estimated_tokens": estimate,
            "quota_wait_ms": round((run.time.clock() - queued) * 1000),
        },
    )


def _request_parameters(
    prepared: ModelRequest, model: str, *, timeout: int, reasoning_effort: Literal["low", "medium"]
) -> dict:
    options = {"timeout": timeout}
    if prepared.tool_choice is not None:
        options["tool_choice"] = prepared.tool_choice
    family = model.rsplit("/", 1)[-1]
    thinking = prepared.thinking_allowed and family in THINKING_MODELS
    if thinking:
        options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
    if prepared.thinking_allowed and family == "v-pro":
        options["reasoning_effort"] = reasoning_effort
    return dict(
        model=model,
        messages=prepared.messages,
        tools=prepared.tools,
        stream=False,
        parallel_tool_calls=prepared.parallel_tool_calls,
        temperature=THINKING_TEMPERATURE if thinking else 0,
        max_tokens=prepared.max_tokens,
        **options,
    )


def _admission_trace(turn: TurnState, reserved: Reservation, admission: dict) -> dict:
    trace = {
        **admission,
        "quota_admitted_monotonic_ms": round(reserved.started * 1000),
        "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
        "quota_total_tokens_reserved": reserved.total_tokens_at_admission,
    }
    if turn.credit_request_for:
        trace["credit_ledger_customer"] = turn.credit_request_for
    if turn.report_images and turn.required_tool == "build_json":
        trace["correspondence_certificate_images"] = len(turn.report_images) // 2
    return trace


def _count_request(run: RunState, model: str) -> None:
    metadata = run.context.metadata
    metadata["model_requests"] += 1
    requests_by_model = metadata["requests_by_model"]
    requests_by_model[model] = requests_by_model.get(model, 0) + 1


def _record_completion(
    run: RunState, turn: TurnState, response: ChatCompletion, request: AdmittedRequest
) -> ModelReply | None:
    _remember_completed_request(run, turn)
    reply = _first_reply(response)
    turn.step = add_step(
        run.history.trajectory,
        "agent",
        reply.content if reply else "",
        model_name=request.model,
        llm_call_count=1,
        metrics=record_usage(run.context, request.model, response.usage),
        extra={
            "response_id": response.id,
            "finish_reason": reply.finish_reason if reply else None,
            "request": turn.index,
            **request.history_trace,
            "output_review": turn.review_now,
            "app_state_pending": turn.app_state_pending,
            "phase": turn.phase,
            "model_duration_ms": request.elapsed_ms(run.time.clock()),
            "reasoning_effort": request.parameters.get("reasoning_effort"),
            "length_recovery": run.gateway.recovering_length,
            "timeout_recovery": run.gateway.recovering_timeout,
            "seconds_left": turn.planned_seconds_left,
            **request.trace,
        },
    )
    persist_trajectory(run)
    return reply


def _first_reply(response: ChatCompletion) -> ModelReply | None:
    if not response.choices:
        return None
    choice = response.choices[0]
    return ModelReply(
        choice.message.content or "",
        choice.finish_reason,
        tuple(choice.message.tool_calls or ()),
    )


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
