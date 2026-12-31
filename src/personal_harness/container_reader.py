"""Self-contained reader sent to Harbor's Linux container through environment.exec."""

import base64
import errno
from uuid import uuid4

from .tools.reader_program import (
    common,
    dispatch,
    images,
    pdf_index,
    pdf_text,
    screen_labels,
    tables,
    x11_actions,
)

EXCEL_DEPENDENCIES = "/tmp/vnpt-file-tools"
_WIN_CMD_CHUNK = 16_000


async def _exec_chunked(environment, command, timeout_sec):
    encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
    staging = f"/tmp/.vnpt-cmd-{uuid4().hex}.b64"
    try:
        for offset in range(0, len(encoded), _WIN_CMD_CHUNK):
            chunk = encoded[offset:offset + _WIN_CMD_CHUNK]
            op = ">" if offset == 0 else ">>"
            result = await environment.exec(f"printf '%s' '{chunk}' {op} {staging}", timeout_sec=15)
            if result.return_code != 0:
                await environment.exec(f"rm -f {staging}", timeout_sec=5)
                return result
        runner = (
            f's=$(mktemp /tmp/.vnpt-run-XXXXXXXX.sh) && base64 -d {staging} > "$s" && rm -f {staging} '
            '&& trap \'rm -f "$s"\' EXIT && bash "$s"'
        )
        return await environment.exec(runner, timeout_sec=timeout_sec)
    except Exception:
        try:
            await environment.exec(f"rm -f {staging}", timeout_sec=5)
        except Exception:
            pass
        raise


async def exec_in_container(environment, command, timeout_sec):
    try:
        try:
            return await environment.exec(command, timeout_sec=timeout_sec)
        except OSError as error:
            if error.errno != errno.E2BIG and getattr(error, "winerror", None) != 206:
                raise
            return await _exec_chunked(environment, command, timeout_sec)
    except RuntimeError as error:
        message = str(error)
        if message.startswith("Command timed out after ") and message.endswith(" seconds"):
            raise TimeoutError(message) from error
        raise


READER_PROGRAM = (
    common.SOURCE
    + tables.SOURCE
    + images.SOURCE
    + screen_labels.SOURCE
    + x11_actions.SOURCE
    + pdf_text.SOURCE
    + pdf_index.SOURCE
    + dispatch.SOURCE
).replace('__EXCEL_DEPENDENCIES__', EXCEL_DEPENDENCIES)
