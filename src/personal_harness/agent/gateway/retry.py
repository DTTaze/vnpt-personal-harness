"""Decide whether gateway failures can be retried within the run budget."""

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

from ..run_state import LoopAction
from ..settings import MIN_MODEL_REQUEST_SECONDS, REQUEST_COMPLETION_RESERVE_SECONDS
from ..trajectory import add_step, persist_trajectory

if TYPE_CHECKING:
    from openai import APIError

    from ..run_state import RunState, TurnState
    from .completion import AdmittedRequest

RATE_LIMIT_RETRY_SECONDS = 60
TRANSIENT_RETRY_SECONDS = 5
_REQUEST_ERROR_CODES = frozenset({
    "bad_request", "invalid_request", "policy_service_error", "IDG-00000418", "IDG-00000403",
})
_RECOGNIZED_ERROR_CODES = _REQUEST_ERROR_CODES | {"http_500", "internal_error"}


async def recover_gateway_failure(
    run: RunState, turn: TurnState, request: AdmittedRequest, error: APIError
) -> LoopAction | None:
    code = _recognized_error_code(error)
    delay = _scheduled_retry(run, turn, error, code)
    action = LoopAction.CONTINUE
    if delay is None:
        run.context.metadata["stop_reason"] = "gateway_error"
        action = LoopAction.BREAK if _has_recoverable_artifacts(run, turn) else None
    else:
        _count_retry(run)
        if isinstance(error, APITimeoutError):
            _prepare_timeout_recovery(run, request.model, local_build=turn.local_build)

    details = {
        "model": request.model,
        "model_duration_ms": request.elapsed_ms(run.time.clock()),
        **request.trace,
        "error_type": type(error).__name__,
        "retry_in_sec": delay,
    }
    if isinstance(status := getattr(error, "status_code", None), int):
        details["status_code"] = status
    if code is not None:
        details["error_code"] = code
    _record_failure(run, turn, details)
    persist_trajectory(run, original_error=error if action is None else None)
    if delay is not None:
        await asyncio.sleep(delay)
    return action


def _scheduled_retry(run: RunState, turn: TurnState, error: APIError, code: str | None) -> float | None:
    if not isinstance(error, (APIConnectionError, InternalServerError, RateLimitError)):
        return None
    delay = retry_delay(error)
    if isinstance(error, RateLimitError):
        run.gateway.budget.defer(delay)
    if code not in _REQUEST_ERROR_CODES and _retry_fits(run, turn, delay):
        return delay
    return None


def _recognized_error_code(error: APIError) -> str | None:
    payload = error.body
    if not isinstance(payload, dict):
        return None
    details = payload.get("error", payload)
    code = details.get("code") if isinstance(details, dict) else None
    return code if isinstance(code, str) and code in _RECOGNIZED_ERROR_CODES else None


def _retry_fits(run: RunState, turn: TurnState, delay: float) -> bool:
    run.time.synchronize()
    return (
        not run.outputs.expansion_review
        and turn.remaining > 0
        and run.gateway.consecutive_gateway_errors < run.agent.options.gateway_retries
        and run.time.clock() + delay + REQUEST_COMPLETION_RESERVE_SECONDS + MIN_MODEL_REQUEST_SECONDS
        <= run.time.deadline
    )


def _has_recoverable_artifacts(run: RunState, turn: TurnState) -> bool:
    return bool(
        run.outputs.expansion_review
        or turn.verified_outputs
        or run.desktop.remote_view
        or run.desktop.x11_view
        or (run.task.web_task.enabled and run.web.sources)
    )


def _record_failure(run: RunState, turn: TurnState, details: dict) -> None:
    add_step(
        run.history.trajectory,
        "system",
        "Lỗi gọi model.",
        extra={
            "request": turn.index,
            "phase": turn.phase,
            "image_limit": turn.image_limit,
            "seconds_left": turn.seconds_left,
            **details,
        },
    )


def _count_retry(run: RunState) -> None:
    run.context.metadata["gateway_retries"] += 1
    run.gateway.consecutive_gateway_errors += 1


def _prepare_timeout_recovery(run: RunState, model: str, *, local_build: bool) -> None:
    gateway = run.gateway
    gateway.recovering_timeout = True
    gateway.timed_out_models.add(model)
    gateway.local_execution_without_reasoning |= local_build
    gateway.pending_reminder = (
        "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
        "đầu ra ngay với các dữ liệu đã đọc. Khi thiếu chi tiết ảnh cũ, mở lại đúng vùng cần đọc."
    )


def retry_delay(error: Exception) -> float:
    default = RATE_LIMIT_RETRY_SECONDS if isinstance(error, RateLimitError) else TRANSIENT_RETRY_SECONDS
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if not header:
        return default
    try:
        seconds = float(header)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(header)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(0, (retry_at - datetime.now(UTC)).total_seconds())
        except (OverflowError, TypeError, ValueError):
            return default
    return seconds if 0 <= seconds < float("inf") else default
