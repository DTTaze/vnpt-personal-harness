"""Data passed between prompt preparation, tool selection and the gateway."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .gateway.routing import ModelRoute


@dataclass(slots=True, repr=False)
class ModelPrompt:
    """Messages and tool schemas that workflow guidance can edit."""

    messages: list[dict]
    tools: list[dict]
    image_limit: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ModelContext:
    """Routing and history decisions carried through tool selection."""

    route: ModelRoute
    prompt: ModelPrompt
    thinking_allowed: bool
    recovering_response: bool
    execution_request: bool
    history_trace: dict[str, int | bool]
    desktop_checkpoint_chars: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ModelRequest:
    """The selected prompt and request limits before quota admission."""

    route: ModelRoute
    messages: list[dict]
    tools: list[dict]
    image_limit: int
    timeout_limit: int
    max_tokens: int
    thinking_allowed: bool
    parallel_tool_calls: bool
    tool_choice: str | dict | None
    history_trace: dict[str, int | bool]
    desktop_checkpoint_chars: int | None = None
