"""Read shell output and preserve script and application evidence before truncating it."""

import json
import re
from enum import Enum

from personal_harness.web.transport.command_output import WebCommandOutput

from .text_output import excerpt

_SHELL_OUTPUT_LIMITS = {"stdout": 4000, "stderr": 1600}
_SAVED_SHELL_SCRIPT = re.compile(r"HARNESS_SCRIPT=/tmp/harness-write-[a-zA-Z0-9]+\.sh")
_SAVED_PYTHON_SCRIPT = re.compile(r"HARNESS_PYTHON_SCRIPT=/tmp/harness-python-[\w-]+\.py")
_WORKBOOK_CHECK_PREFIX = "HARNESS_WORKBOOK_CHECK="


class ShellCapture(Enum):
    OUTPUT = "output"
    SAVED_SHELL = "saved_shell"
    SCOPED_WORKBOOK = "scoped_workbook"
    SAVED_PYTHON = "saved_python"

    @property
    def saves_shell_script(self) -> bool:
        return self in (ShellCapture.SAVED_SHELL, ShellCapture.SCOPED_WORKBOOK)

    @property
    def script_marker(self) -> re.Pattern[str] | None:
        if self.saves_shell_script:
            return _SAVED_SHELL_SCRIPT
        if self is ShellCapture.SAVED_PYTHON:
            return _SAVED_PYTHON_SCRIPT
        return None


def shell_observation(process: WebCommandOutput, capture: ShellCapture) -> dict:
    stdout, evidence = _read_shell_metadata(process.stdout, capture)
    output = {"ok": process.exit_code == 0, "exit_code": process.exit_code, **evidence}
    truncated = []
    for field, value in (("stdout", stdout), ("stderr", process.stderr)):
        limit = _SHELL_OUTPUT_LIMITS[field]
        output[field] = excerpt(value, limit)
        output[f"{field}_chars"] = len(value)
        if len(value) > limit:
            truncated.append(field)
    output.update(process.write_evidence())
    if truncated:
        output["truncated"] = truncated
        output["hint"] = (
            "Parse trong container và chỉ in các trường cần dùng. Với HTML một dòng, head theo dòng vẫn trả cả bảng."
        )
    return output


def _read_shell_metadata(stdout: str, capture: ShellCapture) -> tuple[str, dict]:
    evidence = {}
    if pattern := capture.script_marker:
        marker, _, remaining = stdout.partition("\n")
        marker = marker.removesuffix("\r")
        if pattern.fullmatch(marker):
            evidence["script_path"] = marker.split("=", 1)[1]
            stdout = remaining
    if capture is ShellCapture.SCOPED_WORKBOOK:
        stdout, check = _read_workbook_check(stdout)
        if check is not None:
            evidence["workbook_check"] = check
    return stdout, evidence


def _read_workbook_check(stdout: str) -> tuple[str, dict | None]:
    trimmed = stdout.rstrip()
    preceding, separator, record = trimmed.rpartition("\n" + _WORKBOOK_CHECK_PREFIX)
    if not separator:
        if not trimmed.startswith(_WORKBOOK_CHECK_PREFIX):
            return stdout, None
        preceding, record = "", trimmed.removeprefix(_WORKBOOK_CHECK_PREFIX)
    try:
        check = json.loads(record)
    except ValueError:
        return stdout, None
    if isinstance(check, dict) and all(isinstance(check.get(field), str) for field in ("path", "status")):
        return preceding, check
    return stdout, None
