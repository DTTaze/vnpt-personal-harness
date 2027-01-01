"""Move captured pixels from tool observations to model image parts."""

from __future__ import annotations

from dataclasses import dataclass

_IMAGE_MEDIA_TYPES = ("image/png", "image/jpeg")


@dataclass(frozen=True, slots=True)
class ObservedImage:
    frame: dict
    pixels: str
    path: str | None

    @classmethod
    def take(cls, frame: dict, source: object) -> ObservedImage | None:
        pixels = frame.pop("image_base64", None)
        if not isinstance(pixels, str) or not pixels or frame.get("media_type") not in _IMAGE_MEDIA_TYPES:
            return None
        region = frame.get("region")
        if region is not None and not _integer_list(region, 4):
            return None
        return cls(frame, pixels, source if isinstance(source, str) and source else None)

    @property
    def region(self) -> list[int] | None:
        return self.frame.get("region")

    @property
    def page(self) -> int | None:
        page = self.frame.get("page")
        return page if type(page) is int and page > 0 else None

    @property
    def size(self) -> list[int] | None:
        size = self.frame.get("size")
        return size if _integer_list(size, 2) else None

    def image_part(self) -> dict:
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{self.frame['media_type']};base64,{self.pixels}"},
        }


def checkpoints_and_result(result: dict) -> list[dict]:
    checkpoints = result.get("checkpoints", [])
    frames = [frame for frame in checkpoints if isinstance(frame, dict)] if isinstance(checkpoints, list) else []
    if "checkpoints" in result and frames != checkpoints:
        result["checkpoints"] = frames
    return [*frames, result]


def _integer_list(value: object, length: int) -> bool:
    return isinstance(value, list) and len(value) == length and all(type(item) is int for item in value)
