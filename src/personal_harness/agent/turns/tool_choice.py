"""Translate a turn's tool requirement into a valid gateway option."""

from enum import Enum, auto


class ToolChoice(Enum):
    REQUIRED = auto()


type ToolRequirement = str | ToolChoice | None


def resolve_tool_choice(requirement: ToolRequirement, tools: list[dict]) -> tuple[str | None, str | dict | None]:
    if requirement is None or not tools:
        return None, None
    if isinstance(requirement, str) and any(tool["function"]["name"] == requirement for tool in tools):
        return requirement, {"type": "function", "function": {"name": requirement}}
    return None, "required"
