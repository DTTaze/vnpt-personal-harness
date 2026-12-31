"""Align the asyncio timeout with Harbor's wall-clock budget."""

import asyncio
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
