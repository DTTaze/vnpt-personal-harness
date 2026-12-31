"""Align the asyncio timeout with Harbor's wall-clock budget."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from time import time


def align_wall_deadline(timeout, wall_deadline):
    clock = asyncio.get_running_loop().time
    remaining = wall_deadline - time()
    deadline = min(timeout.when(), clock() + max(0, remaining))
    if deadline < timeout.when():
        timeout.reschedule(deadline)
    return deadline


async def watch_wall_deadline(timeout, wall_deadline):
    while not timeout.expired():
        align_wall_deadline(timeout, wall_deadline)
        await asyncio.sleep(1)


@dataclass(slots=True)
class RunDeadline:
    """Construct the wall and event-loop deadlines together for one run."""

    clock: Callable[[], float]
    deadline: float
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
            deadline=deadline,
            timeout=asyncio.timeout_at(deadline),
            wall_deadline=wall_started + usable_seconds,
            wall_started=wall_started,
        )

    def synchronize(self) -> None:
        self.deadline = align_wall_deadline(self.timeout, self.wall_deadline)

    async def monitor(self) -> None:
        await watch_wall_deadline(self.timeout, self.wall_deadline)

    def elapsed_wall_seconds(self) -> float:
        return time() - self.wall_started
