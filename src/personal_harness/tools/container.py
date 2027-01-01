"""Execute bounded commands through the Harbor task environment."""

from __future__ import annotations

import asyncio
import base64
import errno
from collections.abc import Iterator
from contextlib import suppress
from math import ceil
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment, ExecResult


EXCEL_DEPENDENCIES = "/tmp/vnpt-file-tools"


_WIN_CMD_CHUNK = 16_000
_WINDOWS_COMMAND_TOO_LONG = 206
_CHUNK_UPLOAD_TIMEOUT_SECONDS = 15
_STAGING_CLEANUP_TIMEOUT_SECONDS = 2


async def exec_in_container(
    environment: BaseEnvironment, command: str, timeout_sec: int | None
) -> ExecResult:
    deadline = monotonic() + timeout_sec if timeout_sec else None
    try:
        try:
            return await environment.exec(command, timeout_sec=timeout_sec)
        except OSError as error:
            if not _command_too_long(error):
                raise
            return await _exec_chunked(environment, command, deadline)
    except RuntimeError as error:
        if _is_harbor_timeout(error):
            raise TimeoutError(str(error)) from error
        raise


async def _exec_chunked(environment: BaseEnvironment, command: str, deadline: float | None) -> ExecResult:
    encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
    token = uuid4().hex
    staging = f"/tmp/.vnpt-cmd-{token}.b64"
    script = f"/tmp/.vnpt-run-{token}.sh"
    remove_staged_files = f"rm -f {staging} {script}"
    remaining = _time_left(deadline)
    completed = False
    try:
        async with asyncio.timeout(remaining):
            failure = await _upload_chunks(environment, _chunk_commands(encoded, staging), deadline)
            if failure is not None:
                return failure
            runner = (
                f"s={script}; trap '{remove_staged_files}' EXIT\n"
                f'(umask 077; base64 -d {staging} > "$s") && rm -f {staging} && bash "$s"'
            )
            result = await environment.exec(runner, timeout_sec=_phase_timeout(deadline))
            completed = result.return_code == 0
            return result
    finally:
        if not completed:
            await _clean_up_staging(environment, remove_staged_files)


async def _upload_chunks(
    environment: BaseEnvironment, commands: Iterator[str], deadline: float | None
) -> ExecResult | None:
    for command in commands:
        result = await environment.exec(
            command, timeout_sec=_phase_timeout(deadline, _CHUNK_UPLOAD_TIMEOUT_SECONDS)
        )
        if result.return_code != 0:
            return result
    return None


async def _clean_up_staging(environment: BaseEnvironment, command: str) -> None:
    # Cleanup uses part of the run's reserve and preserves the original failure or cancellation.
    with suppress(Exception):
        async with asyncio.timeout(_STAGING_CLEANUP_TIMEOUT_SECONDS):
            await environment.exec(command, timeout_sec=_STAGING_CLEANUP_TIMEOUT_SECONDS)


def _chunk_commands(encoded: str, staging: str) -> Iterator[str]:
    for offset in range(0, len(encoded), _WIN_CMD_CHUNK):
        chunk = encoded[offset : offset + _WIN_CMD_CHUNK]
        redirect = ">" if offset == 0 else ">>"
        yield f"printf '%s' '{chunk}' {redirect} {staging}"


def _time_left(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError("Container command timed out while preparing or running a staged command")
    return remaining


def _phase_timeout(deadline: float | None, limit: int | None = None) -> int | None:
    remaining = _time_left(deadline)
    if remaining is None:
        return limit
    rounded = ceil(remaining)
    return rounded if limit is None else min(rounded, limit)


def _command_too_long(error: OSError) -> bool:
    return error.errno == errno.E2BIG or getattr(error, "winerror", None) == _WINDOWS_COMMAND_TOO_LONG


def _is_harbor_timeout(error: RuntimeError) -> bool:
    message = str(error)
    return message.startswith("Command timed out after ") and message.endswith(" seconds")
