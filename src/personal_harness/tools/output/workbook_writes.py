"""Validate and execute edits scoped to one source and output workbook."""

from __future__ import annotations

import ast
import json
import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING

from personal_harness.spreadsheets.programs.scoped_edits import WRITE_SCOPED_WORKBOOK
from personal_harness.spreadsheets.tool_schemas import WORKBOOK_PLANS

from ..parameters import valid_field
from ..shell import DEFAULT_SHELL_TIMEOUT_SECONDS, ShellCapture, run_shell
from .checks import match_output_checks, output_checks_passed
from .python_source import strip_shell_terminator, valid_python_source
from .requirements import WORKBOOK_EDIT_RANGES, WORKBOOK_RANGE

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

    from ..context import OutputToolContext, ToolRequest


class WorkbookWriteRejected(ValueError):
    def observation(self) -> dict:
        return {"ok": False, "error": "invalid_arguments", "message": str(self)}


@dataclass(frozen=True, slots=True)
class WorkbookWriteScope:
    path: str
    requirements: dict

    @classmethod
    def from_outputs(cls, outputs: OutputToolContext) -> WorkbookWriteScope | None:
        if len(outputs.expected_paths) != 1:
            return None
        path = outputs.expected_paths[0]
        shape = (outputs.requirements or {}).get(path)
        if isinstance(shape, dict) and shape.get("same_sheets") and shape.get("workbook_source"):
            return cls(path, shape)
        return None

    def inferred_edit_requirements(self, edits: list[dict] | None) -> dict:
        if edits is not None and not self.requirements.get("workbook_edit_ranges_explicit"):
            return {"workbook_edit_ranges": edits}
        return {}

    def prepare(self, arguments: dict) -> _PreparedWorkbookWrite:
        plan_name = next((name for name in WORKBOOK_PLANS if name in arguments), None)
        plan = arguments[plan_name] if plan_name else None
        script = _planned_script(arguments, plan_name, self.requirements) if plan_name else None
        edits = workbook_edit_ranges(arguments, self)
        if script is None:
            script = _validated_script(arguments, plan_name)
        shape = {**self.requirements, **self.inferred_edit_requirements(edits)}
        reviewed = plan if plan_name == "reviewed_updates" else None
        if reviewed is not None:
            shape["protected_sheets"] = list(
                dict.fromkeys([*shape["protected_sheets"], reviewed["source_sheet"]])
            )
        return _PreparedWorkbookWrite(self, shape, strip_shell_terminator(script), reviewed)


@dataclass(frozen=True, slots=True)
class _PreparedWorkbookWrite:
    scope: WorkbookWriteScope
    shape: dict
    script: str
    reviewed_updates: dict | None

    async def execute(self, environment: BaseEnvironment, timeout: int) -> dict:
        path = self.scope.path
        command = [
            "python3",
            "-X",
            "utf8",
            "-c",
            WRITE_SCOPED_WORKBOOK,
            path,
            json.dumps(self.shape),
            self.script,
        ]
        if self.reviewed_updates is not None:
            command.append(json.dumps(self.reviewed_updates))
        result = await run_shell(
            environment,
            {"command": shlex.join(command), "timeout_sec": timeout},
            capture=ShellCapture.SCOPED_WORKBOOK,
        )
        if result["ok"]:
            checks = match_output_checks((path,), [result.pop("workbook_check", None)])
            result["output_checks"] = checks
            if output_checks_passed(checks):
                self.scope.requirements.update(self.shape)
            else:
                result.update(
                    ok=False,
                    error="output_incomplete",
                    message="Sửa phạm vi hoặc nội dung workbook rồi chạy lại script.",
                )
        return result


def scoped_workbook_write_requested(arguments: dict) -> bool:
    return "workbook_script" in arguments or any(name in arguments for name in WORKBOOK_PLANS)


async def write_scoped_workbook(request: ToolRequest, scope: WorkbookWriteScope | None) -> dict:
    arguments = request.arguments
    if scope is None:
        plan = next((name for name in WORKBOOK_PLANS if name in arguments), None)
        if plan:
            raise WorkbookWriteRejected(f"Truyền {plan} đủ trường cho đúng workbook đích.")
        workbook_edit_ranges(arguments, scope)
        raise WorkbookWriteRejected(
            "Truyền workbook_script hợp lệ cho một workbook nguồn giữ nguyên các sheet."
        )
    prepared = scope.prepare(arguments)
    return await prepared.execute(
        request.environment, arguments.get("timeout_sec", DEFAULT_SHELL_TIMEOUT_SECONDS)
    )


def workbook_edit_ranges(arguments: dict, scope: WorkbookWriteScope | None) -> list[dict] | None:
    if "workbook_edit_ranges" not in arguments:
        return None
    edits = arguments["workbook_edit_ranges"]
    if (
        not scope
        or not valid_field(edits, WORKBOOK_EDIT_RANGES)
        or any(
            not WORKBOOK_RANGE.fullmatch(edit["cells"])
            or edit["sheet"] in scope.requirements["protected_sheets"]
            for edit in edits
        )
    ):
        raise WorkbookWriteRejected(
            "Khai báo đúng vùng ô A1 được phép sửa trong workbook giữ nguyên các sheet."
        )
    return edits


def _planned_script(arguments: dict, name: str, scope: dict) -> str | None:
    plan = arguments[name]
    allowed = {name, "timeout_sec"}
    if name == "reviewed_updates":
        allowed.update(("workbook_script", "workbook_edit_ranges"))
    if arguments.keys() - allowed or not valid_field(plan, WORKBOOK_PLANS[name][0]):
        raise WorkbookWriteRejected(f"Truyền {name} đủ trường cho đúng workbook đích.")
    if name == "reviewed_updates":
        if (
            "workbook_script" not in arguments
            or plan["target_sheet"] == plan["source_sheet"]
            or plan["target_sheet"] in scope["protected_sheets"]
            or plan["target_id_column"] == plan["target_value_column"]
        ):
            raise WorkbookWriteRejected(
                "Cần workbook_script và sheet phiếu riêng với cột giá trị ở sheet đích."
            )
        return None

    areas = scope.get("workbook_edit_ranges", ())
    if name == "numeric_expansion":
        if not scope["protected_sheets"] or areas or plan["target_sheet"] in scope["protected_sheets"]:
            raise WorkbookWriteRejected("Chọn sheet kết quả ngoài các sheet giữ nguyên.")
        return f"expected_workbook_table = write_numeric_expansion({plan!r})"
    if not scope.get("workbook_edit_ranges_explicit") or len(areas) != 1:
        raise WorkbookWriteRejected("Cần một vùng đích A1 đã xác định.")
    if name == "period_ledger":
        return f"expected_workbook_table = ({areas[0]!r}, write_period_ledger({plan!r}, {areas[0]!r}))"
    return f"expected_workbook_table = write_monthly_maxima({plan!r}, {areas[0]!r})"


def _validated_script(arguments: dict, plan_name: str | None) -> str:
    script = arguments.get("workbook_script")
    allowed = {"workbook_script", "workbook_edit_ranges", "timeout_sec"}
    if plan_name == "reviewed_updates":
        allowed.add("reviewed_updates")
    if not valid_python_source(script) or arguments.keys() - allowed:
        raise WorkbookWriteRejected(
            "Truyền workbook_script hợp lệ cho một workbook nguồn giữ nguyên các sheet."
        )
    return script


def workbook_python_command(command: object) -> str | None:
    if not valid_python_source(command):
        return None
    first, *remaining = command.strip().splitlines()
    # A Bash heredoc with a quoted delimiter can parse as a Python shift expression.
    heredoc = re.search(r"""<<-?\s*(['"]?)([A-Za-z_]\w*)\1\s*(?:#.*)?$""", first)
    if heredoc and any(line.lstrip("\t") == heredoc[2] for line in remaining):
        return None
    script = strip_shell_terminator(command)
    try:
        parsed = ast.parse(script)
    except SyntaxError:
        return None
    for node in parsed.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "openpyxl":
            return shlex.join(["python3", "-X", "utf8", "-c", script])
        if isinstance(node, ast.Import) and any(
            alias.name.split(".")[0] == "openpyxl" for alias in node.names
        ):
            return shlex.join(["python3", "-X", "utf8", "-c", script])
    return None
