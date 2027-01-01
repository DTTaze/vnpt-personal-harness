"""Choose the initial tool catalog for the task and its declared outputs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.tool_schemas import (
    INSPECT_LINKS_TOOL,
    REMOTE_SCREEN_TOOL,
)
from personal_harness.desktop.interaction.x11_tool_schemas import (
    SCREEN_DECISIONS_TOOL,
    SCREEN_TOOL,
)
from personal_harness.desktop.workflows.credit.ledger import CREDIT_LEDGER_TOOL
from personal_harness.desktop.workflows.progress import DESKTOP_PROGRESS_TOOL
from personal_harness.documents.tool_schema import IMAGE_TEXT_TOOL
from personal_harness.spreadsheets.tool_schemas import output_writer_tool_for
from personal_harness.tools.catalog import TOOLS
from personal_harness.tools.file_schemas import PDF_INDEX_TOOL, PDF_MATCHES_TOOL
from personal_harness.tools.output.tool_schemas import json_tool_for, rules_tool_for
from personal_harness.web.transport.tool_schemas import (
    WEB_FORM_TOOL,
    WEB_JSON_TOOL,
    WEB_PLAN_TOOL,
    WEB_ROWS_TOOL,
)

from .task_sources import LOCAL_SOURCE_FILE, TASK_URL

if TYPE_CHECKING:
    from .run_state import OutputProgress, TaskProfile


def excluded_initial_tools(task: TaskProfile, instruction: str) -> set[str]:
    excluded = set()
    if task.remote_only or task.local_desktop and not TASK_URL.search(instruction):
        excluded.add("read_web")
    if task.remote_json_workflow:
        excluded.add("run_shell")
        if not LOCAL_SOURCE_FILE.search(instruction):
            excluded.update(("read_document", "read_table"))
    if task.x11_ui_report:
        excluded.add("run_shell")
    return excluded


def initial_tool_catalog(task: TaskProfile, outputs: OutputProgress) -> list[dict]:
    tools = [tool for tool in TOOLS if tool["function"]["name"] not in task.excluded_tools]
    if task.web_task.enabled:
        tools.extend((WEB_ROWS_TOOL, WEB_FORM_TOOL, WEB_JSON_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL))
    if task.web_task.verify_plan:
        tools.append(WEB_PLAN_TOOL)
    tools.extend(_output_tools(task, outputs))
    _add_desktop_tools(tools, task)
    if task.planned_keys and not task.local_desktop:
        tools.append(rules_tool_for(task.planned_keys))
    return tools


def _output_tools(task: TaskProfile, outputs: OutputProgress) -> list[dict]:
    tools = []
    workbook = task.workbook
    if workbook.reads or task.document_task.enabled or task.tree_workflow:
        workbook_plan = workbook.plan if workbook.reviewed_updates or workbook.monthly_maxima else None
        tools.append(output_writer_tool_for(
            outputs.expected_outputs, workbook_edits=workbook.edits, workbook_plan=workbook_plan,
        ))
    if outputs.json_outputs:
        tools.append(json_tool_for(outputs.json_outputs, outputs.json_requirements))
    return tools


def _add_desktop_tools(tools: list[dict], task: TaskProfile) -> None:
    if task.local_desktop:
        tools.extend((SCREEN_TOOL, DESKTOP_PROGRESS_TOOL))
        if task.screen_decisions:
            tools.insert(0, SCREEN_DECISIONS_TOOL)
    elif task.remote_desktop:
        tools[:0] = (REMOTE_SCREEN_TOOL, INSPECT_LINKS_TOOL)
        if task.remote_json_workflow:
            tools.extend((IMAGE_TEXT_TOOL, DESKTOP_PROGRESS_TOOL))
            if task.credit_review:
                tools.append(CREDIT_LEDGER_TOOL)
