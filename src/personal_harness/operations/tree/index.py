"""Build a read-only inventory of explicitly named input trees in the task container."""

import asyncio
import json
import re
import shlex

from personal_harness.operations.log_events import LOG_PROGRAM
from personal_harness.operations.tree.index_program.runner import INDEX_PROGRAM
from personal_harness.operations.tree.table_marks import MARK_PROGRAM
from personal_harness.tools.container import exec_in_container
from personal_harness.tools.reader_program.runner import READER_PROGRAM


def source_roots(instruction):
    roots = re.findall(r"`(/app/[\w.-]+(?:/[\w.-]+)*)/`", instruction)
    return sorted(
        {
            root
            for root in roots
            if root.split("/")[2] != "output" and not {".", ".."}.intersection(root.split("/"))
        }
    )


async def prepare_tree(environment, roots, *, instruction="", classify=False):
    named = list(
        dict.fromkeys(re.findall(r"`(/app/[^\n`]+\.(?:txt|pdf|md|docx))`", instruction, re.IGNORECASE))
    )
    program = (
        "__name__ = 'reader'\n"
        + READER_PROGRAM
        + MARK_PROGRAM
        + LOG_PROGRAM
        + INDEX_PROGRAM
        + "\nsave_inventory(*json.loads(sys.argv[1]))"
    )
    command = (
        "python3 -I -B - "
        + shlex.quote(json.dumps([roots, named, classify]))
        + " <<'PY'\n"
        + program
        + "\nPY"
    )
    try:
        async with asyncio.timeout(115):
            reply = await exec_in_container(environment, command, 110)
        if reply.return_code == 0:
            result = json.loads(reply.stdout)
            if isinstance(result, dict) and result.get("index"):
                return result
    except (ValueError, RuntimeError, OSError):
        pass
    return {"error": "index_unavailable"}
