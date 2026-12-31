"""Validate document review crops against the sources observed in this turn."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import ToolState, TurnState


def valid_review_crop(turn: TurnState, tool: ToolState) -> bool:
    candidates = turn.crop_candidates
    scoped_paths = () if candidates else (turn.refine_payers or turn.refine_reasons)
    if not (candidates or scoped_paths):
        return True
    if tool.call.function.name != "view_image":
        return False
    try:
        crop = json.loads(tool.call.function.arguments)
        if not isinstance(crop, dict) or not crop.get("region"):
            return False
        if candidates:
            return any(
                crop.get("path") == path and crop.get("page", 1) == (page or 1)
                for path, page, _ in candidates
            )
        return crop.get("path") in scoped_paths and not crop.get("enhance") and not crop.get("adaptive")
    except (ValueError, TypeError):
        return False
