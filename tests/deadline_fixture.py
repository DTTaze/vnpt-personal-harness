"""A mutable clock and deadline for runtime tests without an active timer."""

from collections.abc import Callable
from unittest.mock import Mock

from personal_harness.agent.deadline import RunDeadline


class ControlledDeadline(RunDeadline):
    def __init__(self, deadline: float, *, clock: Callable[[], float]) -> None:
        super().__init__(clock=clock, timeout=Mock(), wall_deadline=0, wall_started=0)
        self.deadline = deadline
        self.synchronize = Mock()

    @RunDeadline.deadline.setter
    def deadline(self, instant: float) -> None:
        self.timeout.when.return_value = instant
