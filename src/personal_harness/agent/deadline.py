"""Align the asyncio timeout with Harbor's wall-clock budget."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import time

_WALL_CLOCK_CHECK_SECONDS = 1


def align_wall_deadline(timeout: asyncio.Timeout, wall_deadline: float) -> float:
    clock = asyncio.get_running_loop().time
    remaining = wall_deadline - time()
    deadline = clock() + max(0, remaining)
    scheduled = timeout.when()
    if scheduled is not None and scheduled <= deadline:
        return scheduled
    timeout.reschedule(deadline)
    return deadline


async def watch_wall_deadline(timeout: asyncio.Timeout, wall_deadline: float) -> None:
    while not timeout.expired():
        align_wall_deadline(timeout, wall_deadline)
        await asyncio.sleep(_WALL_CLOCK_CHECK_SECONDS)


@dataclass(slots=True)
class RunDeadline:
    """Construct the wall and event-loop deadlines together for one run."""

    clock: Callable[[], float]
    timeout: asyncio.Timeout
    wall_deadline: float
    wall_started: float

    @classmethod
    def start(cls, usable_seconds: float) -> RunDeadline:
        clock = asyncio.get_running_loop().time
        deadline = clock() + usable_seconds
        wall_started = time()
        return cls(
            clock=clock,
            timeout=asyncio.timeout_at(deadline),
            wall_deadline=wall_started + usable_seconds,
            wall_started=wall_started,
        )

    @property
    def deadline(self) -> float:
        scheduled = self.timeout.when()
        assert scheduled is not None
        return scheduled

    def remaining_seconds(self, *, at: float | None = None) -> float:
        """Return signed seconds left on the event-loop clock."""
        return self.deadline - (self.clock() if at is None else at)

    @asynccontextmanager
    async def enforce(self) -> AsyncIterator[None]:
        async with self.timeout:
            self.synchronize()
            watcher = asyncio.create_task(self.monitor())
            try:
                yield
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)

    def synchronize(self) -> None:
        align_wall_deadline(self.timeout, self.wall_deadline)

    async def monitor(self) -> None:
        await watch_wall_deadline(self.timeout, self.wall_deadline)

    def elapsed_wall_seconds(self) -> float:
        return time() - self.wall_started
