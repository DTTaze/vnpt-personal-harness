"""Assemble the executable remote screen helper."""

import base64
import json
import shlex
import zlib

from personal_harness.desktop.screen_program import (
    actions,
    browser_labels,
    capture,
    controls,
)
from personal_harness.tools.reader_program.runner import READER_PROGRAM

REMOTE_PROGRAM = capture.SOURCE + browser_labels.SOURCE + controls.SOURCE + actions.SOURCE

_SCREEN_PROGRAM = READER_PROGRAM.rsplit("if __name__ == '__main__':", 1)[0] + REMOTE_PROGRAM
_PAYLOAD = base64.b64encode(zlib.compress(_SCREEN_PROGRAM.encode("utf-8"))).decode("ascii")
_DECODER = (
    "import base64,sys,zlib;"
    "source=zlib.decompress(base64.b64decode(sys.argv.pop(1)));"
    "exec(compile(source,'<remote_desktop>','exec'))"
)


def remote_screen_command(arguments: dict) -> str:
    # Keep the program compressed to stay below the container's per-argument limit.
    return shlex.join(["python3", "-X", "utf8", "-c", _DECODER, _PAYLOAD, json.dumps(arguments)])
