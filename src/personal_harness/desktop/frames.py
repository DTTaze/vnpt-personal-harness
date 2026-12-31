"""Preserve diagnostic frames from the task desktop."""

from __future__ import annotations

import base64
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DesktopSample:
    arguments: dict
    result: dict
    image_data: str | None

    @classmethod
    def detach_image(cls, arguments: dict, result: dict) -> DesktopSample:
        return cls(arguments, result, result.pop("image_base64", None))

    def evidence(self) -> dict:
        return {"arguments": self.arguments, "result": self.result}

    def image_parts(self, description: str) -> list[dict]:
        if not self.image_data:
            return []
        return [
            {"type": "text", "text": description},
            {
                "type": "image_url",
                "image_url": {"url": f"data:{self.result['media_type']};base64,{self.image_data}"},
            },
        ]


@dataclass(frozen=True, slots=True)
class DesktopTransition:
    before: dict | None
    after: dict
    actions: list[dict]


def desktop_viewport_connection(desktop: dict, frame: dict) -> dict:
    return {**desktop, "viewport": frame.get("size"), "taskbar_top": frame.get("taskbar_top")}


def preserve_desktop_frame(logs_dir, frame, encoded, *, name):
    extension = {"image/png": "png", "image/jpeg": "jpg"}.get(frame.get("media_type"))
    if extension is None or len(encoded) > 2_800_000:
        return
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n" if extension == "png" else b"\xff\xd8\xff"):
            return
        name = f"desktop-{name}.{extension}"
        (logs_dir / name).write_bytes(data)
    except (OSError, ValueError):
        return
    frame["diagnostic_frame"] = name
