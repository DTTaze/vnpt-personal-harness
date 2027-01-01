"""Persist a JSON payload in a named temporary container file."""

import json
import shlex
from pathlib import PurePosixPath

IMAGE_TEXT_PREFIX = "image-text-"
WEB_PLAN_PREFIX = "web-plan-"
_PAYLOAD_ARGUMENT_CHARS = 16_000

SAVE_IMAGE_TEXT = """
import json
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

prefix = sys.argv[-1]
payload = ''.join(sys.argv[1:-1]).encode('utf-8')
stream = tempfile.NamedTemporaryFile(mode='wb', dir='/tmp', prefix=prefix, suffix='.json', delete=False)
path = Path(stream.name)
try:
    with stream:
        stream.write(payload)
    if path.read_bytes() != payload:
        raise OSError('Temporary JSON differs from the submitted payload')
    print(json.dumps({'ok': True, 'path': stream.name}))
except BaseException:
    with suppress(OSError):
        path.unlink()
    raise
"""


def temporary_json_command(payload: str, prefix: str = IMAGE_TEXT_PREFIX) -> str:
    # Split before quoting to keep each UTF-8 argument below Linux's per-argument limit.
    chunks = [
        payload[start : start + _PAYLOAD_ARGUMENT_CHARS]
        for start in range(0, len(payload), _PAYLOAD_ARGUMENT_CHARS)
    ]
    return shlex.join(["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, *chunks, prefix])


def confirmed_temporary_json_path(stdout: object, *, prefix: str) -> str | None:
    if not isinstance(stdout, str):
        return None
    try:
        receipt = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(receipt, dict) or receipt.get("ok") is not True:
        return None
    value = receipt.get("path")
    if not isinstance(value, str) or "\x00" in value:
        return None
    path = PurePosixPath(value)
    if (
        str(path) == value
        and path.parent == PurePosixPath("/tmp")
        and path.suffix == ".json"
        and path.stem.startswith(prefix)
        and len(path.stem) > len(prefix)
    ):
        return value
    return None
