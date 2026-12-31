"""Decide whether gateway failures can be retried within the run budget."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

from openai import APITimeoutError, RateLimitError

from ..run_state import LoopAction
from ..trajectory import add_step, persist_trajectory

if TYPE_CHECKING:
    from ..run_state import RunState, TurnState

RATE_LIMIT_RETRY_SECONDS = 60
TRANSIENT_RETRY_SECONDS = 5
RETRY_RESERVE_SECONDS = 10


async def recover_gateway_failure(
    run: RunState, turn: TurnState, error: Exception, request_trace: dict
) -> LoopAction | None:
    gateway = run.gateway
    delay = retry_delay(error)
    if isinstance(error, RateLimitError):
        gateway.budget.defer(delay)
    can_retry = _retry_fits(run, turn, delay)
    _record_failure(
        run,
        turn,
        {**request_trace, "error_type": type(error).__name__, "retry_in_sec": delay if can_retry else None},
    )
    if not can_retry:
        run.context.metadata["stop_reason"] = "gateway_error"
        return LoopAction.BREAK if _has_recoverable_artifacts(run, turn) else None
    if isinstance(error, APITimeoutError):
        _prepare_timeout_recovery(run, turn)
    run.context.metadata["gateway_retries"] += 1
    gateway.consecutive_gateway_errors += 1
    persist_trajectory(run)
    await asyncio.sleep(delay)
    return LoopAction.CONTINUE


def _retry_fits(run: RunState, turn: TurnState, delay: float) -> bool:
    return (
        not run.outputs.expansion_review
        and turn.remaining > 0
        and run.gateway.consecutive_gateway_errors < run.agent.options.gateway_retries
        and run.time.clock() + delay + RETRY_RESERVE_SECONDS < run.time.deadline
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
            "model": turn.request_model,
            "phase": turn.phase,
            "model_duration_ms": round((run.time.clock() - turn.started) * 1000),
            "image_limit": turn.image_limit,
            "seconds_left": turn.seconds_left,
            **details,
        },
    )


def _prepare_timeout_recovery(run: RunState, turn: TurnState) -> None:
    gateway = run.gateway
    gateway.recovering_timeout = True
    gateway.timed_out_models.add(turn.request_model)
    gateway.local_execution_without_reasoning |= turn.local_build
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
