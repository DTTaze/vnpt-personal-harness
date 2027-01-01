"""Share request and token quotas across Harbor trials in the same event loop."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import struct
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from .usage import reported_token_counts

if TYPE_CHECKING:
    from openai.types import CompletionUsage

REQUEST_LIMIT = 20
TOKEN_LIMIT = 200_000
MODEL_TOKEN_LIMITS = {"v-flash": 80_000, "v-swift": 66_700, "v-pro": 53_300}
WINDOW_SECONDS = 60
_budgets = WeakKeyDictionary()


def estimate_tokens(messages, tools, max_tokens):
    image_tokens = 0
    text_messages = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):
            parts = []
            for part in content:
                if part["type"] != "image_url":
                    parts.append(part)
                    continue
                data = part["image_url"]["url"]
                try:
                    if not data.startswith("data:image/png;base64,"):
                        raise ValueError("Image dimensions are unavailable.")
                    prefix = base64.b64decode(data.split(",", 1)[1][:32])
                    width, height = struct.unpack("!II", prefix[16:24])
                    image_tokens += math.ceil(width * height / 1024) + 100
                except (ValueError, struct.error):
                    image_tokens += 4100
            text_messages.append({**message, "content": parts})
        else:
            text_messages.append(message)
    request = json.dumps([text_messages, tools], ensure_ascii=False, separators=(",", ":"))
    return math.ceil(len(request.encode("utf-8")) / 2.5) + 256 + image_tokens + max_tokens


@dataclass(frozen=True, slots=True)
class Reservation:
    started: float
    model: str
    tokens: int
    model_tokens_at_admission: int
    total_tokens_at_admission: int


class GatewayBudget:
    def __init__(self, models: Iterable[str]):
        self._configured_models: set[str] = set()
        self.register_models(models)
        self._window: deque[Reservation] = deque()
        self._waiters: set[asyncio.Future[None]] = set()
        self._cooldown = 0.0

    @property
    def cooldown(self) -> float:
        return self._cooldown

    def register_models(self, models: Iterable[str]) -> None:
        self._configured_models.update(name.rsplit("/", 1)[-1] for name in models)

    async def acquire(self, models: Sequence[str], tokens: int, deadline: float) -> Reservation | None:
        clock = asyncio.get_running_loop().time
        while (now := clock()) < deadline:
            earliest = math.inf
            for model in models:
                reservation, delay = self.reserve(now, model, tokens)
                if reservation is not None:
                    return reservation
                earliest = min(earliest, delay)
            if not math.isfinite(earliest):
                return None
            await self._wait_for_capacity(min(deadline, now + earliest))
        return None

    def reserve(self, now: float, model: str, tokens: int) -> tuple[Reservation | None, float]:
        self._expire_reservations(now)
        if now < self._cooldown:
            return None, self._cooldown - now
        limit = self._model_limit(model)
        if tokens > limit:
            return None, math.inf

        total = tokens + sum(entry.tokens for entry in self._window)
        model_total = tokens + sum(entry.tokens for entry in self._window if entry.model == model)
        free_requests = REQUEST_LIMIT - len(self._window)
        free_tokens = TOKEN_LIMIT - total
        free_model_tokens = limit - model_total
        if free_requests > 0 and free_tokens >= 0 and free_model_tokens >= 0:
            reservation = Reservation(now, model, tokens, model_total, total)
            self._window.append(reservation)
            return reservation, 0.0

        for entry in self._window:
            free_requests += 1
            free_tokens += entry.tokens
            if entry.model == model:
                free_model_tokens += entry.tokens
            if free_requests > 0 and free_tokens >= 0 and free_model_tokens >= 0:
                return None, entry.started + WINDOW_SECONDS - now
        return None, math.inf

    def record_usage(self, reservation: Reservation, usage: CompletionUsage | None) -> None:
        counts = reported_token_counts(usage)
        if counts is None:
            return
        tokens = sum(counts)
        for index, entry in enumerate(self._window):
            if entry is reservation:
                self._window[index] = replace(entry, tokens=tokens)
                if tokens < entry.tokens:
                    self._wake_waiters()
                return

    def release_unsent(self, reservation: Reservation) -> None:
        """Release a reservation when the request was never sent."""
        for index, entry in enumerate(self._window):
            if entry is reservation:
                del self._window[index]
                self._wake_waiters()
                return

    def defer(self, seconds: float) -> None:
        self._cooldown = max(self._cooldown, asyncio.get_running_loop().time() + seconds)

    def _wake_waiters(self) -> None:
        for waiter in self._waiters:
            if not waiter.done():
                waiter.set_result(None)

    async def _wait_for_capacity(self, deadline: float) -> None:
        # Register before yielding so a completed request cannot release capacity unnoticed.
        waiter = asyncio.get_running_loop().create_future()
        self._waiters.add(waiter)
        try:
            async with asyncio.timeout_at(deadline):
                await waiter
        except TimeoutError:
            pass
        finally:
            self._waiters.discard(waiter)

    def _model_limit(self, model: str) -> int:
        if MODEL_TOKEN_LIMITS.keys() <= self._configured_models:
            return MODEL_TOKEN_LIMITS.get(model, TOKEN_LIMIT)
        return TOKEN_LIMIT

    def _expire_reservations(self, now: float) -> None:
        while self._window and self._window[0].started <= now - WINDOW_SECONDS:
            self._window.popleft()


def shared_budget(base_url: str, api_key: str, models: Iterable[str]) -> GatewayBudget:
    identity = (base_url.rstrip("/"), hashlib.sha256(api_key.encode()).digest())
    budgets = _budgets.setdefault(asyncio.get_running_loop(), {})
    budget = budgets.get(identity)
    if budget is None:
        budget = GatewayBudget(models)
        budgets[identity] = budget
    else:
        budget.register_models(models)
    return budget
