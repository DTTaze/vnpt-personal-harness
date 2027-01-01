"""Validate and execute requests that write task output artifacts."""

from personal_harness.tools.context import ToolRequest

from ..shell import ShellCapture, run_shell
from .checks import check_outputs, output_checks_passed
from .workbook_writes import (
    WorkbookWriteRejected,
    WorkbookWriteScope,
    scoped_workbook_write_requested,
    workbook_edit_ranges,
    workbook_python_command,
    write_scoped_workbook,
)


async def write_outputs(request: ToolRequest) -> tuple[dict, dict]:
    arguments = request.arguments
    scope = WorkbookWriteScope.from_outputs(request.context.outputs)
    try:
        if scoped_workbook_write_requested(arguments):
            return arguments, await write_scoped_workbook(request, scope)
        edits = workbook_edit_ranges(arguments, scope)
    except WorkbookWriteRejected as error:
        return arguments, error.observation()
    return arguments, await _write_and_check_outputs(request, scope, edits)


async def _write_and_check_outputs(
    request: ToolRequest, scope: WorkbookWriteScope | None, edit_ranges: list[dict] | None
) -> dict:
    environment = request.environment
    arguments = request.arguments
    outputs = request.context.outputs
    web = request.context.web
    command_options = {key: value for key, value in arguments.items() if key != "workbook_edit_ranges"}
    if scope and (python_command := workbook_python_command(command_options.get("command"))):
        command_options["command"] = python_command
    result = await run_shell(
        environment,
        command_options,
        capture=ShellCapture.SAVED_SHELL,
        web_helper=web.helper,
        stock_write_scope=web.writes.stock_scope,
    )
    if not result["ok"]:
        return result

    requirements = outputs.requirements
    inferred_edits = scope.inferred_edit_requirements(edit_ranges) if scope else {}
    if scope and inferred_edits:
        shape = {**scope.requirements, **inferred_edits}
        requirements = {**(requirements or {}), scope.path: shape}

    output_checks = await check_outputs(environment, outputs.expected_paths, requirements)
    result["output_checks"] = output_checks
    if not output_checks_passed(output_checks):
        result.update(
            ok=False,
            error="output_incomplete",
            message="Đọc kiểm tra từng tệp đích và sửa nguyên nhân, kể cả các ô đổi ngoài phạm vi.",
        )
    elif scope and inferred_edits:
        scope.requirements.update(inferred_edits)
    return result


def record_output_rules(arguments, json_outputs, json_requirements):
    keys = (json_requirements or {}).get(json_outputs[0], ())
    if isinstance(keys, dict):
        keys = ()
    normalized = {key: [rules] if isinstance(rules, str) else rules for key, rules in arguments.items()}
    if (
        keys
        and set(arguments) == set(keys)
        and all(
            isinstance(rules, list)
            and 1 <= len(rules) <= 8
            and all(isinstance(rule, str) and 0 < len(rule.strip()) <= 700 for rule in rules)
            for rules in normalized.values()
        )
    ):
        return arguments, {"ok": True, "rules": normalized}
    return arguments, {
        "ok": False,
        "error": "invalid_arguments",
        "message": f"Nêu quy tắc cho từng khóa {list(keys)}.",
    }
