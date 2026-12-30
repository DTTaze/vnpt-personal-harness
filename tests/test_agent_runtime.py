import asyncio
import base64
import errno
import json
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from harbor.models.agent.context import AgentContext
from openai import APITimeoutError, RateLimitError

from personal_harness.container_reader import exec_in_container
from personal_harness.desktop_progress import (
    decision_panel, invalid_decision_control, observed_x11_option_commit, rejected_document_marks,
    required_document_field, uses_decision_panel,
)
from personal_harness.file_tools import run_file_tool
from personal_harness.minimal_harness import (MinimalAgent, align_wall_deadline, bounded_messages, compact_prefetched_inbox,
                                              declared_mail_labels, initial_reads, invalid_receipt_order_code,
                                              inventory_count_window, ledger_reference_rule,
                                              named_web_links,
                                              needs_web_plan, observed_post_forms, pending_report_scope,
                                              observed_mail_table, reads_web_attachments, reconciliation_api_reads,
                                              receipt_api_routes, receipt_api_script, receipt_discrepancy_codes,
                                              receipt_refusal_codes, receipt_report_script, remember_saved_delivery_receipt,
                                              reconciliation_listing_reads,
                                              remember_web_batch, requested_inbox_day,
                                              saved_web_sources, solving_messages, verified_receipt_confirmation,
                                              watch_wall_deadline, web_ocr_visual_source)
from personal_harness.tool_runtime import (BUILD_JSON, CHECK_OUTPUTS, JSON_OUTPUT_CHECK, RECONCILIATION_FACTS, UPDATE_WEB_STATE,
                                           WEB_WRITE_ENTRYPOINT, WRITE_SCOPED_WORKBOOK, document_package_catalog, json_output_requirements,
                                           json_tool_for, output_directories, output_paths, package_output_path,
                                           package_report_code_fields, reconciliation_rules_tool,
                                           run_shell, run_tool, workbook_output_requirements, workbook_python_command)
from personal_harness.trajectory import record_usage, redact_secrets, write_trajectory
from personal_harness.web_reader import WEB_READER_PROGRAM


class ToolRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_receipt_image_coordinates_apply_only_to_requested_full_frames(self):
        path = '/app/files/slip.png'
        cases = (
            ({'path': path}, True, {'path': path, 'coordinates': True}),
            ({'path': path, 'region': [25, 75, 250, 40]}, True, {'path': path, 'region': [25, 75, 250, 40]}),
            ({'path': path, 'section': 'upper'}, True, {'path': path, 'section': 'upper'}),
            ({'path': path, 'coordinates': False}, True, {'path': path, 'coordinates': False}),
            ({'path': path}, False, {'path': path}),
        )
        for arguments, include_rulers, expected in cases:
            with self.subTest(arguments=arguments, include_rulers=include_rulers):
                function = SimpleNamespace(name='view_image', arguments=json.dumps(arguments))
                with patch('personal_harness.tool_runtime.run_file_tool', AsyncMock(return_value='{"ok":true}')) as read:
                    used, result = await run_tool(None, function, receipt_image_coordinates=include_rulers)
                read.assert_awaited_once_with(None, 'view_image', expected)
                self.assertEqual(used, expected)
                self.assertTrue(result['ok'])

    def test_receipt_confirmation_matches_the_observed_order_whole_preview_and_policy_code(self):
        action = 'https://inventory.test/receive'
        source = 'https://inventory.test/order?number=ORD-98'
        submitted = {'page_url': source, 'form_url': action, 'fields': {'ghi_chu': 'Nhãn  lô'}}
        form = {'page_url': source, 'form_url': action, 'fields': {'so_phieu_giao': 'SLIP-X', 'kho_nhap': 'ZONE-17',
                                                                 'nhap_G-7': '14'}}
        plans = {('ORD-98', 'SLIP-X'): {'form_arguments': form}}
        rows = [['Số chứng từ', 'ORD-98'], ['Kho nhập', 'ZONE-17'], ['Số phiếu giao hàng', 'SLIP-X'],
                ['Số lượng nhập G-7', '14'], ['Ghi chú', 'Nhãn lô']]
        confirmation = {'page_url': action, 'form_url': action, 'captured_page': '/tmp/web-response-abc.json',
                        'fields': {}, 'preview': [rows]}
        selected = verified_receipt_confirmation(confirmation, submitted, plans)
        self.assertEqual(selected, {key: value for key, value in confirmation.items() if key != 'preview'})
        alternate = {('ORD-98', 'SLIP-X'): {'form_arguments': {**form, 'fields': {
            'delivery_ref': 'SLIP-X', 'warehouse_id': 'ZONE-17', 'qty_G-7': '14',
        }}}}
        self.assertEqual(verified_receipt_confirmation(confirmation, {**submitted, 'fields': {'note': 'Nhãn  lô'}}, alternate),
                         selected)
        changed = {**confirmation, 'preview': [[*rows[:3], ['Số lượng nhập G-7', '15'], rows[4]]]}
        self.assertIsNone(verified_receipt_confirmation(changed, submitted, plans))
        self.assertIsNone(verified_receipt_confirmation({**confirmation, 'page_url': source}, submitted, plans))
        self.assertIsNone(verified_receipt_confirmation(confirmation, submitted, {}))
        source = {'tool': 'read_document', 'result': {'lines': [
            'Đơn mua ghi trên phiếu không có trên phần mềm, đã hủy hoặc đã đóng: mã',
            'ORDER_NO_LONGER_VALID.',
        ]}}
        self.assertEqual(invalid_receipt_order_code([source]), 'ORDER_NO_LONGER_VALID')

    def test_delivery_report_needs_complete_sources_and_current_saved_rows(self):
        policy = {'tool': 'read_document', 'result': {'lines': [
            'DAMAGE: dòng có hàng hỏng; ghi số lượng.', 'OVER: Số đạt lớn hơn còn phải giao.',
            'SHORT: Số nhập nhỏ hơn', 'Còn phải giao; ghi số lượng.',
        ]}}
        codes = receipt_discrepancy_codes([policy])
        self.assertEqual(codes, {'damaged': 'DAMAGE', 'excess': 'OVER', 'shortage': 'SHORT'})
        order = 'https://inventory.test/orders/O-42'
        note = 'https://inventory.test/receipts/R-11'
        image = '/app/files/recording-16.png'
        sku = 'SKU-A'
        key = ('O-42', 'D-32')
        plans = {key: {'order': key[0], 'delivery': key[1], 'image': image, 'page_url': order,
                       'lines': {sku: {'to_receive': 4, 'damaged': 2, 'excess': 0, 'shortage': 3, 'value': 80}},
                       'total_value': 80}}
        writes = {'total': 1}
        result = {'ok': True, 'url': note, 'captured_page': '/tmp/capture.json', 'http_write_responses': writes,
                  'text': 'Loại: Nhập kho · Chứng từ gốc: D-32 Ghi chú: Đơn mua: O-42',
                  'forms': [{'method': 'POST', 'submit_labels': ['Hủy phiếu nhập']}],
                  'tables': [{'headers': ['Mã hàng', 'Số lượng'], 'row_count': 1, 'sample_rows': [[sku, '4']]}]}
        saved = {}
        remember_saved_delivery_receipt('submit_web_form', result, plans, saved)
        self.assertEqual(saved, {key: (note, {sku: 4})})
        closed = {'ok': True, 'url': order, 'text': 'Trạng thái: Đã đóng', 'http_write_responses': writes}
        remember_saved_delivery_receipt('submit_web_form', closed, plans, saved)
        self.assertTrue(receipt_report_script({image}, plans, {}, saved, codes, {}))
        self.assertIsNone(receipt_report_script({image, '/app/files/unread.png'}, plans, {}, saved, codes, {}))
        truncated = {**result, 'tables': [{**result['tables'][0], 'row_count': 2}]}
        remember_saved_delivery_receipt('submit_web_form', truncated, plans, saved)
        self.assertEqual(saved, {})
        remember_saved_delivery_receipt('submit_web_form', {'http_write_responses': {'total': 2},
                                        'receipt_confirmation_result': result}, plans, saved)
        self.assertTrue(saved)
        remember_saved_delivery_receipt('submit_web_form', {'ok': True, 'url': note, 'text': 'Loại: Hủy nhập',
                                        'http_write_responses': writes}, plans, saved)
        self.assertIsNone(receipt_report_script({image}, plans, {}, saved, codes, {}))

    def test_api_receipt_batch_requires_the_observed_ui_action_and_a_reason_for_each_refusal(self):
        reader = {}
        exec(WEB_READER_PROGRAM, reader)
        source = '''function api(path, body) {
            const options = {};
            if (body !== undefined) { options.method = "POST"; options.body = JSON.stringify(body); }
            return fetch(path, options);
        }
        dialog("Lập phiếu nhập kho", [{name: "deliveryNote"}, {name: "warehouseId"}, {name: "note"}], "Lập phiếu",
            v => api(`/ops/orders/${encodeURIComponent(order.id)}/receive`,
                     {warehouseId: v.warehouseId, deliveryNote: v.deliveryNote, note: v.note, lines}));'''
        base = 'https://inventory.test'
        page = {'url': base + '/home', 'script_files': [{'url': base + '/app.js',
                                                       'actions': reader['javascript_actions'](source)}]}
        routes = receipt_api_routes([page])
        self.assertEqual(routes, {(base + '/ops/orders/', '/receive')})
        policy = {'tool': 'read_document', 'result': {'lines': [
            'Nhà cung cấp ghi trên phiếu giao khác nhà cung cấp của đơn mua: mã VENDOR_MISMATCH.',
        ]}}
        refusals = receipt_refusal_codes([policy])
        self.assertEqual(refusals['supplier_mismatch'], 'VENDOR_MISMATCH')
        order, delivery = 'O-8', 'D-42'
        captured = {'order': order, 'delivery': delivery, 'image': '/app/files/001.png',
                    'page_url': base + '/ops/orders/O-8', 'api_order': {'warehouse': 'A'}}
        denied = {'delivery': 'D-60', 'image': '/app/files/002.png', 'reason': 'supplier_mismatch'}
        sources = {captured['image'], denied['image']}
        plans = {(order, delivery): captured}
        rejected = {('O-9', denied['delivery']): denied}
        codes = {'damaged': 'DAMAGE', 'excess': 'OVER', 'shortage': 'SHORT'}
        script = receipt_api_script(sources, plans, rejected, codes, refusals, routes, '/app/.session')
        self.assertIn(base + '/ops/orders/O-8/receive', script)
        self.assertIn('VENDOR_MISMATCH', script)
        self.assertIsNone(receipt_api_script(sources, plans, rejected, codes, {}, routes, '/app/.session'))
        self.assertIsNone(receipt_api_script(sources, plans, rejected, codes, refusals, set(), '/app/.session'))

    def test_trajectory_retries_a_transient_windows_sharing_error(self):
        path = MagicMock()
        replace = path.with_suffix.return_value.replace
        locked = PermissionError("busy")
        locked.winerror = 5
        replace.side_effect = [locked, None]
        with patch("personal_harness.trajectory.time.sleep") as sleep:
            write_trajectory(path, {"steps": []}, AgentContext(), "secret")
        self.assertEqual(replace.call_count, 2)
        sleep.assert_called_once_with(0.01)
        replace.side_effect = PermissionError("unrelated")
        with self.assertRaises(PermissionError):
            write_trajectory(path, {"steps": []}, AgentContext(), "secret")
    def test_tree_destinations_and_nested_json_examples(self):
        report = "/app/output/summary.json"
        prompt = (
            "Ghi `/app/output/archive/<relative path>/...`, `/app/output/archive/` "
            "và `/app/output/export/`.\n\n"
            f"Ghi `{report}`\n\n"
            '```json\n{"rows":[{"kind":["a" | "b", ...]}, ...], "ids":{"x...": <number>, ...}}\n```'
        )
        self.assertEqual(output_paths(prompt), [report])
        self.assertEqual(output_directories(prompt), ["/app/output/archive/", "/app/output/export/"])
        self.assertEqual(output_directories("`/app/output/../bad/` `/app/output/`"), [])
        self.assertEqual(json_output_requirements(prompt, [report]), {})
        self.assertEqual(json_output_requirements(prompt, [report], allow_examples=True),
                         {report: ("rows", "ids")})

    def test_saved_json_alone_does_not_confirm_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "export"
            report = Path(tmp) / "summary.json"
            report.write_text('{"count": 1}', encoding="utf-8")
            args = ["check", json.dumps({str(report): ["count"]}), str(report), str(folder) + "/"]
            for status in ("missing_directory", "empty_directory", "ok"):
                if status == "empty_directory":
                    folder.mkdir()
                if status == "ok":
                    (folder / "record").write_bytes(b"data")
                with patch.object(sys, "argv", args), patch("builtins.print") as printed:
                    exec(CHECK_OUTPUTS, {})
                self.assertEqual([r["status"] for r in json.loads(printed.call_args.args[0])], ["ok", status])
            nested = folder / folder.name
            nested.mkdir()
            (folder / "record").rename(nested / "record")
            with patch.object(sys, "argv", args), patch("builtins.print") as printed:
                exec(CHECK_OUTPUTS, {})
            self.assertEqual(json.loads(printed.call_args.args[0])[1]["status"], "possible_repeated_directory")

    def test_workbook_copy_checks_sheet_order_and_protected_cells_from_the_source(self):
        try:
            from openpyxl import Workbook, load_workbook
        except ImportError:
            self.skipTest("Workbook fixture requires the local evaluator's openpyxl dependency.")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input" / "monthly.xlsx"
            output = root / "output" / source.name
            source.parent.mkdir()
            output.parent.mkdir()
            instruction = "Chỉ đổi bảng tổng hợp. Không đổi sheet `Giao dịch` và không thêm sheet."
            sources = [source.as_posix()]
            requirements = workbook_output_requirements(instruction, [output.as_posix()], sources)
            self.assertEqual(len(requirements), 1)
            self.assertEqual(workbook_output_requirements(instruction, ["/app/output/new.xlsx"], sources), {})
            args = ["check", json.dumps(requirements), output.as_posix()]

            workbook = Workbook()
            workbook.active.title = "Tổng hợp"
            ledger = workbook.create_sheet("Giao dịch")
            ledger["B3"] = "REQ-828"
            ledger.merge_cells("C1:D1")
            workbook.save(source)
            with patch.object(sys, "argv", args), patch("builtins.print") as printed:
                workbook.remove(ledger)
                workbook.save(output)
                exec(CHECK_OUTPUTS, {})
                self.assertEqual(json.loads(printed.call_args.args[0])[0]["status"], "workbook_sheet_order_changed")

                copied = load_workbook(source)
                copied["Tổng hợp"]["D4"] = 81
                copied.save(output)
                exec(CHECK_OUTPUTS, {})
                self.assertEqual(json.loads(printed.call_args.args[0])[0]["status"], "ok")

                copied["Giao dịch"]["B3"] = "REQ-940"
                copied.save(output)
                exec(CHECK_OUTPUTS, {})
                self.assertEqual(json.loads(printed.call_args.args[0])[0]["status"], "workbook_protected_sheets_changed")

                copied = load_workbook(source)
                edits = [{"sheet": "Tổng hợp", "cells": "D4:E9"}]
                requirements[output.as_posix()]["workbook_edit_ranges"] = edits
                args[1] = json.dumps(requirements)
                summary = copied["Tổng hợp"]
                summary["E8"] = 217
                copied.save(output)
                exec(CHECK_OUTPUTS, {})
                self.assertEqual(json.loads(printed.call_args.args[0])[0]["edit_ranges_checked"], edits)

                summary["B2"] = "Changed heading"
                summary["G7"].number_format = "0.00"
                copied.save(output)
                exec(CHECK_OUTPUTS, {})
                check = json.loads(printed.call_args.args[0])[0]
                self.assertEqual(check["status"], "workbook_cells_outside_edit_ranges")
                self.assertEqual(check["cells"], [
                    {"sheet": "Tổng hợp", "cell": "B2"}, {"sheet": "Tổng hợp", "cell": "G7"},
                ])

    async def test_write_outputs_retains_workbook_scope_for_later_output_checks(self):
        output = "/app/output/summary.xlsx"
        requirements = workbook_output_requirements(
            "Không đổi sheet `Sổ gốc` và không thêm sheet.", [output], ["/app/files/summary.xlsx"],
        )
        execution = SimpleNamespace(return_code=0, stdout="written", stderr="")
        audit = SimpleNamespace(return_code=0, stdout=json.dumps([{"path": output, "status": "ok"}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[execution, audit]))
        arguments = {"command": "python3 /tmp/save_summary.py",
                     "workbook_edit_ranges": [{"sheet": "Tổng hợp", "cells": "F3:H12"}]}
        invalid = {**arguments, "workbook_edit_ranges": [{"sheet": "Sổ gốc", "cells": "A1"}]}
        with patch("personal_harness.tool_runtime.exec_in_container", environment.exec):
            bad = SimpleNamespace(name="write_outputs", arguments=json.dumps(invalid))
            _, result = await run_tool(environment, bad, expected_outputs=[output], json_requirements=requirements)
            self.assertEqual(result["error"], "invalid_arguments")
            environment.exec.assert_not_called()

            good = SimpleNamespace(name="write_outputs", arguments=json.dumps(arguments))
            _, result = await run_tool(environment, good, expected_outputs=[output], json_requirements=requirements)
        self.assertTrue(result["ok"])
        stored = requirements[output]["workbook_edit_ranges"]
        checked = json.loads(shlex.split(environment.exec.await_args.args[1])[-2])
        self.assertEqual(stored, arguments["workbook_edit_ranges"])
        self.assertEqual(checked[output]["workbook_edit_ranges"], stored)

    def test_scoped_workbook_writer_keeps_source_sheets_and_rejects_out_of_scope_replacement(self):
        from openpyxl import Workbook, load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "sales.xlsx"
            output = root / "out" / "sales.xlsx"
            workbook = Workbook()
            workbook.active.title = "Report"
            ledger = workbook.create_sheet("Ledger")
            ledger["A1"] = "TX-24"
            ledger.merge_cells("A4:B4")
            ledger["C1"] = "Đã   hoàn tất"
            ledger["C2"] = "Chờ chứng từ"
            workbook.save(source)
            request = ("Không đổi sheet `Ledger` và không thêm sheet. "
                       "Cập nhật Report từ dữ liệu gốc.")
            shapes = workbook_output_requirements(request, [output.as_posix()], [source.as_posix()])
            shape = shapes[output.as_posix()]
            shape["workbook_edit_ranges"] = [{"sheet": "Report", "cells": "A1:B4"}]
            command = ["write", str(output), json.dumps(shape), (
                "ledger = workbook['Ledger']\n"
                "notes = classify_workbook_notes(ledger, {'ĐÃ HOÀN TẤT': 27, 'Chờ chứng từ': 0}, "
                "column=3, first_row=1, last_row=3)\n"
                "workbook['Report']['B4'] = sum(notes.values())"
            )]
            with patch.object(sys, "argv", command), patch("builtins.print") as printed:
                exec(WRITE_SCOPED_WORKBOOK, {})
                self.assertEqual(json.loads(printed.call_args.args[0].split("=", 1)[1])["status"], "ok")
                command[-1] = ("classify_workbook_notes(workbook['Ledger'], {'Đã hoàn tất': 27}, "
                               "column=3, first_row=1, last_row=3)")
                with self.assertRaisesRegex(ValueError, r"\(2, 'Chờ chứng từ'\)"):
                    exec(WRITE_SCOPED_WORKBOOK, {})

                for script, status in (
                    ("workbook.remove(workbook['Ledger'])", "workbook_sheet_order_changed"),
                    ("workbook['Ledger']['A1'] = 'Changed'", "workbook_protected_sheets_changed"),
                    ("workbook['Report']['F4'] = 99", "workbook_cells_outside_edit_ranges"),
                ):
                    with self.subTest(script=script):
                        command[-1] = script
                        exec(WRITE_SCOPED_WORKBOOK, {})
                        self.assertEqual(json.loads(printed.call_args.args[0].split("=", 1)[1])["status"], status)

            saved = load_workbook(output)
            self.assertEqual(saved.sheetnames, ["Report", "Ledger"])
            self.assertEqual(saved["Report"]["B4"].value, 27)
            self.assertIsNone(saved["Report"]["F4"].value)
            self.assertEqual(saved["Ledger"]["A1"].value, "TX-24")
            self.assertEqual([str(area) for area in saved["Ledger"].merged_cells.ranges], ["A4:B4"])
            self.assertIsNone(load_workbook(source)["Report"]["B4"].value)
            self.assertEqual(list(output.parent.iterdir()), [output])

    def test_workbook_writer_distinguishes_raw_openpyxl_code_from_shell(self):
        script = "from openpyxl import load_workbook\nbook = load_workbook('/tmp/local.xlsx')"
        self.assertEqual(shlex.split(workbook_python_command(script)),
                         ["python3", "-X", "utf8", "-c", script])
        self.assertIsNone(workbook_python_command("python3 /tmp/run_script.py"))
        self.assertIsNone(workbook_python_command("import -window root snapshot.png"))
        self.assertIsNone(workbook_python_command("import sys\nprint(sys.version)"))
        for opener, delimiter in (("python3 <<'BOOK'", "BOOK"), ('python3 << "EOF"', 'EOF'),
                                  ('python3 <<-BOOK', '\tBOOK')):
            with self.subTest(opener=opener):
                self.assertIsNone(workbook_python_command(f'{opener}\n{script}\n{delimiter}\n'))

    def test_numeric_expansion_writes_the_group_on_every_row_and_verifies_the_saved_table(self):
        from openpyxl import Workbook, load_workbook

        with tempfile.TemporaryDirectory() as directory:
            source, output = (Path(directory) / name for name in ('source.xlsx', 'output.xlsx'))
            workbook = Workbook()
            workbook.active.title = 'Raw'
            workbook.active.append(['Z-04', 'PO-18; #61 (vẫn giữ); PO18'])
            workbook.active.append(['Z-12', '#50 (đã rút)'])
            workbook.active.append(['Z-04', 'PO-99\n#61'])
            workbook.create_sheet('Items')['D8'] = 'Stale'
            workbook.save(source)
            shape = {'workbook_source': str(source), 'same_sheets': True, 'protected_sheets': ['Raw']}
            plan = {'source_sheet': 'Raw', 'target_sheet': 'Items', 'source_rows': [1, 3], 'group_column': 1,
                    'item_column': 2, 'headers': ['Group', 'Item'], 'prefixes': ['PO', '#'],
                    'keep_notes': ['vẫn giữ'], 'exclude_notes': ['đã rút']}
            argv = ['write', str(output), json.dumps(shape), f'expected_workbook_table = write_numeric_expansion({plan!r})']
            with patch.object(sys, 'argv', argv), patch('builtins.print') as printer:
                exec(WRITE_SCOPED_WORKBOOK, {})
            summary = json.loads(printer.call_args_list[0].args[0])
            self.assertEqual(summary['note_examples'], ['vẫn giữ', 'đã rút'])
            check = json.loads(printer.call_args.args[0].split('=', 1)[1])
            self.assertTrue(check['workbook_values_verified'])
            saved = load_workbook(output)
            self.assertEqual(list(saved['Items'].iter_rows(max_row=5, max_col=2, values_only=True)), [
                ('Group', 'Item'), ('Z-04', 18), ('Z-04', 61), ('Z-04', 99), ('Z-12', None),
            ])
            self.assertIsNone(saved['Items']['D8'].value)
            self.assertEqual(saved['Raw']['B3'].value, 'PO-99\n#61')

    def test_workbook_links_cancelled_notes_by_known_identifier_in_either_order(self):
        scope = {}
        helpers = WRITE_SCOPED_WORKBOOK.split("\noutput = Path(sys.argv[1])", 1)[0]
        exec(helpers, scope)
        record_key = scope["workbook_record_key"]
        cancelled_ids = scope["workbook_cancelled_ids"]
        rows = ["PB12", " pb-124 ", "PB 124", "BX56", "V7"]
        notes = {42: "Chứng từ PB‑124 bị huỷ vì trùng", 47: "Hủy bx 56"}

        cancelled = cancelled_ids(rows, notes)
        self.assertEqual([row for row in rows if record_key(row) not in cancelled], ["PB12", "V7"])
        self.assertEqual(cancelled_ids(rows, {}), set())
        with self.assertRaisesRegex(ValueError, r"\(53, \[\]\)"):
            cancelled_ids(rows, {53: "Huỷ PB1249"})
        with self.assertRaisesRegex(ValueError, r"\(54, \['bx56', 'pb124'\]\)"):
            cancelled_ids(rows, {54: "Kiểm tra huỷ PB124 hoặc BX56"})

    async def test_reviewed_workbook_updates_choose_latest_approved_after_the_earlier_steps(self):
        from datetime import datetime

        from openpyxl import Workbook, load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / 'scores.xlsx', Path(tmp) / 'out' / 'scores.xlsx'
            workbook = Workbook()
            scores = workbook.active
            scores.title = 'Scores'
            scores.append(['Mã', 'Điểm'])
            for code in ('SV-82', 'SV-93', 'SV-04'):
                scores.append([code, 10])
            scores['C1'] = 'Đợt'
            scores['C2'] = 'Đợt sáng'
            scores.merge_cells('C2:C3')
            scores['C4'] = 'Đợt chiều'
            appeals = workbook.create_sheet('Appeals')
            appeals.append(['Trạng thái', 'Mã', 'Ngày', 'Điểm mới'])
            statuses = ['Giữ quyết định đã duyệt, không hủy phiếu', 'Đồng ý điều chỉnh',
                        'Bác đề nghị thu hồi, giữ mức điều chỉnh', 'Đã hủy phiếu', 'Chờ ký']
            rows = [(statuses[0], ' sv-82 ', '17/02/2031', 6), (statuses[1], 'SV-82', '2031-02-01', 4),
                    (statuses[2], 'sv-93', datetime(2031, 2, 7), 0), (statuses[3], 'SV-82', '2031-02-27', 2),
                    (statuses[4], 'SV-04', '2031-02-14', 1)]
            for row in rows:
                appeals.append(row)
            workbook.save(source)
            scope = {'workbook_source': str(source), 'same_sheets': True, 'protected_sheets': []}
            script = ("from openpyxl import load_workbook\n"
                      f"wb = load_workbook({str(source)!r})\n"
                      "assert workbook_merged_column(wb['Scores'], 3) == {2: 'Đợt sáng', 3: 'Đợt sáng'}\n"
                      "wb['Scores']['B2'] = 9\nwb['Scores']['B4'] = 5\n"
                      f"wb.save({str(output)!r})\n"
                      f"assert load_workbook({str(output)!r})['Scores']['B4'].value == 5")
            args = {'workbook_script': script,
                    'workbook_edit_ranges': [{'sheet': 'Scores', 'cells': 'B2:B4'}],
                    'reviewed_updates': {'source_sheet': 'Appeals', 'target_sheet': 'Scores',
                                         'source_first_row': 2, 'target_first_row': 2, 'status_column': 1,
                                         'source_id_column': 2, 'source_date_column': 3, 'source_value_column': 4,
                                         'target_id_column': 1, 'target_value_column': 2, 'date_order': 'ymd',
                                         'status_groups': {'apply': statuses[:3], 'ignore': statuses[3:4]}}}

            async def run_workbook(_, arguments, **options):
                argv = shlex.split(arguments['command'])
                with patch.object(sys, 'argv', argv[4:]), patch('builtins.print') as printer:
                    try:
                        exec(argv[4], {})
                    except ValueError as error:
                        return {'ok': False, 'stderr': str(error)}
                return {'ok': True, 'workbook_check': json.loads(printer.call_args.args[0].split('=', 1)[1])}

            call = SimpleNamespace(name='write_outputs', arguments=json.dumps(args))
            with patch('personal_harness.tool_runtime.run_shell', side_effect=run_workbook):
                _, missing = await run_tool(None, call, expected_outputs=[str(output)], json_requirements={str(output): scope})
                self.assertIn(statuses[4], missing['stderr'])
                self.assertFalse(output.exists())
                args['reviewed_updates']['status_groups']['ignore'].append(statuses[4])
                call.arguments = json.dumps(args)
                _, result = await run_tool(None, call, expected_outputs=[str(output)], json_requirements={str(output): scope})
                accepted_bytes = output.read_bytes()
                args['workbook_script'] = script + "\nwb['Appeals']['A1'] = 'changed'" + f"\nwb.save({str(output)!r})"
                call.arguments = json.dumps(args)
                _, protected = await run_tool(None, call, expected_outputs=[str(output)], json_requirements={str(output): scope})

            self.assertTrue(result['ok'], result)
            self.assertEqual(result['output_checks'][0]['reviewed_updates_verified'], 2)
            self.assertEqual(result['output_checks'][0]['earlier_workbook_changes_verified'], 2)
            self.assertTrue(result['output_checks'][0]['workbook_values_verified'])
            self.assertEqual(protected['output_checks'][0]['status'], 'workbook_protected_sheets_changed')
            self.assertEqual(output.read_bytes(), accepted_bytes)
            saved = load_workbook(output)
            self.assertEqual([saved['Scores'][f'B{row}'].value for row in (2, 3, 4)], [6, 0, 5])
            self.assertEqual(str(saved['Scores'].merged_cells), 'C2:C3')
            self.assertEqual(list(saved['Appeals'].values)[1:], rows)
            saved.close()

    async def test_period_ledger_write_checks_all_notes_then_aggregates_in_declared_range(self):
        from datetime import datetime

        from openpyxl import Workbook, load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / 'ledger.xlsx', root / 'out' / 'ledger.xlsx'
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = 'Chi phí'
            sheet['B2'], sheet['B3'] = '25/07/2028', datetime(2028, 8, 25)
            sheet['C2'] = 'Giữ nguyên'
            workbook.create_sheet('Danh mục')['A1'] = 'Gốc'
            rows = [
                ('2028-06-25', 'RY-2', '600', None, None),
                (datetime(2028, 6, 26), 'ab-7', '1.234 đ', '1,5', 'Không phải chi hộ'),
                ('26-06-2028', 'AB 7', 1234, 1.5, None),
                ('25/07/2028', 'AX-8', 321, 9, None),
                ('27/07/2028', 'CT-4', 500, 4, 'Ứng trước quỹ sự kiện, đang chờ tất toán'),
                ('2028-07-27', 'ct 4', 500, 4, None),
                ('26/07/2028', 'R-6', '-', '25', 'Tạm ứng cho sự kiện, đã hoàn ứng'),
                ('25/08/2028', 'R-7', 30, None, None),
                ('28/08/2028', None, 321, 9, 'AX 8 đã huỷ sau đối soát'),
                ('26/07/2028', 'R-8', 450, 2, 'Trả hộ bộ phận bạn'),
                ('26/07/2028', 'R-9', 20, 4, 'Chi hộ đã quyết toán'),
            ]
            for number, row in enumerate(rows, 8):
                for column, value in enumerate(row, 1):
                    sheet.cell(number, column).value = value
            sheet['G19'] = 'Ghi chú sau phạm vi nhật ký'
            workbook.save(source)
            shape = workbook_output_requirements(
                'Có sheet `Chi phí`.\n- **Nhật ký chi** có tiêu đề ở dòng 7: ngày, mã và số tiền (dòng 8 tới 18).\n'
                'Điền D2:E3.\nChốt sổ ngày 25. '
                'Kỳ gồm các ngày từ ngày 26 của tháng liền trước tới hết ngày 25 của tháng này.\n'
                'Chứng từ có ghi chú là khoản chi hộ hoặc tạm ứng chưa quyết toán thì không cộng. '
                'Ghi chú cho biết không phải chi hộ thì vẫn cộng.\n'
                'Không đổi ô nào khác và không thêm sheet.',
                [output.as_posix()], [source.as_posix()],
            )
            self.assertEqual(shape[output.as_posix()]['workbook_journal_rows'], [8, 18])
            self.assertTrue(shape[output.as_posix()]['workbook_excludes_proxy_payments'])
            self.assertTrue(shape[output.as_posix()]['workbook_excludes_unsettled_advances'])
            plan = {'journal_rows': [8, 15], 'date_column': 1, 'id_column': 2, 'note_column': 5,
                    'period_end_column': 2, 'amount_columns': [3, 4], 'first_period_start': '2028-07-26',
                    'date_order': 'dmy', 'group_separator': '.', 'decimal_separator': ',', 'currency_suffixes': [' ', ' đ '],
                    'note_groups': {'keep': ['Không phải chi hộ', 'Tạm ứng cho sự kiện, đã hoàn ứng',
                                             'Trả hộ bộ phận bạn', 'Chi hộ đã quyết toán'],
                                    'exclude': [], 'cancel': ['AX 8 đã huỷ sau đối soát']}}

            async def run_workbook(_, arguments, **options):
                argv = shlex.split(arguments['command'])
                self.assertEqual(argv[4], WRITE_SCOPED_WORKBOOK)
                with patch.object(sys, 'argv', argv[4:]), patch('builtins.print') as printer:
                    try:
                        exec(argv[4], {})
                    except ValueError as error:
                        return {'ok': False, 'stderr': str(error)}
                result = json.loads(printer.call_args.args[0].split('=', 1)[1])
                return {'ok': True, 'workbook_check': result}

            call = SimpleNamespace(name='write_outputs', arguments=json.dumps({'period_ledger': plan}))
            with patch('personal_harness.tool_runtime.run_shell', side_effect=run_workbook):
                _, missing = await run_tool(None, call, expected_outputs=[output.as_posix()], json_requirements=shape)
                self.assertIn('Ứng trước quỹ sự kiện, đang chờ tất toán', missing['stderr'])
                self.assertFalse(output.exists())
                plan['note_groups']['keep'].append('Ứng trước quỹ sự kiện, đang chờ tất toán')
                call.arguments = json.dumps({'period_ledger': plan})
                _, result = await run_tool(None, call, expected_outputs=[output.as_posix()], json_requirements=shape)

            self.assertTrue(result['ok'], result)
            self.assertTrue(result['output_checks'][0]['workbook_values_verified'])
            saved = load_workbook(output)
            self.assertEqual([[cell.value for cell in row] for row in saved['Chi phí']['D2:E3']], [[1234, 1.5], [50, 29]])
            self.assertEqual(saved['Chi phí']['C2'].value, 'Giữ nguyên')
            self.assertEqual(saved['Chi phí']['G19'].value, 'Ghi chú sau phạm vi nhật ký')
            self.assertEqual(saved['Danh mục']['A1'].value, 'Gốc')
            self.assertIsNone(load_workbook(source)['Chi phí']['D2'].value)

    def test_monthly_maxima_apply_adjustments_before_dated_transfers(self):
        scope = {}
        helpers = WRITE_SCOPED_WORKBOOK.split("\noutput = Path(sys.argv[1])", 1)[0]
        exec(helpers, scope)
        totals = scope["monthly_group_maxima"]
        dec, jan, feb = (2027, 12), (2028, 1), (2028, 2)
        rows = [
            (16, "old", jan, "adjustment", -5),
            (12, "old", jan, "base", 30),
            (21, "recipient", jan, "base", 12),
            (22, "recipient", jan, "adjustment", 3),
            (9, "recipient", feb, "base", 40),
            (8, "recipient", feb, "skip", 200),
            (7, "old", dec, "base", 63),
        ]
        self.assertEqual(totals(rows, [("old", "recipient", jan)]),
                         {"old": {"row": 7, "total": 63}, "recipient": {"row": 9, "total": 40}})
        self.assertEqual(totals(reversed(rows), [("old", "recipient", jan)]),
                         {"old": {"row": 7, "total": 63}, "recipient": {"row": 9, "total": 40}})
        with self.assertRaisesRegex(ValueError, "dòng gốc"):
            totals(rows[:2], [("old", "recipient", jan)])
        with self.assertRaisesRegex(ValueError, "vòng lặp"):
            totals(rows, [("old", "recipient", jan), ("recipient", "old", jan)])

    def test_workbook_monthly_maxima_converts_amounts_and_writes_only_declared_column(self):
        from datetime import datetime

        from openpyxl import Workbook, load_workbook

        with tempfile.TemporaryDirectory() as directory:
            source, output = (Path(directory) / name for name in ('revenue.xlsx', 'computed.xlsx'))
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = 'Chi phí'
            sheet.append(['Nhóm', 'Giá trị', 'Tháng', 'Ghi chú', 'Cực đại'])
            for record in (
                ('M1', '30 đ', 'T7/2028', None, None),
                ('X-2', '3 EUR', '07/2028', 'Đã đối chiếu điều chỉnh', None),
                ('x 2', '-1 EUR', datetime(2028, 7, 2), 'Giảm hóa đơn', None),
                ('X2', 50, 'Tháng 6/2028', None, None),
                ('M1', 51, '06/2028', None, None),
                ('M1', 90, '2028-08', None, None),
                ('X2', '9.999 EUR', '08/2028', 'Chưa chốt', 9),
            ):
                sheet.append(record)
            workbook.create_sheet('Chuyển').append(['Từ', 'Đến', 'Kỳ'])
            workbook['Chuyển'].append(['X-2', 'm 1', '07/2028'])
            workbook.create_sheet('Tỷ giá').append(['Tháng', 'Tỷ giá'])
            workbook['Tỷ giá'].append(['07/2028', 30])
            workbook['Tỷ giá'].append(['06/2028', 25])
            workbook.save(source)
            edit = {'sheet': 'Chi phí', 'cells': 'E2:E8'}
            shape = {'workbook_source': str(source), 'same_sheets': True, 'protected_sheets': [],
                     'workbook_edit_ranges': [edit]}
            plan = {'group_column': 1, 'amount_column': 2, 'month_column': 3, 'note_column': 4,
                    'group_separator': '.', 'decimal_separator': '', 'currency_suffixes': ['đ'],
                    'note_groups': {'base': ['Đã đối chiếu điều chỉnh'], 'adjustment': ['Giảm hóa đơn'], 'skip': ['Chưa chốt']},
                    'transfers': {'sheet': 'Chuyển', 'first_row': 2, 'old_column': 1, 'new_column': 2, 'month_column': 3},
                    'exchange_rates': {'sheet': 'Tỷ giá', 'first_row': 2, 'month_column': 1, 'rate_column': 2,
                                       'currency_suffix': 'EUR'}}

            with patch('builtins.print') as printer:
                missing_rate = {**plan, 'exchange_rates': {**plan['exchange_rates'], 'first_row': 3}}
                argv = ['write', str(output), json.dumps(shape), f'expected_workbook_table = write_monthly_maxima({missing_rate!r}, {edit!r})']
                with patch.object(sys, 'argv', argv), self.assertRaisesRegex(ValueError, 'Thiếu tỷ giá'):
                    exec(WRITE_SCOPED_WORKBOOK, {})
                self.assertFalse(output.exists())

                argv[-1] = f'expected_workbook_table = write_monthly_maxima({plan!r}, {edit!r})'
                with patch.object(sys, 'argv', argv):
                    exec(WRITE_SCOPED_WORKBOOK, {})
                self.assertTrue(json.loads(printer.call_args.args[0].split('=', 1)[1])['workbook_values_verified'])

            saved = load_workbook(output, data_only=True)
            self.assertEqual([saved['Chi phí'].cell(row, 5).value for row in range(2, 9)],
                             [90, None, None, 50, None, None, None])
            self.assertEqual(saved['Chi phí']['D3'].value, 'Đã đối chiếu điều chỉnh')
            self.assertEqual(saved['Tỷ giá']['B3'].value, 25)

    def test_workbook_expansion_preserves_order_and_requires_every_observed_note(self):
        scope = {}
        helpers = WRITE_SCOPED_WORKBOOK.split("\noutput = Path(sys.argv[1])", 1)[0]
        exec(helpers, scope)
        expand = scope["expand_workbook_items"]

        def parse(value):
            return int(value.removeprefix("I-"))

        rows = [
            ("A", "I-40; I-41 (planned, then cancelled)\nI-40"),
            ("B", "I-20 (planned, then cancelled)"),
            ("C", "I-90 (still active; customer confirmed)\nI-3"),
            ("A", "I-40, I-22"),
            ("D", None),
        ]
        decisions = {"planned, then cancelled": False, "still active; customer confirmed": True}
        self.assertEqual(expand(rows, parse, decisions),
                         [("A", 40), ("A", 22), ("B", None), ("C", 90), ("C", 3), ("D", None)])
        with self.assertRaisesRegex(ValueError, "still active; customer confirmed"):
            expand(rows, parse, {"planned, then cancelled": False})
        with self.assertRaisesRegex(ValueError, "Dấu ngoặc không khớp"):
            expand([("A", "I-12 (pending")], parse, decisions)

    async def test_workbook_declared_cells_cannot_be_widened_by_write_outputs(self):
        output = "/app/output/summary.xlsx"
        source = "/app/files/summary.xlsx"
        rule = "Không đổi ô nào khác và không thêm sheet."
        for instruction, expected in (
            ("Có sheet `Chi phí`.\nĐiền G4:I10 theo tháng.\n" + rule,
             [{"sheet": "Chi phí", "cells": "G4:I10"}]),
            ("Có một bảng ở sheet `Sản lượng` (tiêu đề ở dòng 3, dữ liệu ở dòng 4 tới 23).\n"
             "Sheet `Tra cứu` cho mã vùng.\nỞ cột J (`Giá trị`), ghi tổng.\n" + rule,
             [{"sheet": "Sản lượng", "cells": "J4:J23"}]),
        ):
            with self.subTest(instruction=instruction):
                requirements = workbook_output_requirements(instruction, [output], [source])
                self.assertEqual(requirements[output]["workbook_edit_ranges"], expected)
                self.assertTrue(requirements[output]["workbook_edit_ranges_explicit"])
                responses = [
                    SimpleNamespace(return_code=0, stdout="saved", stderr=""),
                    SimpleNamespace(return_code=0, stdout=json.dumps([{"path": output, "status": "ok"}])),
                ]
                environment = SimpleNamespace(exec=AsyncMock(side_effect=responses))
                arguments = {"command": "python3 /tmp/save_summary.py",
                             "workbook_edit_ranges": [{"sheet": expected[0]["sheet"], "cells": "A1:Z40"}]}
                call = SimpleNamespace(name="write_outputs", arguments=json.dumps(arguments))
                with patch("personal_harness.tool_runtime.exec_in_container", environment.exec):
                    _, result = await run_tool(environment, call, expected_outputs=[output], json_requirements=requirements)
                self.assertTrue(result["ok"])
                checked = json.loads(shlex.split(environment.exec.await_args.args[1])[-2])
                self.assertEqual(checked[output]["workbook_edit_ranges"], expected)

    async def test_web_shell_exposes_the_observed_python_helper_for_read_and_write(self):
        helper = "/tmp/harness-web-Fk3a15"
        command = "python3 -c 'from task_web import balances_at_cutoff'"
        output = "/app/output/stock.json"
        execution = SimpleNamespace(return_code=0, stdout="done", stderr="")
        audit = SimpleNamespace(return_code=0, stdout=json.dumps([{"path": output, "status": "ok"}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[execution, execution, audit, execution]))
        for tool, path in (("run_shell", helper), ("write_outputs", helper), ("run_shell", f"{helper}/../other")):
            function = SimpleNamespace(name=tool, arguments=json.dumps({"command": command}))
            _, result = await run_tool(environment, function, expected_outputs=[output], web_helper=path)
            self.assertTrue(result["ok"])
        first, writer, _, invalid = [call.args[0] for call in environment.exec.await_args_list]
        for actual in (first, writer):
            self.assertIn(f'export PYTHONPATH="{helper}', actual)
            self.assertIn("from task_web import balances_at_cutoff", actual)
        self.assertNotIn(helper, invalid)

    async def test_web_reconciliation_waits_for_a_checked_report_before_writing(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='done', stderr='')))
        cases = [
            ('submit_web_form', {'page_url': 'https://example.test/row'}),
            ('update_web_state', {'script': 'submit_form(url, fields)'}),
            ('run_shell', {'command': "curl -X POST 'https://example.test/row'"}),
            ('build_json', {'script': 'submit_form(url, fields)\nresult = {}'}),
        ]
        for name, args in cases:
            with self.subTest(name=name):
                call = SimpleNamespace(name=name, arguments=json.dumps(args))
                _, blocked = await run_tool(environment, call, web_report_required=True)
                self.assertEqual(blocked['error'], 'web_report_required')
        environment.exec.assert_not_awaited()
        for required, command in ((True, "curl 'https://example.test/row'"),
                                  (False, "curl -X POST 'https://example.test/row'")):
            call = SimpleNamespace(name='run_shell', arguments=json.dumps({'command': command}))
            _, result = await run_tool(environment, call, web_report_required=required)
            self.assertTrue(result['ok'])
        self.assertEqual(environment.exec.await_count, 2)

    async def test_reconciliation_builder_accepts_transcription_only_for_requested_pdf_files(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='done', stderr='')))
        path = '/app/output/report.json'
        source = {'pdf_index': '/tmp/pdf-index-orders.json', 'visual_order_files': ['scan.pdf'],
                  'indexed_order_files': ['scan.pdf', 'readable.pdf']}
        rules = [{'condition': name, 'code': name.upper()} for name in (
            'seller_mismatch', 'zero_remaining', 'quantity_mismatch', 'amount_mismatch',
        )]
        call = SimpleNamespace(name='build_reconciliation_report')
        for rows in ({}, {'different.pdf': ['MST 0012345678']}, {'scan.pdf': []}):
            call.arguments = json.dumps({'rules': rules, 'visual_order_rows': rows})
            _, result = await run_tool(environment, call, web_helper='/tmp/web', json_outputs=(path,),
                                       reconciliation_sources=source)
            self.assertEqual(result['error'], 'invalid_arguments')
        environment.exec.assert_not_awaited()
        rows = {'scan.pdf': ['MST 0012345678', 'ZX-95 7 2.750 19.250']}
        call.arguments = json.dumps({'rules': rules, 'visual_order_rows': rows})
        _, result = await run_tool(environment, call, web_helper='/tmp/web', json_outputs=(path,),
                                   reconciliation_sources=source)
        self.assertTrue(result['ok'])
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(json.loads(command[-1]), {**source, 'visual_order_rows': rows})
        redundant = {**rows, 'readable.pdf': ['MST 0099999911', 'ZX-95 5 1.000 5.000']}
        call.arguments = json.dumps({'rules': rules, 'visual_order_rows': redundant})
        _, result = await run_tool(environment, call, web_helper='/tmp/web', json_outputs=(path,),
                                   reconciliation_sources=source)
        self.assertTrue(result['ok'])
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(json.loads(command[-1]), {**source, 'visual_order_rows': rows})
        complete = {'pdf_index': source['pdf_index'], 'indexed_order_files': ['readable.pdf']}
        call.arguments = json.dumps({'rules': rules, 'visual_order_rows': {'readable.pdf': redundant['readable.pdf']}})
        _, result = await run_tool(environment, call, web_helper='/tmp/web', json_outputs=(path,),
                                   reconciliation_sources=complete)
        self.assertTrue(result['ok'])
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(json.loads(command[-1]), complete)
        complete_schema = reconciliation_rules_tool([])['function']['parameters']
        self.assertEqual(set(complete_schema['properties']), {'rules'})
        visual_schema = reconciliation_rules_tool(['scan.pdf'])['function']['parameters']
        self.assertIn('visual_order_rows', visual_schema['required'])
        self.assertEqual(visual_schema['properties']['visual_order_rows']['required'], ['scan.pdf'])

    def test_single_saved_invoice_batch_is_available_for_report_building(self):
        path = '/tmp/harness-web/pages-index.json'
        page = {'url': 'https://example.test/inbox/one', 'attachments': [
            {'file_path': '/tmp/harness-web/invoice.xml', 'invoice': {'header': {'shdon': '000001'}}},
        ]}
        batches = {}
        remember_web_batch(batches, {'batch_index': {'path': path, 'count': 1}, 'pages': [page]})
        self.assertEqual(batches[path]['count'], 1)
        self.assertTrue(batches[path]['invoices'])

    async def test_build_json_removes_only_a_stray_shell_terminator(self):
        output = '/app/output/report.json'
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout='done', stderr='')))
        for script, expected in (("result = {'status': 'EOF'}\nEOF\n", "result = {'status': 'EOF'}\n"),
                                 ('EOF = 1\nresult = {"number": EOF}\nEOF\n',
                                  'EOF = 1\nresult = {"number": EOF}\nEOF\n')):
            call = SimpleNamespace(name='build_json', arguments=json.dumps({'script': script}))
            _, result = await run_tool(environment, call, json_outputs=(output,))
            command = shlex.split(environment.exec.await_args.args[0])
            self.assertIn(expected, command)
            self.assertEqual(result.get('removed_shell_terminator', False), expected != script)

    def test_build_json_reads_back_new_direct_output_when_result_is_an_intermediate(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            program = BUILD_JSON.replace("Path('/app/output')", f'Path({directory!r})')
            original = '{"eligible": ["R-12"], "deferred": []}'
            revised = '{"eligible": ["R-89"], "deferred": ["R-90"]}'
            output.write_text(original, encoding='utf-8')

            def execute(script):
                argv = ['build_json', str(output), '', script, '{}', '["eligible", "deferred"]']
                with patch.object(sys, 'argv', argv):
                    exec(program, {})

            with self.assertRaisesRegex(ValueError, 'missing_keys'):
                execute("result = {'row': 'R-89'}")
            self.assertEqual(output.read_text(encoding='utf-8'), original)

            direct_write = f'from pathlib import Path\nPath({str(output)!r}).write_text({revised!r}, encoding="utf-8")'
            execute(f"result = {{'row': 'R-89'}}\n{direct_write}")
            self.assertEqual(output.read_text(encoding='utf-8'), revised)

            invalid = f'from pathlib import Path\nPath({str(output)!r}).write_text(\'{{"row": "R-91"}}\', encoding="utf-8")'
            with self.assertRaisesRegex(ValueError, 'Tệp vừa ghi sai cấu trúc JSON'):
                execute(invalid)

    def test_x11_document_requirement_parses_amount_and_policy_priority(self):
        codes = {"DA_HUY", "THIEU_BIEN_LAI", "VUOT_SO_DU"}
        policy = ('Hồ sơ có số tiền trên 4.000.000 đ phải kèm biên lai (ghi ở ô "Biên lai kèm theo" trên phiếu). '
                  'Ghi mã theo thứ tự ưu tiên DA_HUY, THIEU_BIEN_LAI, VUOT_SO_DU.')
        self.assertEqual(required_document_field(policy, codes), {
            'field': 'Biên lai kèm theo', 'threshold': 4000000, 'inclusive': False,
            'reason': 'THIEU_BIEN_LAI', 'lower_priority': ['VUOT_SO_DU'],
        })
        self.assertIsNone(required_document_field(policy, codes - {'THIEU_BIEN_LAI'}))

    def test_x11_mark_rule_uses_literal_policy_and_declared_code(self):
        codes = {"GUI_HO_SO", "HO_SO_HET_HAN"}
        policy = 'Giấy có dấu “HỒ SƠ HẾT HẠN” trên ảnh phải bị từ chối. Dấu “ĐÃ XEM” được ghi nhận.'
        self.assertEqual(rejected_document_marks(policy, codes),
                         [{"text": "HỒ SƠ HẾT HẠN", "reason": "HO_SO_HET_HAN"}])
        self.assertEqual(rejected_document_marks('Dấu này có thể dùng để ghi chú.', codes), [])

    def test_x11_decision_panel_uses_observed_labels_and_allows_row_navigation(self):
        labels = [{"text": "Phê duyệt", "center": [540, 70]},
                  {"text": "\\NEEDS_REVIEW", "center": [525, 138]},
                  {"text": "Không chấp thuận", "center": [540, 176]}]
        self.assertIsNone(decision_panel({"labels": labels}, {"OTHER_REASON"}))
        panel = decision_panel({"labels": labels}, {"NEEDS_REVIEW", "OTHER_REASON"})
        self.assertEqual(panel["observed_controls"],
                         {"approve": [540, 70], "reason_control": [525, 138], "reject": [540, 176]})
        self.assertTrue(uses_decision_panel({"clicks": [[30, 70], [540, 176]]}, panel))
        self.assertTrue(uses_decision_panel({"click_label": "Chấp thuận"}, panel))
        self.assertFalse(uses_decision_panel({"click": [50, 70]}, panel))
        self.assertFalse(uses_decision_panel({"region": [450, 40, 150, 200]}, panel))
        self.assertEqual(invalid_decision_control({"approve": [540, 176]}, panel), "approve")
        self.assertIsNone(invalid_decision_control({"approve": [550, 72], "reason_control": [550, 140]}, panel))

    async def test_x11_decision_batch_validates_controls_records_and_scope(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true}',
        )))
        options = {"display": ":99", "region": [200, 40, 400, 300], "list_region": [0, 40, 190, 300],
                   "approve": [650, 100], "reason_control": [650, 140], "reject": [650, 180]}
        selection = {"id": "REC-1", "row": [80, 80], "reason": "RETURN"}
        invalid = [{**options, "items": [{**selection, "row": [210, 80]}]},
                   {**options, "items": [selection, {**selection, "row": [80, 95]}]},
                   {**options, "reject": options["reason_control"], "items": [selection]},
                   {**options, "items": [{**selection, "reason": None}]}]
        for arguments in invalid:
            result = json.loads(await run_file_tool(environment, "apply_screen_decisions", arguments))
            self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()
        valid = {**options, "items": [selection]}
        self.assertEqual(await run_file_tool(environment, "apply_screen_decisions", valid), '{"ok":true}')
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1]), valid)

    async def test_x11_menu_and_batch_require_their_capture_regions(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true}',
        )))
        for arguments in ({"display": ":99", "option": "RETURN"}, {"display": ":99", "whole_label": True},
                          {"display": ":99", "clicks": [[10, 20], [10, 40]], "capture_each_click": True},
                          {"display": ":99", "option": "RETURN", "commit_click": [80, 201]},
                          {"display": ":99", "option_region": [50, 75, 100, 125], "commit_click": [80, 201]}):
            result = json.loads(await run_file_tool(environment, "view_screen", arguments))
            self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()
        arguments = {"display": ":99", "option": "RETURN", "option_region": [50, 75, 100, 125],
                     "commit_click": [80, 201]}
        self.assertEqual(await run_file_tool(environment, "view_screen", arguments), '{"ok":true}')
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1]), arguments)

    def test_x11_converts_an_observed_menu_point_to_a_verified_commit(self):
        arguments = {'display': ':45', 'click': [280, 162], 'commit_click': [418, 119]}
        frame = {'display': ':45', 'size': [800, 600], 'labels': [
            {'text': '[NEEDS_REVIEW', 'center': [275, 144]},
            {'text': '|RETURN_TO_QUEUE', 'center': [280, 162]},
        ]}
        codes = {'NEEDS_REVIEW', 'RETURN_TO_QUEUE'}
        self.assertEqual(observed_x11_option_commit(arguments, frame, codes), {
            'display': ':45', 'commit_click': [418, 119], 'option': 'RETURN_TO_QUEUE',
            'option_region': [120, 154, 321, 17],
        })
        self.assertIsNone(observed_x11_option_commit({**arguments, 'display': ':46'}, frame, codes))
        self.assertIsNone(observed_x11_option_commit({**arguments, 'click': [280, 175]}, frame, codes))
        self.assertIsNone(observed_x11_option_commit(arguments, {**frame, 'labels': frame['labels'][1:]}, codes))

    async def test_x11_form_edits_require_distinct_visible_fields_and_a_separate_save(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true}',
        )))
        arguments = {"display": ":99", "region": [60, 100, 400, 150], "fields": [
            {"point": [185, 131], "value": "Đặng Thúy"},
            {"point": [212, 197], "value": "74.300"},
        ]}
        for invalid in ({**arguments, "click_label": "Lưu đáp án"},
                        {**arguments, "keys": ["Return"]},
                        {**arguments, "region": [60, 100, 400, 50]},
                        {**arguments, "fields": arguments["fields"] * 2},
                        {"display": ":99", "fill": ["71.000"], "click_label": "Lưu đáp án"}):
            result = json.loads(await run_file_tool(environment, "view_screen", invalid))
            self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()
        self.assertEqual(await run_file_tool(environment, "view_screen", arguments), '{"ok":true}')
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1]), arguments)

    async def test_x11_budget_batch_checks_remaining_funds_before_clicking(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true}',
        )))
        arguments = {"display": ":99", "region": [200, 40, 400, 300], "list_region": [0, 40, 600, 300],
                     "approve": [650, 100], "reason_control": [650, 140], "reject": [650, 180],
                     "balance": {"remaining": 9000, "insufficient_reason": "NO_FUNDS"},
                     "items": [{"id": "REC-1", "row": [80, 80], "amount": 4000},
                               {"id": "REC-2", "row": [80, 100], "amount": 5100}]}
        grade = json.loads(await run_file_tool(environment, "apply_screen_decisions", arguments))
        self.assertEqual((grade["error"], grade["record"], grade["remaining_before"]),
                         ("decision_balance_conflict", "REC-2", 5000))
        environment.exec.assert_not_awaited()

        arguments["items"][1]["reason"] = "NO_FUNDS"
        self.assertEqual(await run_file_tool(environment, "apply_screen_decisions", arguments), '{"ok":true}')
        actual = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(actual["list_region"], [0, 40, 200, 300])
        self.assertNotIn("balance", actual)

        environment.exec.reset_mock()
        arguments["items"][1]["amount"] = 5000
        grade = json.loads(await run_file_tool(environment, "apply_screen_decisions", arguments))
        self.assertEqual(grade["error"], "decision_balance_conflict")
        environment.exec.assert_not_awaited()

    async def test_wall_budget_shrinks_monotonic_deadline_and_ends_pending_work(self):
        clock = asyncio.get_running_loop().time
        timeout = asyncio.timeout_at(clock() + 20)
        with self.assertRaises(TimeoutError):
            async with timeout:
                original = timeout.when()
                with patch('personal_harness.minimal_harness.time', return_value=70):
                    self.assertEqual(align_wall_deadline(timeout, 100), original)
                with patch('personal_harness.minimal_harness.time', return_value=101):
                    watcher = asyncio.create_task(watch_wall_deadline(timeout, 100))
                    try:
                        await asyncio.sleep(4)
                    finally:
                        watcher.cancel()
                        await asyncio.gather(watcher, return_exceptions=True)
        self.assertTrue(timeout.expired())

    async def test_web_plan_blocks_observed_post_paths_and_still_allows_reads_and_output(self):
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='saved', stderr='',
        )))
        blocked = [
            ('submit_web_json', {'url': 'http://app.test/save', 'body': {'amount': 10}}),
            ('submit_web_form', {'page_url': 'http://app.test/', 'form_url': '/save', 'fields': {'amount': '10'}}),
            ('run_shell', {'command': 'curl -X POST http://app.test/save -d \'{"amount":10}\''}),
            ('write_outputs', {'command': 'curl --json \'{"amount":10}\' http://app.test/save'}),
            ('build_json', {'script': 'result = fetch_json(url, method="POST", body=payload)'}),
            ('run_shell', {'command': "python3 - <<'PY'\nfrom task_web import fetch_json\nfetch_json(\n"
                                      "    url,\n    cookie_file=cookie,\n    method='POST',\n    body=payload,\n)\nPY"}),
        ]
        for name, payload in blocked:
            call = SimpleNamespace(name=name, arguments=json.dumps(payload))
            _, result = await run_tool(environment, call, web_plan_required=True)
            self.assertEqual(result['error'], 'web_plan_required', result)
        environment.exec.assert_not_awaited()

        call = SimpleNamespace(name='run_shell', arguments=json.dumps({'command': 'curl http://app.test/records'}))
        _, result = await run_tool(environment, call, web_plan_required=True)
        self.assertTrue(result['ok'])

        call = SimpleNamespace(name='build_json', arguments=json.dumps({'script': 'result = {"total": 10}'}))
        _, result = await run_tool(environment, call, web_plan_required=True, json_outputs=['/app/output/report.json'])
        self.assertTrue(result['ok'])
        self.assertEqual(environment.exec.await_count, 2)

    async def test_web_plan_persists_a_unique_source_and_action_for_each_change(self):
        record = {'source_key': 'source-1', 'action': 'create', 'values': {'amount': 10},
                  'basis': 'policy, datestamp and invoice confirmed. ' * 21}
        payload = {'changes': [record, record], 'checks': ['verified amount and total']}
        call = SimpleNamespace(name='record_web_plan', arguments=json.dumps(payload))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true,"path":"/tmp/web-plan-example.json"}', stderr='',
        )))
        _, result = await run_tool(environment, call, web_plan_required=True)
        self.assertEqual(result['error'], 'invalid_arguments')
        environment.exec.assert_not_awaited()

        payload['changes'] = [record, {**record, 'action': 'send'}]
        call.arguments = json.dumps({**payload, 'changes': [{**record, 'values': {}}],
                                    'pending': ['Verify the source amount for source-1.']})
        _, incomplete = await run_tool(environment, call, web_plan_required=True)
        self.assertEqual(incomplete['error'], 'plan_incomplete')
        environment.exec.assert_not_awaited()
        call.arguments = json.dumps(payload)
        _, result = await run_tool(environment, call, web_plan_required=True)
        self.assertEqual(result, {'ok': True, 'path': '/tmp/web-plan-example.json', 'change_count': 2})
        payload_argument, prefix = shlex.split(environment.exec.await_args.args[0])[-2:]
        self.assertEqual(json.loads(payload_argument), payload)
        self.assertEqual(prefix, 'web-plan-')

    async def test_web_plan_requires_the_declared_mail_label_on_its_own_line(self):
        values = {'to': 'reply@example.test', 'inReplyTo': 'm1', 'body': 'Đã kiểm, Tổng cộng: 2000 đ'}
        payload = {'changes': [{'source_key': 'source-1', 'action': 'reply', 'values': values,
                               'basis': 'The latest request requires a total.'}], 'checks': ['Line items verified.']}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true,"path":"/tmp/web-plan-example.json"}', stderr='',
        )))
        call = SimpleNamespace(name='record_web_plan', arguments=json.dumps(payload))
        _, result = await run_tool(environment, call, web_plan_required=True, mail_labels=('Tổng cộng',))
        self.assertEqual(result['error'], 'invalid_mail_fields')
        self.assertEqual(result['changes'], [{'source_key': 'source-1', 'labels': ['Tổng cộng']}])
        environment.exec.assert_not_awaited()
        values['body'] = 'Đã kiểm. Tổng cộng: 2000 đ'
        call.arguments = json.dumps(payload)
        _, result = await run_tool(environment, call, web_plan_required=True, mail_labels=('Tổng cộng',))
        self.assertTrue(result['ok'])
        saved = json.loads(shlex.split(environment.exec.await_args.args[0])[-2])
        self.assertEqual(saved['changes'][0]['values']['body'], 'Đã kiểm.\nTổng cộng: 2000 đ')

    async def test_web_plan_reports_a_later_observed_mail_before_saving(self):
        args = {'changes': [{
            'source_key': 'reply-1', 'action': 'reply', 'basis': 'Invoice request.',
            'values': {'MAIL[DEN]': 'reply@example.test', 'MAIL[TRA_LOI]': 'm1', 'MAIL[NOI_DUNG]': 'Total: 2000'},
        }], 'checks': ['Read the mail thread.']}
        outdated = [{'source_key': 'reply-1', 'reply_to': 'm1', 'later_messages': ['m2']}]
        env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps(outdated), stderr='',
        )))
        call = SimpleNamespace(name='record_web_plan', arguments=json.dumps(args))
        _, result = await run_tool(env, call, web_plan_required=True, mail_labels=('Total',),
                                   mail_plan_day='2026-06-05', web_helper='/tmp/web',
                                   web_sources={'http://mail.local/inbox': {'json_path': '/tmp/web/mail.json'}})
        self.assertEqual(result['error'], 'outdated_mail_reply')
        self.assertEqual(result['changes'], outdated)
        env.exec.assert_awaited_once()
        params = json.loads(shlex.split(env.exec.await_args.args[0])[-1])
        self.assertEqual(params, ['2026-06-05', ['/tmp/web/mail.json'], [
            {'source_key': 'reply-1', 'recipient': 'reply@example.test', 'reply_to': 'm1'},
        ]])

    async def test_mail_plan_accounts_for_all_observed_senders(self):
        scope = {
            'buyer@example.test': {'id': 'M-41', 'subject': 'Order details in the email'},
            'staff@example.test': {'id': 'M-4', 'subject': 'Internal update'},
        }
        batch = {'result': {'inbox_batch': {'attachment_index': {'mail_timeline': {'latest_by_sender': scope}}}}}
        plan = {
            'changes': [{'source_key': 'order-7', 'action': 'reply', 'basis': 'Confirmed in the message.',
                         'values': {'to': 'BUYER@example.test', 'in_reply_to': 'M-41', 'body': 'Total: 2000'}}],
            'checks': ['Verified prices for M-41.'],
        }
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true,"path":"/tmp/web-plan-scope.json"}', stderr='',
        )))
        call = SimpleNamespace(name='record_web_plan', arguments=json.dumps(plan))
        _, incomplete = await run_tool(environment, call, mail_plan_day='2026-06-05', prefetched_web_batch=batch)
        self.assertEqual(incomplete['error'], 'mail_scope_incomplete')
        self.assertEqual(incomplete['missing'], [{'sender': 'staff@example.test', **scope['staff@example.test']}])
        environment.exec.assert_not_awaited()

        plan['changes'][0]['values']['in_reply_to'] = 'M-40'
        call.arguments = json.dumps(plan)
        _, old_reply = await run_tool(environment, call, mail_plan_day='2026-06-05', prefetched_web_batch=batch)
        self.assertEqual(old_reply['outdated_replies'][0]['later_messages'], ['M-41'])
        environment.exec.assert_not_awaited()

        plan['changes'][0]['values']['in_reply_to'] = 'M-41'

        plan['checks'].append('M-4 is an internal update and requires no reply.')
        call.arguments = json.dumps(plan)
        _, complete = await run_tool(environment, call, mail_plan_day='2026-06-05', prefetched_web_batch=batch)
        self.assertEqual(complete, {'ok': True, 'path': '/tmp/web-plan-scope.json', 'change_count': 1})
        environment.exec.assert_awaited_once()

    def test_web_plan_distinguishes_document_comparison_from_simple_updates(self):
        self.assertTrue(needs_web_plan('Đối chiếu số tiền theo tài liệu. Không thực hiện thao tác nào khác.'))
        self.assertFalse(needs_web_plan('Đánh dấu bản ghi đã đọc. Không thực hiện thao tác nào khác.'))
        self.assertFalse(needs_web_plan('Tính theo số lượng. Ghi kết quả.'))

    def test_post_form_reminder_keeps_distinct_actions_at_the_same_endpoint(self):
        root = 'http://app.local'
        action = f'{root}/save'

        def ticket(key):
            return {'url': action, 'method': 'POST', 'fields': [
                {'name': 'id', 'type': 'hidden', 'value': 'internal'},
                {'name': f'status[{key}]', 'type': 'select'},
            ]}

        inbox = {'url': action, 'method': 'POST', 'fields': [
            {'name': 'mail[recipient]', 'type': 'input'}, {'name': 'mail[body]', 'type': 'textarea'},
        ]}
        reading = {'url': action, 'method': 'GET', 'fields': []}
        forms = observed_post_forms({
            f'{root}/ticket/1': {'forms': [ticket('case-1')]},
            f'{root}/mailbox': {'forms': [inbox, reading]},
            f'{root}/ticket/2': {'forms': [ticket('case-2')]},
        })
        self.assertEqual(forms, [
            {'page_url': f'{root}/ticket/2', 'form_url': action, 'fields': ['status[case-2]']},
            {'page_url': f'{root}/mailbox', 'form_url': action, 'fields': ['mail[recipient]', 'mail[body]']},
        ])
        distinct_actions = observed_post_forms({
            f'{root}/order/3': {'forms': [{**ticket('case-3'), 'submit_labels': ['Lưu ghi chú']}]},
            f'{root}/order/4': {'forms': [{**ticket('case-4'), 'submit_labels': ['Xác nhận giao'],
                                          'heading': 'Cập nhật giao hàng'}]},
        })
        self.assertEqual([hint['submit_labels'] for hint in distinct_actions], [['Xác nhận giao'], ['Lưu ghi chú']])
        self.assertEqual(distinct_actions[0]['heading'], 'Cập nhật giao hàng')

    def test_web_start_indexes_an_explicit_document_folder_and_skips_output_and_forbidden_folders(self):
        instruction = (
            'Mở https://docs.local/ với cookie `/app/.session`.\n'
            'Không đọc tài liệu trong `/app/older/`.\n'
            'Xem tài liệu trong `/app/output/`.\n'
            'Đối chiếu với các tài liệu nguồn nằm trong `/app/source bundle/`.\n'
            'Ghi `/app/output/report.json`.\n'
        )
        reads = initial_reads(instruction, web_workflow=True)
        self.assertEqual([read.name for read in reads], ['read_web', 'index_pdfs'])
        self.assertEqual(json.loads(reads[-1].arguments), {'path': '/app/source bundle/', 'max_pages': 3})
        self.assertFalse(any(read.name == 'index_pdfs' for read in initial_reads(instruction)))

    def test_web_source_listing_includes_optional_policy_in_input_root(self):
        instruction = ('Đọc http://example.local/ với cookie `/app/.session`.\n'
                       'Đối chiếu chính sách bổ sung trong `/app/files/` nếu có.\n'
                       'Ghi `/app/output/report.json`.')
        reads = initial_reads(instruction, web_workflow=True)
        self.assertEqual([read.name for read in reads], ['read_web', 'run_shell'])
        listing = shlex.split(json.loads(reads[-1].arguments)['command'])
        self.assertEqual(json.loads(listing[-1]), ['/app/files/'])

    def test_web_start_requests_small_workbook_snapshot_from_named_input(self):
        source = '/app/in/lookup.xlsx'
        instruction = f'Mở https://app.local với cookie `/app/.session`, đối chiếu `{source}`. Ghi `/app/output/a.json`.'
        workbook = next(read for read in initial_reads(instruction, web_workflow=True) if read.name == 'read_table')
        self.assertEqual(json.loads(workbook.arguments), {'path': source, 'overview': True, 'snapshot': True})

    def test_web_attachment_default_requires_source_instruction_and_respects_exclusions(self):
        self.assertTrue(reads_web_attachments('Đọc thư và các tệp đính kèm.'))
        self.assertTrue(reads_web_attachments('Dữ liệu nằm trong tệp đính kèm, mở từ thư.'))
        self.assertTrue(reads_web_attachments('Số nguồn nằm trên tem thiết bị đính kèm, mở từ thư.'))
        self.assertTrue(reads_web_attachments('Hóa đơn XML `bill_*.xml` đính kèm thư, mở từ thư.'))
        self.assertFalse(reads_web_attachments('Không mở hóa đơn XML `bill_*.xml` đính kèm thư.'))
        self.assertFalse(reads_web_attachments('Đọc nội dung thư. Không mở các tệp đính kèm.'))
        self.assertFalse(reads_web_attachments('Ghi danh sách tên tệp đính kèm.'))

    def test_web_start_indexes_only_the_declared_pdf_pattern_and_reads_the_named_ledger(self):
        instruction = ('Mở https://app.local với cookie `/app/.session`.\n'
                       'Đọc `/app/files/orders/order-*.pdf` và `/app/files/ledger.csv`.\n'
                       'Hóa đơn XML `bill_*.xml` đính kèm thư, mở từ thư.\n'
                       'Ghi `/app/output/report.json`.')
        reads = {read.name: json.loads(read.arguments) for read in initial_reads(instruction, web_workflow=True)}
        self.assertEqual(reads['index_pdfs'], {'path': '/app/files/orders', 'file_pattern': 'order-*.pdf',
                                               'max_pages': 3, 'visual_check': True, 'row_layout': True})
        self.assertEqual(reads['read_table'], {'path': '/app/files/ledger.csv', 'max_rows': 5})
        self.assertNotIn('read_document', reads)

    def test_mail_prefetch_requires_one_explicit_received_day(self):
        self.assertEqual(str(requested_inbox_day('Đọc các thư nhận được trong ngày 5/6/2026.')), '2026-06-05')
        self.assertIsNone(requested_inbox_day('Gửi báo cáo ngày 05/06/2026.'))
        self.assertIsNone(requested_inbox_day('Đọc thư nhận trong ngày 05/06/2026 đến 06/06/2026.'))
        self.assertIsNone(requested_inbox_day('Đọc thư nhận trong ngày 45/06/2026.'))

    def test_inventory_count_window_requires_two_distinct_explicit_dates(self):
        self.assertEqual(inventory_count_window('Cuối ngày 25.02.2025 đã kiểm đếm. Hôm nay là 2025-03-02.'),
                         ('2025-02-25', '2025-03-02'))
        self.assertEqual(inventory_count_window('Ngày chốt kiểm kê là 7/4/2025. Hôm nay là 9/4/2025.'),
                         ('2025-04-07', '2025-04-09'))
        for instruction in (
            'Cuối ngày 10/02/2025 đã kiểm đếm.',
            'Cuối ngày 10/02/2025 đã kiểm đếm. Hôm nay là 10/02/2025.',
            'Cuối ngày 30/02/2025 đã kiểm đếm. Hôm nay là 2/3/2025.',
            'Cuối ngày 10/02/2025 và cuối ngày 12/02/2025. Hôm nay là 13/02/2025.',
        ):
            self.assertIsNone(inventory_count_window(instruction))

    def test_package_catalog_uses_required_filenames_from_the_original_text_layer(self):
        path = package_output_path('Sao chép vào `/app/output/bundle/<tên tệp nộp bắt buộc>`.')
        self.assertEqual(path, '/app/output/bundle')
        self.assertIsNone(package_output_path('Sao chép vào `/app/output/../source/<tên đích>`.'))
        read = {'format': 'pdf', 'lines': [
            'Loại   Mô tả      Tên tệp nộp bắt buộc', 'G01    Giấy phép    01_business.pdf',
            '', 'F03    Báo cáo    02_finance.xlsx', 'ngoài danh mục',
        ]}
        self.assertEqual(document_package_catalog(read), {'G01': '01_business.pdf', 'F03': '02_finance.xlsx'})
        self.assertEqual(document_package_catalog({**read, 'ocr': True}), {})
        self.assertEqual(document_package_catalog({**read, 'next_page': 2}), {})

    def test_package_report_uses_empty_code_list_and_keeps_duplicate_filenames_separate(self):
        name = '/app/output/result.json'
        instruction = (f'Ghi `{name}` theo mẫu.\n\n```json\n'
                       '{"included": ["<mã>", ...], "expired": ["<mã loại>", ...], '
                       '"duplicate_files": [["<tên tệp A>", "<tên tệp B>"], ...]}\n```')
        fields = package_report_code_fields(instruction, name)
        self.assertEqual(fields, ['included', 'expired'])
        ns = {}
        exec(JSON_OUTPUT_CHECK, ns)
        shape = {'root_keys': ['included', 'expired', 'duplicate_files'], 'catalog_fields': fields,
                 'catalog_codes': ['A01', 'B01']}
        report = {'included': ['A01'], 'expired': [], 'duplicate_files': [['a.pdf', 'b.pdf']]}
        self.assertEqual(ns['output_shape'](report, shape)['status'], 'ok')
        failure = ns['output_shape']({**report, 'expired': ['Không']}, shape)
        self.assertEqual(failure, {'status': 'invalid_catalog_codes', 'fields': ['expired'],
                                   'catalog_codes': ['A01', 'B01']})
        scanned_catalog = {**shape, 'catalog_codes': []}
        self.assertEqual(ns['output_shape'](report, scanned_catalog)['status'], 'ok')
        failure = ns['output_shape']({**report, 'included': ['a.pdf'], 'expired': ['Không']}, scanned_catalog)
        self.assertEqual(failure, {'status': 'invalid_catalog_codes', 'fields': ['included', 'expired'],
                                   'catalog_codes': []})

    def test_package_review_accepts_a_subset_of_catalog_names_and_reports_an_original_filename(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            declared = {'allowed_filenames': ['01_business.pdf', '02_finance.xlsx']}
            command_args = ['check', json.dumps({folder: declared}), folder]
            (root / '01_business.pdf').write_bytes(b'pdf')
            with patch.object(sys, 'argv', command_args), patch('builtins.print') as printer:
                exec(CHECK_OUTPUTS, {})
            check, = json.loads(printer.call_args.args[0])
            self.assertEqual(check['status'], 'ok')

            (root / 'incoming.pdf').write_bytes(b'pdf')
            with patch.object(sys, 'argv', command_args), patch('builtins.print') as printer:
                exec(CHECK_OUTPUTS, {})
            check, = json.loads(printer.call_args.args[0])
            self.assertEqual(check['status'], 'unexpected_filenames')
            self.assertEqual(check['unexpected_filenames'], ['incoming.pdf'])

            command_args[1] = json.dumps({folder: {'unique_contents': True}})
            with patch.object(sys, 'argv', command_args), patch('builtins.print') as printer:
                exec(CHECK_OUTPUTS, {})
            check, = json.loads(printer.call_args.args[0])
            self.assertEqual(check['status'], 'duplicate_contents')
            self.assertEqual(check['duplicate_contents'], [['01_business.pdf', 'incoming.pdf']])

    async def test_mail_submission_checks_declared_labels_before_sending(self):
        url = 'http://mail.local:8080/inbox'
        sources = {url: {'cookie_file': '/app/.session', 'data_path': '/tmp/page.json'}}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "url": "http://mail.local:8080/inbox"}', stderr='',
        )))
        labels = ('Kết quả', 'Số lượng')
        call = SimpleNamespace(name='submit_web_form')
        fields = {'MAIL[DEN]': 'example@test.invalid', 'MAIL[NOI_DUNG]': 'Ket qua: Đã kiểm\nSố lượng: 3'}
        args = {'page_url': url, 'form_url': '/send', 'fields': fields, 'captured_page': ''}
        for body in ('Ket qua: Đã kiểm\nSố lượng: 3', 'Kết quả: Đã kiểm\nKết quả:\nSố lượng: 3'):
            fields['MAIL[NOI_DUNG]'] = body
            call.arguments = json.dumps(args)
            _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources, mail_labels=labels)
            self.assertEqual(result['error'], 'invalid_mail_fields')
            self.assertEqual(result['labels'], ['Kết quả'])
        environment.exec.assert_not_awaited()

        fields['MAIL[NOI_DUNG]'] = 'Chào bạn\nKết quả: Đã kiểm\nSố lượng: 3'
        fields['MAIL[DEN]'] = 'Bộ phận tiếp nhận'
        call.arguments = json.dumps(args)
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources, mail_labels=labels)
        self.assertEqual(result['error'], 'invalid_mail_fields')
        self.assertIn('recipient', result)
        environment.exec.assert_not_awaited()

        fields['MAIL[DEN]'] = 'example@test.invalid'
        call.arguments = json.dumps(args)
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources, mail_labels=labels)
        self.assertTrue(result['ok'])
        environment.exec.assert_awaited_once()

    def test_declared_mail_labels_use_literal_templates_in_the_task(self):
        instruction = ('Gửi đúng một thư, gồm hai dòng `Số kiện: <số nguyên>` và '
                       '`Kết quả: ACCEPTED | REFUSED`. Sau cùng lưu `/app/output/report.json`.')
        self.assertEqual(declared_mail_labels(instruction), ('Số kiện', 'Kết quả'))
        self.assertEqual(declared_mail_labels('Ghi báo cáo với dòng `Số kiện: <số nguyên>`.'), ())

    def test_pdf_ocr_opens_the_actual_page_when_it_contains_a_filename_table(self):
        source = {'path': '/tmp/sample.pdf'}
        report = {'ok': True, 'ocr': True, 'page': 3, 'lines': ['A 01_don . pdf', 'B 02_bang.XLSX']}
        self.assertEqual(web_ocr_visual_source('read_document', source, report), {**source, 'page': 3})
        self.assertEqual(web_ocr_visual_source('ocr_image', source, {**report, 'ocr': False}), {**source, 'page': 3})
        self.assertIsNone(web_ocr_visual_source('read_document', source, {**report, 'ocr': False}))
        self.assertIsNone(web_ocr_visual_source('read_document', source, {**report, 'lines': ['Mẫu.pdf']}))
        self.assertIsNone(web_ocr_visual_source('ocr_image', source, {**report, 'lines': ['Mẫu.pdf']}))

    async def test_read_web_rows_uses_only_saved_page_paths_and_reuses_cookie(self):
        path = '/tmp/web/page-1.json'
        sources = {'http://mail.local/': {'data_path': path, 'cookie_file': '/app/.session'}}
        args = {'data_path': path, 'table_index': 1, 'row_indices': [0, 3], 'download_attachments': True}
        call = SimpleNamespace(name='read_web_rows', arguments=json.dumps(args))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "helper_dir": "/tmp/web-2", "pages": []}')))
        _, result = await run_tool(environment, call, web_sources=sources)
        self.assertEqual(result['cookie_file'], '/app/.session')

        payload = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(payload, {'table': {'path': path, 'table_index': 1, 'row_indices': [0, 3]},
                                   'download_attachments': True, 'cookie_file': '/app/.session'})
        call.arguments = json.dumps({**args, 'data_path': '/tmp/web/unknown.json'})
        _, result = await run_tool(environment, call, web_sources=sources)
        self.assertEqual(result['error'], 'unobserved_page')
        self.assertEqual(environment.exec.await_count, 1)
        prefix = {'column': 2, 'value': '2026-05-03'}
        call.arguments = json.dumps({**args, 'cell_prefix': prefix})
        _, result = await run_tool(environment, call, web_sources=sources)
        self.assertEqual(result['error'], 'invalid_arguments')
        self.assertEqual(environment.exec.await_count, 1)
        call.arguments = json.dumps({**args, 'row_indices': None, 'cell_prefix': prefix})
        _, result = await run_tool(environment, call, web_sources=sources)
        self.assertTrue(result['ok'])
        payload = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(payload['table']['cell_prefix'], prefix)
        await run_tool(environment, call, web_sources=sources, inherit_listing_fields=True)
        payload = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertIs(payload.pop('inherit_listing_fields'), True)
        self.assertEqual(payload['table']['cell_prefix'], prefix)

    async def test_read_web_rows_accepts_positions_in_the_prefetched_mail_index(self):
        index = '/tmp/batch/pages-index.json'
        pages = [{'url': f'https://mail.example.test/{row}', 'data_path': f'/tmp/batch/page-{row}.json'}
                 for row in range(3)]
        failed = {'url': 'https://mail.example.test/unavailable', 'error': 'HTTPError'}
        prefetched = {'arguments': {'data_path': '/tmp/inbox/page-1.json', 'table_index': 0,
                                    'download_attachments': True},
                      'result': {'ok': True, 'pages': [pages[0], failed, *pages[1:]],
                                 'batch_index': {'path': index, 'count': 3}}}
        environment = SimpleNamespace(exec=AsyncMock())
        arguments = {'data_path': index, 'table_index': 0, 'row_indices': [2, 0, 2],
                     'download_attachments': True}
        call = SimpleNamespace(name='read_web_rows', arguments=json.dumps(arguments))
        _, selected = await run_tool(environment, call, prefetched_web_batch=prefetched)
        self.assertEqual(selected['pages'], [pages[2], pages[0]])
        self.assertTrue(selected['reused_prefetch'])
        call.arguments = json.dumps({**arguments, 'row_indices': None})
        _, all_saved = await run_tool(environment, call, prefetched_web_batch=prefetched)
        self.assertEqual(all_saved['pages'], pages)
        call.arguments = json.dumps({**arguments, 'row_indices': [3]})
        _, invalid = await run_tool(environment, call, prefetched_web_batch=prefetched)
        self.assertEqual(invalid['error'], 'invalid_arguments')
        environment.exec.assert_not_awaited()

    async def test_prefetched_mail_rows_return_evidence_for_the_requested_pages(self):
        data_path = '/tmp/inbox/page-1.json'
        index = '/tmp/inbox/pages-index.json'
        evidence_path = '/tmp/inbox/mail-evidence.jsonl'
        record = {'id': 'M-1', 'data_path': data_path, 'body': 'Approved', 'attachments': []}
        batch = {
            'arguments': {'data_path': '/tmp/listing.json', 'table_index': 0},
            'result': {'ok': True, 'helper_dir': '/tmp/inbox', 'pages': [{'data_path': data_path}],
                       'batch_index': {'path': index, 'count': 1},
                       'inbox_batch': {'attachment_index': {'mail_timeline': {'evidence_path': evidence_path}}}},
        }
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([record]),
        )))
        call = SimpleNamespace(name='read_web_rows', arguments=json.dumps({
            'data_path': index, 'table_index': 0, 'row_indices': [0],
        }))
        _, result = await run_tool(environment, call, prefetched_web_batch=batch)
        self.assertEqual(result['mail_evidence'], [record])
        environment.exec.assert_awaited_once()
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(command[-3:-1], ['/tmp/inbox', evidence_path])
        self.assertEqual(json.loads(command[-1]), [data_path])

    async def test_web_rows_reuse_an_observed_batch_from_a_regular_read(self):
        index = '/tmp/records/pages-index.json'
        table = {'index': 0, 'headers': ['Code'], 'row_count': 3}
        page = {'url': 'http://app.local/records/1', 'data_path': '/tmp/records/page-1.json', 'tables': [table]}
        batch = {index: {'arguments': {'urls': [page['url']]}, 'result': {
            'ok': True, 'helper_dir': '/tmp/records', 'pages': [page], 'batch_index': {'path': index, 'count': 1},
        }}}
        args = {'data_path': index, 'table_index': 0, 'row_indices': [0]}
        environment = SimpleNamespace(exec=AsyncMock())
        call = SimpleNamespace(name='read_web_rows', arguments=json.dumps(args))
        _, saved = await run_tool(environment, call, observed_web_batches=batch)
        self.assertEqual(saved['pages'], [page])
        self.assertTrue(saved['reused_prefetch'])
        call.arguments = json.dumps({**args, 'row_indices': [1, 2]})
        _, wrong_index = await run_tool(environment, call, observed_web_batches=batch)
        self.assertEqual(wrong_index['page_count'], 1)
        self.assertEqual(wrong_index['table_sources'], [page])
        call.arguments = json.dumps({**args, 'download_attachments': True})
        _, not_downloaded = await run_tool(environment, call, observed_web_batches=batch)
        self.assertEqual(not_downloaded['error'], 'attachments_not_downloaded')
        call.arguments = json.dumps({**args, 'data_path': '/tmp/unknown/pages-index.json'})
        _, unknown = await run_tool(environment, call, observed_web_batches=batch)
        self.assertEqual(unknown['error'], 'unobserved_page')
        environment.exec.assert_not_awaited()

    async def test_read_web_rows_can_reuse_already_observed_listing_after_rereading_same_url(self):
        url = 'http://mail.local/inbox'
        first_path, second_path = '/tmp/read-first/page-1.json', '/tmp/read-second/page-1.json'
        table = {'index': 0, 'headers': ['Người gửi', 'Tiêu đề']}
        first = saved_web_sources([{'url': url, 'data_path': first_path, 'tables': [table]}], '/app/.session')
        updated = saved_web_sources([{'url': url, 'data_path': second_path, 'tables': [table]}], '/app/.session', first)
        args = {'data_path': first_path, 'table_index': 0, 'download_attachments': True}
        self.assertTrue(observed_mail_table(args, updated))
        self.assertFalse(observed_mail_table({**args, 'data_path': '/tmp/unseen/page-1.json'}, updated))
        read = AsyncMock(return_value={'ok': True})
        with patch('personal_harness.tool_runtime.collect_web_pages', read):
            call = SimpleNamespace(name='read_web_rows', arguments=json.dumps(args))
            _, result = await run_tool(SimpleNamespace(), call, web_sources=updated)
        self.assertTrue(result['ok'])
        self.assertEqual(read.await_args.args[1]['table']['path'], first_path)
        self.assertEqual(read.await_args.args[1]['cookie_file'], '/app/.session')
        self.assertEqual(updated[url]['data_path'], second_path)

    async def test_read_web_allows_large_page_batches_with_one_origin(self):
        urls = [f'http://mail.local/message/{index}' for index in range(25)]
        call = SimpleNamespace(name='read_web', arguments=json.dumps({'urls': urls}))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "helper_dir": "/tmp/web", "pages": []}')))
        _, result = await run_tool(environment, call)
        self.assertTrue(result['ok'])
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1])['urls'], urls)
        call.arguments = json.dumps({'urls': [*urls, 'http://other.local/']})
        _, result = await run_tool(environment, call)
        self.assertEqual(result['error'], 'mixed_origins')
        call.arguments = json.dumps({'urls': urls, 'download': True})
        _, result = await run_tool(environment, call)
        self.assertEqual(result['error'], 'invalid_arguments')
        self.assertEqual(environment.exec.await_count, 1)
        call.arguments = json.dumps({'urls': urls, 'download_attachments': True})
        _, result = await run_tool(environment, call)
        self.assertTrue(result['ok'])
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1])['urls'], urls)

    async def test_read_web_passes_an_attachment_template_only_with_downloads_enabled(self):
        args = {'urls': ['http://mail.local/message/1'], 'attachment_template': '/files/{filename}'}
        call = SimpleNamespace(name='read_web', arguments=json.dumps(args))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "helper_dir": "/tmp/web", "pages": []}')))
        _, result = await run_tool(environment, call)
        self.assertEqual(result['error'], 'invalid_arguments')
        environment.exec.assert_not_awaited()
        call.arguments = json.dumps({**args, 'download_attachments': True})
        _, result = await run_tool(environment, call)
        self.assertTrue(result['ok'])
        payload = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(payload['attachment_template'], args['attachment_template'])

    async def test_read_web_decodes_nested_json_without_passing_a_cookie_to_another_origin(self):
        root = 'http://mail.local/'
        urls = [f'{root}message/{index}' for index in range(25)]
        sources = {root: {'cookie_file': '/app/.session'}, 'http://another.local/': {'cookie_file': '/app/.alt'}}
        call = SimpleNamespace(name='read_web', arguments=json.dumps({'urls': json.dumps(urls)}))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "helper_dir": "/tmp/web", "pages": []}')))
        arguments, result = await run_tool(environment, call, web_sources=sources)
        self.assertTrue(result['ok'])
        self.assertEqual(arguments, {'urls': urls, 'cookie_file': '/app/.session'})
        call.arguments = json.dumps({'urls': json.dumps([*urls, 'http://another.local/'])})
        arguments, result = await run_tool(environment, call, web_sources=sources)
        self.assertEqual(result['error'], 'mixed_origins')
        self.assertNotIn('cookie_file', arguments)
        environment.exec.assert_awaited_once()

    async def test_web_form_reuses_cookie_path_from_previously_read_page(self):
        url = 'http://mail.local:8080/inbox'
        sources = {url: {'data_path': '/tmp/web/page.json', 'cookie_file': '/app/.session'}}
        fields = {'body': 'Thư trả lời\nĐã nhận'}
        args = {'page_url': url, 'form_url': '/send', 'fields': fields}
        call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(args))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='HARNESS_WEB_WRITE=POST /send HTTP 200\n'
                                  '{"ok": true, "captured_page": "/tmp/web-response-abc.json"}', stderr='')))
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertEqual(result['captured_page'], '/tmp/web-response-abc.json')
        self.assertEqual(result['http_write_responses'], {'total': 1, 'sample': ['POST /send HTTP 200']})
        _, helper, payload = shlex.split(environment.exec.await_args.args[0])[-3:]
        self.assertEqual(helper, '/tmp/web/task_web.py')
        self.assertEqual(json.loads(payload), {**args, 'cookie_file': '/app/.session'})

        call.arguments = json.dumps({**args, 'page_url': 'http://other.local/inbox'})
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertEqual(result['error'], 'unobserved_form')
        self.assertEqual(environment.exec.await_count, 1)

    async def test_stock_form_acknowledges_only_a_fresh_matching_save_count(self):
        root = 'http://inventory.local/counts'
        scope = {'warehouse': 'DEP-14', 'reference': 'KK-214', 'report_path': '/app/output/count.json'}
        fields = {'MOI[SO_BB]': 'KK-214', 'DC[DEP-14/Z-1]': '3', 'DC[DEP-14/Z-2]': '-2'}
        args = {'page_url': root, 'form_url': '/save', 'fields': fields}
        reader = {}
        exec(WEB_READER_PROGRAM, reader)
        reader['submit_form'] = MagicMock(side_effect=[
            reader['parse_page']('<p>Đã lưu 1 thay đổi.</p>', root),
            reader['parse_page']('<p>Đã lưu 2 thay đổi.</p>', root),
        ])
        with patch('runpy.run_path', return_value=reader), patch.object(
            sys, 'argv', ['write', '/tmp/web/task_web.py', json.dumps(args)],
        ), patch.dict('os.environ', {'VNPT_HARNESS_STOCK_SCOPE': json.dumps(scope)}), patch('builtins.print') as printed:
            exec(WEB_WRITE_ENTRYPOINT, {})
            exec(WEB_WRITE_ENTRYPOINT, {})
        partial, complete = [call.args[0] for call in printed.call_args_list]
        receipts = ['HARNESS_WEB_WRITE=POST /save HTTP 200\n', 'HARNESS_WEB_REPLAY=POST /save\n']
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=body, stderr=receipt)
            for body, receipt in [(partial, receipts[0]), (complete, receipts[1]), (complete, receipts[0])]
        ]))
        call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(args))
        for _ in range(2):
            _, result = await run_tool(environment, call, web_helper='/tmp/web',
                                       web_sources={root: {}}, stock_write_scope=scope)
            self.assertNotIn('stock_saved_adjustments', result)
        _, result = await run_tool(environment, call, web_helper='/tmp/web',
                                   web_sources={root: {}}, stock_write_scope=scope)
        self.assertEqual(result['stock_saved_adjustments'], [
            ['DEP-14', 'Z-1', '3', 'KK-214'], ['DEP-14', 'Z-2', '-2', 'KK-214'],
        ])

    async def test_web_form_exposes_receipt_rows_but_does_not_register_replayed_forms(self):
        root = 'http://shop.local/order/42'
        receipt = 'http://shop.local/receipt/17'
        reader = {}
        exec(WEB_READER_PROGRAM, reader)
        page = reader['parse_page'](
            '<table><tr><th>SKU</th><th>Quantity</th></tr><tr><td>A17</td><td>4</td></tr></table>'
            '<form action="/receipt/17/reverse" method="post"><input name="reason"></form>',
            receipt,
        )
        reader['submit_form'] = MagicMock(return_value=page)
        arguments = {'page_url': root, 'form_url': root + '/receive', 'fields': {'quantity_A17': '4'}}
        with patch('runpy.run_path', return_value=reader), patch.object(
            sys, 'argv', ['write', '/tmp/web/task_web.py', json.dumps(arguments)]
        ), patch('builtins.print') as printed:
            exec(WEB_WRITE_ENTRYPOINT, {})

        response = printed.call_args.args[0]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=response, stderr='HARNESS_WEB_REPLAY=POST /order/42/receive\n'),
            SimpleNamespace(return_code=0, stdout=response, stderr='HARNESS_WEB_WRITE=POST /order/42/receive HTTP 200\n'),
        ]))
        sources = {root: {'cookie_file': '/app/.session'}}
        call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(arguments))
        _, replay = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertNotIn('http_write_responses', replay)
        self.assertEqual(replay['http_write_replays']['total'], 1)
        self.assertNotIn(receipt, sources)
        _, fresh = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertEqual(fresh['tables'][0]['sample_rows'], [['A17', '4']])
        self.assertEqual(fresh['http_write_responses']['total'], 1)
        self.assertIn(receipt, sources)

    async def test_web_form_finds_the_observed_form_when_the_record_page_has_no_form(self):
        inbox = 'http://mail.local:8080/inbox'
        letter = 'http://mail.local:8080/inbox/12'
        action = 'http://mail.local:8080/send'
        sources = {letter: {'data_path': '/tmp/letter.json'}, inbox: {'cookie_file': '/app/.session', 'forms': [
            {'url': action, 'method': 'POST', 'fields': [{'name': 'body'}]},
        ]}}
        args = {'page_url': letter, 'form_url': action, 'fields': {'body': 'Reply'}, 'operation_key': 'reply 12'}
        call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(args))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true}')))
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertTrue(result['ok'])
        payload = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(payload, {**args, 'page_url': inbox, 'cookie_file': '/app/.session'})

    async def test_form_returned_after_post_can_be_used_for_the_next_observed_write(self):
        root = 'http://app.local'
        listing = f'{root}/records'
        record = f'{listing}/42'
        add_line = f'{record}/lines'
        sources = {listing: {'cookie_file': '/app/.session', 'data_path': '/tmp/list.json'}}
        response_form = {'url': add_line, 'method': 'POST', 'fields': [{'name': 'amount'}]}
        responses = [
            {'ok': True, 'url': record, 'forms': [response_form]},
            {'ok': True, 'url': record},
            {'ok': True, 'url': 'http://other.local/records', 'forms': [response_form]},
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='') for result in responses
        ]))
        call = SimpleNamespace(name='submit_web_form')
        for page_url, form_url, fields in (
            (listing, '/create', {'target': 'customer'}), (record, add_line, {'amount': '21'}),
            (listing, '/create', {'target': 'other'}),
        ):
            call.arguments = json.dumps({'page_url': page_url, 'form_url': form_url, 'fields': fields})
            _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
            self.assertTrue(result['ok'])
        self.assertEqual(sources[record], {'cookie_file': '/app/.session', 'forms': [response_form]})
        self.assertNotIn('http://other.local/records', sources)

    async def test_web_json_post_requires_a_known_origin_and_receives_the_new_record_id(self):
        endpoint = 'http://shop.local:8080/api/records'
        sources = {'http://shop.local:8080/': {'data_path': '/tmp/web/start.json', 'cookie_file': '/app/.session'}}
        args = {'url': endpoint, 'body': {'code': 'A', 'amount': 12}}
        call = SimpleNamespace(name='submit_web_json', arguments=json.dumps(args))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok": true, "response": {"id": "new-record"}}')))
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertEqual(result['response']['id'], 'new-record')
        self.assertEqual(json.loads(shlex.split(environment.exec.await_args.args[0])[-1]),
                         {**args, 'cookie_file': '/app/.session'})
        call.arguments = json.dumps({**args, 'url': 'http://other.local/api/records'})
        _, result = await run_tool(environment, call, web_helper='/tmp/web', web_sources=sources)
        self.assertEqual(result['error'], 'unobserved_form')
        self.assertEqual(environment.exec.await_count, 1)

    async def test_x11_rejects_invalid_batches_before_executing(self):
        environment = SimpleNamespace(exec=AsyncMock())
        for arguments in ({'clicks': [[12, 14], [17]]}, {'keys': ['bad key']}, {'fill': ['line\nbreak']},
                          {'click': [12, 14], 'clicks': [[12, 14]]}, {'option': 'KEEP'},
                          {'option': 'KEEP', 'click': [12, 14], 'keys': ['Return']},
                          {'option_region': [0, 0, 300, 200]}):
            with self.subTest(arguments=arguments):
                call = SimpleNamespace(name='view_screen', arguments=json.dumps({'display': ':99', **arguments}))
                _, result = await run_tool(environment, call)
                self.assertEqual(result['error'], 'invalid_arguments')
        environment.exec.assert_not_awaited()

    async def test_image_transcription_requires_a_seen_source_when_tracking_is_enabled(self):
        path = '/app/files/form.png'
        notes = SimpleNamespace(return_code=0, stdout='{"path":"/tmp/notes.json"}', stderr='')
        environment = SimpleNamespace(exec=AsyncMock(return_value=notes))
        call = SimpleNamespace(name='record_image_text', arguments=json.dumps({
            'sources': [{'path': path, 'text': 'Mã: 0004'}],
        }))

        _, rejected = await run_tool(environment, call, observed_image_paths=set())
        self.assertEqual(rejected['error'], 'unobserved_source')
        self.assertEqual(rejected['paths'], [path])
        environment.exec.assert_not_awaited()
        _, accepted = await run_tool(environment, call, observed_image_paths={path})
        self.assertEqual(accepted['path'], '/tmp/notes.json')
        environment.exec.assert_awaited_once()

    async def test_failed_script_preserves_prior_web_write_responses(self):
        script_result = SimpleNamespace(return_code=1, stdout='HARNESS_WEB_WRITE=POST /prepare HTTP 200\ncalculated\n',
                                        stderr='HARNESS_WEB_REPLAY=POST /prepare\n'
                                               'HARNESS_WEB_WRITE=POST /records HTTP 201\nNameError: bad name\n')
        environment = SimpleNamespace(exec=AsyncMock(return_value=script_result))
        result = await run_shell(environment, {'command': 'update rows'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['http_write_responses'], {
            'total': 2, 'sample': ['POST /prepare HTTP 200', 'POST /records HTTP 201'],
        })
        self.assertEqual(result['http_write_replays'], {'total': 1, 'sample': ['POST /prepare']})
        self.assertEqual(result['stdout'], 'calculated\n')
        self.assertEqual(result['stderr'], 'NameError: bad name\n')

    async def test_harbor_docker_timeout_is_available_as_a_tool_result(self):
        environment = SimpleNamespace(exec=AsyncMock(side_effect=RuntimeError('Command timed out after 60 seconds')))
        result = await run_shell(environment, {'command': 'probe'})
        self.assertEqual(result['error'], 'timeout')
        self.assertIn('kiểm tra trạng thái', result['message'])

    async def test_exec_in_container_chunks_long_commands_on_winerror_206(self):
        ok = SimpleNamespace(return_code=0, stdout='ok', stderr='')
        direct_env = SimpleNamespace(exec=AsyncMock(return_value=ok))
        self.assertIs(await exec_in_container(direct_env, 'echo hi', 10), ok)
        direct_env.exec.assert_awaited_once_with('echo hi', timeout_sec=10)

        long_cmd = 'echo "' + ('tiếng Việt ' * 3650) + '"'
        self.assertGreater(len(long_cmd), 40_000)
        too_long = FileNotFoundError('The filename or extension is too long')
        too_long.winerror = 206
        calls = []
        staged = {}

        async def fake_exec(cmd, timeout_sec=None):
            calls.append((cmd, timeout_sec))
            if len(calls) == 1:
                raise too_long
            match = re.fullmatch(r"printf '%s' '([A-Za-z0-9+/=]+)' (>>?) (/tmp/\.vnpt-cmd-[0-9a-f]+\.b64)", cmd)
            if match:
                chunk, op, path = match.groups()
                self.assertLessEqual(len(chunk), 16_000)
                staged[path] = chunk if op == '>' else staged[path] + chunk
                return ok
            return ok

        chunk_env = SimpleNamespace(exec=AsyncMock(side_effect=fake_exec))
        result = await exec_in_container(chunk_env, long_cmd, 45)
        self.assertIs(result, ok)
        self.assertEqual(len(staged), 1)
        staging_path, b64_payload = next(iter(staged.items()))
        self.assertEqual(base64.b64decode(b64_payload).decode('utf-8'), long_cmd)
        self.assertIn(f'base64 -d {staging_path} > "$s"', calls[-1][0])
        self.assertIn('bash "$s"', calls[-1][0])
        self.assertEqual(calls[-1][1], 45)

        timeout_env = SimpleNamespace(exec=AsyncMock(side_effect=[
            too_long, ok, ok, ok, ok, RuntimeError('Command timed out after 45 seconds'), ok,
        ]))
        with self.assertRaises(TimeoutError):
            await exec_in_container(timeout_env, long_cmd, 45)

        calls.clear()
        staged.clear()
        too_long = OSError(errno.E2BIG, 'Docker argument exceeds the process limit')
        self.assertIs(await exec_in_container(chunk_env, long_cmd, 45), ok)
        self.assertEqual(base64.b64decode(next(iter(staged.values()))).decode('utf-8'), long_cmd)

    async def test_large_shell_result_preserves_samples_and_error(self):
        stdout = "head" + "x" * 10_000 + "tail"
        result = SimpleNamespace(stdout=stdout, stderr="request failed", return_code=3)
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))

        output = await run_shell(environment, {"command": "show-data"})

        self.assertEqual(output["exit_code"], 3)
        self.assertEqual(output["stdout_chars"], len(stdout))
        self.assertEqual(output["truncated"], ["stdout"])
        self.assertTrue(output["stdout"].startswith("head"))
        self.assertTrue(output["stdout"].endswith("tail"))
        self.assertEqual(output["stderr"], "request failed")

    async def test_json_builder_only_writes_declared_outputs(self):
        path = "/app/output/report.json"
        result = SimpleNamespace(stdout="saved", stderr="", return_code=0)
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))
        call = SimpleNamespace(name="build_json", arguments=json.dumps({"script": "result = {}", "path": path}))

        _, rejected = await run_tool(environment, call, json_outputs=("/app/output/other.json",))
        self.assertFalse(rejected["ok"])
        environment.exec.assert_not_awaited()
        call.arguments = json.dumps({"script": "result = {}"})
        _, accepted = await run_tool(environment, call, json_outputs=(path,))
        self.assertTrue(accepted["ok"])
        self.assertIn("result = {}", environment.exec.await_args.args[0])
        self.assertEqual(json_tool_for((path,))["function"]["parameters"]["required"], ["script"])
        for seconds in (0, 91, True):
            call.arguments = json.dumps({"script": "result = {}", "timeout_sec": seconds})
            _, rejected = await run_tool(environment, call, json_outputs=(path,))
            self.assertFalse(rejected["ok"])
        self.assertEqual(environment.exec.await_count, 1)
        call.arguments = json.dumps({"script": "result = {}", "timeout_sec": 2})
        _, accepted = await run_tool(environment, call, json_outputs=(path,))
        self.assertTrue(accepted["ok"])
        self.assertEqual(environment.exec.await_args.kwargs["timeout_sec"], 2)

    def test_json_builder_preserves_the_saved_data_and_can_read_live_state(self):
        url = 'https://example.test/rows'
        fetch = MagicMock(return_value={'amount': 6})
        load_batch = MagicMock(return_value={url: {'amount': 4}})
        load_records = MagicMock(return_value={url: {'fields': {'Record ID': 'R-4'}}})
        load_invoices = MagicMock(return_value=[{'header': {'shdon': '000041'}}])
        load_purchase_rows = MagicMock(return_value={'purchase.pdf': {'items': [{'quantity': 3}]}})
        load_stock = MagicMock(return_value=[])
        expiry = MagicMock(return_value='2026-01-31')
        helper = SimpleNamespace(fetch_json=fetch, fetch_json_pages=MagicMock(), fetch_page=MagicMock(),
                                 submit_form=MagicMock(), submit_checked_form=MagicMock(),
                                 load_web_batch=load_batch, load_web_records=load_records,
                                 load_invoice_attachments=load_invoices,
                                 purchase_order_rows=load_purchase_rows,
                                 stock_movements=load_stock,
                                 calendar_expiry=expiry, DEFAULT_COOKIE_FILES={}, selected_pdf_rows=MagicMock(),
                                 signed_totals=MagicMock(),
                                 origin=lambda url: 'example.test')
        with tempfile.TemporaryDirectory() as directory:
            output_root = Path(directory)
            source = output_root / 'source.json'
            output = output_root / 'report.json'
            saved_plan = output_root / 'plan.json'
            index = str(output_root / 'pages-index.json')
            source.write_text('{"amount": 4}', encoding='utf-8')
            saved_plan.write_text('{"checks": ["Matched source number."]}', encoding='utf-8')
            sources = {url: {'json_path': str(source), 'cookie_file': '/app/.session'}}
            script = (f'result = {{"before": load_json({url!r})["amount"], "after": fetch_json({url!r})["amount"], '
                      f'"batch": load_web_batch({index!r})[{url!r}]["amount"], '
                      f'"record": load_web_records({index!r})[{url!r}]["fields"]["Record ID"], '
                      '"expiry": calendar_expiry("2025-01-31", 12), "checks": plan["checks"], '
                      '"number": source_data["invoices"][0]["header"]["shdon"], '
                      '"quantity": source_data["purchase_orders"]["purchase.pdf"]["items"][0]["quantity"]}')
            args = ['build_json', str(output), directory, script, json.dumps(sources),
                    '["before", "after", "batch", "record", "expiry", "checks", "number", "quantity"]',
                    str(saved_plan), json.dumps({'invoice_batches': [index], 'pdf_index': 'purchase-index'})]
            program = BUILD_JSON.replace("Path('/app/output')", f"Path({directory!r})")
            with patch.dict(sys.modules, {'task_web': helper}), patch.object(sys, 'argv', args), patch.object(sys, 'path', sys.path.copy()):
                exec(program, {})
            self.assertEqual(json.loads(output.read_bytes()),
                             {'before': 4, 'after': 6, 'batch': 4, 'record': 'R-4', 'expiry': '2026-01-31',
                              'checks': ['Matched source number.'], 'number': '000041', 'quantity': 3})
        fetch.assert_called_once_with(url, cookie_file='/app/.session', method='GET', body=None, allow_repeat=False)
        load_batch.assert_called_once_with(index)
        load_records.assert_called_once_with(index)
        load_invoices.assert_called_once_with([index])
        load_purchase_rows.assert_called_once_with('purchase-index', active_label='Áp dụng')
        expiry.assert_called_once_with('2025-01-31', 12)

    async def test_failed_json_builder_reports_the_saved_python_for_repair(self):
        path = '/app/output/report.json'
        script = '/tmp/harness-python-checkpoint.py'
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=1, stdout=f'HARNESS_PYTHON_SCRIPT={script}\n',
            stderr=f'  File "{script}", line 2\nNameError: name \'value\' is not defined\n',
        )))
        call = SimpleNamespace(name='build_json', arguments=json.dumps({'script': 'result = value'}))
        _, result = await run_tool(environment, call, json_outputs=(path,))
        self.assertFalse(result['ok'])
        self.assertEqual(result['script_path'], script)
        self.assertEqual(result['stdout'], '')
        self.assertIn('NameError', result['stderr'])

    def test_paths_are_taken_from_the_instruction(self):
        instruction = (
            "Lưu `/app/output/báo cáo.json` và /app/output/table.csv. "
            "Kiểm tra `/app/output/`, /app/output/*.csv, /app/input.json và `/app/output/../input.json`."
        )
        self.assertEqual(output_paths(instruction), ["/app/output/báo cáo.json", "/app/output/table.csv"])

    def test_web_update_reads_the_validated_report_and_leaves_it_intact(self):
        url = 'https://example.test/records'
        submit = MagicMock()
        helper = SimpleNamespace(fetch_json=MagicMock(), fetch_json_pages=MagicMock(), fetch_page=MagicMock(),
                                 submit_form=submit, submit_checked_form=MagicMock(),
                                 load_web_batch=MagicMock(), load_web_records=MagicMock(),
                                 calendar_expiry=MagicMock(), origin=lambda url: 'example.test', DEFAULT_COOKIE_FILES={},
                                 selected_pdf_rows=MagicMock(), signed_totals=MagicMock())
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            sources = {url: {'cookie_file': '/app/.session'}}
            script = f'submit_form({url!r}, report["fields"], operation_key="record-adjustment")'
            args = ['update_web_state', str(output), directory, script, json.dumps(sources), '["fields"]']
            program = UPDATE_WEB_STATE.replace("Path('/app/output')", f"Path({directory!r})")
            with patch.dict(sys.modules, {'task_web': helper}), patch.object(sys, 'argv', args), patch.object(sys, 'path', sys.path.copy()):
                output.write_text('{}', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'missing_keys'):
                    exec(program, {})
                submit.assert_not_called()
                content = '{"fields": {"amount": 4}}'
                output.write_text(content, encoding='utf-8')
                exec(program, {})
                self.assertEqual(output.read_text(encoding='utf-8'), content)
        submit.assert_called_once_with(url, {'amount': 4}, form_url=None, cookie_file='/app/.session',
                                       allow_repeat=False, operation_key='record-adjustment')
        self.assertEqual(helper.DEFAULT_COOKIE_FILES, {'example.test': '/app/.session'})

    async def test_web_update_uses_the_saved_report_when_the_model_also_sends_a_report(self):
        path = '/app/output/report.json'
        script = 'print(report["amount"])'
        injected = {'amount': 87654321}
        call = SimpleNamespace(name='update_web_state', arguments=json.dumps({
            'script': script, 'report': injected, 'timeout_sec': 600,
        }))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='4', stderr='',
        )))
        _, result = await run_tool(environment, call, web_helper='/tmp/web', json_outputs=(path,))
        self.assertTrue(result['ok'])
        command = shlex.split(environment.exec.await_args.args[0])
        self.assertIn(path, command)
        self.assertIn(script, command)
        self.assertNotIn('87654321', environment.exec.await_args.args[0])
        self.assertEqual(environment.exec.await_args.kwargs['timeout_sec'], 90)

    def test_json_key_contract_comes_from_the_output_paragraph(self):
        path = "/app/output/report.json"
        prompt = f"Ghi `{path}`, dùng các khóa (`item`, `total`).\n\nDữ liệu nguồn có các khóa (`raw`, `id`)."
        self.assertEqual(json_output_requirements(prompt, [path]), {path: ("item", "total")})
        self.assertEqual(json_output_requirements("Chỉ đọc các khóa (`raw`, `id`).", [path]), {})

    def test_json_contract_uses_top_level_keys_in_fenced_template(self):
        path = '/app/output/result.json'
        prompt = (
            f'Ghi vào `{path}` theo cấu trúc sau.\n\n'
            '```json\n{"items": [{"id": "<mã>", "value": <số>}], "total": <số nguyên>}\n```\n'
        )
        self.assertEqual(json_output_requirements(prompt, [path]), {path: ('items', 'total')})

    def test_json_contract_handles_alternatives_and_abbreviated_lists(self):
        path = '/app/output/result.json'
        prefix = f'Ghi `{path}` theo định dạng.\n\n```json\n'
        prompt = prefix + '{"status":"DONE" | "REFUSED", "items":["<mã>", ...], "reason":<mã hoặc null>}\n```'
        self.assertEqual(json_output_requirements(prompt, [path]), {path: ('status', 'items', 'reason')})
        dynamic_keys = prefix + '{"ID-...":{"done":true | false}}\n```'
        self.assertEqual(json_output_requirements(dynamic_keys, [path]), {})
        self.assertEqual(json_output_requirements(dynamic_keys, [path], dynamic_maps=True), {
            path: {'key_prefix': 'ID-', 'entry_fields': ['done'], 'entry_enums': {'done': [True, False]}},
        })
        dynamic_states = prefix + '{"ID-...":{"status":"DONE" | "REFUSED","reason":<mã hoặc null>}}\n```'
        self.assertEqual(json_output_requirements(dynamic_states, [path], dynamic_maps=True), {
            path: {'key_prefix': 'ID-', 'entry_fields': ['status', 'reason'],
                   'entry_enums': {'status': ['DONE', 'REFUSED']}},
        })
        nested_entries = prefix + '{"items":{"ID-...":{"done":true | false}}}\n```'
        self.assertEqual(json_output_requirements(nested_entries, [path], dynamic_maps=True), {
            path: {'container_key': 'items', 'key_prefix': 'ID-', 'entry_fields': ['done'],
                   'entry_enums': {'done': [True, False]}},
        })
        dates = prefix + '{"items":{"ID-...":{"expiry":"YYYY-MM-DD" | null}}}\n```'
        self.assertEqual(json_output_requirements(dates, [path], dynamic_maps=True), {
            path: {'container_key': 'items', 'key_prefix': 'ID-', 'entry_fields': ['expiry'],
                   'entry_dates': {'expiry': True}},
        })

    def test_web_report_shape_checks_dynamic_keys_and_record_fields_before_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'answer.json'
            shape = {'key_prefix': 'CASE-', 'entry_fields': ['done', 'reason'], 'entry_enums': {'done': [True, False]}}
            report_args = ['check', json.dumps({str(output): shape}), str(output)]
            builder = BUILD_JSON.replace("Path('/app/output')", f'Path({directory!r})')
            good = {'CASE-12': {'done': False, 'reason': 'RULE'}}
            builder_args = ['build', str(output), '', f'result = {good!r}', '{}', json.dumps(shape)]
            with patch.object(sys, 'argv', builder_args), patch('builtins.print'):
                exec(builder, {})
            self.assertEqual(json.loads(output.read_bytes()), good)

            invalid = (
                {'ORDER-12': {'done': False, 'reason': 'RULE'}},
                {'CASE-12': {'done': False}},
                {'CASE-12': {'done': 0, 'reason': 'RULE'}},
                {'CASE-12': {'done': 'TODO', 'reason': 'RULE'}},
            )
            for bad in invalid:
                builder_args[3] = f'result = {bad!r}'
                with patch.object(sys, 'argv', builder_args), self.assertRaisesRegex(ValueError, 'invalid_entries'):
                    exec(builder, {})
                self.assertEqual(json.loads(output.read_bytes()), good)
                output.write_text(json.dumps(bad), encoding='utf-8')
                with patch.object(sys, 'argv', report_args), patch('builtins.print') as printer:
                    exec(CHECK_OUTPUTS, {})
                check, = json.loads(printer.call_args.args[0])
                self.assertEqual(check['status'], 'invalid_entries')
                output.write_text(json.dumps(good), encoding='utf-8')

            nested = {**shape, 'container_key': 'items'}
            report_args[1] = json.dumps({str(output): nested})
            for body, expected_status, expected_count in (
                ({'items': good}, 'ok', 1),
                ({'items': {}}, 'ok', 0),
                ({'items': invalid[0]}, 'invalid_entries', None),
                ({'items': []}, 'invalid_entries', None),
            ):
                output.write_text(json.dumps(body), encoding='utf-8')
                with patch.object(sys, 'argv', report_args), patch('builtins.print') as printer:
                    exec(CHECK_OUTPUTS, {})
                check, = json.loads(printer.call_args.args[0])
                self.assertEqual((check['status'], check.get('entry_count')), (expected_status, expected_count))

            date_shape = {'container_key': 'items', 'key_prefix': 'CASE-', 'entry_fields': ['expiry'],
                          'entry_dates': {'expiry': True}}
            report_args[1] = json.dumps({str(output): date_shape})
            builder_args[-1] = json.dumps(date_shape)
            for value, status in (('2024-02-29', 'ok'), (None, 'ok'), ('YYYY-MM-DD', 'invalid_entries'),
                                  ('2025-02-29', 'invalid_entries'), ('29/02/2024', 'invalid_entries')):
                body = {'items': {'CASE-12': {'expiry': value}}}
                output.write_text(json.dumps(body), encoding='utf-8')
                with patch.object(sys, 'argv', report_args), patch('builtins.print') as printer:
                    exec(CHECK_OUTPUTS, {})
                self.assertEqual(json.loads(printer.call_args.args[0])[0]['status'], status)
                if status == 'ok':
                    builder_args[3] = f'result = {body!r}'
                    with patch.object(sys, 'argv', builder_args), patch('builtins.print'):
                        exec(builder, {})
                    self.assertEqual(json.loads(output.read_bytes()), body)

    def test_report_with_dynamic_entries_and_sibling_lists_requires_nonnull_integer_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            instruction = (f'Ghi `{output}`.\n\n```json\n'
                           '{"records":{"ID-...":{"decision":"OK" | "REJECTED", "reason":null | "...", '
                           '"balance":<số đồng nguyên>, "sources":[<mã>, ...]}}, "rejects":["0000..."]}\n```')
            shape = json_output_requirements(instruction, [str(output)], dynamic_maps=True)[str(output)]
            self.assertEqual(shape['entry_integers'], ['balance'])
            self.assertEqual(shape['root_lists'], ['rejects'])
            self.assertEqual(shape['entry_enums'], {'decision': ['OK', 'REJECTED']})
            self.assertIn('số nguyên', json_tool_for([str(output)], {str(output): shape})['function']['description'])
            builder = BUILD_JSON.replace("Path('/app/output')", f'Path({directory!r})')
            row = {'decision': 'REJECTED', 'reason': 'RULE', 'balance': 0, 'sources': ['ENTRY-1']}
            good = {'records': {'ID-1': row}, 'rejects': ['00001']}
            invalid = [
                {**good, 'records': {'ID-1': {**row, 'balance': value}}} for value in (None, True, '0', 0.0)
            ]
            invalid.extend(({**good, 'records': {'ID-1': {**row, 'sources': None}}}, {**good, 'rejects': None}))
            with patch('builtins.print'):
                with patch.object(sys, 'argv', ['build', str(output), '', f'result = {good!r}', '{}', json.dumps(shape)]):
                    exec(builder, {})
                for candidate in invalid:
                    args = ['build', str(output), '', f'result = {candidate!r}', '{}', json.dumps(shape)]
                    with patch.object(sys, 'argv', args), self.assertRaisesRegex(ValueError, 'invalid_entries|invalid_lists'):
                        exec(builder, {})
            self.assertEqual(json.loads(output.read_bytes()), good)

    def test_web_update_marks_full_readback_only_when_every_reported_decision_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            entries = {'ID-1': {'status': 'DONE', 'reason_code': None},
                       'ID-2': {'status': 'REJECTED', 'reason_code': 'RULE'}}
            output.write_text(json.dumps({'records': entries}), encoding='utf-8')
            shape = {'container_key': 'records', 'key_prefix': 'ID-', 'entry_fields': ['status', 'reason_code'],
                     'entry_enums': {'status': ['DONE', 'REJECTED']}}
            program = UPDATE_WEB_STATE.replace("Path('/app/output')", f'Path({directory!r})')
            for verified, matches in ((entries, True), ({'ID-1': entries['ID-1']}, False),
                                      ({**entries, 'ID-2': {**entries['ID-2'], 'reason_code': None}}, False)):
                args = ['update', str(output), '', f'verified_records = {verified!r}', '{}', json.dumps(shape)]
                with patch.object(sys, 'argv', args), patch('builtins.print') as printer:
                    exec(program, {})
                found = any(call.args[0] == 'HARNESS_VERIFIED_RECORDS=2' for call in printer.call_args_list)
                self.assertEqual(found, matches)

    def test_explicit_cutoff_checks_reported_ledger_references_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            ledger = Path(directory) / 'ledger.csv'
            ledger.write_text('entry_id,posting_date\nR-1,2026-03-13\nR-2,2026-03-14\nR-3,2026-03-15\n')
            instruction = (f'Đối chiếu tại ngày chốt **2026-03-14**. Ghi `{output}`.\n\n```json\n'
                           '{"records":{"ID-...":{"sources":[<mã dòng sổ đã tính>, ...]}}, "rejects":[]}\n```')
            shape = json_output_requirements(instruction, [str(output)], dynamic_maps=True)[str(output)]
            table = {'path': str(ledger), 'rows': [{'values': ['entry_id', 'posting_date']}]}
            rule = ledger_reference_rule(instruction, shape, table)
            self.assertEqual(rule['cutoff'], '2026-03-14')
            self.assertIsNone(ledger_reference_rule(instruction.replace('ngày chốt', 'ngày lập'), shape, table))
            shape['dated_references'] = rule
            builder = BUILD_JSON.replace("Path('/app/output')", f'Path({directory!r})')
            with patch('builtins.print'):
                for codes, passed in ((['R-1', 'R-2'], True), (['R-2', 'R-3'], False),
                                      (['UNKNOWN'], False), (['R-2', 'R-2'], False)):
                    report = {'records': {'ID-1': {'sources': codes}}, 'rejects': []}
                    args = ['build', str(output), '', f'result = {report!r}', '{}', json.dumps(shape)]
                    with patch.object(sys, 'argv', args):
                        if passed:
                            exec(builder, {})
                        else:
                            with self.assertRaisesRegex(ValueError, 'invalid_ledger_references'):
                                exec(builder, {})
            self.assertEqual(json.loads(output.read_bytes())['records']['ID-1']['sources'], ['R-1', 'R-2'])

    def test_pending_scope_checks_all_saved_rows_even_when_the_preview_truncates(self):
        headers = ['Số phiếu', 'Bộ phận', 'Tình trạng']
        table = {'index': 0, 'headers': headers, 'sample_rows': [['ID-1', 'Phòng A', 'Chờ duyệt']]}
        rows = [
            ['ID-1', 'Phòng A', 'Chờ duyệt'],
            ['ID-2', 'Phòng B', 'Chờ duyệt'],
            ['ID-3', 'Phòng A', 'Đã duyệt'],
            ['ID-4', 'Phòng A', 'Chờ duyệt'],
        ]
        scope = {'container_key': 'records', 'key_prefix': 'ID-', 'entry_fields': ['result']}
        instruction = 'Xử lý mọi phiếu đang chờ duyệt của **Phòng A**.'
        with tempfile.TemporaryDirectory() as directory:
            saved = Path(directory) / 'page.json'
            saved.write_text(json.dumps({'tables': [{'headers': headers, 'rows': rows}]}), encoding='utf-8')
            pages = [{'data_path': str(saved), 'tables': [table]}]
            rule = pending_report_scope(instruction, scope, pages)
            self.assertIsNone(pending_report_scope('Xử lý một số phiếu.', scope, pages))
            requirements = {**scope, 'listing_scope': rule}
            namespace = {}
            exec(JSON_OUTPUT_CHECK, namespace)
            verify = namespace['output_shape']
            self.assertEqual(verify({'records': {}}, requirements),
                             {'status': 'missing_observed_records', 'missing': ['ID-1', 'ID-4']})
            report = {'records': {'ID-1': {'result': 'ok'}, 'ID-4': {'result': 'ok'}}}
            self.assertEqual(verify(report, requirements)['status'], 'ok')

    def test_reconciliation_prefetch_selects_observed_inventory_invoices_and_only_pending_scope(self):
        def table(headers, count):
            return {'index': 0, 'headers': headers, 'row_count': count,
                    'first_row_links': [{'url': 'https://example.test/detail'}]}

        pages = [
            {'data_path': '/tmp/vouchers.json', 'tables': [table(['Số phiếu', 'Bộ phận', 'Tình trạng'], 9)]},
            {'data_path': '/tmp/warehouse.json', 'tables': [table(['Số chứng từ', 'Loại', 'Đơn bán'], 13)]},
            {'data_path': '/tmp/inbox.json', 'tables': [table(['Người gửi', 'Tiêu đề', 'Tệp kèm'], 8)]},
            {'data_path': '/tmp/oversized.json', 'tables': [table(['Người gửi', 'Tiêu đề', 'Tệp kèm'], 55)]},
        ]
        scope = {'path': '/tmp/vouchers.json', 'table_index': 0, 'scope_column': 'bộ phận',
                 'scope_value': 'phòng a', 'state_column': 'tình trạng', 'state': 'chờ duyệt'}
        result = list(reconciliation_listing_reads(pages, scope))
        self.assertEqual(result, [
            ({'data_path': '/tmp/vouchers.json', 'table_index': 0},
             [('bộ phận', 'equals', 'phòng a'), ('tình trạng', 'equals', 'chờ duyệt')]),
            ({'data_path': '/tmp/warehouse.json', 'table_index': 0}, []),
            ({'data_path': '/tmp/inbox.json', 'table_index': 0, 'download_attachments': True},
             [('tệp kèm', 'contains', '.xml')]),
        ])

    def test_pending_scope_can_read_complete_json_collection(self):
        instruction = 'Xử lý mọi phiếu đang chờ duyệt của **Phòng A**.'
        rows = [{'id': 'ID-1', 'purpose': 'Invoice 0001', 'amount': 18, 'department': 'Phòng A', 'status': 'Chờ duyệt'},
                {'id': 'ID-2', 'purpose': 'Invoice 0002', 'amount': 20, 'department': 'Phòng B', 'status': 'Chờ duyệt'}]
        payload = {'items': rows, 'total': 2, 'nextOffset': None}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'page.json'
            path.write_text(json.dumps(payload), encoding='utf-8')
            page = {'url': 'https://example.test/api', 'json_path': str(path), 'sample': json.dumps(payload)}
            rule = pending_report_scope(instruction, {'key_prefix': 'ID-'}, [page])
            namespace = {}
            exec(JSON_OUTPUT_CHECK, namespace)
            read = namespace['observed_record_rows']
            self.assertEqual(read(rule, named=True), {'ID-1': {'nội dung': 'Invoice 0001', 'số tiền': '18'}})
            path.write_text(json.dumps({**payload, 'nextOffset': 2}), encoding='utf-8')
            self.assertEqual(read(rule, named=True), {})

    def test_json_reconciliation_discovers_prefixes_only_from_visible_client_routes(self):
        origin = 'https://example.test/start'
        routes = {
            '/gateway/payment-vouchers', '/gateway/stock-documents', '/gateway/mails',
            '/gateway/stock-documents/${encodeURIComponent(row.id)}', '/gateway/mails/${id}',
            '/download/files/${encodeURIComponent(mail.attachment)}',
            '/download/files/${encodeURIComponent(record.attachment)}', 'https://other.test/gateway/mails',
        }
        self.assertEqual(reconciliation_api_reads(origin, routes), [
            ('vouchers', 'https://example.test/gateway/payment-vouchers', None, None),
            ('stock', 'https://example.test/gateway/stock-documents', 'https://example.test/gateway/stock-documents/{id}', None),
            ('attachments', 'https://example.test/gateway/mails', 'https://example.test/gateway/mails/{id}',
             'https://example.test/download/files/{filename}'),
        ])
        self.assertEqual(reconciliation_api_reads(origin, routes - {'/gateway/mails/${id}'}), [])

    def test_ledger_totals_require_every_matching_posted_row_even_when_the_net_is_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            ledger = folder / 'ledger.csv'
            ledger.write_text(
                'entry_id,mst_ban,ky_hieu,so_hoa_don,posting_date,trang_thai,loai,so_tien\n'
                'L-1,0100000001,SY,0005,2026-03-14,DA_GHI_SO,CHI,20\n'
                'L-2,0100000001,SY,0005,2026-03-14,DA_GHI_SO,DAO,20\n'
                'L-3,0100000002,SY,0005,2026-03-14,DA_GHI_SO,CHI,25\n'
                'L-4,0100000001,SY,0005,2026-03-15,DA_GHI_SO,CHI,30\n'
                'L-5,0100000001,SY,0005,2026-03-14,NHAP,CHI,40\n'
                'L-6,0100000001,XX,0005,2026-03-14,DA_GHI_SO,CHI,50\n', encoding='utf-8',
            )
            listing = folder / 'listing.json'
            listing.write_text(json.dumps({'tables': [{'headers': ['Mã', 'Bộ phận', 'Tình trạng', 'Nội dung'],
                'rows': [['ID-1', 'Phòng A', 'Chờ duyệt', 'Đơn ORD-1 theo hóa đơn 0005']]}]}), encoding='utf-8')
            index = folder / 'pages-index.json'
            invoice = {'header': {'sopo': 'ORD-1', 'shdon': '0005', 'khhdon': 'SY'},
                       'seller': {'mst': '0100000001'}, 'payment': {'tgtttbso': '100'}}
            index.write_text(json.dumps([{'url': 'https://example.test/mail', 'attachments': [
                {'url': 'https://example.test/invoice.xml', 'invoice': invoice},
            ]}]), encoding='utf-8')
            requirements = {
                'container_key': 'records', 'key_prefix': 'ID-', 'entry_fields': ['remaining', 'ledger'],
                'entry_integers': ['remaining'], 'entry_lists': ['ledger'], 'invoice_indexes': [str(index)],
                'listing_scope': {'path': str(listing), 'table_index': 0, 'key_prefix': 'ID-',
                                  'scope_column': 'bộ phận', 'scope_value': 'phòng a',
                                  'state_column': 'tình trạng', 'state': 'chờ duyệt'},
                'dated_references': {'path': str(ledger), 'delimiter': ',', 'field': 'ledger',
                                     'reference_column': 'entry_id', 'date_column': 'posting_date',
                                     'cutoff': '2026-03-14', 'electronic_invoice_keys': True},
            }
            scope = {}
            exec(JSON_OUTPUT_CHECK, scope)
            for amount, refs, message in ((100, ['L-2', 'L-1'], 'ok'), (100, [], 'invalid_ledger_totals'),
                                          (75, ['L-1', 'L-2'], 'invalid_ledger_totals'),
                                          (75, ['L-3'], 'invalid_ledger_totals'),
                                          (70, ['L-4'], 'invalid_ledger_references')):
                candidate = {'records': {'ID-1': {'remaining': amount, 'ledger': refs}}}
                self.assertEqual(scope['output_shape'](candidate, requirements)['status'], message)

    def test_reconciliation_facts_match_item_codes_and_apply_supplied_rule_priority(self):
        invoice = {
            'header': {'sopo': 'ORD-1', 'shdon': '00005', 'khhdon': 'SY'},
            'seller': {'mst': '0100000011'}, 'payment': {'tgtttbso': '7500'},
            'lines': [{'mhhdvu': 'W-1', 'sluong': '3', 'dgia': '2500'}],
        }
        source_data = {
            'invoices': [invoice], 'settlements': {'PAY-1': {'remaining': 0, 'references': ['L-1']}},
            'purchase_orders': {'ORD-1.pdf': {'sellers': [{'tax_id': '0100000022'}], 'unparsed_rows': [],
                'items': [{'codes': ['VV-1', 'W-1'], 'quantity': 3, 'unit_price': 2500, 'line_total': 7500}]}},
            'stock_totals': {('ORD-1', 'W-1'): {'total': 2}},
        }
        requirements = {
            'listing_scope': {}, 'container_key': 'payments',
            'entry_fields': ['status', 'reason_code', 'amount', 'refs'], 'entry_integers': ['amount'],
            'dated_references': {'field': 'refs'}, 'root_lists': ['rejected'],
        }
        namespace = {}
        exec(JSON_OUTPUT_CHECK + RECONCILIATION_FACTS, namespace)
        namespace['observed_record_rows'] = lambda scope, named: {
            'PAY-1': {'nội dung': 'ORD-1, hóa đơn 00005', 'số tiền': '7.500 đ'},
        }
        facts = namespace['reconciliation_facts'](source_data, requirements)
        self.assertTrue(facts['PAY-1']['quantity_mismatch'])
        rules = [
            {'condition': 'seller_mismatch', 'code': 'SELLER'},
            {'condition': 'zero_remaining', 'code': 'PAID'},
            {'condition': 'quantity_mismatch', 'code': 'STOCK'},
            {'condition': 'amount_mismatch', 'code': 'PRICE'},
        ]
        report = namespace['apply_reconciliation_rules'](facts, rules, requirements)
        self.assertEqual(report, {'payments': {'PAY-1': {
            'status': 'Từ chối', 'reason_code': 'SELLER', 'amount': 0, 'refs': ['L-1'],
        }}, 'rejected': ['00005']})
        self.assertEqual(namespace['apply_reconciliation_rules'](facts, list(reversed(rules)), requirements)
                         ['payments']['PAY-1']['reason_code'], 'PRICE')

    def test_web_prefetch_only_uses_same_origin_navigation_requested_in_the_task(self):
        base = 'http://example.local:8080'
        pages = [{'url': base + '/', 'links': [
            {'url': base + '/sales', 'text': 'Đơn hàng'},
            {'url': 'https://another.local/mail', 'text': 'Hộp thư'},
            {'url': base + '/settings', 'text': 'Cấu hình'},
            {'url': base + '/logout', 'text': 'Đăng xuất'},
            {'url': base + '/mail', 'text': 'Hộp thư'},
            {'url': base + '/mail', 'text': 'Hộp thư'},
        ]}]
        self.assertEqual(named_web_links('Kiểm hộp thư và đơn hàng. Đọc trước khi đăng xuất.', pages),
                         [base + '/sales', base + '/mail'])
        self.assertEqual(named_web_links('Kiểm đơn hàng. Không truy cập hộp thư.', pages), [base + '/sales'])

    def test_web_prefetch_matches_inventory_document_and_mail_navigation_labels(self):
        base = 'http://example.local:8080'
        pages = [{'url': base + '/', 'links': [
            {'url': base + '/mail', 'text': 'Thư'},
            {'url': base + '/movement', 'text': 'Chứng từ kho'},
        ]}]
        self.assertEqual(named_web_links('Kiểm phiếu kho và hộp thư.', pages), [base + '/mail', base + '/movement'])
        self.assertEqual(named_web_links('Kiểm phiếu kho và không mở hộp thư.', pages), [base + '/movement'])

    def test_context_preserves_call_ids_and_recent_messages(self):
        messages = [{"role": "system", "content": "instructions"}]
        for number in range(8):
            messages.append({"role": "assistant", "tool_calls": [{"id": str(number)}]})
            messages.append({"role": "tool", "tool_call_id": str(number), "content": "x" * 5000})

        compacted, count, size = bounded_messages(messages)

        self.assertGreater(count, 0)
        self.assertLessEqual(size, 24_000)
        self.assertEqual(len(compacted), len(messages))
        self.assertEqual(compacted[-6:], messages[-6:])
        self.assertEqual(compacted[2]["tool_call_id"], "0")
        self.assertEqual(len(messages[2]["content"]), 5000)

    def test_web_context_keeps_download_and_page_paths_when_removing_old_previews(self):
        url = 'http://mail.local:8080/message'
        result = {'pages': [{'url': url, 'data_path': '/tmp/page.json', 'text': 'large preview ' * 1000,
                             'forms': [{'url': url + '/send', 'method': 'POST', 'fields': [{'name': 'body'}]}],
                             'tables': [{'index': 0, 'headers': ['Id'], 'row_count': 22, 'sample_rows': [['one']]}],
                             'attachments': [{'file_path': '/tmp/appendix.pdf', 'filename': 'appendix.pdf'}]}]}
        messages = [{'role': 'system', 'content': 'instructions'}]
        for number, name in enumerate(('read_web', 'read_text', 'read_text', 'read_text')):
            call = {'id': str(number), 'function': {'name': name}}
            messages.extend([{'role': 'assistant', 'tool_calls': [call]}, {'role': 'tool', 'tool_call_id': str(number),
                             'content': json.dumps(result) if not number else 'policy'}])
        compacted, count, size = bounded_messages(messages, tool_char_limit=1000, web=True)
        self.assertEqual(count, 1)
        self.assertLess(size, 1000)
        self.assertEqual(compacted[2]['tool_call_id'], '0')
        page = json.loads(compacted[2]['content'])['pages'][0]
        self.assertEqual(page['data_path'], '/tmp/page.json')
        self.assertEqual(page['attachments'][0]['file_path'], '/tmp/appendix.pdf')
        self.assertEqual(page['forms'][0]['fields'], [{'name': 'body'}])
        self.assertEqual(page['tables'], [{'index': 0, 'headers': ['Id'], 'row_count': 22}])

    def test_web_context_reduces_bursts_of_document_results_below_the_budget(self):
        messages = []
        for number in range(18):
            call = {'id': str(number), 'function': {'name': 'read_document'}}
            messages.extend([{'role': 'assistant', 'tool_calls': [call]}, {'role': 'tool', 'tool_call_id': str(number),
                             'content': 'proof ' * 900}])
        compacted, _, size = bounded_messages(messages, tool_char_limit=16_000, web=True)
        self.assertLessEqual(size, 16_000)
        self.assertEqual(len(compacted), len(messages))
        self.assertEqual(compacted[-1]['content'], messages[-1]['content'])

    def test_web_inbox_preview_retains_source_pages_and_the_complete_saved_index(self):
        listing = {'data_path': '/tmp/list/page.json', 'tables': [{'index': 0}]}
        details = [{'url': f'https://app.local/{index}', 'data_path': f'/tmp/batch/page-{index}.json'}
                   for index in range(10)]
        index = {'path': '/tmp/batch/pages-index.json', 'count': len(details)}
        batch = {'ok': True, 'pages': len(details), 'batch_index': index, 'pdf_index': {'index_path': '/tmp/pdf.json'}}
        observed = {'pages': [listing, *details], 'inbox_batch': batch}

        compacted = compact_prefetched_inbox(observed)

        self.assertEqual(compacted['pages'], [listing, details[0]])
        self.assertEqual(compacted['inbox_batch'], {**batch, 'preview_pages': 1})
        self.assertEqual(observed['pages'], [listing, *details])
        incomplete = {**observed, 'inbox_batch': {**batch, 'batch_index': {**index, 'count': len(details) - 1}}}
        self.assertIs(compact_prefetched_inbox(incomplete), incomplete)

    def test_web_context_reduces_old_scripts_and_keeps_recent_scripts_and_tool_pairs(self):
        messages = [{'role': 'system', 'content': 'instructions'}]
        for number in range(7):
            code = f'# Pass {number}\n' + 'data = collect_rows()\n' * 120 + 'print("/tmp/rows.json")'
            call = {'id': str(number), 'function': {'name': 'run_shell', 'arguments': json.dumps({'command': code})}}
            messages.extend([
                {'role': 'assistant', 'tool_calls': [call]},
                {'role': 'tool', 'tool_call_id': str(number), 'content': '{"path": "/tmp/rows.json"}'},
            ])
        compacted, _, _ = bounded_messages(messages, web=True)
        self.assertEqual(compacted[-6:], messages[-6:])
        for index in range(1, len(messages), 2):
            self.assertEqual(compacted[index]['tool_calls'][0]['id'], compacted[index + 1]['tool_call_id'])
        first = json.loads(compacted[1]['tool_calls'][0]['function']['arguments'])['command']
        original = json.loads(messages[1]['tool_calls'][0]['function']['arguments'])['command']
        self.assertLess(len(first), len(original))
        self.assertIn('/tmp/rows.json', first)
        self.assertIn('collect_rows()', original)
        self.assertEqual(bounded_messages(messages)[0], messages)

    def test_context_keeps_short_policy_document_before_large_shell_output(self):
        messages = [{"role": "system", "content": "instructions"}]
        for number, name in enumerate(("read_document", *("run_shell",) * 5)):
            call_id = str(number)
            messages.extend([
                {"role": "assistant", "tool_calls": [{"id": call_id, "function": {"name": name}}]},
                {"role": "tool", "tool_call_id": call_id, "content": "policy" if number == 0 else "x" * 5000},
            ])
        messages[2]["content"] = "policy" * 740

        compacted, _, size = bounded_messages(messages)

        self.assertEqual(compacted[2], messages[2])
        self.assertLess(len(compacted[4]["content"]), len(messages[4]["content"]))
        self.assertLessEqual(size, 24_000)

    def test_timeout_context_keeps_recent_images_and_earlier_image_labels(self):
        messages = [{'role': 'system', 'content': 'instructions'}, {'role': 'user', 'content': 'task'}]
        for number in range(3):
            messages.append({'role': 'user', 'content': [
                {'type': 'text', 'text': f'Image {number}'},
                {'type': 'image_url', 'image_url': {'url': f'old-data-{number}'}},
            ]})

        compacted, _, _ = bounded_messages(messages, image_limit=2)

        self.assertEqual(compacted[2]['content'], 'Image 0')
        self.assertEqual(compacted[3:], messages[3:])
        self.assertEqual(messages[2]['content'][1]['image_url']['url'], 'old-data-0')

    def test_solving_context_keeps_source_and_rule_observations(self):
        messages = [{"role": "system", "content": "instructions"}, {"role": "user", "content": "task"}]
        for name in ("read_document", "run_shell", "record_rules", "build_json"):
            messages.extend([
                {"role": "assistant", "tool_calls": [{"id": name, "function": {"name": name}}]},
                {"role": "tool", "tool_call_id": name, "content": name},
            ])

        retained = solving_messages(messages)

        self.assertEqual([m["tool_call_id"] for m in retained if m["role"] == "tool"],
                         ["read_document", "record_rules", "build_json"])
        self.assertEqual(retained[:2], messages[:2])

    async def test_record_rules_uses_keys_declared_in_the_task(self):
        path = "/app/output/report.json"
        rules = {"total": ["Sum verified input amounts."]}
        call = SimpleNamespace(name="record_rules", arguments=json.dumps(rules))
        _, result = await run_tool(None, call, json_outputs=(path,), json_requirements={path: ("total",)})
        self.assertEqual(result, {"ok": True, "rules": rules})

    def test_standard_csv_check_distinguishes_delimiters_from_quoted_text(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory, 'report.csv')
            requirements = {str(output): {'standard_csv': True}}
            cases = [
                ('store,address,total\n"An Bình", "12 Uyên, Hải Phòng", 888\n',
                 {'status': 'csv_column_count', 'row': 2, 'expected_columns': 3, 'actual_columns': 4}),
                ('store,address,total\n"An Bình","12 Uyên, Hải Phòng\ntầng 2",888\n', {'status': 'ok'}),
                ('store,address,total\n"An Bình","12 Uyên, Hải Phòng', {'status': 'invalid_csv'}),
            ]
            for contents, expected in cases:
                with self.subTest(contents=contents):
                    output.write_text(contents, encoding='utf-8')
                    args = ['check', json.dumps(requirements), str(output)]
                    with patch.object(sys, 'argv', args), patch('builtins.print') as printer:
                        exec(CHECK_OUTPUTS, {})
                    self.assertEqual(json.loads(printer.call_args.args[0]), [{'path': str(output), **expected}])

    async def test_output_writer_checks_files_even_when_a_script_exits_successfully(self):
        path = "/app/output/report.csv"
        results = [{"path": path, "status": "missing_file"}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout="diagnostics only", stderr=""),
            SimpleNamespace(return_code=0, stdout=json.dumps(results)),
        ]))
        call = SimpleNamespace(name="write_outputs", arguments='{"command":"echo diagnostics only"}')

        _, result = await run_tool(environment, call, expected_outputs=[path])

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "output_incomplete")
        self.assertEqual(result["output_checks"], results)

    async def test_output_writer_returns_a_reusable_script_after_failure(self):
        path = '/tmp/harness-write-Ab12Cd34.sh'
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=1, stdout=f'HARNESS_SCRIPT={path}\ncalculating\n', stderr='NameError: missing value',
        )))
        call = SimpleNamespace(name='write_outputs', arguments=json.dumps({'command': "python3 -c 'print(missing)'"}))

        _, result = await run_tool(environment, call, expected_outputs=['/app/output/report.csv'])

        self.assertFalse(result['ok'])
        self.assertEqual(result['script_path'], path)
        self.assertEqual(result['stdout'], 'calculating\n')
        self.assertIn('bash "$script"', environment.exec.await_args.args[0])

    def test_logging_masks_credentials(self):
        value = "session=app-cookie, Authorization: Bearer shared-token, key=team-secret"
        self.assertEqual(redact_secrets(value, "team-secret"),
                         "session=[redacted], Authorization: Bearer [redacted], key=[redacted]")
        self.assertEqual(redact_secrets('cookies = {"session": "app-cookie"}', "team-secret"),
                         'cookies = {"session": "[redacted]"}')

    def test_usage_totals_include_every_model(self):
        context = AgentContext(model_usage={})
        first = SimpleNamespace(prompt_tokens=100, completion_tokens=10, prompt_tokens_details=None)
        second = SimpleNamespace(prompt_tokens=25, completion_tokens=7,
                                 prompt_tokens_details=SimpleNamespace(cached_tokens=5))
        record_usage(context, "first", first)
        record_usage(context, "second", second)

        self.assertEqual((context.n_input_tokens, context.n_output_tokens, context.n_cache_tokens), (125, 17, 5))
        self.assertEqual(context.model_usage["second"].n_input_tokens, 25)


class AgentLoopTests(unittest.IsolatedAsyncioTestCase):
    def test_gateway_connection_uses_the_endpoint_passed_by_harbor(self):
        endpoint = 'https://gateway.example.test/v1'
        model_name = 'openai/vnptai-hackathon-2026/v-swift'

        def credentials(*names):
            return ('OPENAI_API_KEY', 'fixture') if 'OPENAI_API_KEY' in names else None

        gateway = MinimalAgent.resolve_model_connection_for_execution(model_name, credentials, base_url=endpoint)
        self.assertEqual(gateway.resolved_base_url, endpoint)
        self.assertEqual(gateway.model_id, model_name.removeprefix('openai/'))
        self.assertEqual(gateway.api_key, 'fixture')
        absent = MinimalAgent.resolve_model_connection_for_execution(model_name, credentials)
        self.assertIsNone(absent.resolved_base_url)

    def test_harbor_accepts_the_requested_turn_limit(self):
        self.assertEqual(MinimalAgent.parse_options({"max_turns": 3}).max_turns, 3)
        self.assertEqual(MinimalAgent.parse_options().max_turns, 16)

    @staticmethod
    def response(content="Done", finish_reason="stop", tool_calls=()):
        return SimpleNamespace(id="test-response", usage=None, choices=[SimpleNamespace(
            finish_reason=finish_reason, message=SimpleNamespace(content=content, tool_calls=tool_calls),
        )])

    async def run_agent(self, responses, environment, *, turns, instruction,
                        model="vnptai-hackathon-2026/v-flash", specialist=None, additional_models=(), **options):
        client = MagicMock()
        client.__aenter__.return_value = client
        client.chat.completions.create = AsyncMock(side_effect=responses)
        context = AgentContext()
        with tempfile.TemporaryDirectory() as directory:
            agent = SimpleNamespace(
                max_turns=turns, logs_dir=Path(directory), session_id="test", name=lambda: "agent",
                version=lambda: "test", options=MinimalAgent.parse_options({"specialist_model": specialist, **options}),
                model_connection=SimpleNamespace(
                    model_id=model, api_key="secret", resolved_base_url="https://example.invalid",
                ),
            )
            models = ",".join(filter(None, (model, specialist, *additional_models)))
            with patch.dict("os.environ", {"VNPTAI_MODELS": models}), patch(
                "personal_harness.minimal_harness.AsyncOpenAI", return_value=client,
            ):
                await MinimalAgent.run(agent, instruction, environment, context)
            trajectory = json.loads((agent.logs_dir / "trajectory.json").read_text(encoding="utf-8"))
        return client.chat.completions.create, trajectory

    async def test_review_can_use_a_specialist_within_the_same_turn_budget(self):
        path = "/app/output/report.json"
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "ok"}]),
        )))
        requests, trace = await self.run_agent(
            [self.response(), self.response()], environment, turns=8,
            instruction=f"Ghi `{path}`.", specialist="vnptai-hackathon-2026/v-pro",
        )

        self.assertEqual([request.kwargs["model"] for request in requests.await_args_list],
                         ["vnptai-hackathon-2026/v-flash", "vnptai-hackathon-2026/v-pro"])
        self.assertEqual(requests.await_args.kwargs["reasoning_effort"], "medium")
        self.assertEqual(trace["extra"]["run_metadata"]["requests_by_model"],
                         {"vnptai-hackathon-2026/v-flash": 1, "vnptai-hackathon-2026/v-pro": 1})

    async def test_web_entry_reads_the_named_section_with_the_same_session(self):
        root = 'http://app.local:8080'
        entry = f'{root}/admin'
        inbox = f'{root}/inbox'

        def response(pages):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'pages': pages, 'helper_dir': '/tmp/web',
            }))

        result_path = '/app/output/report.json'
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            response([{'url': entry, 'links': [{'text': 'Hộp thư', 'url': inbox}]}]),
            response([{'url': inbox, 'data_path': '/tmp/web/page-1.json', 'tables': [{'index': 0}]}]),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': result_path, 'status': 'ok'}])),
        ]))
        requests, trace = await self.run_agent(
            [self.response(), self.response()], environment, turns=8,
            instruction=f'Đọc hộp thư tại {entry} với cookie `/app/.session`. Ghi `{result_path}`.',
        )
        initial_reads = [step['extra']['initial_read'] for step in trace['steps']
                         if 'initial_read' in step.get('extra', {})]
        self.assertEqual([step['arguments']['urls'] for step in initial_reads], [[entry], [inbox]])
        self.assertTrue(all(step['arguments']['cookie_file'] == '/app/.session' for step in initial_reads))
        self.assertIn('/tmp/web/page-1.json', requests.await_args_list[0].kwargs['messages'][1]['content'])

    async def test_price_workflow_prefetches_observed_lists_and_preserves_the_dialog_method(self):
        root = 'http://catalog.local:8080'
        entry = root + '/admin'
        report = '/app/output/changes.json'
        route = '/service/products/${item}/price'
        asset = {'url': root + '/client.js', 'routes': [
            {'route': path} for path in ('/service/products', '/service/suppliers', '/service/promotions', route)
        ], 'actions': [{
            'label': 'Lưu giá', 'dialog_fields': ['price'], 'conditional_dialog_fields': ['cost'],
            'json_writes': [{'route': route, 'method': 'POST'}], 'route_values': {'item': 'encodeURIComponent(record.code)'},
        }]}
        external = {**asset, 'url': 'https://external.test/client.js', 'actions': [{
            **asset['actions'][0], 'json_writes': [{'route': route, 'method': 'PUT'}],
        }]}

        def response(pages):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'pages': pages, 'helper_dir': '/tmp/web',
            }), stderr='')

        urls = [root + '/service/' + name for name in ('products', 'suppliers', 'promotions')]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            response([{'url': entry, 'data_path': '/tmp/start.json', 'script_files': [asset, external]}]),
            *(response([{'url': url, 'json_path': f'/tmp/page-{i}.json',
                         'records': {'path': f'/tmp/records-{i}.json', 'count': i + 10}}]) for i, url in enumerate(urls, 1)),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': report, 'status': 'missing_file'}])),
        ]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Cập nhật giá nhập và giá bán trên {entry}, dùng cookie `/app/.session`. Ghi `{report}`.',
        )

        reads = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual([read['arguments']['urls'] for read in reads], [[entry], *([url] for url in urls)])
        self.assertEqual(reads[1]['arguments']['cookie_file'], '/app/.session')
        self.assertEqual(reads[1]['arguments']['pagination']['next_key'], 'nextOffset')
        messages = requests.await_args.kwargs['messages']
        sources = json.loads(messages[1]['content'].rsplit('\n', 1)[1])
        self.assertEqual(sources['method'], 'POST')
        self.assertEqual(sources['record_binding'], 'encodeURIComponent(record.code)')
        self.assertEqual(sources['records']['products']['path'], '/tmp/records-1.json')
        self.assertIn('Chỉ giải tham số trong route', messages[0]['content'])
        self.assertIn('giữ cả giá nhập và giá bán và không gửi POST', messages[0]['content'])
        self.assertIn('để lấy tập mã cần ghi từ unverified', messages[0]['content'])

    async def test_recording_delivery_slips_prefetches_the_observed_order_detail_before_the_next_request(self):
        url, output = 'http://inventory.local:8080/', '/app/output/receipts.json'
        image, transcript = '/app/files/delivery.png', '/tmp/image-text-inventory.json'
        page = {'url': url, 'data_path': '/tmp/web/page-1.json', 'links': [], 'tables': [], 'script_files': [
            {'url': url + 'app.js', 'routes': [{'route': '/data/purchase-orders/${encodeURIComponent(item.id)}'}]},
        ]}
        order = url + 'data/purchase-orders/ORDER-A'
        order_path = '/tmp/purchase/page-1.json'
        loaded = {'ok': True, 'pages': [{'url': order, 'json_path': order_path}], 'receipt_plans': [
            {'order': 'ORDER-A', 'delivery': 'SLIP-A', 'lines': {'SKU-8': {'to_receive': 9}}},
        ]}

        async def run_tool(environment, function, **options):
            result = {
                'read_web': {'ok': True, 'helper_dir': '/tmp/web', 'pages': [page]},
                'view_image': {'ok': True, 'path': image, 'image_base64': 'mock', 'media_type': 'image/png'},
                'record_image_text': {'ok': True, 'path': transcript},
            }[function.name]
            return json.loads(function.arguments), result

        function = {'name': 'record_image_text', 'arguments': json.dumps({'sources': [{'path': image, 'text': 'slip'}]})}
        call = MagicMock(id='receipt-image', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        collect = AsyncMock(return_value=loaded)
        audit = AsyncMock(return_value=[{'path': output, 'status': 'ok'}])
        with (patch('personal_harness.minimal_harness.run_tool', side_effect=run_tool),
              patch('personal_harness.minimal_harness.collect_web_pages', collect),
              patch('personal_harness.minimal_harness.check_outputs', audit)):
            requests, _ = await self.run_agent([self.response(tool_calls=[call]), self.response()], SimpleNamespace(),
                turns=2, instruction=(f'Đọc phiếu giao `{image}` và lập phiếu nhập kho tại {url}. '
                                      f'Dùng cookie `/app/.session`. Ghi báo cáo tại `{output}`.'))
        request = collect.await_args.args[1]
        self.assertEqual(request['receipt_transcriptions'], [transcript])
        self.assertEqual(request['receipt_lookup']['detail_template'], url + 'data/purchase-orders/{id}')
        second = requests.await_args_list[1].kwargs['messages']
        self.assertIn('to_receive', second[0]['content'])
        self.assertTrue(any(order_path in str(message.get('content')) for message in second))

    async def test_agent_writes_and_verifies_bound_receipts_after_recording_all_sources(self):
        root = 'http://inventory.local:8080/'
        output = '/app/output/report.json'
        image = '/app/files/delivery.png'
        policy = '/app/files/procedure.pdf'
        order = root + 'flows/purchase-orders/ORDER-5'
        route = '/flows/purchase-orders/${encodeURIComponent(o.id)}/receive'
        page = {'url': root, 'data_path': '/tmp/web/page-1.json', 'links': [], 'tables': [], 'script_files': [{
            'url': root + 'app.js', 'routes': [{'route': '/flows/purchase-orders/${encodeURIComponent(o.id)}'}],
            'actions': [{'label': 'Lập phiếu nhập kho', 'dialog_fields': ['deliveryNote', 'warehouseId', 'note'],
                         'json_writes': [{'route': route, 'method': 'POST',
                                          'body_fields': ['deliveryNote', 'warehouseId', 'note', 'lines']}]}],
        }]}
        plan = {'order': 'ORDER-5', 'delivery': 'SLIP-3', 'page_url': order, 'image': image}
        responses = {
            'read_web': {'ok': True, 'helper_dir': '/tmp/web', 'pages': [page]},
            'read_document': {'ok': True, 'path': policy, 'lines': [
                'DAMAGED: dòng có hàng hỏng.', 'OVER: Số đạt lớn hơn Còn phải giao.',
                'SHORT: Số nhập nhỏ hơn Còn phải giao.', 'Nếu phiếu không ghi gì về phần còn thiếu, thì không đóng đơn.',
            ]},
            'view_image': {'ok': True, 'path': image, 'image_base64': 'mock', 'media_type': 'image/png'},
            'record_image_text': {'ok': True, 'path': '/tmp/image-text-inventory.json'},
            'build_json': {'ok': True, 'http_write_responses': {'total': 1}},
        }

        async def execute(environment, function, **options):
            return json.loads(function.arguments), responses[function.name]

        function = {'name': 'record_image_text', 'arguments': json.dumps({'sources': [{'path': image, 'text': 'slip'}]})}
        call = MagicMock(id='receipt-image', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        for mode, binding in (('api', {'api_order': {'warehouse': 'ATL'}}),
                              ('html', {'html_order': {'supplier': {'tax': '0181234567', 'name': 'Supplier'}},
                                        'form_arguments': {'page_url': order, 'form_url': order + '/receive'}})):
            loaded = {'ok': True, 'pages': [{'url': order, 'json_path': '/tmp/detail/page-1.json'}],
                      'receipt_plans': [{**plan, **binding}]}
            with (self.subTest(mode=mode), patch('personal_harness.minimal_harness.run_tool', side_effect=execute) as invoked,
                  patch('personal_harness.minimal_harness.collect_web_pages', AsyncMock(return_value=loaded)),
                  patch('personal_harness.minimal_harness.check_outputs', AsyncMock(return_value=[{'path': output, 'status': 'ok'}]))):
                requests, trace = await self.run_agent([self.response(tool_calls=[call]), self.response()], SimpleNamespace(), turns=2,
                    instruction=(f'Đọc phiếu giao `{image}` và lập phiếu nhập kho tại {root} theo `{policy}`. '
                                 f'Dùng cookie `/app/.session`. Ghi `{output}` với cấu trúc '
                                 '{"chenh_lech": [{"phieu_giao": "", "ma_hang": "", "loai": "", "so_luong": 0}], '
                                 '"tu_choi": [{"phieu_giao": "", "ma_ly_do": ""}], "tong_gia_tri_nhap": 0}.'))
                self.assertEqual(trace['extra']['run_metadata']['stop_reason'], f'receipt_{mode}_batch_verified')
                requests.assert_awaited_once()
                writer, = [args.args[1] for args in invoked.await_args_list if args.args[1].name == 'build_json']
                self.assertIn(order + '/receive', json.loads(writer.arguments)['script'])
                self.assertIn(f'apply_receipt_{mode}_batch', json.loads(writer.arguments)['script'])

    async def test_stock_count_prefetch_uses_routes_from_the_loaded_same_origin_script(self):
        root = 'http://inventory.local:8080'
        output = '/app/output/recount.json'
        page = {'url': root + '/', 'data_path': '/tmp/web/page-1.json', 'links': [], 'tables': [], 'script_files': [
            {'url': root + '/main.js', 'routes': [{'route': route} for route in (
                '/data/inventory', '/data/stock-documents', '/data/stock-documents/${encodeURIComponent(row.code)}',
            )]},
            {'url': 'https://unrelated.test/external.js', 'routes': [{'route': '/ex/api/inventory'}]},
        ]}
        observations = ({'ok': True, 'pages': [page], 'helper_dir': '/tmp/web'}, [{'path': output, 'status': 'ok'}])
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in observations
        ]))
        loaded = {'ok': True, 'path': '/tmp/web/stock-api-sources.json', 'stock_rows': 39, 'document_rows': 4}
        instruction = (f'Cuối ngày 2.3.2025, Kho phía Tây (VUNG-TA) đã kiểm kê. Hôm nay là 05/03/2025. '
                       f'Lập phiếu điều chỉnh kiểm kê trên ứng dụng {root}/. Dùng cookie `/app/.session`. '
                       f'Ghi báo cáo tại `{output}`.')
        with patch('personal_harness.minimal_harness.collect_web_pages', AsyncMock(return_value=loaded)) as collect:
            requests, trace = await self.run_agent([self.response()], environment, turns=1, instruction=instruction)
        collect.assert_awaited_once_with(environment, {'cookie_file': '/app/.session', 'stock_api': {
            'inventory_url': root + '/data/inventory', 'listing_url': root + '/data/stock-documents',
            'detail_template': root + '/data/stock-documents/{id}', 'warehouse': 'VUNG-TA',
            'cutoff': '2025-03-02', 'snapshot_date': '2025-03-05',
        }})
        self.assertIn(loaded['path'], requests.await_args.kwargs['messages'][1]['content'])
        self.assertTrue(any(step.get('extra', {}).get('initial_read', {}).get('tool') == 'read_stock_api'
                            for step in trace['steps']))

    async def test_stock_count_prefetch_reaches_observed_movement_history_before_the_first_request(self):
        root = 'http://inventory.local:8080'
        entry, stock, history = (root + suffix for suffix in ('/office', '/balances', '/journal'))
        report = '/app/output/count.json'

        def page_response(url, links, data_path, **metadata):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'pages': [{'url': url, 'links': links, 'data_path': data_path, **metadata}],
                'helper_dir': '/tmp/web',
            }))

        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            page_response(entry, [{'text': 'Kho', 'url': stock},
                                  {'text': 'Lịch sử kho', 'url': 'https://elsewhere.test/history'}], '/tmp/start.json'),
            page_response(stock, [{'text': 'Tồn kho', 'url': stock}, {'text': 'Danh sách phiếu kho', 'url': history},
                                  {'text': 'Kho', 'url': entry}], '/tmp/balances.json'),
            page_response(history, [{'text': '2', 'url': history + '?page_no=2'}], '/tmp/journal.json',
                          forms=[{'url': history, 'method': 'GET', 'fields': [
                              {'name': name, 'type': 'input'} for name in ('kho', 'tu', 'den')
                          ]}], tables=[{'index': 0, 'headers': ['Số chứng từ', 'Kho', 'Loại', 'Ngày'],
                                        'sample_rows': [['PX-50', 'VUNG-ZX', 'Xuất', '02.03.2025']],
                                        'first_row_links': [{'url': history + '?id=PX-50', 'text': 'PX-50'}]}]),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': report, 'status': 'ok'}])),
        ]))
        instruction = (f'Cuối ngày 2.3.2025, Kho phía Đông (VUNG-ZX) đã kiểm kê. Hôm nay là 05/03/2025. '
                       f'Lập phiếu điều chỉnh kiểm kê trên ứng dụng {entry}. Dùng cookie `/app/.session`. '
                       f'Ghi báo cáo tại `{report}`.')
        loaded = {'ok': True, 'count': 2, 'listing_url': history, 'documents': [],
                  'batch_index': {'path': '/tmp/history/pages-index.json'}, 'pages': []}
        with patch('personal_harness.minimal_harness.collect_web_pages', AsyncMock(return_value=loaded)) as collect:
            requests, trace = await self.run_agent([self.response(), self.response()], environment,
                                                   turns=8, instruction=instruction)
        history_request = collect.await_args.args[1]['stock_history']
        self.assertEqual(history_request['filters'], {'kho': 'VUNG-ZX', 'tu': '03.03.2025', 'den': '05.03.2025'})
        self.assertEqual(history_request['page_field'], 'page_no')

        reads = [step['extra']['initial_read'] for step in trace['steps']
                 if step.get('extra', {}).get('initial_read', {}).get('tool') == 'read_web']
        self.assertEqual([step['arguments']['urls'] for step in reads], [[entry], [stock], [history]])
        self.assertTrue(all(step['arguments']['cookie_file'] == '/app/.session' for step in reads))
        first_messages = requests.await_args_list[0].kwargs['messages']
        self.assertIn('/tmp/journal.json', first_messages[1]['content'])
        self.assertIn('/tmp/history/pages-index.json', first_messages[1]['content'])
        self.assertIn('2025-03-02', first_messages[0]['content'])

    async def test_saved_stock_report_uses_the_prefetched_filtered_forms_for_application_writes(self):
        url, output = 'http://inventory.local:8080/adjustments', '/app/output/check.json'
        page = {'url': url, 'data_path': '/tmp/start.json', 'links': [], 'tables': [
            {'headers': ['Kho', 'Mã hàng', 'Tồn'], 'index': 0},
        ], 'forms': [{'method': 'GET', 'url': url, 'fields': [{'name': 'kho', 'type': 'select'}]}]}
        read = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [page]}
        loaded = {'ok': True, 'listing_url': url + '?kho=BIN-WEST', 'pages': [url + '?kho=BIN-WEST'],
                  'forms_path': '/tmp/stock/stock-snapshot-forms.json',
                  'records': {'path': '/tmp/stock/stock-snapshot.json', 'count': 24},
                  'form_sources': [{'url': url + '?kho=BIN-WEST', 'forms': [{'method': 'POST', 'url': url,
                      'fields': [{'name': 'DC[BIN-WEST/G-42]'}, {'name': 'MOI[SO_BB]'}]}]}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(observation))
            for observation in (read, [{'path': output, 'status': 'ok'}], {'ok': True, 'url': url})
        ]))
        instruction = (f'Cuối ngày 02/03/2025, Kho phía tây (BIN-WEST) đã kiểm kê. Hôm nay là 05/03/2025. '
                       f'Lập phiếu điều chỉnh kiểm kê trên ứng dụng {url}. Dùng cookie `/app/.session`. '
                       f'Ghi báo cáo tại `{output}`.')
        function = {'name': 'submit_web_form', 'arguments': json.dumps({
            'page_url': loaded['listing_url'], 'form_url': url,
            'fields': {'MOI[SO_BB]': 'COUNT-37', 'DC[BIN-WEST/G-42]': '-8'},
        })}
        call = MagicMock(id='stock-form', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with patch('personal_harness.minimal_harness.collect_web_pages', AsyncMock(return_value=loaded)):
            requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=1,
                                                   instruction=instruction)
        request = requests.await_args.kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'update_web_state'}})
        self.assertIn(loaded['forms_path'], request['messages'][0]['content'])
        self.assertIn('plan_stock_snapshot_posts', request['messages'][0]['content'])
        result = json.loads(trace['steps'][-1]['observation']['results'][0]['content'])
        self.assertTrue(result['ok'])
        self.assertEqual(environment.exec.await_count, 3)

    async def test_stock_count_schedules_report_readback_after_the_first_confirmed_write(self):
        url = 'http://inventory.local:8080/adjustments'
        output = '/app/output/check.json'

        def call(call_id, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return entry

        async def run_tool(environment, function, **options):
            if function.name == 'read_web':
                return json.loads(function.arguments), {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url}]}
            if function.name == 'submit_web_form':
                return json.loads(function.arguments), {'ok': True}
            self.assertEqual(function.name, 'build_json')
            return json.loads(function.arguments), {'ok': True, 'output_path': output}

        audit = AsyncMock(side_effect=[[{'path': output, 'status': 'missing_file'}], [{'path': output, 'status': 'ok'}]])
        submit = self.response(tool_calls=[call('submit', 'submit_web_form', {'page_url': url, 'fields': {'quantity': '2'}})])
        save = self.response(tool_calls=[call('save', 'build_json', {'script': 'result = {"checks": []}'})])
        instruction = (f'Cuối ngày 2.3.2025, kiểm kê theo biên bản. Hôm nay là 05/03/2025. '
                       f'Lập phiếu điều chỉnh kiểm kê trên ứng dụng {url}. Dùng cookie `/app/.session`. '
                       f'Ghi báo cáo tại `{output}`.')
        with patch('personal_harness.minimal_harness.run_tool', side_effect=run_tool), patch(
            'personal_harness.minimal_harness.check_outputs', audit,
        ):
            requests, _ = await self.run_agent([submit, save, self.response(), self.response()], SimpleNamespace(),
                                                turns=12, instruction=instruction)

        request = requests.await_args_list[1].kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'build_json'}})
        self.assertIn('GET các phiếu đã lưu cùng kho và số biên bản', request['messages'][0]['content'])

    async def test_stock_report_uses_cutoff_sources_before_writes_and_restores_the_same_plan(self):
        output = '/app/output/count.json'
        url = 'http://inventory.local:8080/counts'
        basis = '/tmp/harness-web-fixture/stock-report-plan.json'
        sources = {'cutoff_path': '/tmp/harness-web-fixture/balances.json'}

        def call(call_id, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return entry

        tool = AsyncMock(side_effect=[
            ({'urls': [url], 'cookie_file': '/app/.session'}, {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url}]}),
            ({'rows': []}, {'ok': True, 'stock_basis_path': basis, 'stock_adjustments': {'Z-1': 3, 'Z-2': -2}}),
            ({}, {'ok': True, 'stock_saved_adjustments': [['DEP-14', 'Z-1', '3', 'KK-214']]}),
            ({}, {'ok': True, 'stock_saved_adjustments': [['DEP-14', 'Z-2', '-2', 'KK-214']]}),
            ({}, {'ok': True}),
        ])
        collected = AsyncMock(side_effect=[
            {'ok': True, 'listing_url': url, 'count': 0, 'documents': []},
            {'ok': True, 'listing_url': url, 'records': {}, 'pages': []},
            {'ok': True, 'path': sources['cutoff_path']},
        ])
        checks = AsyncMock(return_value=[{'path': output, 'status': 'ok'}])
        instruction = (
            f'Cuối ngày 02/03/2025, Kho Bắc (DEP-14) kiểm kê theo biên bản số KK-214. Hôm nay là 05/03/2025. '
            f'Lập phiếu điều chỉnh kiểm kê tại {url} với cookie `/app/.session`. Ghi `{output}`. '
            'Mẫu báo cáo {"dieu_chinh": [{"ma_hang": "Z-1", "so_luong": 3, "phan_loai": "GOOD"}]}.'
        )
        rows = [{'line': 1, 'sku': 'Z-1', 'count': 9, 'held_for_customer': False}]
        responses = [
            self.response(tool_calls=[call('report', 'build_json', {'rows': rows})]),
            self.response(tool_calls=[call('page-1', 'submit_web_form', {'page_url': url})]),
            self.response(content='Xong báo cáo.'),
            self.response(tool_calls=[call('page-2', 'submit_web_form', {'page_url': f'{url}?page=2'})]),
            self.response(),
        ]
        with patch('personal_harness.minimal_harness.run_tool', tool), patch(
            'personal_harness.minimal_harness.collect_web_pages', collected,
        ), patch('personal_harness.minimal_harness.check_outputs', checks), patch(
            'personal_harness.minimal_harness.observed_stock_history', return_value={'url': url},
        ), patch('personal_harness.minimal_harness.observed_stock_snapshot', return_value={'url': url}), patch(
            'personal_harness.minimal_harness.stock_cutoff_sources', return_value={'warehouse': 'DEP-14'},
        ), patch('personal_harness.minimal_harness.observed_stock_report_sources', return_value=sources):
            requests, trace = await self.run_agent(responses, SimpleNamespace(), turns=5, instruction=instruction)
        first = requests.await_args_list[0].kwargs
        self.assertEqual(first['tool_choice'], {'type': 'function', 'function': {'name': 'build_json'}})
        schema = next(t['function']['parameters'] for t in first['tools'] if t['function']['name'] == 'build_json')
        self.assertEqual(schema['required'], ['rows'])
        self.assertEqual(tool.await_args_list[1].kwargs['stock_report_sources'], sources)
        self.assertEqual(tool.await_args_list[2].kwargs['stock_write_scope']['basis_path'], basis)
        self.assertIn('"Z-2": -2', requests.await_args_list[3].kwargs['messages'][0]['content'])
        self.assertNotIn('"Z-2": -2', requests.await_args_list[4].kwargs['messages'][0]['content'])
        self.assertIn(basis, tool.await_args_list[4].args[1].arguments)
        self.assertTrue(any(s.get('extra', {}).get('stock_report_basis') == basis for s in trace['steps']))

    async def test_stock_agent_applies_saved_report_and_stops_after_readback(self):
        url = 'http://inventory.local:8080/stock'
        adjust = url + '/count'
        output = '/app/output/count.json'
        basis = '/tmp/harness-web-fixture/stock-report-plan.json'
        sources = {'cutoff_path': '/tmp/harness-web-fixture/balances.json'}
        delta = {'Z-1': 3}
        tool = AsyncMock(side_effect=[
            ({'urls': [url], 'cookie_file': '/app/.session'}, {'ok': True, 'helper_dir': '/tmp/web', 'pages': [
                {'url': url, 'links': [{'url': adjust, 'text': 'Lập chứng từ điều chỉnh kiểm kê'}]},
            ]}),
            ({}, {'ok': True, 'stock_basis_path': basis, 'stock_adjustments': delta}),
        ])
        snapshot = {'url': url, 'warehouse': 'DEP-14', 'columns': ['Kho', 'SKU', 'Tồn']}
        collected = AsyncMock(side_effect=[
            {'ok': True, 'listing_url': url, 'count': 0, 'documents': []},
            {'ok': True, 'listing_url': url, 'records': {'path': '/tmp/stock.json'}, 'pages': []},
            {'ok': True, 'path': sources['cutoff_path']},
        ])
        apply = AsyncMock(return_value={'ok': True, 'read_back': {'verified': True, 'saved': delta},
                                        'http_write_responses': {'total': 1}})
        instruction = (f'Cuối ngày 02/03/2025, Kho Bắc (DEP-14) kiểm kê theo biên bản số KK-214. Hôm nay là 05/03/2025. '
                       f'Lập phiếu điều chỉnh kiểm kê tại {url} với cookie `/app/.session`. Ghi `{output}`. '
                       'Mẫu báo cáo {"dieu_chinh": [{"ma_hang": "Z-1", "so_luong": 3, "phan_loai": "GOOD"}]}.')
        function = {'name': 'build_json', 'arguments': json.dumps({
            'rows': [{'line': 1, 'sku': 'Z-1', 'count': 9, 'held_for_customer': False}],
        })}
        call = MagicMock(id='report', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with (patch('personal_harness.minimal_harness.run_tool', tool),
              patch('personal_harness.minimal_harness.collect_web_pages', collected),
              patch('personal_harness.minimal_harness.check_outputs', AsyncMock(return_value=[{'path': output, 'status': 'ok'}])),
              patch('personal_harness.minimal_harness.observed_stock_history', return_value={'url': url}),
              patch('personal_harness.minimal_harness.observed_stock_snapshot', return_value=snapshot),
              patch('personal_harness.minimal_harness.stock_cutoff_sources', return_value={'warehouse': 'DEP-14'}),
              patch('personal_harness.minimal_harness.observed_stock_report_sources', return_value=sources),
              patch('personal_harness.minimal_harness.apply_saved_stock_count', apply)):
            requests, trace = await self.run_agent([self.response(tool_calls=[call]), self.response()],
                                                   SimpleNamespace(), turns=5, instruction=instruction)
        requests.assert_awaited_once()
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'stock_count_verified')
        self.assertEqual(apply.await_args.args[3]['adjust_page'], adjust)
        self.assertEqual(apply.await_args.args[3]['basis_path'], basis)
        self.assertEqual(tool.await_count, 2)

    async def test_scoped_approval_uses_one_plan_and_records_the_saved_state(self):
        entry = 'http://app.local:8080/reviews'
        report = '/app/output/report.json'
        policy = '/app/files/policy.pdf'
        request = f'''Hãy xử lý **tất cả yêu cầu đang chờ duyệt của Phòng Vận hành** trên ứng dụng {entry}.
Dùng cookie từ `/app/.session`. Đối chiếu PDF đính kèm và hồ sơ nhân sự theo `{policy}`.
Duyệt với số tiền theo quy chế và từ chối với mã lý do tương ứng. Không thực hiện thao tác nào khác.
Ghi `{report}` theo mẫu sau.

```json
{{"total": <tổng số tiền đã duyệt>, "rejected": {{"<mã>": "<mã lý do>"}}}}
```
'''
        source = {'ok': True, 'path': policy, 'lines': ['Nộp chậm nhất 2 ngày sau ngày kết thúc.']}
        index = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': entry, 'data_path': '/tmp/web/page-1.json'}]}
        batch = {'ok': True, 'review_path': '/tmp/approval/review.json', 'records': [
            {'id': 'R-7', 'service': {'Đến': '2026-04-03', 'Ngày nộp': '2026-04-04'}, 'pdf': {'text': 'Khoản 350'}},
        ]}
        saved = {'ok': True, 'verified': {'R-7': 350}, 'report': {'total': 350, 'rejected': {}}, 'output': report}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (source, index, batch, saved, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'entries': [{'id': 'R-7', 'components': [350]}]}
        function = {'name': 'apply_approval_batch', 'arguments': json.dumps(args)}
        call = MagicMock(id='review-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8, instruction=request)
        self.assertEqual(requests.await_count, 1)
        options = requests.await_args.kwargs
        self.assertEqual(options['tool_choice']['function']['name'], 'apply_approval_batch')
        self.assertEqual([tool['function']['name'] for tool in options['tools']], ['apply_approval_batch'])
        self.assertIn('2026-04-05', options['messages'][1]['content'])
        apply_args = json.loads(shlex.split(environment.exec.await_args_list[3].args[0])[-1])
        self.assertEqual(apply_args, {**args, 'review_path': batch['review_path'], 'cookie': '/app/.session', 'checks': {}})
        self.assertEqual(trace['extra']['run_metadata']['verified_approval_records'], saved['verified'])
        self.assertEqual(trace['extra']['run_metadata']['output_checks'], [{'path': report, 'status': 'ok'}])

    async def test_mail_order_batch_preserves_model_and_saves_verified_state_in_trajectory(self):
        report = '/app/output/report.json'
        url = 'http://app.local:8080/shop'
        instruction = f'''Đọc thư nhận được trong ngày 01/02/2026 ở hộp thư {url} với cookie `/app/.session`.
Đối chiếu đơn đặt hàng, bảng giá `/app/files/catalog.xlsx` và nhóm giá. Với mỗi khách có đơn hiệu lực, tạo một đơn.
Ghi `{report}` theo mẫu.

```json
{{"delta": [<mã hàng có đơn giá khác bảng giá>], "unavailable": [<mã hàng không nhận đặt>]}}
```
'''
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        batch = {'ok': True, 'source': '/tmp/web/orders.json', 'policy': None, 'policies': [], 'cookie': '/app/.session',
                 'evidence': {'mail': [{'id': 'MAIL-1'}]}}
        reply = {'ok': True, 'orders': [{'id': 'ORDER-1'}], 'replies': []}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (page, {'ok': True, 'snapshot_path': '/tmp/catalog.json'}, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'requests': [{'id': 'MAIL-1', 'mode': 'order', 'lines': [{'sku': 'SKU-A', 'quantity': 1}]}], 'updates': []}
        function = {'name': 'apply_order_batch', 'arguments': json.dumps(args)}
        call = MagicMock(id='submit-order-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with patch('personal_harness.minimal_harness.prepare_orders', AsyncMock(return_value=(batch, []))), patch(
            'personal_harness.minimal_harness.run_orders', AsyncMock(return_value=reply),
        ) as apply_orders:
            requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8,
                                                   instruction=instruction)
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(requests.await_args.kwargs['model'], 'vnptai-hackathon-2026/v-flash')
        self.assertEqual(requests.await_args.kwargs['tool_choice']['function']['name'], 'apply_order_batch')
        self.assertEqual(apply_orders.await_args.kwargs,
                         {**args, 'source': batch['source'], 'policy': None, 'cookie': '/app/.session'})
        self.assertEqual(trace['extra']['run_metadata']['verified_orders'], reply['orders'])
        self.assertEqual(trace['extra']['run_metadata']['output_checks'], [{'path': report, 'status': 'ok'}])

    async def test_discount_batch_interprets_policy_then_records_saved_amounts(self):
        url, report = 'http://app.local:8080/shop', '/app/output/report.json'
        instruction = f'''Xử lý phiếu **REQ-81** trên {url} với cookie `/app/.session`.
Áp dụng thể lệ `/app/files/rules.pdf`. Áp mã giảm giá cho đúng đơn, với số tiền tính theo thể lệ.
Cập nhật khoản giảm trên ứng dụng.
Không thực hiện thao tác nào khác.
Ghi `{report}` theo mẫu {{"REQ-81": {{"status": "DONE", "discount_vnd": 0, "reason_code": null}}}}.
'''
        codes = ['BAD_CODE', 'TOO_EARLY', 'TOO_LATE', 'NO_USES', 'NO_ITEMS', 'MIN_NOT_MET', 'NO_STACK']
        source = {'ok': True, 'lines': ['Lý do theo thứ tự ưu tiên: ' + ', '.join(codes) + '.']}
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        batch = {'ok': True, 'source': '/tmp/web/discounts.json', 'evidence': {'tickets': ['REQ-81']}}
        saved = {'ok': True, 'orders_read_back': 1, 'verified': [{'ticket': 'REQ-81', 'order': 'ORD-1', 'amount': 450}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (source, page, batch, saved, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'supported': True, 'date_basis': 'order_date', 'priority': []}
        function = {'name': 'apply_discount_batch', 'arguments': json.dumps(args)}
        call = MagicMock(id='discount-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8,
                                               instruction=instruction)
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(requests.await_args.kwargs['model'], 'vnptai-hackathon-2026/v-flash')
        self.assertEqual(requests.await_args.kwargs['tool_choice']['function']['name'], 'apply_discount_batch')
        self.assertIn(', '.join(codes), requests.await_args.kwargs['messages'][1]['content'])
        collect = json.loads(shlex.split(environment.exec.await_args_list[2].args[0])[-1])
        apply = json.loads(shlex.split(environment.exec.await_args_list[3].args[0])[-1])
        self.assertEqual(collect['scope']['tickets'], ['REQ-81'])
        self.assertEqual((apply['source'], apply['policy'], apply['codes']), (batch['source'], args, codes))
        metadata = trace['extra']['run_metadata']
        self.assertEqual(metadata['verified_discounts'], saved['verified'])
        self.assertEqual(metadata['discount_orders_read_back'], 1)
        self.assertEqual(metadata['output_checks'], [{'path': report, 'status': 'ok'}])

    async def test_refund_batch_uses_scoped_evidence_and_records_saved_refunds(self):
        url, report = 'http://app.local:8080/shop', '/app/output/report.json'
        instruction = f'''Xử lý phiếu **REQ-2** trên {url} với cookie `/app/.session`.
Đối chiếu chính sách `/app/files/refunds.pdf` và tạo phiếu hoàn tiền cho đúng sản phẩm.
Ghi `{report}` theo mẫu {{"status": "DONE", "refund_vnd": 0, "reason_code": null}}.
'''
        source = {'ok': True, 'lines': ['Chính sách hoàn tiền.']}
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        scope = {'entry': url, 'ticket': 'REQ-2', 'output': report}
        rules = {'text': source['lines'][0]}
        batch = {'ok': True, 'source': '/tmp/web/refunds.json', 'evidence': {
            'ticket': {'request': 'Hoàn tiền đèn bàn.'},
            'requested_items': {'ITEM-1': {'product': 'đèn bàn', 'evidence': ['Đèn bàn không sáng.']}},
            'order': {'id': 'ORD-1', 'refunds': [{'id': 'prior'}]},
        }}
        applied = {'ok': True, 'verified': [{'orderId': 'ORD-1', 'sku': 'ITEM-1', 'amount': 25, 'note': 'REQ-2'}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (source, page, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'items': [{'sku': 'ITEM-1', 'issue': 'defect'}]}
        function = {'name': 'apply_refund_batch', 'arguments': json.dumps(args)}
        call = MagicMock(id='refund-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with patch('personal_harness.minimal_harness.refund_policy', return_value=rules), patch(
            'personal_harness.minimal_harness.run_refunds', AsyncMock(side_effect=[batch, applied]),
        ) as refunds:
            requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8,
                                                   instruction=instruction)
        self.assertEqual(requests.await_count, 1)
        options = requests.await_args.kwargs
        self.assertEqual(options['tool_choice']['function']['name'], 'apply_refund_batch')
        self.assertIn('ITEM-1', options['messages'][1]['content'])
        self.assertNotIn('prior', options['messages'][1]['content'])
        collect, apply = refunds.await_args_list
        self.assertEqual((collect.args[-1], collect.kwargs),
                         ('collect', {'scope': scope, 'pages': page['pages'], 'cookie': '/app/.session'}))
        self.assertEqual((apply.args[-1], apply.kwargs),
                         ('apply', {'source': batch['source'], 'rules': rules, 'policy': args, 'cookie': '/app/.session'}))
        metadata = trace['extra']['run_metadata']
        self.assertEqual(metadata['verified_refunds'], applied['verified'])
        self.assertEqual(metadata['output_checks'], [{'path': report, 'status': 'ok'}])

    async def test_warranty_batch_uses_workbook_snapshot_and_records_saved_reply_and_ticket(self):
        url, report = 'http://app.local:8080/admin', '/app/output/status.json'
        instruction = f'''Hôm nay là ngày **11/03/2028**. Xử lý tất cả yêu cầu kiểm tra bảo hành đang mở ở {url}.
Dùng cookie `/app/.session` và sổ `/app/files/ledger.xlsx`. Gửi thư trả lời cho từng yêu cầu.
Trạng thái bảo hành: CON_HAN | HET_HAN | KHONG_DU_DIEU_KIEN.
Hạn bảo hành: ngày hết hạn hoặc Không áp dụng.
Ghi `{report}` theo mẫu {{"yeu_cau": {{"REQ-...": {{"trang_thai": "", "han_bao_hanh": null, "dong_ticket": false}}}}}}.
'''
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        scope = {'entry': url, 'output': report, 'today': '11/03/2028', 'require_mark': False}
        batch = {'ok': True, 'source': '/tmp/web/warranty.json', 'images': [], 'evidence': {'serials_to_read': []}}
        applied = {'ok': True, 'verified': {'tickets': [{'id': 'REQ-1', 'status': 'đã đóng'}], 'replies': ['MAIL-1']}}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (page, {'ok': True, 'snapshot_path': '/tmp/sheets.json'}, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'serials': []}
        function = {'name': 'apply_warranty_batch', 'arguments': json.dumps(args)}
        call = MagicMock(id='warranty-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with patch('personal_harness.minimal_harness.run_warranties', AsyncMock(side_effect=[batch, applied])) as runner:
            requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8,
                                                   instruction=instruction)
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(requests.await_args.kwargs['tool_choice']['function']['name'], 'apply_warranty_batch')
        collect, apply = runner.await_args_list
        self.assertEqual((collect.args[-1], collect.kwargs),
                         ('collect', {'scope': scope, 'snapshot': '/tmp/sheets.json', 'documents': [], 'cookie': '/app/.session'}))
        self.assertEqual((apply.args[-1], apply.kwargs),
                         ('apply', {'source': batch['source'], 'policy': args, 'cookie': '/app/.session'}))
        metadata = trace['extra']['run_metadata']
        self.assertEqual(metadata['verified_warranties'], applied['verified'])
        self.assertEqual(metadata['output_checks'], [{'path': report, 'status': 'ok'}])

    async def test_tender_batch_dispatches_prepared_evidence_and_records_verified_package(self):
        url, report, package = 'http://app.local:8080/mail', '/app/output/status.json', '/app/output/package'
        instruction = f'''Mở thư tại {url} với cookie `/app/.session`.
Đọc thư mời và mọi tệp đính kèm rồi đối chiếu với các tài liệu trong `/app/documents/`:
Sao chép tài liệu hợp lệ vào `{package}/<tên tệp nộp bắt buộc>`, chỉ áp dụng dấu ✓, bỏ dấu ✗.
Trả lời đúng **1 thư** vào thư mời thầu gốc, có hai dòng:
- `Tài liệu hợp lệ: <số nguyên>`
- `Tài liệu hết hạn: <mã loại>`

Ghi báo cáo `{report}`:
```json
{{"hop_le": ["<mã>", ...], "het_han": ["<mã>", ...], "trung_lap": [["<tên tệp gốc 1>", "<tên tệp gốc 2>"], ...]}}
```
'''
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/mail.json'}]}
        index = {'ok': True, 'index_path': '/tmp/documents.json', 'documents': []}
        batch = {'ok': True, 'source': '/tmp/web/tender.json', 'evidence': {'mail': ['Invitation']}}
        applied = {'ok': True, 'verified': {'package': {'Report.pdf': '2028.pdf'}, 'reply': {'in_reply_to': 'INV'}}}
        async def read_tool(environment, call):
            arguments = json.loads(call.arguments)
            if call.name == 'read_web':
                return arguments, page
            return arguments, json.loads(await run_file_tool(environment, call.name, arguments))

        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (index, [{'path': report, 'status': 'ok'}])
        ]))
        args = {'catalog': []}
        function = {'name': 'apply_tender_package', 'arguments': json.dumps(args)}
        call = MagicMock(id='tender-batch', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        with (
            patch('personal_harness.minimal_harness.run_tool', side_effect=read_tool),
            patch('personal_harness.minimal_harness.prepare_tender', AsyncMock(return_value=(batch, []))) as prepare,
            patch('personal_harness.minimal_harness.run_tenders', AsyncMock(return_value=applied)) as apply,
        ):
            requests, trace = await self.run_agent([self.response(tool_calls=[call])], environment, turns=8,
                                                   instruction=instruction)
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(requests.await_args.kwargs['tool_choice']['function']['name'], 'apply_tender_package')
        prepared = prepare.await_args.args[3]
        self.assertEqual(prepared[1]['arguments'], {'path': '/app/documents/', 'max_pages': 6,
                                                    'visual_check': True, 'row_layout': True})
        self.assertEqual(prepared[1]['result'], index)
        self.assertEqual(apply.await_args.args[-1], 'apply')
        self.assertEqual(apply.await_args.kwargs, {'source': batch['source'], 'policy': args, 'cookie': '/app/.session'})
        self.assertEqual(trace['extra']['run_metadata']['verified_tenders'], applied['verified'])

    async def test_web_row_reads_default_to_downloading_only_when_the_task_requests_attachments(self):
        url, page, report = 'http://app.local:8080/', '/tmp/page.json', '/app/output/result.json'
        response = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': page, 'tables': [
            {'index': 0, 'headers': ['Số thư', 'Người gửi', 'Tiêu đề', 'Tệp kèm']},
            {'index': 1, 'headers': ['Record', 'Status']},
        ]}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (response, [{'path': report, 'status': 'ok'}], response, response, response)
        ]))
        calls = []
        for marker, args in enumerate(({}, {'download_attachments': False}, {'table_index': 1})):
            function = {'name': 'read_web_rows', 'arguments': json.dumps({'data_path': page, 'table_index': 0, **args})}
            call = MagicMock(id=f'rows-{marker}', type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
            calls.append(call)
        _, trace = await self.run_agent(
            [self.response(tool_calls=calls), self.response()], environment, turns=2,
            instruction=f'Đọc thư và các tệp đính kèm ở {url} với cookie `/app/.session`. Ghi `{report}`.',
        )
        args = [call['arguments'] for step in trace['steps'] for call in step.get('tool_calls', [])]
        self.assertEqual([a.get('download_attachments') for a in args], [True, False, None])

    async def test_inbox_prefetch_uses_the_observed_received_column_and_keeps_the_artifact_links(self):
        report = '/app/output/report.json'
        inbox = 'http://app.local:8080/inbox'
        page = '/tmp/inbox/page-1.json'
        response = {'ok': True, 'helper_dir': '/tmp/inbox', 'pages': [
            {'url': inbox, 'data_path': page, 'tables': [
                {'index': 1, 'headers': ['Người gửi', 'Tiêu đề', 'Nhận lúc'],
                 'sample_rows': [['user@example.test', 'Example', '2026-06-04 12:00']]},
            ]},
        ]}
        attachment = '/tmp/batch/notice.png'
        documents = {'ok': True, 'helper_dir': '/tmp/batch', 'batch_index': {'path': '/tmp/batch/pages-index.json'},
                     'pdf_batch': {'directory': '/tmp/batch', 'count': 3},
                     'pages': [{'url': f'{inbox}/message', 'data_path': '/tmp/batch/page-1.json',
                                'attachments': [{'file_path': attachment}]}]}
        pdf_index = {'ok': True, 'index_path': '/tmp/pdf-index-example.json', 'total_files': 3,
                     'documents': [{'file': 'source.pdf'}]}
        joined = {'path': '/tmp/batch/pages-with-pdfs.json', 'pages': 1, 'indexed_attachments': 3,
                  'recognized_images': 1}
        shell = {'ok': True, 'summary': 'Inspection only'}
        marked = [{'mark': 'selected', 'text': 'Nhóm mới', 'box': [100, 50, 20, 20]}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (response, documents, pdf_index,
                           {'ok': True, 'lines': ['Nhóm mới', 'Có hiệu lực'], 'marked_rows': marked},
                           joined, [{'path': report, 'status': 'ok'}], shell, [{'path': report, 'status': 'ok'}])
        ]))
        same_scope = {
            'name': 'read_web_rows',
            'arguments': json.dumps({
                'data_path': page, 'table_index': 1, 'cell_prefix': {'column': 2, 'value': '2026-06-05'},
                'download_attachments': True,
            }),
        }
        reread = MagicMock(id='reread', type='function', function=SimpleNamespace(**same_scope))
        reread.model_dump.return_value = {'id': reread.id, 'type': 'function', 'function': same_scope}
        command = {'name': 'run_shell', 'arguments': '{"command":"ls /tmp/batch"}'}
        inspect = MagicMock(id='inspect', type='function', function=SimpleNamespace(**command))
        inspect.model_dump.return_value = {'id': inspect.id, 'type': 'function', 'function': command}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[inspect]), self.response(tool_calls=[reread]), self.response()], environment, turns=3,
            instruction=f'Xử lý các thư nhận được trong ngày 05/06/2026 ở {inbox} với cookie `/app/.session`. '
                        f'Đọc các tệp đính kèm. Ghi `{report}`.',
        )
        command = json.loads(shlex.split(environment.exec.await_args_list[1].args[0])[-1])
        self.assertEqual(command['table'], {'path': page, 'table_index': 1,
                                           'cell_prefix': {'column': 2, 'value': '2026-06-05'}})
        self.assertEqual(command['cookie_file'], '/app/.session')
        self.assertTrue(command['download_attachments'])
        indexed = shlex.split(environment.exec.await_args_list[2].args[0])
        self.assertEqual(indexed[-2], 'index_pdfs')
        self.assertEqual(json.loads(indexed[-1]), {'path': '/tmp/batch', 'max_pages': 6, 'visual_check': True})
        image = shlex.split(environment.exec.await_args_list[3].args[0])
        self.assertEqual(image[-2], 'ocr_image')
        self.assertEqual(json.loads(image[-1]), {'path': attachment, 'visual_check': True})
        join = shlex.split(environment.exec.await_args_list[4].args[0])
        self.assertEqual(json.loads(join[-2]), {
            attachment: {'source': 'ocr', 'text': 'Nhóm mới\nCó hiệu lực', 'marked_rows': marked},
        })
        self.assertEqual(join[-1], page)
        self.assertIn('/tmp/batch/pages-index.json', requests.await_args_list[0].kwargs['messages'][1]['content'])
        read = next(entry['extra']['initial_read'] for entry in trace['steps'] if 'initial_read' in entry.get('extra', {}))
        self.assertEqual(read['result']['inbox_batch']['pages'], 1)
        self.assertEqual(read['result']['inbox_batch']['pdf_index']['index_path'], pdf_index['index_path'])
        self.assertNotIn('documents', read['result']['inbox_batch']['pdf_index'])
        self.assertEqual(read['result']['inbox_batch']['attachment_index'], joined)
        self.assertIn(joined['path'], requests.await_args_list[0].kwargs['messages'][1]['content'])
        reused = json.loads(requests.await_args_list[2].kwargs['messages'][-1]['content'])
        self.assertTrue(reused['reused_prefetch'])
        self.assertEqual(reused['inbox_batch']['attachment_index'], joined)
        self.assertEqual(environment.exec.await_count, 8)

    async def test_package_json_builder_and_final_review_use_the_same_code_fields(self):
        url = 'http://app.local:8080/inbox'
        report = '/app/output/report.json'
        response = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='')
            for result in (response, [{'path': report, 'status': 'missing'}], {'path': report},
                           [{'path': report, 'status': 'ok'}])
        ]))
        function = {'name': 'build_json', 'arguments': json.dumps({'script': 'result = {"included": ["A01"]}'})}
        call = MagicMock(id='build-report', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Đọc tệp từ {url} với cookie `/app/.session`. '
                        f'Sao chép vào `/app/output/bundle/<tên tệp nộp bắt buộc>`. Ghi `{report}` theo mẫu.\n\n'
                        '```json\n{"included": ["<mã>", ...]}\n```',
        )
        build = shlex.split(environment.exec.await_args_list[2].args[0])
        check = shlex.split(environment.exec.await_args_list[3].args[0])
        fields = {'root_keys': ['included'], 'catalog_fields': ['included'], 'catalog_codes': []}
        self.assertEqual(json.loads(build[-1]), fields)
        self.assertEqual(json.loads(check[-2])[report], fields)

    async def test_scoped_mail_prioritizes_planning_before_the_write_reserve(self):
        url = 'http://app.local:8080/inbox'
        page_path = '/tmp/inbox/page-1.json'
        output = '/app/output/report.json'
        initial = {'ok': True, 'helper_dir': '/tmp/inbox', 'pages': [
            {'url': url, 'data_path': page_path, 'tables': [
                {'index': 0, 'headers': ['Người gửi', 'Tiêu đề', 'Nhận lúc'],
                 'sample_rows': [['buyer@example.test', 'Order', '2026-06-05 09:00']]},
            ]},
        ]}
        fetched = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [
            {'url': f'{url}/message', 'data_path': '/tmp/web/page-1.json'},
        ]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='')
            for value in (initial, fetched, [{'path': output, 'status': 'ok'}])
        ]))
        instruction = (
            f'Xử lý các thư nhận được trong ngày 05/06/2026 tại {url} với cookie `/app/.session`. '
            f'Đối chiếu số tiền theo bảng rồi gửi thư trả lời, dùng mã thư mới nhất của khách. '
            f'Không thực hiện thao tác nào khác. Ghi `{output}`.'
        )
        with patch('personal_harness.minimal_harness.TIME_BUDGET_SECONDS', 212):
            requests, trace = await self.run_agent([self.response(), self.response()], environment,
                                                   turns=8, instruction=instruction,
                                                   model='vnptai-hackathon-2026/v-swift')
        request = requests.await_args_list[0].kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'record_web_plan'}})
        self.assertNotIn('extra_body', request)
        self.assertTrue(trace['extra']['run_metadata']['mail_plan_requested_before_reserve'])

    async def test_blocked_web_write_keeps_the_mail_scope_for_the_plan(self):
        url = 'http://app.local:8080/inbox'
        page = '/tmp/inbox/page-1.json'
        report = '/app/output/report.json'
        initial = {'ok': True, 'helper_dir': '/tmp/inbox', 'pages': [
            {'url': url, 'data_path': page, 'tables': [
                {'index': 0, 'headers': ['Người gửi', 'Tiêu đề', 'Nhận lúc'],
                 'sample_rows': [['buyer@example.test', 'Order', '2026-06-05 09:00']]},
            ]},
        ]}
        scope = {'buyer@example.test': {'id': 'M-40', 'subject': 'Order'}}
        fetched = {'result': {'inbox_batch': {'attachment_index': {'mail_timeline': {'latest_by_sender': scope}}}}}
        plan = {'changes': [{'source_key': 'other', 'action': 'adjust', 'values': {'amount': 1},
                             'basis': 'Approved list'}], 'checks': ['Verified prices.']}

        def call(name, args):
            tool = {'name': name, 'arguments': json.dumps(args)}
            value = MagicMock(id=name, type='function', function=SimpleNamespace(**tool))
            value.model_dump.return_value = {'id': value.id, 'type': 'function', 'function': tool}
            return value

        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='')
            for value in (initial, [{'path': report, 'status': 'ok'}])
        ]))
        with patch('personal_harness.minimal_harness.prefetch_inbox_day', AsyncMock(return_value=fetched)):
            requests, trace = await self.run_agent(
                [self.response(tool_calls=[call('run_shell', {'command': f'curl -d "amount=1" {url}'})]),
                 self.response(tool_calls=[call('record_web_plan', plan)]), self.response()],
                environment, turns=8,
                instruction=f'Xử lý các thư nhận được trong ngày 05/06/2026 tại {url} dùng cookie `/app/.session`. '
                            'Đối chiếu số tiền rồi gửi thư trả lời, dùng mã thư mới nhất của khách. '
                            f'Không thực hiện thao tác nào khác. Ghi `{report}`.',
            )
        second = requests.await_args_list[1].kwargs
        self.assertEqual(second['tool_choice']['function']['name'], 'record_web_plan')
        repair = requests.await_args_list[2].kwargs
        self.assertEqual(repair['tool_choice']['function']['name'], 'record_web_plan')
        self.assertTrue(trace['extra']['run_metadata']['mail_plan_repair_requested'])
        results = {item['source_call_id']: json.loads(item['content'])
                   for step in trace['steps'] for item in step.get('observation', {}).get('results', [])}
        self.assertEqual(results['run_shell']['error'], 'web_plan_required')
        self.assertEqual(results['record_web_plan']['missing'], [{'sender': 'buyer@example.test', **scope['buyer@example.test']}])
        self.assertEqual(environment.exec.await_count, 2)

    async def test_web_record_workflow_requests_a_report_from_saved_batches(self):
        url = 'http://app.local:8080/'
        output = '/app/output/report.json'

        def loaded(section, labels):
            directory = f'/tmp/{section}'
            return {'ok': True, 'helper_dir': directory, 'batch_index': {
                'path': f'{directory}/pages-index.json', 'count': 2, 'definition_labels': labels,
            }, 'pages': [{'url': url + section, 'data_path': f'{directory}/page-1.json'}]}

        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='')
            for value in (loaded('claims', ['Claim number']), {'ok': True, 'path': '/app/files/source.png',
                          'image_base64': 'test-image', 'media_type': 'image/png', 'region': None},
                          loaded('orders', ['Order number', 'Delivered']),
                          [{'path': output, 'status': 'ok'}])
        ]))
        tool = {'name': 'read_web', 'arguments': json.dumps({'urls': [url + 'orders']})}
        call = MagicMock(id='read-orders', type='function', function=SimpleNamespace(**tool))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': tool}
        instruction = f'Cập nhật hồ sơ tại {url} dùng cookie `/app/.session`. Đọc `/app/files/source.png`. Ghi `{output}`.'
        with patch('personal_harness.minimal_harness.TIME_BUDGET_SECONDS', 240):
            requests, trace = await self.run_agent(
                [self.response(tool_calls=[call]), self.response(),
                 self.response(content='', finish_reason='length'), self.response()], environment,
                turns=8, instruction=instruction,
            )
        request = requests.await_args_list[1].kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'build_json'}})
        self.assertIn('/tmp/claims/pages-index.json', request['messages'][0]['content'])
        self.assertIn('Delivered', request['messages'][0]['content'])
        self.assertTrue(trace['extra']['run_metadata']['web_record_build_requested'])
        update = requests.await_args_list[2].kwargs
        self.assertEqual(update['tool_choice'], {'type': 'function', 'function': {'name': 'update_web_state'}})
        self.assertTrue({'update_web_state', 'record_image_text'} <= {tool['function']['name'] for tool in update['tools']})
        self.assertIn('report đã nạp sẵn', update['messages'][0]['content'])
        self.assertEqual(requests.await_args_list[3].kwargs['tool_choice'], update['tool_choice'])
        state_step = next(s for s in trace['steps'] if s.get('extra', {}).get('app_state_pending'))
        self.assertTrue(state_step['extra']['execution_without_reasoning'])

    async def test_web_xml_reconciliation_moves_to_report_when_source_batches_are_ready(self):
        url = 'http://app.local:8080/'
        output = '/app/output/report.json'
        stock_path = '/tmp/stock/pages-index.json'
        mail_path = '/tmp/messages/pages-index.json'
        pdf_index = '/tmp/pdf-index-orders.json'
        stock = {'ok': True, 'helper_dir': '/tmp/stock', 'batch_index': {
            'path': stock_path, 'count': 2, 'definition_labels': ['Order'],
        }, 'pages': [{'url': url, 'data_path': '/tmp/stock/page-1.json', 'definitions': [['Order', 'A']],
                      'tables': [{'index': 0, 'headers': ['Units'], 'row_count': 1}]}]}
        indexed = {'ok': True, 'path': '/app/files/orders', 'index_path': pdf_index,
                   'documents': [{'file': 'order-a.pdf', 'unread': []}]}
        mail = {'ok': True, 'helper_dir': '/tmp/messages', 'batch_index': {'path': mail_path, 'count': 2},
                'pages': [{'url': url + 'message/1', 'data_path': '/tmp/messages/page-1.json',
                           'attachments': [{'file_path': '/tmp/messages/invoice.xml'}]}]}
        replies = [stock, indexed, mail, [{'path': output, 'status': 'ok'}]]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in replies
        ]))
        tool = {'name': 'read_web', 'arguments': json.dumps({'urls': [url + 'message/1']})}
        call = MagicMock(id='read-mail', type='function', function=SimpleNamespace(**tool))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': tool}
        instruction = (f'Cập nhật hồ sơ tại {url} dùng cookie `/app/.session`. Đọc `/app/files/orders/order-*.pdf`. '
                       f'Hóa đơn XML đính kèm thư, mở từ thư. Ghi `{output}`.')
        requests, trace = await self.run_agent([self.response(tool_calls=[call]), self.response(), self.response()],
                                               environment, turns=8, instruction=instruction)
        request = requests.await_args_list[1].kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'build_json'}})
        for path in (pdf_index, stock_path, mail_path):
            self.assertIn(path, request['messages'][0]['content'])
        self.assertTrue(trace['extra']['run_metadata']['web_record_build_requested'])

    async def test_web_xml_reconciliation_repairs_invalid_report_before_requesting_application_write(self):
        url = 'http://app.local/'
        output = '/app/output/report.json'
        page = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page-1.json'}]}
        invalid = [{'path': output, 'status': 'invalid_entries', 'invalid_keys': ['R-1']}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in (page, invalid)
        ]))
        instruction = (f'Cập nhật hồ sơ tại {url} dùng cookie `/app/.session`. '
                       f'Hóa đơn XML đính kèm thư, mở từ thư. Ghi `{output}`.')
        requests, trace = await self.run_agent([self.response(), self.response()], environment, turns=2,
                                               instruction=instruction)
        request = requests.await_args_list[0].kwargs
        self.assertEqual(request['tool_choice'], {'type': 'function', 'function': {'name': 'build_json'}})
        self.assertIn('R-1', request['messages'][0]['content'])
        step = next(step for step in trace['steps'] if step.get('source') == 'agent')
        self.assertTrue(step['extra']['execution_without_reasoning'])

    async def test_web_xml_reconciliation_blocks_a_post_until_the_saved_ledger_report_passes(self):
        url, output = 'http://app.local/', '/app/output/report.json'
        ledger_path = '/app/files/ledger.csv'
        page = {'ok': True, 'helper_dir': '/tmp/web',
                'pages': [{'url': url, 'data_path': '/tmp/web/page-1.json'}]}
        ledger = {'ok': True, 'path': ledger_path, 'rows': [{'values': ['entry_id', 'posting_date']}]}
        rejected = [{'path': output, 'status': 'invalid_ledger_references', 'invalid_keys': ['ID-1']}]
        checked = [{'path': output, 'status': 'ok'}]
        replies = [page, ledger, rejected, rejected, 'wrote report', checked, 'post completed', checked]

        def call(call_id, name, args):
            fn = {'name': name, 'arguments': json.dumps(args)}
            tool = MagicMock(id=call_id, type='function', function=SimpleNamespace(**fn))
            tool.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': fn}
            return tool

        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in replies
        ]))
        post = {'command': f'curl -d "value=1" {url}'}
        instruction = (
            f'Cập nhật hồ sơ tại {url} dùng cookie `/app/.session`. Hóa đơn XML đính kèm thư, mở từ thư. '
            f'Đối chiếu tại ngày chốt **2026-03-14**. Đọc `{ledger_path}`. Ghi `{output}`.\n\n'
            '```json\n{"records":{"ID-...":{"sources":[<mã dòng sổ đã tính>, ...]}}, "rejects":[]}\n```'
        )
        _, trace = await self.run_agent(
            [self.response(tool_calls=[call('early-post', 'run_shell', post)]),
             self.response(tool_calls=[call('report', 'build_json', {
                 'script': 'result = {"records": {"ID-1": {"sources": ["R-1"]}}, "rejects": []}',
             })]),
             self.response(tool_calls=[call('checked-post', 'run_shell', post)]), self.response()],
            environment, turns=4, instruction=instruction,
        )
        results = {item['source_call_id']: json.loads(item['content'])
                   for step in trace['steps'] for item in step.get('observation', {}).get('results', [])}
        self.assertEqual(results['early-post']['error'], 'web_report_required')
        self.assertTrue(results['checked-post']['ok'])
        self.assertEqual(sum('curl -d' in call.args[0] for call in environment.exec.await_args_list), 1)

    async def test_scoped_web_workflow_sends_only_after_the_plan_has_been_returned(self):
        url, report_path = 'http://app.local:8080/', '/app/output/report.json'
        plan = {'changes': [{'source_key': 'R1', 'action': 'adjust', 'values': {'amount': 12},
                             'basis': 'approved list'}], 'checks': ['Only the record in the request']}
        write = {'url': f'{url}records/R1', 'body': {'amount': 12}, 'operation_key': 'R1/adjust'}

        def make_call(call_id, name, args):
            function = {'name': name, 'arguments': json.dumps(args)}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
            return call

        responses = [
            {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]},
            [{'path': report_path, 'status': 'ok'}],
            {'ok': True, 'path': '/tmp/web-plan-example.json'},
            {'ok': True, 'response': {'id': 'R1'}},
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='') for result in responses
        ]))
        requests, trajectory = await self.run_agent(
            [self.response(tool_calls=[make_call('plan', 'record_web_plan', plan),
                                       make_call('early-post', 'submit_web_json', write)]),
             self.response(tool_calls=[make_call('second-post', 'submit_web_json', write)])],
            environment, turns=2,
            instruction=f'Cập nhật số tiền tại {url} với cookie `/app/.session` sau khi đối chiếu bảng. '
                        f'Không thực hiện thao tác nào khác. Ghi `{report_path}`.',
        )
        self.assertIn('record_web_plan', [tool['function']['name'] for tool in requests.await_args_list[0].kwargs['tools']])
        self.assertIn('/tmp/web-plan-example.json', requests.await_args_list[1].kwargs['messages'][0]['content'])
        results = {item['source_call_id']: json.loads(item['content'])
                   for step in trajectory['steps'] for item in step.get('observation', {}).get('results', [])}
        self.assertEqual(results['early-post']['error'], 'web_plan_required')
        self.assertEqual(results['second-post']['response']['id'], 'R1')
        self.assertEqual(environment.exec.await_count, 4)

    async def test_approved_web_plan_passes_to_the_json_builder_on_the_next_turn(self):
        url = 'http://app.local:8080/'
        report = '/app/output/report.json'
        plan_path = '/tmp/web-plan-stored.json'
        plan = {'changes': [{'source_key': 'record', 'action': 'adjust', 'values': {'amount': 12},
                             'basis': 'Approved value'}], 'checks': ['Only the record in scope']}

        def call(name, args):
            tool = {'name': name, 'arguments': json.dumps(args)}
            value = MagicMock(id=name, type='function', function=SimpleNamespace(**tool))
            value.model_dump.return_value = {'id': value.id, 'type': 'function', 'function': tool}
            return value

        initial = {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]}
        checks = [{'path': report, 'status': 'missing_file'}]
        complete = [{'path': report, 'status': 'ok'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='')
            for value in (initial, checks, {'path': plan_path}, {'ok': True}, complete)
        ]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call('record_web_plan', plan)]),
             self.response(tool_calls=[call('build_json', {'script': 'result = plan["checks"]'})]),
             self.response()],
            environment, turns=5,
            instruction=f'Cập nhật số tiền tại {url} với cookie `/app/.session` sau khi đối chiếu bảng. '
                        f'Không thực hiện thao tác nào khác. Ghi `{report}`.',
        )
        second = requests.await_args_list[1].kwargs
        self.assertEqual(second['tool_choice']['function']['name'], 'build_json')
        self.assertIn('Biến plan', second['messages'][0]['content'])
        self.assertEqual(shlex.split(environment.exec.await_args_list[-2].args[0])[-1], plan_path)
        self.assertTrue(trace['extra']['run_metadata']['planned_web_build_requested'])

    async def test_web_output_review_reports_package_names_learned_during_the_run(self):
        url = 'http://app.local:8080/'
        report = '/app/output/report.json'
        package = '/app/output/bundle'
        catalog = {'A01': '01_a.pdf', 'B01': '02_b.pdf'}
        function = {'name': 'read_document', 'arguments': json.dumps({'path': '/tmp/catalog.pdf'})}
        call = MagicMock(id='catalog', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        read = {'ok': True, 'format': 'pdf', 'ocr': False, 'lines': [
            'Mã   Mô tả      Tên tệp nộp bắt buộc', 'A01    A document    01_a.pdf', 'B01    B document    02_b.pdf',
        ]}
        answers = [
            {'ok': True, 'helper_dir': '/tmp/web', 'pages': [{'url': url, 'data_path': '/tmp/web/page.json'}]},
            [{'path': report, 'status': 'ok'}],
            read,
            [{'path': report, 'status': 'ok'}, {'path': package, 'status': 'unexpected_filenames',
                                                'unexpected_filenames': ['incoming.pdf']}],
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='') for result in answers
        ]))
        requests, trajectory = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Đọc trang {url} với cookie `/app/.session`. '
                        f'Sao chép tệp vào `{package}/<tên tệp nộp bắt buộc>` và ghi `{report}`.',
        )
        check_command = shlex.split(environment.exec.await_args.args[0])
        self.assertEqual(json.loads(check_command[-3]), {package: {'allowed_filenames': sorted(catalog.values())}})
        self.assertEqual(check_command[-2:], [report, package])
        prompt = requests.await_args_list[1].kwargs['messages'][0]['content']
        self.assertIn('A01 → 01_a.pdf', prompt)
        self.assertIn('incoming.pdf', prompt)
        self.assertEqual(trajectory['extra']['run_metadata']['stop_reason'], 'output_incomplete')

    async def test_x11_prefetches_declared_pdf_and_recovers_once_from_empty_stop(self):
        rules = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'lines': ['Read the policy first']}))
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': 'màn hình :99', 'size': [1280, 800], 'region': None,
            'image_base64': 'screen', 'media_type': 'image/png',
        }))
        function = {'name': 'record_desktop_progress', 'arguments': json.dumps({'items': [
            {'item': 'Trang đầu', 'observed': 'Giá trị đã đọc 024'},
        ]})}
        call = MagicMock(id='progress', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'progress', 'type': 'function', 'function': function}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[rules, screenshot]))
        requests, trace = await self.run_agent(
            [self.response(content=''), self.response(tool_calls=[call]), self.response(content='')],
            environment, turns=4, instruction='Dùng DISPLAY=:99 và đọc `/app/files/policy.pdf`.',
        )

        first, recovery, finish = (request.kwargs for request in requests.await_args_list)
        self.assertIn('Read the policy first', first['messages'][1]['content'])
        self.assertIn('data:image/png;base64,screen', str(first['messages'][-1]['content']))
        tools = {tool['function']['name'] for tool in first['tools']}
        self.assertTrue({'view_screen', 'record_desktop_progress'} <= tools)
        self.assertNotIn('read_web', tools)
        self.assertEqual(recovery['tool_choice'], 'required')
        self.assertEqual(recovery['model'], first['model'])
        self.assertIn('Giá trị đã đọc 024', finish['messages'][2]['content'])
        self.assertNotIn('tool_choice', finish)
        self.assertEqual(trace['extra']['run_metadata']['model_requests'], 3)

    async def test_x11_does_not_repeat_a_click_that_left_the_screen_unchanged(self):
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': 'màn hình :99', 'size': [1280, 800], 'region': None,
            'image_base64': 'screen', 'media_type': 'image/png', 'frame_sha256': 'a' * 64,
        }))
        function = {'name': 'view_screen', 'arguments': '{"display":":99","click":[140,321]}'}
        calls = [MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
                 for call_id in ('click-once', 'click-again')]
        for call in calls:
            call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot, screenshot]))
        _, trace = await self.run_agent(
            [self.response(tool_calls=[call]) for call in calls] + [self.response()],
            environment, turns=3, instruction='Dùng DISPLAY=:99.',
        )
        self.assertEqual(environment.exec.await_count, 2)
        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        self.assertIn('screen_notice', results[0])
        self.assertEqual(results[1]['error'], 'unchanged_screen')

    async def test_x11_save_waits_for_the_model_to_read_the_edited_form(self):
        screen = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                  'image_base64': 'screen', 'media_type': 'image/png'}
        observations = [screen, {**screen, 'image_base64': 'edited', 'form_readback': 'Verify the values.'},
                        {**screen, 'image_base64': 'saved'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(frame)) for frame in observations
        ]))

        def view(call_id, **arguments):
            function = {'name': 'view_screen', 'arguments': json.dumps(arguments)}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return call

        edit = view('edit', fields=[{'point': [214, 386], 'value': 'Bản sao 42'}], click_label='Lưu đáp án', whole_label=True)
        premature = view('premature', click=[305, 402])
        save = view('save', click=[305, 402])
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[edit, premature]), self.response(tool_calls=[save]), self.response()],
            environment, turns=3, instruction='Dùng DISPLAY=:99 để sửa form.',
        )

        self.assertEqual(environment.exec.await_count, 3)
        sent_edit = json.loads(shlex.split(environment.exec.await_args_list[1].args[0])[-1])
        self.assertEqual(sent_edit, {'display': ':99', 'fields': [{'point': [214, 386], 'value': 'Bản sao 42'}]})
        self.assertTrue(any(step.get('extra', {}).get('x11_save_deferred') == 'Lưu đáp án' for step in trace['steps']))
        self.assertIn('data:image/png;base64,edited', str(requests.await_args_list[1].kwargs['messages']))
        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        self.assertEqual(results[1]['error'], 'form_readback_required')
        self.assertNotIn('error', results[2])

    async def test_x11_unchanged_form_requests_new_field_coordinates(self):
        screen = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600], 'region': None,
                  'image_base64': 'screen', 'media_type': 'image/png', 'frame_sha256': 'a' * 64}
        review = {**screen, 'region': [150, 220, 500, 300], 'form_readback': 'Verify the values.'}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(frame)) for frame in
            (screen, review, {**review, 'frame_sha256': 'b' * 64})
        ]))

        def edit(call_id, point):
            function = {'name': 'view_screen', 'arguments': json.dumps({
                'display': ':99', 'fields': [{'point': point, 'value': 'Đã nhận'}], 'region': review['region'],
            })}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return call

        calls = [edit('miss', [220, 380]), edit('repeat', [220, 380]), edit('corrected', [514, 376])]
        _, trace = await self.run_agent(
            [self.response(tool_calls=[call]) for call in calls] + [self.response()],
            environment, turns=4, instruction='Dùng DISPLAY=:99 để sửa form.',
        )
        self.assertEqual(environment.exec.await_count, 3)
        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        self.assertIn('Các ô chưa đổi', results[0]['screen_notice'])
        self.assertEqual(results[1]['error'], 'unchanged_screen')
        self.assertNotIn('error', results[2])

    async def test_x11_requests_another_save_after_editing_a_saved_form(self):
        base = {'ok': True, 'path': 'màn hình :99', 'size': [960, 600], 'image_base64': 'screen',
                'media_type': 'image/png', 'labels': [{'text': 'Lưu phiếu', 'center': [425, 334]}]}
        saved = {**base, 'clicked_label': base['labels'][0], 'labels': [
            base['labels'][0], {'text': 'Đã lưu phiếu.', 'center': [425, 365]},
        ]}

        def call(name, call_id, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return self.response(tool_calls=[entry])

        async def handle(environment, function, **options):
            arguments = json.loads(function.arguments)
            if function.name == 'run_shell':
                return arguments, {'ok': True, 'stdout': ''}
            if arguments.get('fields'):
                return arguments, {**base, 'action_error': 'field_position_unverified'}
            return arguments, saved if arguments.get('click_label') else base

        start = call('view_screen', 'save', {'click_label': 'Lưu phiếu'})
        finish = call('view_screen', 'resave', {'click_label': 'Lưu phiếu'})
        edits = [
            (call('run_shell', 'capture', {'command': 'DISPLAY=:99 import -window root /tmp/latest.png'}), False),
            (call('view_screen', 'unverified', {'fields': [{'point': [700, 420], 'value': '185'}]}), False),
            (call('run_shell', 'edit', {'command': 'DISPLAY=:99 xdotool key End shift+Home Delete\nxdotool type "185"'}),
             True),
        ]
        for edit, changed in edits:
            with self.subTest(changed=changed), patch('personal_harness.minimal_harness.run_tool', AsyncMock(side_effect=handle)):
                requests, trace = await self.run_agent(
                    [start, edit, self.response('Đã làm xong'), finish, self.response('Đã lưu lại')],
                    SimpleNamespace(), turns=5, instruction='Dùng DISPLAY=:99 để sửa và lưu form.',
                )
                if changed:
                    self.assertEqual(requests.await_count, 5)
                    retry = requests.await_args_list[3].kwargs
                    self.assertEqual(retry.get('tool_choice'), 'required')
                    self.assertIn('Các ô đã được sửa sau lần xác nhận lưu trước', str(retry['messages']))
                    self.assertEqual(trace['steps'][-1]['message'], 'Đã lưu lại')
                else:
                    self.assertEqual(requests.await_count, 3)

    async def test_x11_ui_only_report_uses_gui_and_requests_action_after_missing_output(self):
        path = '/app/output/report.json'
        screenshot = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                      'image_base64': 'screen', 'media_type': 'image/png'}
        checks = [{'path': path, 'status': 'missing'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(screenshot)),
            SimpleNamespace(return_code=0, stdout=json.dumps(checks)),
            SimpleNamespace(return_code=0, stdout=json.dumps(checks)),
        ]))
        function = {'name': 'run_shell', 'arguments': '{"command":"find /app -name *.db"}'}
        call = MagicMock(id='shell', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'shell', 'type': 'function', 'function': function}
        requests, trace = await self.run_agent(
            [self.response(content='Tiếp theo tôi sẽ thực hiện thao tác.'), self.response(tool_calls=[call])],
            environment, turns=2, instruction=(
                f'Dùng DISPLAY=:99. Dữ liệu chỉ xem và sửa được qua phần mềm. Ghi `{path}`.'
            ),
        )
        for request in requests.await_args_list:
            names = {tool['function']['name'] for tool in request.kwargs['tools']}
            self.assertNotIn('run_shell', names)
            self.assertTrue({'view_screen', 'build_json'} <= names)
        self.assertEqual(requests.await_args.kwargs['tool_choice'], 'required')
        self.assertEqual(environment.exec.await_count, 3)
        results = [json.loads(result['content']) for step in trace['steps']
                   for result in (step.get('observation') or {}).get('results', [])]
        self.assertEqual([result['error'] for result in results], ['desktop_ui_only'])

    async def test_x11_decision_batch_returns_saved_row_evidence_to_model(self):
        path = '/app/output/report.json'
        rules = {'ok': True, 'lines': ['Hồ sơ có dấu “HỒ SƠ HẾT HẠN” phải bị từ chối.']}
        initial = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                   'image_base64': 'initial', 'media_type': 'image/png',
                   'labels': [{'text': 'Duyệt', 'center': [530, 70]},
                              {'text': 'NEEDS_REVIEW', 'center': [515, 100]},
                              {'text': 'Từ chối', 'center': [535, 145]}]}
        saved = {**initial, 'image_base64': 'saved', 'region': [0, 20, 200, 300],
                 'outcomes': [{'id': 'REC-1', 'before_row': ['Pending'], 'after_row': ['Rejected RETURN']}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(rules)),
            SimpleNamespace(return_code=0, stdout=json.dumps(initial)),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing'}])),
            SimpleNamespace(return_code=0, stdout=json.dumps(saved)),
        ]))
        action = {'display': ':99', 'region': [200, 20, 300, 300], 'list_region': saved['region'],
                  'reason_control': [520, 95], 'reject': [520, 145],
                  'items': [{'id': 'REC-1', 'row': [60, 60], 'reason': 'RETURN'}]}
        function = {'name': 'apply_screen_decisions', 'arguments': json.dumps(action)}
        call = MagicMock(id='decide', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'decide', 'type': 'function', 'function': function}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2, instruction=(
                f'Dùng DISPLAY=:99. Bản ghi chỉ xem và sửa qua ứng dụng. Có khung chi tiết theo hàng. '
                f'Đọc `/app/files/policy.pdf`. '
                f'Mã lý do `NEEDS_REVIEW` và `HO_SO_HET_HAN`. Ghi `{path}`.'
            ),
        )
        first, second = [request.kwargs for request in requests.await_args_list]
        self.assertIn('apply_screen_decisions', {tool['function']['name'] for tool in first['tools']})
        result = next(message for message in second['messages'] if message['role'] == 'tool')
        self.assertEqual(json.loads(result['content'])['outcomes'], saved['outcomes'])
        actual_arguments = json.loads(shlex.split(environment.exec.await_args.args[0])[-1])
        self.assertEqual(actual_arguments['reason_control'], [515, 100])
        self.assertEqual(actual_arguments['reject'], [535, 145])
        self.assertEqual(actual_arguments['reject_marks'], [{'text': 'HỒ SƠ HẾT HẠN', 'reason': 'HO_SO_HET_HAN'}])
        self.assertIn('data:image/png;base64,saved', str(second['messages'][-1]['content']))
        self.assertNotIn('data:image/png;base64,saved', json.dumps(trace))

    async def test_x11_table_without_a_separate_preview_keeps_direct_actions(self):
        path = '/app/output/report.json'
        screen = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                  'image_base64': 'initial', 'media_type': 'image/png'}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(screen)),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'ok'}])),
        ]))
        requests, _ = await self.run_agent(
            [self.response()], environment, turns=1, instruction=(
                f'Dùng DISPLAY=:99. Bản ghi chỉ xem và sửa qua ứng dụng. '
                f'Bảng nằm trong hai tab. Dùng mã `NEEDS_REVIEW` hoặc `RETURN_TO_QUEUE`. Ghi `{path}`.'
            ),
        )
        names = {tool['function']['name'] for tool in requests.await_args.kwargs['tools']}
        self.assertIn('view_screen', names)
        self.assertNotIn('apply_screen_decisions', names)

    async def test_x11_irreversible_menu_separates_navigation_from_the_verified_commit(self):
        output = '/app/output/report.json'
        frame = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                 'image_base64': 'screen', 'media_type': 'image/png'}
        check = [{'path': output, 'status': 'ok'}]
        verified = {**frame, 'option_read_back': {'text': 'REQUIRES_REVIEW'}, 'commit_click': [420, 205]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in (frame, check, verified)
        ]))

        def view(call_id, **arguments):
            function = {'name': 'view_screen', 'arguments': json.dumps({'display': ':99', **arguments})}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return self.response(tool_calls=[call])

        batch = view('batch', clicks=[[115, 82], [420, 205]], option='REQUIRES_REVIEW')
        separated = view('verified', click=[350, 205], option='REQUIRES_REVIEW', commit_click=[420, 205])
        requests, trace = await self.run_agent([batch, separated], environment, turns=2, instruction=(
            'Dùng DISPLAY=:99. Bản ghi chỉ xem và sửa qua ứng dụng. '
            'Dùng mã `REQUIRES_REVIEW` hoặc `RETURN_TO_QUEUE`. Quyết định đã lưu không sửa lại được. '
            f'Ghi `{output}`.'
        ))
        self.assertIn('commit_click là điểm nút ghi đã thấy', requests.await_args_list[0].kwargs['messages'][0]['content'])
        self.assertEqual(environment.exec.await_count, 3)
        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        self.assertEqual(results[0]['error'], 'separate_menu_selection_required')
        self.assertEqual(results[1]['option_read_back'], {'text': 'REQUIRES_REVIEW'})

    async def test_x11_failed_reason_holds_bare_commits_until_a_new_selection(self):
        output = '/app/output/report.json'
        frame = {'ok': True, 'path': 'màn hình :45', 'size': [960, 620], 'image_base64': 'screen',
                 'media_type': 'image/png'}
        check = [{'path': output, 'status': 'ok'}]
        failed = {**frame, 'action_error': 'label_not_found'}
        verified = {**frame, 'option_read_back': {'text': 'RETURN_TO_QUEUE'}, 'commit_click': [510, 332]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result))
            for result in (frame, check, failed, frame, verified, frame)
        ]))

        def view(call_id, **arguments):
            function = {'name': 'view_screen', 'arguments': json.dumps({'display': ':45', **arguments})}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return call

        attempt = view('attempt', click=[545, 336], option='RETURN_TO_QUEUE', commit_click=[760, 336])
        navigation = view('navigation', click=[100, 20])
        bare = view('bare', click=[510, 332])
        reject = view('reject', click_label='Từ chối')
        retry = view('verified', click=[382, 332], option='RETURN_TO_QUEUE', commit_click=[510, 332])
        next_action = view('next-action', click=[510, 332])
        _, trace = await self.run_agent([
            self.response(tool_calls=[attempt, navigation, bare, reject]),
            self.response(tool_calls=[retry]),
            self.response(tool_calls=[next_action]),
        ], environment, turns=3, instruction=(
            'Dùng DISPLAY=:45. Bản ghi chỉ xem và sửa qua ứng dụng. '
            'Dùng mã `REQUIRES_REVIEW` hoặc `RETURN_TO_QUEUE`. Quyết định đã lưu không sửa lại được. '
            f'Ghi `{output}`.'
        ))
        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        self.assertIn('Chưa lưu quyết định', results[0]['reason_commit_notice'])
        self.assertTrue(results[1]['ok'])
        self.assertEqual([item['error'] for item in results[2:4]], ['reason_readback_required'] * 2)
        self.assertEqual(results[4]['option_read_back']['text'], 'RETURN_TO_QUEUE')
        self.assertTrue(results[5]['ok'])
        self.assertEqual(environment.exec.await_count, 6)

    async def test_x11_decision_preview_requests_a_write_when_only_the_report_exists(self):
        path = '/app/output/report.json'
        screen = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600],
                  'image_base64': 'initial', 'media_type': 'image/png',
                  'labels': [{'text': 'Duyệt', 'center': [530, 70]},
                             {'text': 'NEEDS_REVIEW', 'center': [515, 100]}]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(screen)),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'ok'}])),
        ]))
        requests, _ = await self.run_agent(
            [self.response()], environment, turns=1, instruction=(
                f'Dùng DISPLAY=:99. Bản ghi chỉ xem và sửa qua ứng dụng. Có khung chi tiết theo hàng. '
                f'Dùng mã `NEEDS_REVIEW` hoặc `RETURN_TO_QUEUE`. Ghi `{path}`.'
            ),
        )
        self.assertEqual(requests.await_args.kwargs['tool_choice'],
                         {'type': 'function', 'function': {'name': 'apply_screen_decisions'}})

    async def test_swift_requests_use_the_gateway_thinking_option(self):
        requests, trace = await self.run_agent(
            [self.response()], SimpleNamespace(), turns=1, instruction="Đọc dữ liệu.", model="vnptai-hackathon-2026/v-swift",
        )

        self.assertEqual(requests.await_args.kwargs["extra_body"], {"chat_template_kwargs": {"enable_thinking": True}})
        self.assertEqual(requests.await_args.kwargs["max_tokens"], 8192)
        self.assertTrue(trace["extra"]["run_metadata"]["enable_thinking"])

    async def test_report_with_missing_tree_forces_one_writer_in_reserve(self):
        folder = "/app/output/archive/"
        report = "/app/output/result.json"
        check = SimpleNamespace(return_code=0, stdout=json.dumps([
            {"path": report, "status": "ok"}, {"path": folder, "status": "missing_directory"},
        ]))
        requests, _ = await self.run_agent(
            [self.response()], SimpleNamespace(exec=AsyncMock(return_value=check)), turns=1,
            instruction=f"Xuất vào `{folder}` và ghi `{report}`.",
        )
        kwargs = requests.await_args.kwargs
        self.assertEqual(kwargs["tool_choice"]["function"]["name"], "write_outputs")
        self.assertEqual([t["function"]["name"] for t in kwargs["tools"]].count("write_outputs"), 1)
        self.assertIn(folder, kwargs["messages"][0]["content"])
        prompt = " ".join(message["content"] for message in kwargs["messages"])
        self.assertIn("pdftotext -layout input.pdf -", prompt)
        self.assertIn("GHI vào /app/output", prompt)

    async def test_indexed_sources_reach_model_and_trace(self):
        check = SimpleNamespace(return_code=0, stdout='[]')
        with patch("personal_harness.minimal_harness.prepare_tree",
                   return_value={"index": "/tmp/table.json"}) as prepare:
            requests, trace = await self.run_agent(
                [self.response()], SimpleNamespace(exec=AsyncMock(return_value=check)), turns=1,
                instruction="Đọc `/app/source/`, ghi `/app/output/data/` và `/app/output/result.json`.",
            )
        self.assertEqual(prepare.await_args.args[1], ["/app/source"])
        self.assertEqual(trace["steps"][1]["extra"]["inventory"]["index"], "/tmp/table.json")
        kwargs = requests.await_args.kwargs
        self.assertIn("/tmp/table.json", kwargs["messages"][1]["content"])
        self.assertEqual({t["function"]["name"] for t in kwargs["tools"]},
                         {"run_shell", "view_image", "write_outputs"})

    async def test_copy_workflow_requests_a_structured_plan(self):
        check = SimpleNamespace(return_code=0, stdout='[{"path":"/app/output/data/","status":"missing_directory"}]')
        with patch("personal_harness.minimal_harness.prepare_tree", return_value={"index": "/tmp/data.json"}):
            requests, _ = await self.run_agent(
                [self.response()], SimpleNamespace(exec=AsyncMock(return_value=check)), turns=1,
                instruction="Sao chép từ `/app/source/` vào `/app/output/data/`, ghi `/app/output/result.json`.",
            )
        kwargs = requests.await_args.kwargs
        self.assertEqual(kwargs["tool_choice"]["function"]["name"], "save_copies")
        self.assertIn("save_copies", [t["function"]["name"] for t in kwargs["tools"]])

    async def test_contact_sheet_keeps_index_and_source_mapping(self):
        sheet = {"path": "/tmp/board.png", "top_to_bottom": [["/app/files/a.pdf", 3]]}
        picture = {"ok": True, "path": sheet["path"], "image_base64": "QUJD", "media_type": "image/png"}
        check = SimpleNamespace(return_code=0, stdout='[]')
        with patch("personal_harness.minimal_harness.prepare_tree",
                   return_value={"index": "/tmp/index.json", "sheets": [sheet]}), patch(
                "personal_harness.minimal_harness.run_tool", return_value=({"path": sheet["path"]}, picture)):
            requests, trace = await self.run_agent(
                [self.response()], SimpleNamespace(exec=AsyncMock(return_value=check)), turns=1,
                instruction="Đọc `/app/files/`, ghi `/app/output/data/` và `/app/output/result.json`.",
            )
        messages = requests.await_args.kwargs["messages"]
        self.assertIn("/tmp/index.json", messages[1]["content"])
        self.assertIn("/app/files/a.pdf", messages[2]["content"][0]["text"])
        self.assertNotIn("QUJD", json.dumps(trace))

    async def test_log_writer_uses_approved_rows_from_observed_contact_sheet_sources(self):
        source, other = "/app/files/mapping.png", "/app/files/unseen.png"
        report = "/app/output/summary.json"
        sheet = {"path": "/tmp/board.png", "top_to_bottom": [[source, 1]]}
        inventory = {"index": "/tmp/index.json", "sheets": [sheet],
                     "logs": {"services": {"node-1": 4}, "unparsed": {}}}
        header = "Tên phụ | Tên chuẩn | Hiệu lực\n"
        transcripts = {"sources": [
            {"path": source, "text": header + "node-1 | search | ✗\nnode-1 | mail | ✓"},
            {"path": other, "text": header + "node-1 | unrelated | ✓"},
        ]}
        check = {"path": report, "status": "ok"}

        def call(name, arguments):
            function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
            call = MagicMock(id=name, type="function", function=SimpleNamespace(**function))
            call.model_dump.return_value = {"id": name, "type": "function", "function": function}
            return call

        async def tool(_, request, **options):
            arguments = json.loads(request.arguments)
            if request.name == "view_image":
                return arguments, {"ok": True, "path": sheet["path"], "image_base64": "QUJD", "media_type": "image/png"}
            if request.name == "record_image_text":
                return arguments, {"ok": True, "path": "/tmp/transcription.json"}
            self.assertEqual(request.name, "write_outputs")
            return arguments, {"ok": True, "output_checks": [check]}

        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": report, "status": "missing_file"}]),
        )))
        responses = [
            self.response(tool_calls=[call("record_image_text", transcripts)]),
            self.response(tool_calls=[call("summarize_logs", {"aliases": {"node-1": "search"}})]),
            self.response(),
        ]
        with patch("personal_harness.minimal_harness.prepare_tree", return_value=inventory), patch(
            "personal_harness.minimal_harness.run_tool", side_effect=tool,
        ), patch("personal_harness.minimal_harness.log_command", return_value="write summary") as writer:
            _, trace = await self.run_agent(
                responses, environment, turns=3,
                instruction=f"Tổng hợp nhật ký từ `/app/logs/` và quy chế trong `/app/files/`. Ghi vào `{report}`.",
            )
        self.assertEqual(writer.call_args.args[2]["aliases"], {"node-1": "mail"})
        self.assertIn("approved_log_aliases", json.dumps(trace))

    async def test_config_writer_revisits_unwritten_assignments_after_the_model_finishes(self):
        source = "/app/files/approval.png"
        destination = "/app/output/config/"
        report = "/app/output/changes.json"
        sheet = {"path": "/tmp/board.png", "top_to_bottom": [[source, 1]]}
        inventory = {
            "index": "/tmp/index.json", "sheets": [sheet], "text_files": ["/app/config/relay.env"],
            "documents": {"/app/files/rules.pdf": "Đồng bộ relay.env và settings . json (nếu có)."},
        }
        transcript = {"sources": [{
            "path": source, "text": "relay.env | Lê Anh | Đồng bộ RETRIES=8 theo lịch. | ✓",
        }]}
        state = {"writes": 0}

        def call(call_id, name, arguments):
            function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
            call = MagicMock(id=call_id, type="function", function=SimpleNamespace(**function))
            call.model_dump.return_value = {"id": call_id, "type": "function", "function": function}
            return call

        async def tool(_, request, **options):
            arguments = json.loads(request.arguments)
            if request.name == "view_image":
                return arguments, {"ok": True, "path": sheet["path"], "image_base64": "QUJD", "media_type": "image/png"}
            if request.name == "record_image_text":
                return arguments, {"ok": True, "path": "/tmp/transcript.json"}
            self.assertEqual(request.name, "write_outputs")
            state["writes"] += 1
            return arguments, {"ok": True}

        async def read_outputs(*args):
            status = "ok" if state["writes"] else "missing_file"
            return [{"path": path, "status": status} for path in (report, destination)]

        async def read_assignments(_, folder, candidates):
            self.assertEqual(folder, destination)
            self.assertEqual([(row["file"], row["key"], row["value"]) for row in candidates], [("relay.env", "RETRIES", "8")])
            return candidates if state["writes"] == 1 else []

        responses = [
            self.response(tool_calls=[call("notes", "record_image_text", transcript)]),
            self.response(tool_calls=[call("first-save", "write_outputs", {"command": "save tree"})]),
            self.response(),
            self.response(tool_calls=[call("repair", "write_outputs", {"command": "update relay"})]),
            self.response(),
        ]
        with patch("personal_harness.minimal_harness.prepare_tree", return_value=inventory), patch(
            "personal_harness.minimal_harness.run_tool", side_effect=tool,
        ), patch("personal_harness.minimal_harness.check_outputs", side_effect=read_outputs), patch(
            "personal_harness.minimal_harness.check_config_changes", return_value="",
        ), patch("personal_harness.minimal_harness.check_config_assignments", side_effect=read_assignments):
            requests, trace = await self.run_agent(
                responses, SimpleNamespace(), turns=5,
                instruction=(f"Cập nhật tệp cấu hình trong `/app/config/` theo phiếu ảnh trong `/app/files/`. "
                             f"Xuất vào `{destination}` và ghi `{report}`."),
            )
        self.assertEqual(requests.await_count, 5)
        self.assertIn("Cây đích chưa khớp các dòng phụ lục", requests.await_args_list[3].kwargs["messages"][0]["content"])
        for request in (requests.await_args_list[1], requests.await_args_list[2]):
            prompt = request.kwargs['messages'][0]['content']
            self.assertIn('tệp tùy chọn vắng mặt theo quy định: settings.json', prompt)
            self.assertIn('một tệp bắt buộc có thật bị thiếu quyền', prompt)
        self.assertTrue(any(step.get('extra', {}).get('absent_optional_config_files') == ['settings.json']
                            for step in trace['steps']))
        checks = [step["extra"]["config_assignment_pending"] for step in trace["steps"]
                  if "config_assignment_pending" in step.get("extra", {})]
        self.assertEqual([len(rows) for rows in checks], [1, 0])

    async def test_workbook_sources_and_saved_writer_are_available_before_first_model_request(self):
        output = '/app/output/result.xlsx'
        workbook = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'sheets': ['Data'], 'overview': [{'columns_total': 44}],
        }))
        rules = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'lines': [
            'Điều 3. Phần chịu thuế là đơn giá chuẩn nhân số giờ;',
            'phần phụ trội được miễn', '', 'thuế.', 'Policy last clause',
        ]}))
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[workbook, rules, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Dùng `/app/files/source.xlsx` và `/app/files/policy.pdf`. Lưu vào `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertIn('Policy last clause', kwargs['messages'][1]['content'])
        self.assertIn('Trích nguyên văn phần chịu thuế và miễn thuế từ /app/files/policy.pdf',
                      kwargs['messages'][1]['content'])
        self.assertIn('đơn giá chuẩn nhân số giờ; phần phụ trội được miễn thuế.', kwargs['messages'][1]['content'])
        self.assertIn('kiểm hai hệ số khác nhau', kwargs['messages'][0]['content'])
        self.assertIn('"columns_total": 44', kwargs['messages'][1]['content'])
        self.assertEqual([tool['function']['name'] for tool in kwargs['tools']].count('write_outputs'), 1)
        prefetch = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual(prefetch[0]['arguments'], {'path': '/app/files/source.xlsx', 'overview': True})
        self.assertEqual(prefetch[1]['arguments'], {'path': '/app/files/policy.pdf', 'max_pages': 4})

    async def test_complete_purchase_pdf_filters_each_row_and_round_trips_csv(self):
        output = '/app/output/purchases.csv'
        header = 'Mã      Tên hàng             Số lượng     Ngày mua     Thành tiền (đ)'
        source = {'ok': True, 'path': '/app/files/list.pdf', 'format': 'pdf', 'page': 1, 'end_page': 2,
                  'page_count': 2, 'start_line': 1, 'start_column': 1, 'lines': [
                      'HÀNG ĐÃ MUA', header, 'IT-07  Cáp, loại 2    12  13/04/2031   1.780 đ',
                      'IT-08  Kẹp hồ sơ      2   15/04/2031   900 đ', 'HÀNG ĐÃ MUA', header,
                      'IT-08  Kẹp hồ sơ      10  15/04/2031   1.900 đ',
                      'IT-07  Cáp, loại 2    12  13/03/2031   1.780 đ',
                  ]}
        instruction = (
            'Đọc `/app/files/list.pdf`. Lọc các dòng thỏa cả hai điều kiện: ngày mua trong tháng 04/2031 và '
            'số lượng từ 10 trở lên (cột Số lượng). Mỗi dòng một mặt hàng theo khuôn `ma,ten,gia`:\n'
            '`ma` là mã hàng, `ten` là tên hàng, `gia` là số nguyên ở cột Thành tiền. '
            f'Không cần dòng tiêu đề. Ghi `{output}`.'
        )
        with tempfile.TemporaryDirectory() as tmp:
            actual = Path(tmp) / 'purchases.csv'

            async def run(_, call, **options):
                arguments = json.loads(call.arguments)
                if call.name == 'read_document':
                    return arguments, source
                self.assertEqual(call.name, 'write_outputs')
                script = shlex.split(arguments['command'])[-1]
                exec(script.replace(repr(output), repr(str(actual))), {})
                return arguments, {'ok': True, 'output_checks': [{'path': output, 'status': 'ok'}]}

            with patch('personal_harness.minimal_harness.run_tool', side_effect=run):
                requests, trace = await self.run_agent([], SimpleNamespace(exec=AsyncMock()), turns=1,
                                                       instruction=instruction)
            requests.assert_not_awaited()
            self.assertEqual(actual.read_text(encoding='utf-8').splitlines(),
                             ['IT-07,"Cáp, loại 2",1780', 'IT-08,Kẹp hồ sơ,1900'])
            self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'purchase_table_verified')

    async def test_saved_workbook_requests_an_executable_audit_before_finishing(self):
        output = '/app/output/result.xlsx'
        workbook = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'sheets': ['Data']}))
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[workbook, check]))
        requests, _ = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Tính bảng từ `/app/files/source.xlsx`. Lưu vào `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertEqual(kwargs['tool_choice']['function']['name'], 'run_shell')
        self.assertIn('phép tính độc lập', kwargs['messages'][0]['content'])

    async def test_workbook_structured_writers_are_exposed_before_writing(self):
        output = '/app/output/journal.xlsx'
        workbook = {'ok': True, 'sheets': ['Chi phí'], 'text_profiles': [{'values': [{'text': 'Đã hoàn ứng'}]}]}
        missing = [{'path': output, 'status': 'missing_file'}]
        tasks = (
            ('period_ledger', 'Sheet `Chi phí`.\nĐiền C2:D6 các kỳ kế toán có ngày chốt. '
             'Loại chứng từ hủy theo ghi chú. Không đổi ô nào khác và không thêm sheet.'),
            ('numeric_expansion', 'Ở sheet `Danh sách` ghi mỗi dòng một mục dạng số, đọc ghi chú trong ngoặc. '
             'Không có gì khác trên sheet đó. Không đổi sheet `Nguồn` và không thêm sheet.'),
            ('monthly_maxima', 'Có một bảng ở sheet `Chi phí` (tiêu đề ở dòng 1, dữ liệu ở dòng 2 tới 6).\n'
             'Ở cột E, ghi số cao nhất sau khi cộng điều chỉnh cùng tháng. Không đổi ô nào khác và không thêm sheet.'),
            ('reviewed_updates', '1. Điền giá trị theo mã.\n'
             '2. Từ sheet `Phúc khảo`, xem trạng thái và lấy phiếu áp dụng có ngày muộn nhất cho mỗi mã.\n'
             'Không đổi ô nào khác và không thêm sheet.'),
        )
        for plan, instructions in tasks:
            with self.subTest(plan=plan):
                environment = SimpleNamespace(exec=AsyncMock(side_effect=[
                    SimpleNamespace(return_code=0, stdout=json.dumps(value)) for value in (workbook, missing)
                ]))
                requests, _ = await self.run_agent(
                    [self.response()], environment, turns=1,
                    instruction=f'Đọc `/app/files/journal.xlsx`. {instructions} Lưu vào `{output}`.',
                )
                kwargs = requests.await_args.kwargs
                tools = {tool['function']['name']: tool['function']['parameters'] for tool in kwargs['tools']}
                self.assertEqual(set(tools), {'read_table', 'write_outputs'})
                required = [plan, 'workbook_script'] if plan == 'reviewed_updates' else [plan]
                self.assertEqual(tools['write_outputs']['required'], required)
                self.assertIn('Đã hoàn ứng', kwargs['messages'][1]['content'])

    async def test_numeric_expansion_reviews_the_notes_without_revealing_previous_classification(self):
        source, output = '/app/files/source.xlsx', '/app/output/source.xlsx'
        note, retained = 'đơn vị đề nghị khép hồ sơ', 'đã chuyển hồ sơ'
        plan = {'source_sheet': 'Nguồn', 'target_sheet': 'Danh sách', 'source_rows': [2, 8], 'group_column': 1,
                'item_column': 2, 'headers': ['Nhóm', 'Mục'], 'prefixes': [], 'keep_notes': [note, retained], 'exclude_notes': []}
        instruction = (f'Đọc `{source}`. Ở sheet `Danh sách` ghi mỗi dòng một mục dạng số, đọc ghi chú trong ngoặc. '
                       'Loại mục đã dừng. Không có gì khác trên sheet đó. Không đổi sheet `Nguồn` và không thêm sheet. '
                       f'Lưu vào `{output}`.')

        def write_call(call_id, arguments):
            function = {'name': 'write_outputs', 'arguments': json.dumps(arguments, ensure_ascii=False)}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return call

        def execution(stdout):
            return SimpleNamespace(return_code=0, stdout=stdout, stderr='')

        check = {'path': output, 'status': 'ok', 'workbook_values_verified': True}
        write_result = execution(json.dumps({'note_examples': [note, retained]}) + '\nHARNESS_WORKBOOK_CHECK=' + json.dumps(check))
        corrected = {'exclude_note_numbers': [1]}
        for reviews, status in (([corrected], 'verified'), ([{'exclude_note_numbers': [True]}, corrected], 'verified'),
                                ([{'exclude_note_numbers': [1, 1]}, {'exclude_note_numbers': [3]}], 'incomplete')):
            with self.subTest(status=status, reviews=reviews):
                environment = SimpleNamespace(exec=AsyncMock(side_effect=[
                    execution(json.dumps({'ok': True, 'sheets': ['Nguồn', 'Danh sách']})),
                    execution(json.dumps([{'path': output, 'status': 'missing_file'}])),
                    write_result,
                    *([write_result] if status == 'verified' else []),
                ]))
                responses = [self.response(tool_calls=[write_call('draft', {'numeric_expansion': plan})])]
                responses.extend(self.response(tool_calls=[write_call(f'review-{index}', review)])
                                 for index, review in enumerate(reviews))
                requests, trace = await self.run_agent(responses, environment, turns=3, instruction=instruction)
                self.assertEqual(requests.await_count, 1 + len(reviews))
                review_request = requests.await_args.kwargs
                self.assertEqual([tool['function']['name'] for tool in review_request['tools']], ['write_outputs'])
                review_schema = review_request['tools'][0]['function']['parameters']
                self.assertEqual(review_schema['required'], ['exclude_note_numbers'])
                self.assertIn(note, review_request['messages'][1]['content'])
                self.assertNotIn('keep_notes', review_request['messages'][1]['content'])
                self.assertEqual(environment.exec.await_count, 4 if status == 'verified' else 3)
                metadata = trace['extra']['run_metadata']
                self.assertEqual(metadata['stop_reason'], 'workbook_values_verified')
                self.assertEqual(metadata['numeric_expansion_review'], status)
                self.assertEqual(bool(metadata.get('numeric_expansion_review_retry')), len(reviews) == 2)
                if status == 'verified':
                    executed = [call['arguments']['numeric_expansion'] for step in trace['steps']
                                for call in step.get('tool_calls', []) if call['function_name'] == 'write_outputs']
                    self.assertEqual(executed[-1], {**plan, 'keep_notes': [retained], 'exclude_notes': [note]})

    async def test_complete_monthly_maxima_notes_start_with_the_scoped_writer(self):
        source, output = '/app/files/monthly.xlsx', '/app/output/monthly.xlsx'
        instruction = (
            f'Đọc `{source}`. Có một bảng ở sheet `Sản lượng` (tiêu đề ở dòng 3, dữ liệu ở dòng 4 tới 23).\n'
            'Ở cột J, ghi số lớn nhất sau khi cộng điều chỉnh cùng tháng. Không đổi ô nào khác và không thêm sheet. '
            f'Lưu vào `{output}`.'
        )
        for values_partial in (False, True):
            with self.subTest(values_partial=values_partial):
                source_overview = {
                    'ok': True, 'path': source, 'sheets': ['Sản lượng'],
                    'overview': [{'sheet': 'Sản lượng', 'rows_total': 23}],
                    'text_profiles': [{
                        'sheet': 'Sản lượng', 'column': 7, 'label': 'Ghi chú', 'sampled_through_row': 23,
                        'distinct_count': 1, 'values_partial': values_partial,
                        'values': [{'text': 'Bổ sung biên bản đã duyệt'}],
                    }],
                }
                environment = SimpleNamespace(exec=AsyncMock(side_effect=[
                    SimpleNamespace(return_code=0, stdout=json.dumps(value)) for value in (
                        source_overview, [{'path': output, 'status': 'missing_file'}],
                    )
                ]))
                responses = [self.response()] if values_partial else [self.response(finish_reason='length'), self.response()]
                requests, _ = await self.run_agent(responses, environment, turns=len(responses), instruction=instruction)
                kwargs = requests.await_args.kwargs
                tools = {tool['function']['name']: tool['function']['parameters'] for tool in kwargs['tools']}
                self.assertEqual(tools['write_outputs']['required'], ['monthly_maxima'])
                if values_partial:
                    self.assertEqual(set(tools), {'read_table', 'write_outputs'})
                else:
                    self.assertEqual(requests.await_count, 2)
                    self.assertEqual(requests.await_args_list[0].kwargs['tool_choice'], kwargs['tool_choice'])
                    self.assertEqual(set(tools), {'write_outputs'})
                    self.assertEqual(kwargs['tool_choice']['function']['name'], 'write_outputs')
                    self.assertIn('Bổ sung biên bản đã duyệt', kwargs['messages'][1]['content'])

    async def test_saved_reviewed_workbook_still_checks_rules_that_depend_on_merged_groups(self):
        source, output = '/app/files/scores.xlsx', '/app/output/scores.xlsx'
        plan = {'source_sheet': 'Xét lại', 'target_sheet': 'Điểm', 'source_first_row': 2, 'target_first_row': 2,
                'source_id_column': 2, 'source_date_column': 1, 'source_value_column': 4, 'status_column': 3,
                'target_id_column': 1, 'target_value_column': 2, 'date_order': 'dmy',
                'status_groups': {'apply': ['Đã duyệt'], 'ignore': ['Đã hủy']}}
        check = {'path': output, 'status': 'ok', 'workbook_values_verified': True,
                 'reviewed_updates_verified': 1, 'earlier_workbook_changes_verified': 2}
        function = {'name': 'write_outputs', 'arguments': json.dumps({
            'reviewed_updates': plan, 'workbook_script': "workbook['Điểm']['B2'] = 8",
        }, ensure_ascii=False)}
        call = MagicMock(id='write-review', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'write-review', 'type': 'function', 'function': function}

        for merged_group, first_rule in ((False, 'Điền theo mã.'), (True, 'Điền theo đợt sáng.')):
            with self.subTest(merged_group=merged_group):
                instruction = (
                    f'Đọc `{source}`. Cột `Đợt` được gộp ô theo từng đợt.\n1. {first_rule}\n'
                    '2. Dùng trạng thái phúc khảo, chọn phiếu được duyệt mới nhất theo mã. '
                    f'Không đổi ô nào khác và không thêm sheet. Lưu vào `{output}`.'
                )
                outcomes = [
                    {'ok': True, 'sheets': ['Điểm', 'Xét lại']},
                    [{'path': output, 'status': 'missing_file'}],
                ]
                environment = SimpleNamespace(exec=AsyncMock(side_effect=[
                    *(SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in outcomes),
                    SimpleNamespace(return_code=0, stdout='\nHARNESS_WORKBOOK_CHECK=' + json.dumps(check), stderr=''),
                ]))
                requests, trace = await self.run_agent(
                    [self.response(tool_calls=[call]), self.response()], environment, turns=2, instruction=instruction,
                )
                self.assertEqual(requests.await_count, 2 if merged_group else 1)
                prompt = requests.await_args_list[0].kwargs['messages'][0]['content']
                self.assertEqual('workbook_merged_column' in prompt, merged_group)
                metadata = trace['extra']['run_metadata']
                if merged_group:
                    self.assertTrue(metadata['output_review_requested'])
                else:
                    self.assertEqual(metadata['stop_reason'], 'workbook_values_verified')

    async def test_local_image_extraction_lists_the_directory_and_prefetches_a_bounded_batch(self):
        output = '/app/output/rows.csv'
        sources = [f'/app/files/scans/{number}.png' for number in range(5)]
        listing = SimpleNamespace(return_code=0, stdout=json.dumps(sources), stderr='')
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'media_type': 'image/png', 'region': None,
            'size': [800, 600], 'image_base64': f'frame-{number}',
        })) for number, source in enumerate(sources[:4])]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[listing, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Đọc ảnh trong `/app/files/scans/` và ghi `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertIn('/app/files/scans/4.png', kwargs['messages'][1]['content'])
        pictures = [part for part in kwargs['messages'][-1]['content'] if part['type'] == 'image_url']
        self.assertEqual(len(pictures), 4)
        self.assertEqual([tool['function']['name'] for tool in kwargs['tools']].count('write_outputs'), 1)
        self.assertNotIn('frame-0', json.dumps(trace))

    async def test_local_scanned_pdf_prefetches_and_labels_the_boundary_pages(self):
        source = '/app/files/source.pdf'
        output = '/app/output/extract.txt'
        text_layer = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page_count': 6, 'lines': [], 'hint': 'Không có lớp chữ.',
        }))
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page': page, 'media_type': 'image/png',
            'region': None, 'size': [1200, 1600], 'image_base64': f'pdf-frame-{page}',
        })) for page in (1, 6)]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[text_layer, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Trích thông tin trong `{source}` và ghi vào `{output}`.',
        )

        parts = requests.await_args.kwargs['messages'][-1]['content']
        self.assertEqual([part['text'] for part in parts if part['type'] == 'text'],
                         [f'Ảnh nguồn được chỉ định trong đề: {source}, trang {page}.' for page in (1, 6)])
        reads = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual([read['arguments'].get('page') for read in reads], [None, 1, 6])
        self.assertNotIn('pdf-frame', json.dumps(trace))

    async def test_scanned_signatory_request_includes_a_separate_signature_crop(self):
        source, output = '/app/files/notice.pdf', '/app/output/name.txt'
        observations = [
            {'ok': True, 'path': source, 'page_count': 2, 'hint': 'Không có lớp chữ.'},
            *({'ok': True, 'path': source, 'page': page, 'media_type': 'image/png',
               'image_base64': image} for page, image in [(1, 'first'), (2, 'last'), (2, 'signature')]),
            [{'path': output, 'status': 'ok'}],
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in observations
        ]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Trích họ tên người ký trong `{source}` và lưu vào `{output}`.',
        )

        reads = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual(reads[-1]['arguments'], {'path': source, 'page': 2, 'section': 'content_end'})
        self.assertIn('data:image/png;base64,signature', str(requests.await_args.kwargs['messages']))

    async def test_signatory_request_crops_a_pdf_with_a_text_layer(self):
        source, output = '/app/files/letter.pdf', '/app/output/fields.txt'
        observations = [
            {'ok': True, 'path': source, 'page_count': 3, 'lines': ['Thông báo tiếp nhận hồ sơ']},
            {'ok': True, 'path': source, 'page': 3, 'media_type': 'image/png', 'image_base64': 'signature'},
            [{'path': output, 'status': 'ok'}],
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in observations
        ]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Trích tên người ký trong `{source}` và ghi vào `{output}`.',
        )

        reads = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual([read['tool'] for read in reads], ['read_document', 'view_image'])
        self.assertEqual(reads[1]['arguments'], {'path': source, 'page': 3, 'section': 'content_end'})
        self.assertIn('data:image/png;base64,signature', str(requests.await_args.kwargs['messages']))

    async def test_signatory_review_rereads_crop_without_showing_the_first_reading(self):
        source, output = '/app/files/notice.pdf', '/app/output/name.txt'

        def call(call_id, name, args):
            function = {'name': name, 'arguments': json.dumps(args)}
            entry = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return entry

        frames = [{'ok': True, 'path': source, 'page': page, 'media_type': 'image/png', 'image_base64': image}
                  for page, image in [(1, 'cover'), (2, 'end'), (2, 'signature-crop')]]
        check = [{'path': output, 'status': 'ok'}]
        values = [{'ok': True, 'path': source, 'page_count': 2, 'hint': 'Không có lớp chữ.'}, *frames,
                  {}, check, check, {'path': '/tmp/signature-read.json'}, {}, check, check]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in values
        ]))
        commands = [
            call('first-write', 'write_outputs', {'command': f'echo FIRST_READING > {output}'}),
            call('read-crop', 'record_image_text', {'sources': [{'path': source, 'text': 'Tên người ký: Lê Minh An'}]}),
            call('correct-output', 'write_outputs', {'command': f'echo Lê Minh An > {output}'}),
        ]
        requests, trace = await self.run_agent(
            [*(self.response(tool_calls=[command]) for command in commands), self.response()],
            environment, turns=8, instruction=f'Trích tên người ký trong `{source}` và ghi `{output}`.',
        )

        review = requests.await_args_list[1].kwargs
        self.assertEqual(review['tool_choice']['function']['name'], 'record_image_text')
        review_context = json.dumps(review['messages'])
        self.assertIn('data:image/png;base64,signature-crop', review_context)
        self.assertNotIn('data:image/png;base64,cover', review_context)
        self.assertNotIn('FIRST_READING', review_context)
        self.assertIn('/tmp/signature-read.json', json.dumps(requests.await_args_list[2].kwargs['messages']))
        self.assertTrue(trace['extra']['run_metadata']['image_transcription_saved'])

    async def test_handwritten_review_rereads_distinct_crops_collected_before_writing(self):
        source, output = '/app/files/note.png', '/app/output/names.csv'
        name_region = [100, 110, 370, 78]
        reason_region = [120, 250, 420, 72]

        def response(call_id, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return self.response(tool_calls=[entry])

        full = {'ok': True, 'path': source, 'media_type': 'image/png', 'region': None, 'image_base64': 'whole-page'}
        name_crop = {**full, 'region': name_region, 'image_base64': 'name-only'}
        reason_crop = {**full, 'region': reason_region, 'image_base64': 'reason-only'}
        check = [{'path': output, 'status': 'ok'}]
        values = [full, {'path': '/tmp/first-read.json'}, name_crop, reason_crop, {}, check, check,
                  {'path': '/tmp/crop-read.json'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value), stderr='') for value in values
        ]))

        requests, _ = await self.run_agent([
            response('transcribe', 'record_image_text', {'sources': [{'path': source, 'text': 'Tên: FIRST_READING'}]}),
            response('name-crop', 'view_image', {'path': source, 'region': name_region}),
            response('reason-crop', 'view_image', {'path': source, 'region': reason_region}),
            response('write', 'write_outputs', {'command': f'echo FIRST_READING > {output}'}),
            response('reread', 'record_image_text', {'sources': [{'path': source, 'text': 'Tên: Lê Minh An. Lý do: Chi phí'}]}),
            self.response(),
        ], environment, turns=10, instruction=f'Đọc biểu mẫu viết tay trong `{source}`. Ghi tên vào `{output}`.')

        review = requests.await_args_list[4].kwargs
        self.assertEqual(review['tool_choice']['function']['name'], 'record_image_text')
        review_context = json.dumps(review['messages'])
        self.assertIn('data:image/png;base64,name-only', review_context)
        self.assertIn('data:image/png;base64,reason-only', review_context)
        self.assertIn(str(name_region), review_context)
        self.assertIn(str(reason_region), review_context)
        self.assertNotIn('data:image/png;base64,whole-page', review_context)
        self.assertNotIn('FIRST_READING', review_context)
        self.assertIn('/tmp/crop-read.json', json.dumps(requests.await_args_list[5].kwargs['messages']))

    async def test_receipt_name_conflict_combines_full_image_and_crop_before_correcting_csv(self):
        source = '/app/files/form.png'
        output = '/app/output/register.csv'
        region = [10, 7, 440, 70]
        padded_region = [0, 0, 475, 102]
        tight_region = [215, 134, 198, 45]
        checked = [{'path': output, 'status': 'ok'}]
        full = {'ok': True, 'path': source, 'media_type': 'image/png', 'size': [800, 600],
                'image_base64': 'whole-receipt'}
        crop = {**full, 'region': padded_region, 'image_base64': 'payer-row'}
        tight_crop = {**full, 'region': tight_region, 'image_base64': 'payer-color-detail'}

        def call(identifier, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=identifier, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': identifier, 'type': 'function', 'function': function}
            return self.response(tool_calls=[entry])

        def read(identifier, text):
            return call(identifier, 'record_image_text', {'sources': [{'path': source, 'text': text}]})

        tools = AsyncMock(side_effect=[
            ({'path': source}, full),
            ({'sources': [{'path': source, 'text': 'Số: 00372\nHọ và tên người nộp tiền: Tô Liên Hà'}]},
             {'ok': True, 'path': '/tmp/first.json'}),
            ({}, {'ok': True, 'output_checks': checked}),
            ({'path': source, 'region': padded_region}, crop),
            ({'sources': [{'path': source, 'text': 'Họ và tên người nộp tiền: Tô Liên Hạ'}]},
             {'ok': True, 'path': '/tmp/review.json'}),
            ({'path': source, 'region': tight_region}, tight_crop),
            ({'sources': [{'path': source, 'text': 'Họ và tên người nộp tiền: ?'}]},
             {'ok': True, 'path': '/tmp/unreadable.json'}),
            ({'sources': [{'path': source, 'text': 'Họ và tên người nộp tiền: Tô Liên Hà'}]},
             {'ok': True, 'path': '/tmp/confirmed.json'}),
            ({}, {'ok': True, 'output_checks': checked}),
        ])
        with patch('personal_harness.minimal_harness.run_tool', tools), patch(
            'personal_harness.minimal_harness.check_outputs', AsyncMock(return_value=checked),
        ):
            requests, trace = await self.run_agent([
                read('source', 'Số: 00372\nHọ và tên người nộp tiền: Tô Liên Hà'),
                call('write', 'write_outputs', {'command': 'write-initial-csv'}),
                call('crop', 'view_image', {'path': source, 'region': region, 'enhance': True}),
                read('crop-reading', 'Họ và tên người nộp tiền: Tô Liên Hạ'),
                call('refine', 'view_image', {'path': source, 'region': tight_region}),
                read('uncertain', 'Họ và tên người nộp tiền: ?'),
                read('confirm', 'Họ và tên người nộp tiền: Tô Liên Hà'),
            ], SimpleNamespace(), turns=9, instruction=(
                f'Đọc họ và tên trên phiếu viết tay `{source}`. Ghi `{output}` phân cách bằng dấu phẩy '
                'với các cột so_phieu, nguoi_nop và so_tien.'
            ))
        crop_arguments = json.loads(tools.await_args_list[3].args[1].arguments)
        self.assertEqual(crop_arguments, {'path': source, 'region': padded_region, 'enhance': False, 'adaptive': False})
        self.assertEqual(json.loads(tools.await_args_list[5].args[1].arguments)['region'], tight_region)
        arguments = json.loads(tools.await_args.args[1].arguments)
        self.assertEqual(json.loads(shlex.split(arguments['command'])[-1]), {'00372': 'Tô Liên Hà'})
        conflict = requests.await_args.kwargs
        self.assertEqual(conflict['tool_choice']['function']['name'], 'record_image_text')
        self.assertFalse(conflict['parallel_tool_calls'])
        content = json.dumps(conflict['messages'], ensure_ascii=False)
        self.assertIn('base64,whole-receipt', content)
        self.assertIn('base64,payer-color-detail', content)
        self.assertNotIn('base64,payer-row', content)
        self.assertIn('Tô Liên Hạ', content)
        self.assertEqual(requests.await_args_list[-2].kwargs['tool_choice'], conflict['tool_choice'])
        refine = requests.await_args_list[-3].kwargs
        self.assertEqual(refine['tool_choice']['function']['name'], 'view_image')
        self.assertIn('enhance=false', refine['messages'][0]['content'])
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'receipt_payer_verified')

    async def test_receipt_reason_review_reads_its_own_crop_and_patches_only_the_reason(self):
        source, output = '/app/files/slip.png', '/app/output/ledger.csv'
        full = {'ok': True, 'path': source, 'size': [800, 600], 'media_type': 'image/png', 'image_base64': 'whole'}
        name_crop, reason_crop = [75, 140, 320, 55], [70, 260, 420, 60]
        checked = [{'path': output, 'status': 'ok'}]
        first = 'Số: 00682\nHọ và tên người nộp tiền: Lê An\nLý do nộp: Nhập quỹ quý ba'
        correct = 'Lý do nộp: Nộp quỹ quý ba'

        def call(identifier, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            entry = MagicMock(id=identifier, type='function', function=SimpleNamespace(**function))
            entry.model_dump.return_value = {'id': identifier, 'type': 'function', 'function': function}
            return self.response(tool_calls=[entry])

        def read(identifier, text):
            return call(identifier, 'record_image_text', {'sources': [{'path': source, 'text': text}]})

        async def handle(environment, function, **options):
            arguments = json.loads(function.arguments)
            if function.name == 'view_image':
                region = arguments.get('region')
                previews = {tuple(name_crop): 'name-only', tuple(reason_crop): 'reason-only'}
                preview = 'reason-contrast' if arguments.get('enhance') else previews.get(tuple(region or ()), 'whole')
                return arguments, {**full, 'region': region, 'image_base64': preview}
            if function.name == 'record_image_text':
                return arguments, {'ok': True, 'path': '/tmp/read.json'}
            self.assertEqual(function.name, 'write_outputs')
            return arguments, {'ok': True, 'output_checks': checked}

        tool = AsyncMock(side_effect=handle)
        with (patch('personal_harness.minimal_harness.run_tool', tool),
              patch('personal_harness.minimal_harness.check_outputs', AsyncMock(return_value=checked))):
            requests, trace = await self.run_agent([
                read('first', first),
                call('write', 'write_outputs', {'command': 'write-initial-csv'}),
                call('name-crop', 'view_image', {'path': source, 'region': name_crop}),
                read('name', 'Họ và tên người nộp tiền: Lê An'),
                self.response(),
                call('reason-crop', 'view_image', {'path': source, 'region': reason_crop}),
                read('reason', correct), read('confirm-reason', correct), self.response(),
            ], SimpleNamespace(), turns=10, instruction=(
                f'Đọc họ và tên và lý do trên phiếu viết tay `{source}`. Ghi `{output}` phân cách bằng dấu phẩy '
                'với các cột so_phieu, nguoi_nop, ly_do và so_tien.'
            ))
        self.assertEqual([request.kwargs['tool_choice']['function']['name'] for request in requests.await_args_list[4:6]],
                         ['view_image', 'view_image'])
        review = requests.await_args_list[6].kwargs
        self.assertEqual(review['tool_choice']['function']['name'], 'record_image_text')
        review_content = json.dumps(review['messages'], ensure_ascii=False)
        self.assertIn('base64,reason-only', review_content)
        self.assertNotIn('base64,name-only', review_content)
        self.assertNotIn('Nhập quỹ quý ba', review_content)
        confirmation = requests.await_args_list[7].kwargs
        confirmation_content = json.dumps(confirmation['messages'], ensure_ascii=False)
        self.assertIn('base64,reason-only', confirmation_content)
        self.assertIn('base64,reason-contrast', confirmation_content)
        self.assertNotIn('base64,whole', confirmation_content)
        self.assertNotIn('Nhập quỹ quý ba', confirmation_content)
        self.assertNotIn('Nộp quỹ quý ba', confirmation_content)
        contrast = [json.loads(call.args[1].arguments) for call in tool.await_args_list
                    if call.args[1].name == 'view_image' and json.loads(call.args[1].arguments).get('enhance')]
        self.assertEqual(contrast, [{'path': source, 'region': reason_crop, 'enhance': True}])
        patches = [json.loads(call.args[1].arguments)['command'] for call in tool.await_args_list
                   if call.args[1].name == 'write_outputs']
        self.assertEqual(patches[0], 'write-initial-csv')
        self.assertEqual(shlex.split(patches[1])[-2], 'ly_do')
        self.assertEqual(json.loads(shlex.split(patches[1])[-1]), {'00682': 'Nộp quỹ quý ba'})
        self.assertTrue(any(step.get('extra', {}).get('receipt_reason_readback', {}).get('ok') for step in trace['steps']))

    async def test_handwritten_name_review_uses_new_crops_and_keeps_full_image_fallback(self):
        first, second = '/app/files/form-a.png', '/app/files/form-b.png'
        output = '/app/output/extract.csv'

        def frame(source, content):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'path': source, 'media_type': 'image/png', 'region': None,
                'size': [800, 600], 'image_base64': content,
            }), stderr='')

        def call(call_id, name, arguments):
            entry = MagicMock(id=call_id, type='function')
            entry.function.name, entry.function.arguments = name, json.dumps(arguments)
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': name, 'arguments': entry.function.arguments,
            }}
            return entry

        recorded = SimpleNamespace(return_code=0, stdout='{"path":"/tmp/observations.json"}', stderr='')
        checked = [{'path': output, 'status': 'ok'}]
        region = [65, 90, 430, 85]
        reason_region = [65, 280, 440, 65]
        reads = [call('first', 'record_image_text', {'sources': [{'path': first, 'text': 'Mã: 0004'}]}),
                 call('view', 'view_image', {'path': second}),
                 call('second', 'record_image_text', {'sources': [{'path': second, 'text': 'Mã: 0005'}]}),
                 call('reason', 'view_image', {'path': second, 'region': reason_region}),
                 call('write', 'write_outputs', {'command': f'echo FIRST_READING > {output}'}),
                 call('crop', 'view_image', {'path': first, 'region': region}),
                 call('crop-missing', 'view_image', {'path': second, 'region': region, 'enhance': True}),
                 call('review', 'record_image_text', {'sources': [
                     {'path': first, 'text': 'Mã: 0004'}, {'path': second, 'text': 'Mã: 0005'},
                 ]})]
        missing = [{'path': output, 'status': 'missing_file'}]
        first_crop = {'ok': True, 'path': first, 'region': region, 'size': [800, 600],
                      'media_type': 'image/png', 'image_base64': 'cropped-a'}
        reason_crop = {**first_crop, 'path': second, 'region': reason_region, 'image_base64': 'reason-b'}
        remaining_results = [reason_crop, {}, first_crop, {'ok': False, 'error': 'read_failed'},
                             {'path': '/tmp/review.json'}]
        tool_results = iter([frame(first, 'image-a'), recorded, frame(second, 'image-b'), recorded, *(
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='') for result in remaining_results
        )])
        output_ready = False

        def observe(command, **options):
            nonlocal output_ready
            if CHECK_OUTPUTS in shlex.split(command):
                return SimpleNamespace(return_code=0, stdout=json.dumps(checked if output_ready else missing), stderr='')
            if 'FIRST_READING' in command:
                output_ready = True
            return next(tool_results)

        environment = SimpleNamespace(exec=AsyncMock(side_effect=observe))
        requests, trace = await self.run_agent(
            [*(self.response(tool_calls=[read]) for read in reads), self.response()], environment, turns=10,
            instruction=f'Đọc họ và tên trên biểu mẫu viết tay trong `{first}` và `{second}`. Ghi `{output}`.',
        )

        for turn, expected, old in ((0, 'image-a', 'image-b'), (2, 'image-b', 'image-a')):
            request = requests.await_args_list[turn].kwargs
            self.assertEqual(request['tool_choice']['function']['name'], 'record_image_text')
            self.assertIn(f'base64,{expected}', json.dumps(request['messages']))
            self.assertNotIn(f'base64,{old}', json.dumps(request['messages']))
        crop_request = requests.await_args_list[5].kwargs
        crop_context = json.dumps(crop_request['messages'], ensure_ascii=False)
        self.assertEqual(crop_request['tool_choice']['function']['name'], 'view_image')
        self.assertIn('data:image/png;base64,image-a', crop_context)
        self.assertIn('data:image/png;base64,image-b', crop_context)
        self.assertIn('800 × 600 pixel', crop_context)
        self.assertNotIn('FIRST_READING', crop_context)
        retry = requests.await_args_list[6].kwargs
        self.assertEqual(retry['tool_choice']['function']['name'], 'view_image')
        retry_context = json.dumps(retry['messages'])
        self.assertIn('data:image/png;base64,image-b', retry_context)
        self.assertNotIn('data:image/png;base64,image-a', retry_context)
        review = requests.await_args_list[7].kwargs
        review_context = json.dumps(review['messages'])
        self.assertEqual(review['tool_choice']['function']['name'], 'record_image_text')
        self.assertNotIn('data:image/png;base64,image-a', review_context)
        self.assertIn('data:image/png;base64,cropped-a', review_context)
        self.assertIn('data:image/png;base64,image-b', review_context)
        self.assertNotIn('data:image/png;base64,reason-b', review_context)
        self.assertNotIn('FIRST_READING', review_context)
        self.assertIn('/tmp/review.json', json.dumps(requests.await_args_list[8].kwargs['messages']))
        self.assertEqual(trace['steps'][1]['extra']['initial_read']['arguments'], {'path': first})
        self.assertTrue(trace['extra']['run_metadata']['image_transcription_saved'])

    async def test_document_tool_batch_reports_when_a_fifth_image_is_deferred(self):
        source = '/app/files/source.pdf'
        output = '/app/output/extract.txt'
        text_layer = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page_count': 5, 'lines': ['Nội dung'],
        }))
        calls = []
        for page in range(1, 6):
            call_id = f'image-{page}'
            args = json.dumps({'path': source, 'page': page})
            call = MagicMock(id=call_id, type='function')
            call.function.name, call.function.arguments = 'view_image', args
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': 'view_image', 'arguments': args,
            }}
            calls.append(call)
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page': page, 'region': None, 'media_type': 'image/png',
            'image_base64': f'frame-{page}',
        })) for page in range(1, 5)]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[text_layer, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=calls), self.response()], environment, turns=6,
            instruction=f'Trích thông tin trong `{source}` và ghi vào `{output}`.',
        )

        second = requests.await_args_list[1].kwargs['messages']
        self.assertEqual(sum(part['type'] == 'image_url' for part in second[-1]['content']), 4)
        result = json.loads(trace['steps'][2]['observation']['results'][-1]['content'])
        self.assertEqual(result['error'], 'image_batch_limit')
        self.assertEqual(environment.exec.await_count, 6)

    async def test_desktop_routes_the_initial_screen_to_pro(self):
        image = "test-encoded-screen"
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            "ok": True, "path": "màn hình :42", "size": [640, 480], "media_type": "image/png",
            "coordinates": True, "image_base64": image,
        }))
        environment = SimpleNamespace(exec=AsyncMock(return_value=screenshot))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1, instruction="Thao tác trên `DISPLAY=:42`.",
            additional_models=("vnptai-hackathon-2026/v-pro",),
        )

        request = requests.await_args.kwargs
        self.assertEqual(request["model"], "vnptai-hackathon-2026/v-pro")
        self.assertEqual(request["messages"][-1]["content"][-1]["image_url"]["url"], f"data:image/png;base64,{image}")
        self.assertEqual(trace["extra"]["run_metadata"]["initial_model_reason"], "desktop_visual_workflow")
        self.assertFalse(trace["steps"][1]["extra"]["initial_read"]["arguments"]["coordinates"])
        self.assertNotIn(image, json.dumps(trace))

    async def test_remote_desktop_replay_requires_a_changed_screen_or_a_different_action(self):
        def tool_call(key, action):
            function = {'name': 'view_remote_screen', 'arguments': json.dumps({'actions': [action]})}
            call = MagicMock(id=key, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': key, 'type': 'function', 'function': function}
            return call

        def screenshot(fingerprint, applied):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
                'image_base64': 'test-image', 'media_type': 'image/png',
                'frame_sha256': fingerprint, 'actions_applied': applied,
            }))

        click = {'type': 'click', 'x': 25, 'y': 40}
        calls = (tool_call('click', click), tool_call('replay', click), tool_call('back', {'type': 'back'}))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot('A', 0), screenshot('A', 1), screenshot('B', 1)]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]) for call in calls], environment, turns=3,
            instruction='Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`).',
        )
        results = [json.loads(result['content']) for step in trace['steps']
                   for result in (step.get('observation') or {}).get('results', [])]
        self.assertEqual(environment.exec.await_count, 3)
        first = requests.await_args_list[0].kwargs
        self.assertEqual(first['tool_choice']['function']['name'], 'view_remote_screen')
        self.assertEqual(first['max_tokens'], 4096)
        self.assertNotIn('read_web', [tool['function']['name'] for tool in first['tools']])
        self.assertIn('screen_notice', results[0])
        self.assertEqual(results[1]['error'], 'unchanged_screen')
        self.assertNotIn('screen_notice', results[2])

    async def test_remote_completion_rechecks_pending_notes_before_stopping(self):
        output = '/app/output/review.json'
        screen = {'ok': True, 'path': '/tmp/remote.png', 'size': [1280, 720],
                  'image_base64': 'current', 'media_type': 'image/png'}
        checks = [{'path': output, 'status': 'ok'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(response)) for response in [screen, checks]
        ]))
        function = {'name': 'record_desktop_progress', 'arguments': json.dumps({'items': [
            {'item': 'RQ-789', 'observed': 'Hàng thuộc phạm vi', 'to_do': 'Duyệt'},
            {'item': 'RQ-954', 'observed': 'Hàng thuộc phạm vi', 'read_back': 'Đã duyệt'},
        ]})}
        call = MagicMock(id='progress', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'progress', 'type': 'function', 'function': function}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response(content='Đã xong.'), self.response()],
            environment, turns=4,
            instruction=f'Duyệt hồ sơ trên desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )

        messages = requests.await_args.kwargs['messages']
        reminders = [message['content'] for message in messages if isinstance(message['content'], str)
                     and 'Kiểm lại trạng thái đã lưu của các mục còn ghi việc cần làm' in message['content']]
        self.assertEqual(len(reminders), 1)
        self.assertIn('RQ-789', reminders[0])
        self.assertNotIn('RQ-954', reminders[0])
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'model_finished')

    async def test_remote_reconfirmation_is_blocked_after_readback_even_after_back_navigation(self):
        frame = {'ok': True, 'path': '/tmp/preview.png', 'size': [1280, 720],
                 'image_base64': 'preview', 'media_type': 'image/png'}
        preview = {**frame, 'frame_sha256': 'preview', 'labels': [
            {'text': 'Xác nhận thao tác', 'center': [100, 170]},
            {'text': 'Bạn sắp từ chối hồ sơ', 'center': [100, 205]},
            {'text': 'RQ-817', 'center': [600, 320]},
            {'text': 'MISSING_RECEIPT', 'center': [630, 360]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'bounds': [300, 230, 390, 260], 'center': [345, 245]}]}
        saved = {**frame, 'path': '/tmp/detail.png', 'frame_sha256': 'saved', 'labels': [
            {'text': 'Hồ sơ RQ-817', 'center': [100, 150]},
            {'text': 'Tình trạng: Từ chối', 'center': [101, 250]},
        ]}
        output = '/app/output/decision.json'
        start = 'http://records.local/work/pending'
        queue = {**frame, 'path': '/tmp/queue.png', 'frame_sha256': 'queue'}
        reopened = {**preview, 'controls': [{**preview['controls'][0], 'text': 'Xác phận'}]}
        screenshots = iter([{**preview, 'initial_browser_url': start}, saved, queue, reopened])

        def observe(command, **kwargs):
            result = [{'path': output, 'status': 'ok'}] if CHECK_OUTPUTS in shlex.split(command) else next(screenshots)
            return SimpleNamespace(return_code=0, stdout=json.dumps(result))

        environment = SimpleNamespace(exec=AsyncMock(side_effect=observe))

        def view(call_id, action):
            function = {'name': 'view_remote_screen', 'arguments': json.dumps({'actions': [action, {'type': 'capture'}]})}
            call = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return call

        confirm = {'type': 'click', 'x': 322, 'y': 244}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[view('save', confirm)]),
             self.response(tool_calls=[view('back', {'type': 'back'})]),
             self.response(tool_calls=[view('open', {'type': 'click', 'x': 110, 'y': 180})]),
             self.response(tool_calls=[view('repeat', confirm)]), self.response()],
            environment, turns=8,
            instruction=f'Duyệt hồ sơ trên desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )

        results = [json.loads(item['content']) for step in trace['steps']
                   for item in step.get('observation', {}).get('results', [])]
        commands = [shlex.split(call.args[0]) for call in environment.exec.await_args_list]
        self.assertEqual(sum(CHECK_OUTPUTS not in command for command in commands), 4)
        return_step = next(step for step in trace['steps']
                           if step.get('extra', {}).get('desktop_queue_return_after'))
        self.assertEqual(return_step['extra']['desktop_queue_return_after'], 'RQ-817')
        self.assertEqual(return_step['tool_calls'][0]['arguments']['actions'], [{'type': 'return_to_start'}])
        self.assertTrue(any(result.get('decision_preview', {}).get('already_saved') for result in results))
        scheduled_messages = json.dumps(requests.await_args_list[3].kwargs['messages'], ensure_ascii=False)
        self.assertIn('RQ-817 đã được xác nhận và đọc lại', scheduled_messages)
        self.assertEqual(results[-1]['error'], 'decision_already_saved')
        self.assertEqual(results[-1]['record'], 'RQ-817')

    async def test_desktop_approval_writes_report_in_the_confirmation_turn(self):
        address = {'text': 'screen.local/vouchers/REQ-73', 'center': [280, 64]}
        initial = {'ok': True, 'path': '/tmp/detail.png', 'size': [1280, 720], 'frame_sha256': 'detail',
                   'region': None, 'media_type': 'image/png', 'image_base64': 'fixture', 'labels': [
                       address,
                       {'text': 'Phiếu chi REQ-73', 'center': [260, 140]},
                       {'text': 'Phòng Dịch vụ - Người đề nghị', 'center': [390, 205]},
                       {'text': 'Số tiền: 4.200.000 đ', 'center': [315, 228]},
                   ]}
        preview = {**initial, 'path': '/tmp/preview.png', 'frame_sha256': 'preview', 'labels': [
            address,
            {'text': 'Xác nhận thao tác', 'center': [120, 155]},
            {'text': 'Bạn sắp duyệt phiếu chi.', 'center': [255, 204]},
            {'text': 'REQ-73', 'center': [300, 290]},
        ], 'controls': [{'text': 'Xác nhận', 'kind': 'button', 'bounds': [300, 220, 390, 250], 'center': [345, 235]}]}
        saved = {**initial, 'frame_sha256': 'saved', 'labels': [*initial['labels'],
            {'text': 'Trạng thái: Đã duyệt', 'center': [335, 267]},
        ]}
        written = []
        screens = iter([initial, preview, saved])

        async def execute(environment, function, **options):
            arguments = json.loads(function.arguments)
            if function.name == 'build_json':
                script = arguments['script']
                written.append(script)
                stdout = 'HARNESS_APPROVAL_SCOPE_RESTORED' if 'HARNESS_APPROVAL_SCOPE_RESTORED' in script else 'Đã ghi báo cáo.'
                return arguments, {'ok': True, 'stdout': stdout}
            self.assertEqual(function.name, 'view_remote_screen')
            return arguments, next(screens)

        def invocation(identifier, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            call = MagicMock(id=identifier, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': identifier, 'type': 'function', 'function': function}
            return self.response(tool_calls=[call])

        output = '/app/output/check.json'
        instruction = ('Duyệt phiếu chi **Phòng Dịch vụ** qua desktop ảo '
                       '(`http://screen.local`, token ở `/app/.screen_token`). '
                       f'Ghi `{output}` theo mẫu\n```json\n'
                       '{"da_duyet": ["REQ-..."], "tu_choi": {"REQ-...": "REASON"}, "tong_tien_duyet": 0}\n```')
        audit = AsyncMock(return_value=[{'path': output, 'status': 'ok'}])
        responses = [
            invocation('open', 'view_remote_screen', {'actions': [{'type': 'click', 'x': 220, 'y': 235}]}),
            invocation('confirm', 'view_remote_screen', {'actions': [{'type': 'click', 'x': 345, 'y': 235}]}),
            invocation('rewrite', 'build_json', {
                'script': "result = {'da_duyet': ['REQ-73', 'REQ-98'], 'tu_choi': {}, 'tong_tien_duyet': 9700000}",
            }),
        ]
        with (patch('personal_harness.minimal_harness.run_tool', side_effect=execute),
              patch('personal_harness.minimal_harness.check_outputs', audit)):
            _, trace = await self.run_agent(responses, SimpleNamespace(), turns=3, instruction=instruction)
        self.assertEqual(len(written), 3)
        self.assertIn(str({'da_duyet': ['REQ-73'], 'tu_choi': {}, 'tong_tien_duyet': 4200000}), written[0])
        self.assertIn('REQ-98', written[1])
        self.assertIn('HARNESS_APPROVAL_SCOPE_RESTORED', written[2])
        final_call = next(step for step in trace['steps'] if any(
            tool['tool_call_id'] == 'confirm' for tool in step.get('tool_calls', ())))
        result = json.loads(final_call['observation']['results'][0]['content'])
        self.assertEqual(result['approval_report_readback']['da_duyet'], ['REQ-73'])

    async def test_remote_checkpoints_reach_the_model_and_trajectory_excludes_the_pixels(self):
        output = '/app/output/report.json'
        actions = [{'type': 'visit_links', 'values': ['HS-14'], 'text': 'Danh sách'}]
        function = {'name': 'view_remote_screen', 'arguments': json.dumps({'actions': actions})}
        call = MagicMock(id='visit', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'visit', 'type': 'function', 'function': function}
        base = {'ok': True, 'path': '/tmp/current.png', 'size': [1280, 720], 'region': None,
                'media_type': 'image/png', 'image_base64': 'base-pixels', 'frame_sha256': 'same-frame'}
        labels = [{'text': text, 'center': [50, 100 + index * 24]}
                  for index, text in enumerate(('Hồ sơ số 14', 'Ngày lập 01/02/2026', 'Dấu xác nhận'))]
        checkpoint = {**base, 'path': '/tmp/checkpoint.png', 'after_action': 1, 'image_base64': 'checkpoint-pixels',
                      'target_label': 'HS-14', 'labels': labels}
        finished = {**base, 'actions_applied': 4, 'checkpoints': [checkpoint]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(view))
            for view in (base, [{'path': output, 'status': 'ok'}], finished)
        ]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        messages = requests.await_args_list[1].kwargs['messages']
        self.assertIn('data:image/png;base64,checkpoint-pixels', str(messages[-1]['content']))
        evidence = next(m['content'] for m in messages if m['role'] == 'user' and isinstance(m['content'], str)
                        and m['content'].startswith('Ảnh đã lấy sau khi mở'))
        self.assertIn('Dấu xác nhận', evidence)
        self.assertIn('/tmp/checkpoint.png', str(trace))
        self.assertNotIn('checkpoint-pixels', str(trace))
        self.assertNotIn('screen_notice', str(trace))

    async def test_standalone_browser_action_is_normalized_and_keeps_its_image(self):
        original = {'name': 'switch_tab', 'arguments': '{"index":"1"}'}
        call = MagicMock(id='tab', type='function', function=SimpleNamespace(**original))
        call.model_dump.return_value = {'id': 'tab', 'type': 'function', 'function': original}
        view = {'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
                'image_base64': 'screen-pixels', 'media_type': 'image/png', 'frame_sha256': 'frame'}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=json.dumps(view))))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction='Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`).',
        )
        messages = requests.await_args_list[1].kwargs['messages']
        routed = next(message['tool_calls'][0]['function'] for message in messages if message.get('tool_calls'))
        self.assertEqual(routed['name'], 'view_remote_screen')
        self.assertEqual(json.loads(routed['arguments']), {'actions': [{'type': 'switch_tab', 'index': 1}]})
        self.assertIn('data:image/png;base64,screen-pixels', str(messages[-1]['content']))
        self.assertNotIn('screen-pixels', str(trace))

    async def test_desktop_progress_is_reused_in_later_model_requests(self):
        output = '/app/output/report.json'
        function = {'name': 'record_desktop_progress', 'arguments': json.dumps({'items': [
            {'item': 'Mục đang xem', 'observed': 'Mã gốc 024', 'to_do': 'Lưu và xác minh'},
        ]})}
        call = MagicMock(id='progress', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'progress', 'type': 'function', 'function': function}
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
            'image_base64': 'screen-pixels', 'media_type': 'image/png', 'frame_sha256': 'frame',
        }))
        output_check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot, output_check]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        following_messages = requests.await_args_list[1].kwargs['messages']
        saved = next(message for message in following_messages if message['role'] == 'user'
                     and isinstance(message['content'], str)
                     and message['content'].startswith('Bảng theo dõi'))
        self.assertIn('Mã gốc 024', saved['content'])
        self.assertIn('Lưu và xác minh', saved['content'])
        self.assertIn('record_desktop_progress', str(trace))

    async def test_remote_json_uses_desktop_for_app_and_json_builder_for_report(self):
        output = '/app/output/answer.json'
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': '/tmp/current.png', 'size': [1280, 720], 'region': None,
            'media_type': 'image/png', 'image_base64': 'base-pixels', 'frame_sha256': 'frame',
        }))
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot, missing, missing]))
        function = {'name': 'run_shell', 'arguments': '{"command":"check"}'}
        call = MagicMock(id='shell', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'shell', 'type': 'function', 'function': function}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        tools = {tool['function']['name'] for tool in requests.await_args_list[0].kwargs['tools']}
        self.assertTrue({'view_remote_screen', 'record_image_text', 'build_json'} <= tools)
        self.assertFalse({'read_web', 'run_shell', 'read_document', 'read_table'} & tools)
        self.assertEqual(requests.await_args_list[1].kwargs['tool_choice']['function']['name'], 'build_json')
        self.assertIn('desktop_json_workflow', str(trace))
        self.assertEqual(environment.exec.await_count, 3)

    async def test_web_update_keeps_service_actions_available_after_reading_multiple_tables(self):
        call = MagicMock(id='read-pages', type='function')
        call.function.name = 'read_web'
        call.function.arguments = '{"urls":["https://example.test/a","https://example.test/b"]}'
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': {
            'name': 'read_web', 'arguments': call.function.arguments,
        }}
        pages = [{'url': f'https://example.test/{name}', 'tables': [{}]} for name in ('a', 'b')]
        web_result = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'helper_dir': '/tmp/web',
                                                                      'pages': pages}))
        path = '/app/output/result.json'
        file_check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[*([web_result] * 3), file_check, *([web_result] * 3)]))
        requests, _ = await self.run_agent(
            [*([self.response(tool_calls=[call])] * 6), self.response(), self.response()], environment, turns=8,
            instruction=f'Cập nhật bản ghi trên https://example.test/a. Sau đó ghi `{path}`.',
        )
        self.assertNotIn('tool_choice', requests.await_args_list[4].kwargs)
        self.assertIn('Ghi báo cáo trong cùng lượt', requests.await_args_list[4].kwargs['messages'][0]['content'])
        end = requests.await_args_list[5].kwargs
        self.assertEqual(end['tool_choice']['function']['name'], 'write_outputs')
        self.assertIn('Không gửi lại thao tác đã thành công', end['messages'][0]['content'])

    async def test_web_report_is_requested_when_remaining_time_reaches_the_write_reserve(self):
        path = '/app/output/result.json'
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        ok = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'ok'}]))
        call = MagicMock(id='write', type='function')
        call.function.name = 'write_outputs'
        call.function.arguments = '{"command":"write report"}'
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': {
            'name': call.function.name, 'arguments': call.function.arguments,
        }}
        shell = SimpleNamespace(return_code=0, stdout='', stderr='')
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[missing, shell, ok, ok]))
        with patch('personal_harness.minimal_harness.TIME_BUDGET_SECONDS', 125):
            requests, _ = await self.run_agent(
                [self.response(tool_calls=[call]), self.response()], environment, turns=5,
                instruction=f'Cập nhật bản ghi trên https://example.test/a. Sau đó ghi `{path}`.',
            )
        self.assertEqual(requests.await_args_list[0].kwargs['tool_choice']['function']['name'], 'write_outputs')

    async def test_partial_service_write_prompts_state_verification_before_retry(self):
        path = '/app/output/result.json'
        mutation = MagicMock(id='save', type='function')
        mutation.function.name = 'run_shell'
        mutation.function.arguments = json.dumps({'command': "fetch_json(url, method='POST', body=payload)"})
        mutation.model_dump.return_value = {'id': mutation.id, 'type': 'function', 'function': {
            'name': 'run_shell', 'arguments': mutation.function.arguments,
        }}
        shell = SimpleNamespace(return_code=1, stdout='', stderr='HARNESS_WEB_WRITE=POST /records HTTP 201\nNameError\n')
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[shell, missing]))

        requests, _ = await self.run_agent(
            [self.response(tool_calls=[mutation]), self.response(), self.response()], environment, turns=10,
            instruction=f'Cập nhật bản ghi trên https://example.test. Sau đó ghi `{path}`.',
        )

        next_request = requests.await_args_list[1].kwargs
        self.assertIn('Đọc lại trạng thái đích theo từng bản ghi trước khi gửi thêm', next_request['messages'][0]['content'])
        self.assertNotIn('tool_choice', next_request)

    async def test_successful_service_write_in_document_batch_requests_early_report(self):
        paths = ['/app/files/source/a.png', '/app/files/source/b.png']
        output = '/app/output/result.json'

        def call(call_id, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            tool = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            tool.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return tool

        def result(content, stderr=''):
            return SimpleNamespace(return_code=0, stdout=content, stderr=stderr)

        images = [result(json.dumps({'ok': True, 'path': path, 'region': None,
                                    'media_type': 'image/png', 'image_base64': 'image-data'})) for path in paths]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            result(json.dumps(paths)), *images, result('{"path":"/tmp/source.json"}'),
            result('', 'HARNESS_WEB_WRITE=POST /records HTTP 201\n'),
            result(json.dumps([{'path': output, 'status': 'missing_file'}])),
        ]))
        notes = call('notes', 'record_image_text', {'sources': [{'path': path, 'text': 'Input row'} for path in paths]})
        submit = call('submit', 'run_shell', {'command': 'apply selected records'})
        responses = [self.response(tool_calls=[notes]), self.response(tool_calls=[submit]), self.response(), self.response()]
        requests, trace = await self.run_agent(
            responses, environment, turns=10,
            instruction=f'Cập nhật https://example.local từ ảnh trong `/app/files/source/`. Ghi `{output}`.',
        )

        self.assertEqual(requests.await_args_list[2].kwargs['tool_choice']['function']['name'], 'write_outputs')
        self.assertTrue(trace['extra']['run_metadata']['report_requested_after_batch_write'])

    async def test_image_reaches_specialist_without_being_written_to_trajectory(self):
        call = MagicMock(id="image-call", type="function")
        call.function.name = "view_image"
        call.function.arguments = '{"path":"/app/input/image.png"}'
        call.model_dump.return_value = {"id": call.id, "type": "function", "function": {
            "name": call.function.name, "arguments": call.function.arguments,
        }}
        image = "base64-test-image"
        result = SimpleNamespace(return_code=0, stdout=json.dumps({
            "ok": True, "path": "/app/input/image.png", "region": None,
            "media_type": "image/png", "image_base64": image,
        }))
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment,
            turns=2, instruction="Đọc ảnh.", specialist="vnptai-hackathon-2026/v-pro",
        )

        request = requests.await_args.kwargs
        self.assertEqual(request["model"], "vnptai-hackathon-2026/v-pro")
        self.assertEqual([message["role"] for message in request["messages"]],
                         ["system", "user", "assistant", "tool", "user"])
        self.assertEqual(request["messages"][-1]["content"][-1]["image_url"]["url"],
                         f"data:image/png;base64,{image}")
        self.assertNotIn(image, json.dumps(trace))

    async def test_agent_captures_image_data_before_continuing_a_file_workflow(self):
        def tool_call(call_id, name, arguments):
            call = MagicMock(id=call_id, type='function')
            call.function.name = name
            call.function.arguments = json.dumps(arguments)
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': name, 'arguments': call.function.arguments,
            }}
            return call

        source = '/app/files/source.png'
        target = '/app/output/report.json'
        view = tool_call('view', 'view_image', {'path': source})
        notes = tool_call('transcribe', 'record_image_text', {'sources': [{'path': source, 'text': 'ID | Qty\nA | 4'}]})
        probe = tool_call('probe', 'read_text', {'path': '/tmp/image-text-test.json'})
        image = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'region': None, 'media_type': 'image/png', 'image_base64': 'test-image',
        }))
        saved = SimpleNamespace(return_code=0, stdout='{"ok":true,"path":"/tmp/image-text-test.json"}', stderr='')
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': target, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[image, saved, saved, saved, check, saved]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[view]), self.response(tool_calls=[notes]),
             *([self.response(tool_calls=[probe])] * 3), self.response()],
            environment, turns=9, instruction=f'Đọc bảng trong ảnh và ghi số liệu vào `{target}`.',
        )
        self.assertEqual(requests.await_args_list[1].kwargs['tool_choice']['function']['name'], 'record_image_text')
        self.assertNotIn('extra_body', requests.await_args_list[1].kwargs)
        self.assertNotIn('tool_choice', requests.await_args_list[2].kwargs)
        self.assertTrue(trace['extra']['run_metadata']['image_transcription_saved'])
        self.assertIn('data:image/png;base64,test-image', json.dumps(requests.await_args_list[3].kwargs['messages']))
        self.assertIn('/tmp/image-text-test.json', requests.await_args_list[3].kwargs['messages'][0]['content'])
        self.assertNotIn('data:image/png;base64,test-image', json.dumps(requests.await_args_list[4].kwargs['messages']))

    async def test_web_workflow_sends_pdf_match_image_with_panel_provenance(self):
        url = 'http://mail.local:8080/'
        target = '/app/output/report.json'
        index = '/tmp/pdf-index-example.json'
        call = MagicMock(id='read-matches', type='function')
        call.function.name = 'view_pdf_matches'
        call.function.arguments = json.dumps({'path': index, 'term': 'identifier', 'files': ['source.pdf']})
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': {
            'name': call.function.name, 'arguments': call.function.arguments,
        }}
        panels = [{'label': 1, 'file': 'source.pdf', 'page': 2}]
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        image = {'ok': True, 'path': index, 'panels': panels, 'region': None,
                 'media_type': 'image/png', 'image_base64': 'test-contact-sheet'}
        check = [{'path': target, 'status': 'ok'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in (page, check, image)
        ]))
        requests, trace = await self.run_agent([self.response(tool_calls=[call]), self.response()], environment,
                                               turns=2, instruction=f'Đọc thư tại {url} với cookie `/app/.session`. '
                                               f'Ghi báo cáo `{target}`.')
        initial = requests.await_args_list[0].kwargs
        self.assertIn('view_pdf_matches', [tool['function']['name'] for tool in initial['tools']])
        messages = requests.await_args_list[1].kwargs['messages']
        self.assertEqual(messages[-1]['content'][-1]['image_url']['url'], 'data:image/png;base64,test-contact-sheet')
        self.assertNotIn('test-contact-sheet', json.dumps(trace))
        observations = [json.loads(obj['content']) for step in trace['steps']
                        for obj in step.get('observation', {}).get('results', [])]
        self.assertEqual(observations[0]['panels'], panels)

    async def test_web_workflow_keeps_download_directory_evidence_after_an_empty_pdf_index(self):
        url = 'http://mail.local:8080/'
        output = '/app/output/report.json'
        downloaded = '/tmp/with-pdfs'
        turns = [
            ('read_web', {'urls': [url], 'cookie_file': '/app/.session', 'download_attachments': True}),
            ('index_pdfs', {'path': '/tmp/html-only', 'terms': ['Số hồ sơ']}),
            ('index_pdfs', {'path': downloaded, 'terms': ['Số hồ sơ']}),
        ]
        calls = []
        for number, (name, args) in enumerate(turns):
            function = {'name': name, 'arguments': json.dumps(args)}
            call = MagicMock(id=f'tool-{number}', type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
            calls.append(call)
        batch = {'directory': downloaded, 'count': 9}
        linked = {'path': f'{downloaded}/pages-with-pdfs.json', 'pages': 3, 'indexed_attachments': 9}
        replies = [
            {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/start/page.json'}], 'helper_dir': '/tmp/start'},
            [{'path': output, 'status': 'ok'}],
            {'ok': True, 'pages': [{'url': url, 'data_path': f'{downloaded}/page.json'}],
             'helper_dir': downloaded, 'pdf_batch': batch, 'batch_index': {'path': f'{downloaded}/pages-index.json'}},
            {'ok': False, 'error': 'invalid_arguments', 'message': 'No documents'},
            {'ok': True, 'path': downloaded, 'index_path': '/tmp/pdf-index-saved.json', 'total_files': 9},
            linked,
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result), stderr='') for result in replies
        ]))
        requests, trace = await self.run_agent(
            [*(self.response(tool_calls=[call]) for call in calls), self.response()], environment, turns=4,
            instruction=f'Đọc thư tại {url} với cookie `/app/.session`. Ghi báo cáo `{output}`.',
        )
        last_observation = json.loads(requests.await_args_list[2].kwargs['messages'][-1]['content'])
        self.assertEqual(last_observation['downloaded_pdf_batches'], [batch])
        indexed_observation = json.loads(requests.await_args_list[3].kwargs['messages'][-1]['content'])
        self.assertEqual(indexed_observation['attachment_index'], linked)
        self.assertIn(downloaded, json.dumps(trace))

    async def test_web_ocr_shows_the_original_raster_before_the_next_model_request(self):
        url, source = 'http://mail.local:8080/', '/tmp/attachment.png'
        target = '/app/output/report.json'
        function = {'name': 'ocr_image', 'arguments': json.dumps({'path': source})}
        call = MagicMock(id='read-attachment', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        replies = [
            {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'},
            [{'path': target, 'status': 'ok'}],
            {'ok': True, 'lines': ['Visible text']},
            {'ok': True, 'path': source, 'region': None, 'media_type': 'image/png', 'image_base64': 'raster-data'},
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in replies
        ]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Đọc thư tại {url} với cookie `/app/.session`. Ghi báo cáo `{target}`.',
        )
        payload = requests.await_args_list[1].kwargs['messages'][-1]['content']
        self.assertEqual(payload[-1]['image_url']['url'], 'data:image/png;base64,raster-data')
        self.assertIn(source, payload[0]['text'])
        self.assertNotIn('raster-data', json.dumps(trace))
        observations = [json.loads(obj['content']) for step in trace['steps']
                        for obj in step.get('observation', {}).get('results', [])]
        self.assertEqual(observations[0]['visual']['path'], source)

    async def test_visual_web_task_receives_numbered_pdf_matches_with_the_index(self):
        url = 'http://mail.local:8080/'
        output = '/app/output/report.json'
        index = '/tmp/pdf-index-scan.json'
        arguments = {'path': '/tmp/batch', 'terms': ['identifier']}
        function = {'name': 'index_pdfs', 'arguments': json.dumps(arguments)}
        call = MagicMock(id='index', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': function}
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        read = {'ok': True, 'index_path': index, 'checkpoints': [
                {'panels': [{'label': 1, 'file': 'source.pdf', 'page': 2}], 'media_type': 'image/png',
                'image_base64': 'test-image'}]}
        replies = [page, [{'path': output, 'status': 'ok'}], read]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(reply)) for reply in replies
        ]))
        requests, trace = await self.run_agent([self.response(tool_calls=[call]), self.response()], environment,
                                               turns=2, instruction=f'Đọc thư tại {url} dùng `/app/.session`. '
                                               f'Đọc dòng ✓ và bỏ dòng ✗. Ghi `{output}`.')
        command = environment.exec.await_args_list[-1].args[0]
        self.assertEqual(json.loads(shlex.split(command)[-1]), {**arguments, 'visual_check': True})
        parts = requests.await_args_list[1].kwargs['messages'][-1]['content']
        self.assertIn(index, parts[-2]['text'])
        self.assertIn('panels', parts[-2]['text'])
        self.assertEqual(parts[-1]['image_url']['url'], 'data:image/png;base64,test-image')
        self.assertNotIn('test-image', json.dumps(trace))

    async def test_prefetched_pdf_keeps_panel_metadata_and_sends_the_image_separately(self):
        url, output = 'http://app.local/', '/app/output/report.json'
        folder, index = '/app/files/orders', '/tmp/pdf-index-example.json'
        panels = [{'label': 1, 'file': 'order-first.pdf', 'page': 1}]
        replies = [
            {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'},
            {'ok': True, 'path': folder, 'index_path': index, 'checkpoints': [
                {'panels': panels, 'media_type': 'image/png', 'image_base64': 'panel-data'}]},
            [{'path': output, 'status': 'ok'}],
        ]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(reply)) for reply in replies
        ]))
        requests, trace = await self.run_agent([self.response()], environment, turns=1,
                                               instruction=f'Đọc {url} với cookie `/app/.session`. '
                                               f'Kiểm `{folder}/order-*.pdf`. Ghi `{output}`.')
        messages = requests.await_args.kwargs['messages']
        images = [part['image_url']['url'] for message in messages if isinstance(message['content'], list)
                  for part in message['content'] if part['type'] == 'image_url']
        self.assertEqual(images, ['data:image/png;base64,panel-data'])
        self.assertIn(index, messages[1]['content'])
        self.assertIn('order-first.pdf', messages[1]['content'])
        self.assertNotIn('panel-data', messages[1]['content'])
        self.assertNotIn('panel-data', json.dumps(trace))

    async def test_web_write_review_uses_an_executable_state_check_even_when_report_exists(self):
        url = 'http://shop.local:8080/'
        target = '/app/output/report.json'
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        check = [{'path': target, 'status': 'ok'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(result)) for result in (page, check)
        ]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Trả lời đúng một thư trên {url} với cookie `/app/.session`. Ghi `{target}`.',
        )
        request = requests.await_args.kwargs
        self.assertEqual(request['tool_choice'], 'required')
        self.assertIn('trạng thái thật', request['messages'][0]['content'])
        self.assertTrue(request['messages'][0]['content'].startswith('Báo cáo đã lưu và đúng cấu trúc.'))
        self.assertEqual(trace['extra']['run_metadata']['initial_model_reason'], 'gateway_default')

    async def test_web_write_reserves_the_penultimate_request_for_missing_json(self):
        url = 'http://shop.local:8080/'
        path = '/app/output/answer.json'
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        check = [{'path': path, 'status': 'missing_file'}]
        build = MagicMock(id='save', type='function')
        build.function.name = 'build_json'
        build.function.arguments = json.dumps({'script': 'result = {"done": True}'})
        build.model_dump.return_value = {'id': 'save', 'type': 'function', 'function': {
            'name': build.function.name, 'arguments': build.function.arguments,
        }}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(page)),
            SimpleNamespace(return_code=0, stdout=json.dumps(check)),
            SimpleNamespace(return_code=0, stdout='JSON saved', stderr=''),
            SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'ok'}])),
        ]))
        instructions = f'Cập nhật hồ sơ trên {url} dùng cookie `/app/.session`. Ghi `{path}`.'
        requests, _ = await self.run_agent([self.response(tool_calls=[build]), self.response()], environment,
                                           turns=2, instruction=instructions)
        first = requests.await_args_list[0].kwargs
        self.assertEqual(first['tool_choice']['function']['name'], 'build_json')
        self.assertIn('Lưu ngay JSON', first['messages'][0]['content'])

    async def test_web_report_reserve_points_to_the_latest_json_saved_by_a_script(self):
        url = 'http://shop.local:8080/'
        path = '/app/output/answer.json'
        saved = '/tmp/computed-results.json'
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        check = [{'path': path, 'status': 'missing_file'}]
        shell = MagicMock(id='calculate', type='function')
        shell.function.name = 'run_shell'
        shell.function.arguments = json.dumps({'command': (
            "python3 - <<'PY'\nimport json\n"
            f"with open({saved!r}, 'w') as result:\n    json.dump({{'done': True}}, result)\n"
            "print('Đã xử lý xong')\n"
            "with open('/tmp/source.json', 'r') as source:\n    json.load(source)\nPY"
        )})
        shell.model_dump.return_value = {'id': shell.id, 'type': 'function', 'function': {
            'name': shell.function.name, 'arguments': shell.function.arguments,
        }}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(page)),
            SimpleNamespace(return_code=0, stdout=json.dumps(check)),
            SimpleNamespace(return_code=0, stdout='Đã xử lý xong\n', stderr=''),
            SimpleNamespace(return_code=0, stdout=json.dumps(check)),
        ]))
        instructions = f'Cập nhật hồ sơ trên {url} dùng cookie `/app/.session`. Ghi `{path}`.'
        requests, _ = await self.run_agent([self.response(tool_calls=[shell]), self.response()], environment,
                                           turns=2, instruction=instructions)
        reminder = requests.await_args_list[1].kwargs['messages'][0]['content']
        self.assertIn(f'Kiểm tra JSON tạm tại {saved}', reminder)
        self.assertNotIn('Kiểm tra JSON tạm tại /tmp/source.json', reminder)
        self.assertIn('đối chiếu tập mã', reminder)

    async def test_stock_count_uses_its_saved_draft_before_the_write_reserve(self):
        url = 'http://warehouse.local/'
        path = '/app/output/count.json'
        saved = '/tmp/count-plan.json'
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/stock.json'}], 'helper_dir': '/tmp'}
        missing = [{'path': path, 'status': 'missing_file'}]
        shell = MagicMock(id='calculate-stock', type='function')
        shell.function.name = 'run_shell'
        shell.function.arguments = json.dumps({'command': 'python3 calculate.py'})
        shell.model_dump.return_value = {'id': shell.id, 'type': 'function', 'function': {
            'name': shell.function.name, 'arguments': shell.function.arguments,
        }}
        build = MagicMock(id='save-stock-report', type='function')
        build.function.name = 'build_json'
        build.function.arguments = json.dumps({'script': f'import json\nresult = json.load(open({saved!r}))'})
        build.model_dump.return_value = {'id': build.id, 'type': 'function', 'function': {
            'name': build.function.name, 'arguments': build.function.arguments,
        }}
        report_written = False

        async def execute(command, **kwargs):
            nonlocal report_written
            if 'python3 calculate.py' in command:
                output = f'Đã lưu {saved}\n'
            elif saved in command:
                report_written = True
                output = 'Đã ghi báo cáo\n'
            elif url in command:
                output = json.dumps(page)
            else:
                output = json.dumps([{'path': path, 'status': 'ok'}] if report_written else missing)
            return SimpleNamespace(return_code=0, stdout=output, stderr='')

        environment = SimpleNamespace(exec=AsyncMock(side_effect=execute))
        instructions = f'Lập phiếu điều chỉnh kiểm kê trên {url} dùng cookie `/app/.session`. Ghi `{path}`.'
        requests, _ = await self.run_agent([self.response(tool_calls=[shell]), self.response(tool_calls=[build]),
                                           self.response(), self.response()], environment, turns=12, instruction=instructions)
        request = requests.await_args_list[1].kwargs
        self.assertEqual(request['tool_choice']['function']['name'], 'build_json')
        self.assertIn(f'Đã có bản tính tại {saved}', request['messages'][0]['content'])
        self.assertIn('đọc lại số lượng đã lưu', request['messages'][0]['content'])
        self.assertTrue(report_written)

    async def test_agent_gets_one_chance_to_repair_missing_output(self):
        path = "/app/output/report.json"

        def file_check(status):
            return SimpleNamespace(return_code=0, stdout=json.dumps([{"path": path, "status": status}]))

        call = MagicMock(id="safe-call", type="function")
        call.function.name = "run_shell"
        call.function.arguments = '{"command":"write file"}'
        call.model_dump.return_value = {"id": call.id, "type": "function", "function": {
            "name": "run_shell", "arguments": call.function.arguments,
        }}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            file_check("missing_file"), SimpleNamespace(return_code=0, stdout="", stderr=""), file_check("ok"),
        ]))
        requests, trace = await self.run_agent(
            [self.response(), self.response(tool_calls=[call]), self.response()], environment,
            turns=3, instruction=f"Ghi kết quả vào `{path}`.",
        )

        self.assertEqual(requests.await_count, 3)
        repair = requests.await_args_list[1].kwargs["messages"][0]["content"]
        self.assertIn("missing_file", repair)
        final_review = requests.await_args_list[-1].kwargs["messages"][0]["content"]
        self.assertIn("Đối soát tệp đầu ra", final_review)
        self.assertTrue(trace["extra"]["run_metadata"]["output_review_requested"])
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_zero_gateway_retries_stops_on_first_error(self):
        response = httpx.Response(429, headers={"Retry-After": "0"}, request=httpx.Request("POST", "https://example.invalid"))
        error = RateLimitError("busy", response=response, body=None)
        with self.assertRaises(RateLimitError):
            await self.run_agent([error, self.response()], SimpleNamespace(), turns=3,
                                 instruction="Đọc dữ liệu.", gateway_retries=0)

    async def test_verified_writer_blocks_a_shell_call_in_the_same_response(self):
        calls = []
        for name, args in (("select_versions", {"report": {"hold": []}, "cutoffs": {}}),
                           ("run_shell", {"command": "echo overwrite"})):
            entry = MagicMock(id=name, type="function")
            entry.function.name, entry.function.arguments = name, json.dumps(args)
            entry.model_dump.return_value = {"id": name, "type": "function", "function": {
                "name": name, "arguments": entry.function.arguments}}
            calls.append(entry)
        instruction = ('Sao chép bản mới nhất từ `/app/source/` tới `/app/output/data/`, ghi nhóm trùng '
                       'vào `/app/output/result.json`.\n\n```json\n{"groups":[["a", "b"]], "hold":[]}\n```')
        result = {"ok": True, "stdout": '{"review_unparsed": [], "selection": [["date","a","b"]]}'}
        with patch("personal_harness.minimal_harness.prepare_tree", return_value={"index": "/tmp/index"}), patch(
            "personal_harness.minimal_harness.run_tool", return_value=({}, result)
        ) as run, patch("personal_harness.minimal_harness.check_report_overlap", return_value=""):
            requests, trace = await self.run_agent(
                [self.response(tool_calls=calls), self.response()],
                SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout="[]"))),
                turns=6, instruction=instruction)
        self.assertEqual(run.await_count, 1)
        self.assertIn("verified_plan_protected", json.dumps(trace))
        tools = {t["function"]["name"] for t in requests.await_args.kwargs["tools"]}
        self.assertEqual(tools, {"select_versions", "view_image"})

    async def test_gateway_retry_and_length_recovery_share_request_budget(self):
        response = httpx.Response(429, headers={"Retry-After": "0"}, request=httpx.Request("POST", "https://example.invalid"))
        rate_limit = RateLimitError("temporarily unavailable", response=response, body=None)
        requests, trace = await self.run_agent(
            [rate_limit, self.response(finish_reason="length"), self.response()],
            SimpleNamespace(), turns=3, instruction="Đọc dữ liệu.",
        )

        self.assertEqual(requests.await_count, 3)
        self.assertEqual(trace["extra"]["run_metadata"]["gateway_retries"], 1)
        self.assertEqual(trace["extra"]["run_metadata"]["model_requests"], 3)
        self.assertIn("chưa chạy", requests.await_args_list[-1].kwargs["messages"][0]["content"])
        self.assertNotIn("extra_body", requests.await_args.kwargs)
        self.assertEqual(requests.await_args.kwargs["max_tokens"], 8192)
        self.assertEqual(sum(message["role"] == "system" for message in requests.await_args.kwargs["messages"]), 1)

    async def test_local_work_disables_reasoning_after_a_gateway_timeout(self):
        path = "/app/output/report.json"
        error = APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "missing_file"}]),
        )))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=0):
            requests, trace = await self.run_agent(
                [error, self.response(), self.response()], environment, turns=3,
                instruction=f"Ghi `{path}`.", model="vnptai-hackathon-2026/v-pro",
            )

        self.assertEqual(requests.await_args_list[0].kwargs["reasoning_effort"], "low")
        for request in requests.await_args_list[1:]:
            self.assertNotIn("reasoning_effort", request.kwargs)
            self.assertEqual(request.kwargs["max_tokens"], 8192)
        self.assertEqual(trace["extra"]["run_metadata"]["gateway_retries"], 1)

    async def test_web_write_keeps_execution_mode_after_late_length_and_returns_on_final_timeout(self):
        url = 'http://shop.local:8080/'
        path = '/app/output/report.json'
        page = {'ok': True, 'pages': [{'url': url, 'data_path': '/tmp/page.json'}], 'helper_dir': '/tmp'}
        missing = [{'path': path, 'status': 'missing_file'}]
        peek = MagicMock(id='peek', type='function')
        peek.function.name = 'run_shell'
        peek.function.arguments = '{"command":"true"}'
        peek.model_dump.return_value = {'id': peek.id, 'type': 'function', 'function': {
            'name': peek.function.name, 'arguments': peek.function.arguments,
        }}

        async def exec_command(command, **_):
            if 'true' in shlex.split(command):
                return SimpleNamespace(return_code=0, stdout='', stderr='')
            result = missing if 'missing_file' in command else page
            return SimpleNamespace(return_code=0, stdout=json.dumps(result))

        environment = SimpleNamespace(exec=AsyncMock(side_effect=exec_command))
        timeout = APITimeoutError(request=httpx.Request('POST', 'https://example.invalid'))
        with patch('personal_harness.minimal_harness.TIME_BUDGET_SECONDS', 180):
            requests, trace = await self.run_agent(
                [self.response('', finish_reason='length'), self.response(tool_calls=[peek]), timeout],
                environment, turns=3,
                instruction=f'Cập nhật hồ sơ trên {url} dùng cookie `/app/.session`. Ghi `{path}`.',
            )

        self.assertEqual(requests.await_args_list[0].kwargs['extra_body'],
                         {'chat_template_kwargs': {'enable_thinking': True}})
        for request in requests.await_args_list[1:]:
            self.assertNotIn('extra_body', request.kwargs)
            self.assertEqual(request.kwargs['max_tokens'], 8192)
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'gateway_error')
        self.assertEqual(trace['extra']['run_metadata']['output_checks'], missing)

    async def test_timeout_recovery_uses_the_other_configured_model(self):
        error = APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=0):
            requests, trace = await self.run_agent(
                [error, error, self.response()], SimpleNamespace(), turns=3, instruction="Đọc dữ liệu.",
                model="vnptai-hackathon-2026/v-swift", specialist="vnptai-hackathon-2026/v-pro",
                additional_models=("vnptai-hackathon-2026/v-flash",),
            )
        self.assertEqual([request.kwargs['model'] for request in requests.await_args_list], [
            'vnptai-hackathon-2026/v-swift', 'vnptai-hackathon-2026/v-pro', 'vnptai-hackathon-2026/v-flash',
        ])
        for request in requests.await_args_list[1:]:
            self.assertNotIn('reasoning_effort', request.kwargs)
            self.assertNotIn('extra_body', request.kwargs)
            self.assertEqual(request.kwargs['timeout'], 40)
        self.assertEqual([step['extra']['image_limit'] for step in trace['steps'] if 'image_limit' in step.get('extra', {})],
                         [4, 2, 0])

    async def test_gateway_error_after_outputs_exist_allows_harbor_to_grade(self):
        path = "/app/output/report.json"
        response = httpx.Response(429, request=httpx.Request("POST", "https://example.invalid"))
        error = RateLimitError("temporarily unavailable", response=response, body=None)
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "ok"}]),
        )))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=1000):
            _, trace = await self.run_agent(
                [self.response(), error], environment, turns=6, instruction=f"Ghi `{path}`.",
            )

        self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "gateway_error")
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_last_desktop_timeout_preserves_application_artifacts_for_harbor(self):
        output = '/app/output/report.json'
        screenshot = {'ok': True, 'size': [1280, 720], 'region': None, 'frame_sha256': 'frame'}
        missing = [{'path': output, 'status': 'missing_file'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value)) for value in (screenshot, missing)
        ]))
        error = APITimeoutError(request=httpx.Request('POST', 'https://example.invalid'))
        requests, trace = await self.run_agent(
            [error], environment, turns=1,
            instruction=f'Dùng desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'gateway_error')
        self.assertEqual(trace['extra']['run_metadata']['output_checks'], missing)
        self.assertEqual(trace['steps'][-1]['extra']['error_type'], 'APITimeoutError')

    async def test_last_x11_timeout_preserves_application_artifacts_for_harbor(self):
        screenshot = {'ok': True, 'path': 'màn hình :99', 'size': [1280, 720], 'region': None,
                      'image_base64': 'screen', 'media_type': 'image/png'}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps(screenshot),
        )))
        error = APITimeoutError(request=httpx.Request('POST', 'https://example.invalid'))
        requests, trace = await self.run_agent([error], environment, turns=1, instruction='Dùng DISPLAY=:99.')
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'gateway_error')
        self.assertEqual(trace['steps'][-1]['extra']['error_type'], 'APITimeoutError')

    async def test_last_x11_turn_uses_the_available_json_builder_for_missing_output(self):
        output = '/app/output/review.json'
        screen = {'ok': True, 'path': 'màn hình :99', 'size': [800, 600], 'region': None,
                  'image_base64': 'screen', 'media_type': 'image/png'}
        missing = [{'path': output, 'status': 'missing_file'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value)) for value in (screen, missing)
        ]))
        requests, _ = await self.run_agent([self.response()], environment, turns=1, instruction=(
            'Dùng DISPLAY=:99. Bản ghi chỉ xem và sửa qua ứng dụng. '
            f'Quyết định đã lưu không sửa lại được. Ghi `{output}` theo mẫu {{"approved": 0}}.'
        ))
        request = requests.await_args.kwargs
        names = {tool['function']['name'] for tool in request['tools']}
        self.assertNotIn('run_shell', names)
        self.assertEqual(request['tool_choice']['function']['name'], 'build_json')
        self.assertIn('build_json', names)

    async def test_repeated_local_probe_moves_to_output_writer(self):
        path = "/app/output/report.csv"

        def function_call(call_id, name, command):
            call = MagicMock(id=call_id, type="function")
            call.function.name = name
            call.function.arguments = json.dumps({"command": command})
            call.model_dump.return_value = {"id": call_id, "type": "function", "function": {
                "name": name, "arguments": call.function.arguments,
            }}
            return call

        def check(status):
            return SimpleNamespace(return_code=0, stdout=json.dumps([{"path": path, "status": status}]))

        successful_shell = SimpleNamespace(return_code=0, stdout="", stderr="")
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            check("missing_file"), successful_shell, check("missing_file"), check("missing_file"),
            successful_shell, check("ok"), check("ok"),
        ]))
        requests, trace = await self.run_agent([
            self.response(tool_calls=[function_call("probe", "run_shell", "probe input")]),
            self.response(tool_calls=[function_call("repeat", "run_shell", "probe input")]),
            self.response(tool_calls=[function_call("write", "write_outputs", "write output")]),
            self.response(),
        ], environment, turns=5, instruction=f"Ghi `{path}`.")

        commands = [call.args[0] for call in environment.exec.await_args_list]
        self.assertEqual(sum("probe input" in command for command in commands), 1)
        self.assertEqual(requests.await_args_list[2].kwargs["tool_choice"]["function"]["name"], "write_outputs")
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_last_request_checks_for_missing_output_before_asking_the_model(self):
        path = "/app/output/report.json"
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "missing_file"}]),
        )))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1, instruction=f"Ghi kết quả vào `{path}`.",
        )

        self.assertIn("missing_file", requests.await_args.kwargs["messages"][0]["content"])
        self.assertEqual(requests.await_args.kwargs["tool_choice"]["function"]["name"], "run_shell")
        self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "output_incomplete")
