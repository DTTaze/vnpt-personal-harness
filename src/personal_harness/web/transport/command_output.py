"""Read the output and HTTP write evidence of a web command."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from harbor.environments.base import ExecResult

_WRITE_RECEIPT = "HARNESS_WEB_WRITE"
_REPLAY_RECEIPT = "HARNESS_WEB_REPLAY"
_MAX_RECEIPT_CHARS = 300
_MAX_SAMPLE_RECEIPTS = 8
_RECEIPT_PAYLOADS = {
    _WRITE_RECEIPT: re.compile(r"POST (?:/[^\s]*)? HTTP 2[0-9]{2}"),
    _REPLAY_RECEIPT: re.compile(r"POST(?: /[^\s]*)?"),
}


@dataclass(frozen=True, slots=True)
class WebCommandOutput:
    exit_code: int
    stdout: str
    stderr: str
    writes: tuple[str, ...]
    replays: tuple[str, ...]

    @classmethod
    def capture(cls, result: ExecResult) -> WebCommandOutput:
        receipts: dict[str, list[str]] = {_WRITE_RECEIPT: [], _REPLAY_RECEIPT: []}
        stdout = _separate_receipts(getattr(result, "stdout", None) or "", receipts)
        stderr = _separate_receipts(getattr(result, "stderr", None) or "", receipts)
        return cls(
            exit_code=result.return_code,
            stdout=stdout,
            stderr=stderr,
            writes=tuple(receipts[_WRITE_RECEIPT]),
            replays=tuple(receipts[_REPLAY_RECEIPT]),
        )

    def json_response(self) -> dict | None:
        if self.exit_code != 0 or not self.stdout:
            return None
        try:
            response = json.loads(self.stdout)
        except ValueError:
            return None
        if isinstance(response, dict) and isinstance(response.get("ok"), bool):
            return response
        return None

    def write_evidence(self) -> dict:
        evidence = {}
        if self.writes:
            evidence["http_write_responses"] = _receipt_sample(self.writes)
        if self.replays:
            evidence["http_write_replays"] = _receipt_sample(self.replays)
            evidence["state_check"] = (
                "Các POST trong http_write_replays đã dùng phản hồi cũ. "
                "Đọc lại trạng thái hiện tại của từng bản ghi đó trước khi tiếp tục."
            )
        return evidence

    def observation(self, failure: dict) -> dict:
        return {**(self.json_response() or failure), **self.write_evidence()}


def _separate_receipts(stream: str, receipts: dict[str, list[str]]) -> str:
    lines = []
    for line in stream.splitlines(keepends=True):
        prefix, separator, detail = line.partition("=")
        pattern = _RECEIPT_PAYLOADS.get(prefix)
        if separator and pattern and pattern.fullmatch(payload := detail.strip()):
            receipts[prefix].append(payload[:_MAX_RECEIPT_CHARS])
        else:
            lines.append(line)
    return "".join(lines)


def _receipt_sample(receipts: tuple[str, ...]) -> dict:
    return {"total": len(receipts), "sample": list(receipts[:_MAX_SAMPLE_RECEIPTS])}
