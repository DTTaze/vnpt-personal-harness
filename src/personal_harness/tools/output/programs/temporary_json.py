"""Persist a JSON payload in a named temporary container file."""

import shlex

SAVE_IMAGE_TEXT = """
import json
import sys
import tempfile

prefix = sys.argv[2] if len(sys.argv) > 2 else 'image-text-'
with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix=prefix,
                                 suffix='.json', delete=False) as stream:
    stream.write(sys.argv[1])
print(json.dumps({'ok': True, 'path': stream.name}))
"""


def temporary_json_command(payload: str, prefix: str | None = None) -> str:
    arguments = ["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, payload]
    if prefix is not None:
        arguments.append(prefix)
    return shlex.join(arguments)
