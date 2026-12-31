"""Run output validation and return evidence about generated artifacts."""

import json
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.output.programs.output_verification import CHECK_OUTPUTS


async def check_outputs(environment, paths, requirements=None):
    try:
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                CHECK_OUTPUTS,
                json.dumps(requirements or {}),
                *paths,
            ]
        )
        result = await exec_in_container(environment, command, 8)
        if result.return_code == 0:
            return json.loads(result.stdout)
    except (TimeoutError, ValueError):
        pass
    return [{"path": path, "status": "check_unavailable"} for path in paths]
