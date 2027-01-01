"""Pass the observed stock scope to commands that use the web helper."""

import json
import shlex


def with_stock_write_scope(command: str, scope: dict | None) -> str:
    if not scope:
        return command
    encoded = shlex.quote(json.dumps(scope, ensure_ascii=False))
    return f"export VNPT_HARNESS_STOCK_SCOPE={encoded}\n{command}"
