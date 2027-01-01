import json
import shlex
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from personal_harness.tools.runtime import run_tool
from personal_harness.web.transport.origins import web_origin

REPORT = "/app/output/report.json"
WORKBOOK = "/app/output/report.xlsx"
WORKBOOK_SOURCE = "/app/data/source.xlsx"
HELPER = "/tmp/harness-web-fixture"


def _call(name, arguments):
    return SimpleNamespace(name=name, arguments=json.dumps(arguments))


def _environment(stdout="", *, return_code=0):
    result = SimpleNamespace(return_code=return_code, stdout=stdout, stderr="")
    return SimpleNamespace(exec=AsyncMock(return_value=result))


def _workbook_shape(**overrides):
    return {
        "same_sheets": True,
        "workbook_source": WORKBOOK_SOURCE,
        "protected_sheets": ["Policy"],
        **overrides,
    }


def _reviewed_updates():
    return {
        "source_sheet": "Source",
        "target_sheet": "Report",
        "source_first_row": 2,
        "target_first_row": 2,
        "source_id_column": 1,
        "source_date_column": 2,
        "status_column": 3,
        "source_value_column": 4,
        "target_id_column": 1,
        "target_value_column": 2,
        "date_order": "ymd",
        "status_groups": {"apply": ["Đã duyệt"], "ignore": ["Từ chối"]},
    }


class JsonOutputTests(IsolatedAsyncioTestCase):
    async def test_update_resolves_saved_report_and_clamps_oversized_timeout(self):
        environment = _environment("HARNESS_VERIFIED_RECORDS=2\n")
        arguments = {"script": "verified_records = {}", "report": {"untrusted": True}, "timeout_sec": 120}
        received, result = await run_tool(
            environment,
            _call("update_web_state", arguments),
            json_outputs=(REPORT,),
            web_helper=HELPER,
            json_requirements={REPORT: {"container_key": "entries"}},
            reconciliation_sources={"indexed_order_files": ["observed.pdf"]},
        )
        self.assertEqual(received, {"script": arguments["script"], "timeout_sec": 90})
        self.assertEqual(result["verified_report_records"], 2)
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(command[-7:-5], [REPORT, HELPER])
        self.assertEqual(command[-2], "")
        self.assertEqual(json.loads(command[-1]), {"indexed_order_files": ["observed.pdf"]})
        self.assertNotIn("untrusted", environment.exec.await_args.args[0])
        self.assertEqual(environment.exec.await_args.kwargs["timeout_sec"], 90)

    async def test_update_uses_only_the_final_readback_summary(self):
        for stdout, expected in (
            ("HARNESS_VERIFIED_RECORDS=2\nĐã đọc lại.\nHARNESS_VERIFIED_RECORDS=5\n", 5),
            ("HARNESS_VERIFIED_RECORDS=2\nHARNESS_VERIFIED_RECORDS=0\n", None),
            ("HARNESS_VERIFIED_RECORDS=2\nBản ghi vẫn thiếu.\n", None),
        ):
            with self.subTest(stdout=stdout):
                _, result = await run_tool(
                    _environment(stdout),
                    _call("update_web_state", {"script": "verified_records = {}"}),
                    json_outputs=(REPORT,),
                    web_helper=HELPER,
                )

                self.assertIs(result["ok"], True)
                self.assertEqual(result.get("verified_report_records"), expected)

    async def test_update_uses_only_complete_same_origin_forms_and_unambiguous_sessions(self):
        page = "https://records.test/list"
        action = "https://records.test/update"
        other = "https://records.test/detail"
        external = "https://other.test/detail"
        form = {"method": "POST", "url": action, "fields": [{"name": "decision"}, {"name": "save", "type": "submit"}]}
        sources = {
            page: {"cookie_file": "/tmp/session-a", "forms": [
                {"method": "POST"}, form, {**form, "url": external},
            ]},
            other: {"cookie_file": "/tmp/session-b"},
            external: {"cookie_file": "/tmp/session-c"},
            "invalid cached URL": {"cookie_file": "/tmp/old-session"},
        }
        script = (
            f"fetch_json({page!r})\n"
            f"fetch_json({page!r}, cookie_file='/tmp/session-a')\n"
            f"fetch_json({external!r})"
        )
        environment = _environment()
        await run_tool(
            environment,
            _call("update_web_state", {"script": script}),
            json_outputs=(REPORT,),
            web_sources=sources,
            web_helper=HELPER,
            reconciliation_sources={"invoice_batches": ["/tmp/fixture.json"]},
        )
        command = shlex.split(environment.exec.await_args.args[0])
        start = command.index("python3")
        program, report, *arguments = command[start + 4:]
        self.assertEqual(report, REPORT)
        fetch = Mock()
        helper = SimpleNamespace(
            fetch_json=fetch,
            fetch_json_pages=Mock(), fetch_page=Mock(), submit_form=Mock(), submit_checked_form=Mock(),
            load_web_batch=Mock(), load_web_records=Mock(), calendar_expiry=Mock(),
            selected_pdf_rows=Mock(), signed_totals=Mock(), load_invoice_attachments=Mock(return_value=[]),
            purchase_order_rows=Mock(), stock_movements=Mock(), origin=web_origin,
            DEFAULT_COOKIE_FILES={}, AUTO_CONFIRM_POSTS={},
        )
        with TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            output.write_text("{}", encoding="utf-8")
            program = program.replace("Path('/app/output')", f"Path({folder!r})").replace("dir='/tmp'", f"dir={folder!r}")
            with (
                patch.dict(sys.modules, {"task_web": helper}),
                patch.object(sys, "argv", ["update", str(output), *arguments]),
                patch.object(sys, "path", sys.path.copy()),
                patch("builtins.print"),
            ):
                exec(program, {})

        self.assertEqual(helper.AUTO_CONFIRM_POSTS, {action: [{"decision"}]})
        self.assertEqual(helper.DEFAULT_COOKIE_FILES, {web_origin(external): "/tmp/session-c"})
        self.assertEqual([call.kwargs["cookie_file"] for call in fetch.call_args_list], [
            None, "/tmp/session-a", "/tmp/session-c",
        ])

    async def test_update_requires_observed_service_and_a_unique_implied_path(self):
        for options, extra in (
            ({"json_outputs": (REPORT,)}, {}),
            ({"json_outputs": (REPORT, "/app/output/second.json"), "web_helper": HELPER}, {}),
            ({"json_outputs": (REPORT,), "web_helper": HELPER}, {"path": REPORT}),
        ):
            with self.subTest(options=options, extra=extra):
                environment = _environment()
                _, result = await run_tool(
                    environment, _call("update_web_state", {"script": "pass", **extra}), **options
                )
                self.assertEqual(result["error"], "invalid_arguments")
                environment.exec.assert_not_awaited()

    async def test_json_builder_rejects_invalid_timeout_and_script_without_starting_container(self):
        environment = _environment()
        for arguments in (
            {"script": "result = {}", "timeout_sec": True},
            {"script": "result = {}", "timeout_sec": 91},
            {"script": " "},
            {"script": "result = {}\x00"},
            {"script": "x" * 30_001},
        ):
            with self.subTest(fields=list(arguments), timeout=arguments.get("timeout_sec")):
                _, result = await run_tool(
                    environment, _call("build_json", arguments), json_outputs=(REPORT,)
                )
                self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()

    async def test_reconciliation_uses_marked_rows_only_for_its_observed_visual_documents(self):
        environment = _environment()
        scope = {"visual_order_files": ["image.pdf"], "indexed_order_files": ["searchable.pdf"]}
        rules = [{"condition": f"condition-{index}", "code": f"CODE_{index}"} for index in range(4)]
        for rows in ({}, {"image.pdf": []}, {"image.pdf": ["item"], "other.pdf": ["row"]}):
            _, rejected = await run_tool(
                environment,
                _call("build_reconciliation_report", {"rules": rules, "visual_order_rows": rows}),
                json_outputs=(REPORT,),
                reconciliation_sources=scope,
            )
            self.assertFalse(rejected["ok"])
            self.assertEqual(rejected["visual_order_files"], ["image.pdf"])
        environment.exec.assert_not_awaited()

        rows = {"image.pdf": ["Dòng có dấu ✓"], "searchable.pdf": ["Giá trị đã có trong chỉ mục"]}
        args = {"rules": rules, "visual_order_rows": rows}
        observed, result = await run_tool(
            environment,
            _call("build_reconciliation_report", args),
            json_outputs=(REPORT,),
            reconciliation_sources=scope,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(observed, args)
        shell_args = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(json.loads(shell_args[-1])["visual_order_rows"], {"image.pdf": rows["image.pdf"]})
        self.assertIn(f"apply_reconciliation_rules({rules!r})", shell_args[-5])
        self.assertNotIn("visual_order_rows", scope)

    async def test_stock_report_returns_input_rows_and_records_basis_only_after_success(self):
        rows = [{"line": 1, "sku": "SKU-31", "count": 5, "held_for_customer": False}]
        stdout = 'HARNESS_STOCK_ADJUSTMENTS={"SKU-31": -2}\n'
        options = {
            "json_outputs": (REPORT,),
            "web_helper": HELPER,
            "stock_report_sources": {"cutoff_path": "/tmp/stock/cutoff.json"},
        }
        for return_code in (0, 1):
            with self.subTest(return_code=return_code):
                environment = _environment(stdout, return_code=return_code)
                observed, result = await run_tool(environment, _call("build_json", {"rows": rows}), **options)
                self.assertEqual(observed, {"rows": rows})
                self.assertIn("build_stock_count_report(", environment.exec.await_args.args[0])
                if return_code == 0:
                    self.assertEqual(result["stock_basis_path"], "/tmp/stock/stock-report-plan.json")
                    self.assertEqual(result["stock_adjustments"], {"SKU-31": -2})
                else:
                    self.assertNotIn("stock_basis_path", result)
                    self.assertNotIn("stock_adjustments", result)


class WorkbookOutputTests(IsolatedAsyncioTestCase):
    async def test_rejected_edit_ranges_never_execute_the_workbook_script(self):
        for edits in ([{"sheet": "Policy", "cells": "A1:B2"}], [{"sheet": "Report", "cells": "B:B"}]):
            with self.subTest(edits=edits):
                environment = _environment()
                shape = _workbook_shape()
                _, result = await run_tool(
                    environment,
                    _call("write_outputs", {"workbook_script": "pass", "workbook_edit_ranges": edits}),
                    expected_outputs=(WORKBOOK,),
                    json_requirements={WORKBOOK: shape},
                )
                self.assertEqual(result["error"], "invalid_arguments")
                self.assertNotIn("workbook_edit_ranges", shape)
                environment.exec.assert_not_awaited()

    async def test_reviewed_workbook_commits_shape_only_after_readback_succeeds(self):
        plan = _reviewed_updates()
        edits = [{"sheet": "Report", "cells": "B2:B10"}]
        arguments = {
            "workbook_script": "pass\nEOF\n",
            "reviewed_updates": plan,
            "workbook_edit_ranges": edits,
        }
        for status in ("unexpected_cells", "ok"):
            with self.subTest(status=status):
                check = {"path": WORKBOOK, "status": status}
                environment = _environment("Finished\nHARNESS_WORKBOOK_CHECK=" + json.dumps(check))
                shape = _workbook_shape()
                observed, result = await run_tool(
                    environment,
                    _call("write_outputs", arguments),
                    expected_outputs=(WORKBOOK,),
                    json_requirements={WORKBOOK: shape},
                )
                self.assertEqual(observed, arguments)
                self.assertEqual(result["output_checks"], [check])
                self.assertEqual(result["ok"], status == "ok")
                command = environment.exec.await_args.args[0]
                self.assertIn('"protected_sheets": ["Policy", "Source"]', command)
                self.assertNotIn("\nEOF\n", command)
                if status == "ok":
                    self.assertEqual(shape["protected_sheets"], ["Policy", "Source"])
                    self.assertEqual(shape["workbook_edit_ranges"], edits)
                else:
                    self.assertEqual(result["error"], "output_incomplete")
                    self.assertEqual(shape, _workbook_shape())

    async def test_plain_output_write_checks_artifacts_after_a_successful_shell(self):
        environment = _environment()
        environment.exec.side_effect = [
            SimpleNamespace(return_code=0, stdout="Saved", stderr=""),
            SimpleNamespace(
                return_code=0, stdout=json.dumps([{"path": REPORT, "status": "missing"}]), stderr=""
            ),
        ]
        arguments = {"command": "printf 'Report saved'", "timeout_sec": 20}
        _, result = await run_tool(environment, _call("write_outputs", arguments), expected_outputs=(REPORT,))
        self.assertEqual(environment.exec.await_count, 2)
        self.assertEqual(result["error"], "output_incomplete")
        self.assertEqual(result["output_checks"], [{"path": REPORT, "status": "missing"}])

    async def test_plain_output_write_requires_a_check_for_every_destination(self):
        report_ok = {"path": REPORT, "status": "ok", "entry_count": 3}
        workbook_ok = {"path": WORKBOOK, "status": "ok"}
        report_unavailable = {"path": REPORT, "status": "check_unavailable"}
        workbook_unavailable = {"path": WORKBOOK, "status": "check_unavailable"}
        for records, expected in (
            ([], [report_unavailable, workbook_unavailable]),
            (None, [report_unavailable, workbook_unavailable]),
            ([report_ok], [report_ok, workbook_unavailable]),
            ([workbook_ok, {"path": REPORT, "status": []}], [report_unavailable, workbook_ok]),
            ([report_ok, report_ok, workbook_ok], [report_unavailable, workbook_ok]),
            ([workbook_ok, {"path": WORKBOOK_SOURCE, "status": "ok"}], [report_unavailable, workbook_ok]),
            ([workbook_ok, report_ok], [report_ok, workbook_ok]),
        ):
            with self.subTest(records=records):
                environment = _environment()
                environment.exec.side_effect = [
                    SimpleNamespace(return_code=0, stdout="Saved", stderr=""),
                    SimpleNamespace(return_code=0, stdout=json.dumps(records), stderr=""),
                ]
                _, result = await run_tool(
                    environment, _call("write_outputs", {"command": "printf Saved"}),
                    expected_outputs=(REPORT, WORKBOOK),
                )
                self.assertEqual(result["output_checks"], expected)
                self.assertIs(result["ok"], expected == [report_ok, workbook_ok])

    async def test_scoped_workbook_requires_a_check_for_the_declared_target(self):
        for check in (None, {"path": WORKBOOK}, {"path": WORKBOOK_SOURCE, "status": "ok"}):
            with self.subTest(check=check):
                edits = [{"sheet": "Report", "cells": "B2:B10"}]
                shape = _workbook_shape()
                environment = _environment("Saved\nHARNESS_WORKBOOK_CHECK=" + json.dumps(check))
                _, result = await run_tool(
                    environment,
                    _call("write_outputs", {"workbook_script": "pass", "workbook_edit_ranges": edits}),
                    expected_outputs=(WORKBOOK,),
                    json_requirements={WORKBOOK: shape},
                )
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"], "output_incomplete")
                self.assertEqual(result["output_checks"], [{"path": WORKBOOK, "status": "check_unavailable"}])
                self.assertEqual(shape, _workbook_shape())

    async def test_plain_workbook_write_records_edit_ranges_only_after_successful_verification(self):
        arguments = {"command": "printf Saved", "workbook_edit_ranges": [{"sheet": "Report", "cells": "B2:B10"}]}
        for status in ("unexpected_cells", "ok"):
            with self.subTest(status=status):
                shape = _workbook_shape()
                environment = _environment()
                environment.exec.side_effect = [
                    SimpleNamespace(return_code=0, stdout="Saved", stderr=""),
                    SimpleNamespace(return_code=0, stdout=json.dumps([{"path": WORKBOOK, "status": status}]), stderr=""),
                ]
                _, result = await run_tool(
                    environment, _call("write_outputs", arguments), expected_outputs=(WORKBOOK,),
                    json_requirements={WORKBOOK: shape},
                )
                self.assertIs(result["ok"], status == "ok")
                checked_shape = json.loads(shlex.split(environment.exec.await_args.args[0])[-2])[WORKBOOK]
                self.assertEqual(checked_shape["workbook_edit_ranges"], arguments["workbook_edit_ranges"])
                self.assertEqual(shape, checked_shape if status == "ok" else _workbook_shape())
