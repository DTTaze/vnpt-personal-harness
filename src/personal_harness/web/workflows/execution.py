"""Build and run workflow commands through the task environment."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.reader_program.runner import READER_PROGRAM
from personal_harness.web.transport.command_output import WebCommandOutput

from .programs.runner import INSTALL_WORKFLOW_READER, RUN_WORKFLOW

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

_READER_INSTALL_TIMEOUT_SECONDS = 10


@dataclass(frozen=True, slots=True)
class WorkflowProgram:
    source: str
    handlers: dict[str, str]
    reader_kind: str = ""

    def command(self, helper: str, operation: str, inputs: dict, *, reader_path: str = "") -> str:
        invocation = {"operation": operation, "handlers": self.handlers}
        if self.reader_kind:
            invocation["reader"] = {"namespace": f"{self.reader_kind}_reader", "path": reader_path}
        helper_path = f"{helper}/task_web.py"
        dispatch = json.dumps(invocation, ensure_ascii=False)
        payload = json.dumps(inputs, ensure_ascii=False)
        return shlex.join(["python3", "-X", "utf8", "-c", RUN_WORKFLOW, helper_path, self.source, dispatch, payload])

    async def install_reader(self, environment: BaseEnvironment) -> str | None:
        prefix = f"{self.reader_kind}-reader-"
        command = shlex.join(["python3", "-X", "utf8", "-c", INSTALL_WORKFLOW_READER, prefix, READER_PROGRAM])
        result = await exec_in_container(environment, command, _READER_INSTALL_TIMEOUT_SECONDS)
        path = (result.stdout or "").strip()
        if result.return_code == 0 and re.fullmatch(rf"/tmp/{re.escape(prefix)}[a-zA-Z0-9_-]+\.py", path):
            return path
        return None


async def run_workflow_command(
    environment: BaseEnvironment, command: str, timeout_seconds: int, *, failure: dict,
) -> dict:
    try:
        result = await exec_in_container(environment, command, timeout_seconds)
    except (TimeoutError, ValueError):
        return failure
    return WebCommandOutput.capture(result).observation(failure)
