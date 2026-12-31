"""Validate and execute requests that write task output artifacts."""

import ast
import json
import re
import shlex
from pathlib import PurePosixPath

from personal_harness.spreadsheets.programs.scoped_edits import WRITE_SCOPED_WORKBOOK
from personal_harness.spreadsheets.tool_schemas import WORKBOOK_PLANS
from personal_harness.tools.context import ToolRequest
from personal_harness.tools.output.programs.json_output import (
    BUILD_JSON,
    UPDATE_WEB_STATE,
)
from personal_harness.web.transport.tool_schemas import STOCK_REPORT_ROWS

from ..files import valid_field
from ..shell import DEFAULT_SHELL_TIMEOUT_SECONDS, ShellCapture, run_shell
from .checks import check_outputs
from .requirements import WORKBOOK_EDIT_RANGES, WORKBOOK_RANGE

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


def strip_shell_terminator(script):
    body, separator, last_line = script.rstrip().rpartition("\n")
    if not separator or last_line != "EOF":
        return script
    try:
        tree = ast.parse(script)
    except SyntaxError:
        return script
    last = tree.body[-1]
    if (
        isinstance(last, ast.Expr)
        and isinstance(last.value, ast.Name)
        and last.value.id == "EOF"
        and sum(isinstance(node, ast.Name) and node.id == "EOF" for node in ast.walk(tree)) == 1
    ):
        return body + "\n"
    return script


def workbook_python_command(command):
    if not isinstance(command, str) or not command.strip() or len(command) > 30_000 or "\x00" in command:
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
    command = shlex.join(["python3", "-X", "utf8", "-c", SAVE_IMAGE_TEXT, json.dumps(sources)])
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


async def write_outputs(request: ToolRequest):
    environment = request.environment
    arguments = request.arguments
    expected_outputs = request.context.outputs.expected_paths
    json_requirements = request.context.outputs.requirements
    web_helper = request.context.web.helper
    stock_write_scope = request.context.web.writes.stock_scope
    uses_workbook_script = "workbook_script" in arguments
    scoped_workbooks = [
        (path, shape)
        for path, shape in (json_requirements or {}).items()
        if path in expected_outputs
        and isinstance(shape, dict)
        and shape.get("same_sheets")
        and shape.get("workbook_source")
    ]
    workbook_target = scoped_workbooks[0] if len(expected_outputs) == len(scoped_workbooks) == 1 else None
    workbook_plan = next((name for name in WORKBOOK_PLANS if name in arguments), None)
    reviewed_updates = workbook_plan == "reviewed_updates"
    if workbook_plan:
        plan = arguments[workbook_plan]
        allowed = {workbook_plan, "timeout_sec"}
        if reviewed_updates:
            allowed.update(("workbook_script", "workbook_edit_ranges"))
        if (
            not workbook_target
            or set(arguments) - allowed
            or not valid_field(plan, WORKBOOK_PLANS[workbook_plan][0])
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": f"Truyền {workbook_plan} đủ trường cho đúng workbook đích.",
            }
        scope = workbook_target[1]
        areas = scope.get("workbook_edit_ranges", ())
        if reviewed_updates:
            if (
                not uses_workbook_script
                or plan["target_sheet"] == plan["source_sheet"]
                or plan["target_sheet"] in scope["protected_sheets"]
                or plan["target_id_column"] == plan["target_value_column"]
            ):
                return arguments, {
                    "ok": False,
                    "error": "invalid_arguments",
                    "message": "Cần workbook_script và sheet phiếu riêng với cột giá trị ở sheet đích.",
                }
        elif workbook_plan == "numeric_expansion":
            if not scope["protected_sheets"] or areas or plan["target_sheet"] in scope["protected_sheets"]:
                return arguments, {
                    "ok": False,
                    "error": "invalid_arguments",
                    "message": "Chọn sheet kết quả ngoài các sheet giữ nguyên.",
                }
            script = f"expected_workbook_table = write_numeric_expansion({plan!r})"
        elif not scope.get("workbook_edit_ranges_explicit") or len(areas) != 1:
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Cần một vùng đích A1 đã xác định.",
            }
        elif workbook_plan == "period_ledger":
            script = f"expected_workbook_table = ({areas[0]!r}, write_period_ledger({plan!r}, {areas[0]!r}))"
        else:
            script = f"expected_workbook_table = write_monthly_maxima({plan!r}, {areas[0]!r})"
    if "workbook_edit_ranges" in arguments:
        edits = arguments["workbook_edit_ranges"]
        if (
            not workbook_target
            or not valid_field(edits, WORKBOOK_EDIT_RANGES)
            or any(
                not WORKBOOK_RANGE.fullmatch(edit["cells"])
                or edit["sheet"] in workbook_target[1]["protected_sheets"]
                for edit in edits
            )
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Khai báo đúng vùng ô A1 được phép sửa trong workbook giữ nguyên các sheet.",
            }
    if uses_workbook_script:
        script = arguments["workbook_script"]
        allowed = {"workbook_script", "workbook_edit_ranges", "timeout_sec"}
        if reviewed_updates:
            allowed.add("reviewed_updates")
        if (
            not workbook_target
            or not isinstance(script, str)
            or not script.strip()
            or len(script) > 30_000
            or "\x00" in script
            or set(arguments) - allowed
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Truyền workbook_script hợp lệ cho một workbook nguồn giữ nguyên các sheet.",
            }
    if uses_workbook_script or workbook_plan:
        shape = dict(workbook_target[1])
        if reviewed_updates:
            shape["protected_sheets"] = list(
                dict.fromkeys([*shape["protected_sheets"], plan["source_sheet"]])
            )
        if "workbook_edit_ranges" in arguments and not shape.get("workbook_edit_ranges_explicit"):
            shape["workbook_edit_ranges"] = edits
        command_args = [
            "python3",
            "-X",
            "utf8",
            "-c",
            WRITE_SCOPED_WORKBOOK,
            workbook_target[0],
            json.dumps(shape),
            strip_shell_terminator(script),
        ]
        if reviewed_updates:
            command_args.append(json.dumps(plan))
        command = shlex.join(command_args)
        result = await run_shell(
            environment,
            {"command": command, "timeout_sec": arguments.get("timeout_sec", DEFAULT_SHELL_TIMEOUT_SECONDS)},
            capture=ShellCapture.SCOPED_WORKBOOK,
        )
        if result["ok"]:
            check = result.pop(
                "workbook_check",
                {"path": workbook_target[0], "status": "check_unavailable"},
            )
            result["output_checks"] = [check]
            if check["status"] == "ok":
                workbook_target[1].update(shape)
            else:
                result.update(
                    ok=False,
                    error="output_incomplete",
                    message="Sửa phạm vi hoặc nội dung workbook rồi chạy lại script.",
                )
        return arguments, result
    if "workbook_edit_ranges" in arguments and not workbook_target[1].get("workbook_edit_ranges_explicit"):
        workbook_target[1]["workbook_edit_ranges"] = edits
    command_options = {key: value for key, value in arguments.items() if key != "workbook_edit_ranges"}
    if workbook_target and (python_command := workbook_python_command(command_options.get("command"))):
        command_options["command"] = python_command
    result = await run_shell(
        environment,
        command_options,
        capture=ShellCapture.SAVED_SHELL,
        web_helper=web_helper,
        stock_write_scope=stock_write_scope,
    )
    if result["ok"]:
        output_checks = await check_outputs(environment, expected_outputs, json_requirements)
        result["output_checks"] = output_checks
        if any(entry["status"] != "ok" for entry in output_checks):
            result.update(
                ok=False,
                error="output_incomplete",
                message="Đọc kiểm tra từng tệp đích và sửa nguyên nhân, kể cả các ô đổi ngoài phạm vi.",
            )
    return arguments, result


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


async def run_json_output(request: ToolRequest):
    environment = request.environment
    name = request.name
    arguments = request.arguments
    json_outputs = request.context.outputs.json_paths
    json_requirements = request.context.outputs.requirements
    web = request.context.web
    web_helper = web.helper
    web_sources = web.sources
    web_plan_path = web.writes.plan_path
    reconciliation_sources = web.writes.reconciliation_sources
    stock_write_scope = web.writes.stock_scope
    stock_report_sources = web.writes.stock_report_sources
    receipt_rejections = web.writes.receipt_rejections
    updating = name == "update_web_state"
    using_rules = name == "build_reconciliation_report"
    stock_basis = None
    if name == "build_json" and stock_report_sources and "rows" in arguments:
        if arguments.keys() != {"rows"} or not valid_field(arguments["rows"], STOCK_REPORT_ROWS):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Chép mỗi dòng với số thứ tự, mã, số đếm và có giữ hộ hay không.",
            }
        stock_basis = str(
            PurePosixPath(stock_report_sources["cutoff_path"]).with_name("stock-report-plan.json")
        )
        stock_script = (
            "import json\nimport tempfile\nfrom pathlib import Path\nfrom task_web import build_stock_count_report\n"
            f"result = build_stock_count_report({arguments['rows']!r}, {stock_report_sources!r})\n"
            f"basis = Path({stock_basis!r})\n"
            "with tempfile.TemporaryDirectory(dir=basis.parent) as directory:\n"
            "    temporary = Path(directory) / basis.name\n"
            '    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")\n'
            "    temporary.replace(basis)\n"
            "print('HARNESS_STOCK_ADJUSTMENTS=' + json.dumps({"
            "entry['ma_hang']: entry['so_luong'] for entry in result['dieu_chinh']}, ensure_ascii=False))\n"
        )
        arguments = {**arguments, "script": stock_script}
    if using_rules:
        rules = arguments.get("rules")
        if (
            arguments.keys() - {"rules", "visual_order_rows"}
            or not isinstance(rules, list)
            or len(rules) != 4
            or any(
                not isinstance(rule, dict)
                or rule.keys() != {"condition", "code"}
                or any(not isinstance(value, str) or not 1 <= len(value) <= 80 for value in rule.values())
                for rule in rules
            )
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Cần bốn điều kiện và mã đúng quy chế.",
            }
        sources = reconciliation_sources or {}
        visual_orders = set(sources.get("visual_order_files", ()))
        indexed_orders = set(sources.get("indexed_order_files", ()))
        submitted_rows = arguments.get("visual_order_rows", {})
        if (
            not isinstance(submitted_rows, dict)
            or not visual_orders <= submitted_rows.keys()
            or submitted_rows.keys() - (visual_orders | indexed_orders)
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Chép các dòng có dấu ✓ cho đúng các PDF được yêu cầu.",
                "visual_order_files": sorted(visual_orders),
            }
        visual_rows = {name: rows for name, rows in submitted_rows.items() if name in visual_orders}
        if any(
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 32
            or any(not isinstance(row, str) or not 1 <= len(row.strip()) <= 240 for row in rows)
            for rows in visual_rows.values()
        ):
            return arguments, {
                "ok": False,
                "error": "invalid_arguments",
                "message": "Thiếu dòng có dấu ✓ hoặc bản chép sai định dạng.",
                "visual_order_files": sorted(visual_orders),
            }
        if visual_rows:
            reconciliation_sources = {**sources, "visual_order_rows": visual_rows}
    if updating and (not web_helper or len(json_outputs) != 1 or "path" in arguments):
        return arguments, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Cần báo cáo JSON duy nhất đã lưu và nguồn ứng dụng đã đọc.",
        }
    if updating and "report" in arguments:
        # Some completions pass the preloaded variable as a tool argument.
        # The validated file in the container is the only source for it.
        arguments = {key: value for key, value in arguments.items() if key != "report"}
    path = arguments.get("path", json_outputs[0] if len(json_outputs) == 1 else None)
    script = (
        'if "apply_reconciliation_rules" not in globals():\n'
        '    evidence = globals().get("source_data", {})\n'
        '    raise ValueError(evidence.get("facts_error") or evidence.get("stock_totals_error") '
        'or "Chưa đủ dữ liệu nguồn đã ghép để lập báo cáo.")\n'
        f"result = apply_reconciliation_rules({rules!r})"
        if using_rules
        else arguments.get("script")
    )
    seconds = arguments.get("timeout_sec", 90)
    if updating and type(seconds) is int and seconds > 90:
        seconds = 90
        arguments = {**arguments, "timeout_sec": seconds}
    if (
        path not in json_outputs
        or not isinstance(script, str)
        or not script.strip()
        or len(script) > 30_000
        or "\x00" in script
        or not using_rules
        and set(arguments) - ({"rows"} if stock_basis else set()) - {"path", "script", "timeout_sec"}
    ):
        return arguments, {
            "ok": False,
            "error": "invalid_arguments",
            "message": (
                "Truyền script Python. Biến report được đọc từ tệp đã lưu trước khi chạy."
                if updating
                else f"Cần script hợp lệ gán biến result cho tệp đích trong {list(json_outputs)}."
            ),
        }
    if type(seconds) is not int or not 1 <= seconds <= 90:
        return arguments, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "timeout_sec phải từ 1 đến 90.",
        }
    keys = (json_requirements or {}).get(path, ())
    program = UPDATE_WEB_STATE if updating else BUILD_JSON
    python_source = strip_shell_terminator(script)
    removed_terminator = python_source != script
    if name == "build_json" and receipt_rejections and web_helper:
        python_source += (
            "\nfrom task_web import merge_receipt_rejections\n"
            f"result = merge_receipt_rejections(result, {receipt_rejections!r})\n"
        )
    command_args = [
        "python3",
        "-X",
        "utf8",
        "-c",
        program,
        path,
        web_helper,
        python_source,
        json.dumps(web_sources or {}),
        json.dumps(keys),
    ]
    if web_plan_path or reconciliation_sources:
        command_args.append(web_plan_path or "")
    if reconciliation_sources:
        command_args.append(json.dumps(reconciliation_sources))
    command = shlex.join(command_args)
    result = await run_shell(
        environment,
        {"command": command, "timeout_sec": seconds},
        capture=ShellCapture.SAVED_PYTHON,
        stock_write_scope=stock_write_scope,
    )
    if stock_basis:
        arguments.pop("script")
        if result.get("ok"):
            result["stock_basis_path"] = stock_basis
            if match := re.search(
                r"^HARNESS_STOCK_ADJUSTMENTS=(\{[^\n]*\})$",
                result.get("stdout", ""),
                re.MULTILINE,
            ):
                result["stock_adjustments"] = json.loads(match[1])
    if removed_terminator:
        result["removed_shell_terminator"] = True
    if (
        updating
        and result.get("ok")
        and (
            match := re.search(
                r"^HARNESS_VERIFIED_RECORDS=([1-9]\d*)$", result.get("stdout", ""), re.MULTILINE
            )
        )
    ):
        result["verified_report_records"] = int(match[1])
    return arguments, result
