"""Validate and execute requests that write task output artifacts."""

import json

from personal_harness.tools.context import ToolRequest

from ..shell import ShellCapture, run_shell
from .checks import check_outputs
from .programs.temporary_json import temporary_json_command
from .workbook_writes import (
    WorkbookWriteRejected,
    WorkbookWriteScope,
    scoped_workbook_write_requested,
    workbook_edit_ranges,
    workbook_python_command,
    write_scoped_workbook,
)


async def record_image_text(environment, arguments, observed_image_paths):
    sources = arguments.get("sources")
    if (
        set(arguments) != {"sources"}
        or not isinstance(sources, list)
        or not 1 <= len(sources) <= 4
        or any(
            not isinstance(source, dict)
            or set(source) != {"path", "text"}
            or not isinstance(source["path"], str)
            or not 1 <= len(source["path"]) <= 1024
            or not isinstance(source["text"], str)
            or len(source["text"]) > 6000
            or not source["text"].strip()
            for source in sources
        )
    ):
        return arguments, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Cần 1–4 ảnh có đường dẫn và nội dung.",
        }
    if observed_image_paths is not None:
        unseen = [source["path"] for source in sources if source["path"] not in observed_image_paths]
        if unseen:
            return arguments, {
                "ok": False,
                "error": "unobserved_source",
                "paths": unseen,
                "message": "Dùng view_image mở nguồn này trước khi lưu bản chép.",
            }
    command = temporary_json_command(json.dumps(sources))
    result = await run_shell(environment, {"command": command, "timeout_sec": 20})
    if result["ok"]:
        try:
            result["path"] = json.loads(result["stdout"])["path"]
        except (ValueError, TypeError, KeyError):
            result.update(
                ok=False,
                error="write_failed",
                message="Không xác nhận được tệp ghi nhận ảnh.",
            )
    return arguments, result


async def write_outputs(request: ToolRequest) -> tuple[dict, dict]:
    arguments = request.arguments
    scope = WorkbookWriteScope.from_outputs(request.context.outputs)
    try:
        if scoped_workbook_write_requested(arguments):
            return arguments, await write_scoped_workbook(request, scope)
        edits = workbook_edit_ranges(arguments, scope)
    except WorkbookWriteRejected as error:
        return arguments, error.observation()
    if (
        scope is not None
        and edits is not None
        and not scope.requirements.get("workbook_edit_ranges_explicit")
    ):
        scope.requirements["workbook_edit_ranges"] = edits
    return arguments, await _write_and_check_outputs(request, scope)


async def _write_and_check_outputs(request: ToolRequest, scope: WorkbookWriteScope | None) -> dict:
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
    if result["ok"]:
        output_checks = await check_outputs(environment, outputs.expected_paths, outputs.requirements)
        result["output_checks"] = output_checks
        if any(entry["status"] != "ok" for entry in output_checks):
            result.update(
                ok=False,
                error="output_incomplete",
                message="Đọc kiểm tra từng tệp đích và sửa nguyên nhân, kể cả các ô đổi ngoài phạm vi.",
            )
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
