"""Default tools exposed for a model turn."""

from personal_harness.tools.file_schemas import FILE_TOOLS
from personal_harness.tools.shell import SHELL_TOOL
from personal_harness.web.transport.tool_schemas import WEB_TOOL

TOOLS = [SHELL_TOOL, WEB_TOOL, *FILE_TOOLS]
