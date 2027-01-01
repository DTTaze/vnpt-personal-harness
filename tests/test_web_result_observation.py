import json
from datetime import date
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import OutputProgress, ToolState, TurnState
from personal_harness.agent.tool_calls.observations import (
    observe_source_reads,
    observe_tool_result,
)
from personal_harness.desktop.runtime_state import DesktopEvidence
from personal_harness.desktop.workflows.approval_reports import (
    APPROVAL_REPORT_RESTORED_MARKER,
)
from personal_harness.tools.output.package import PackageOutput
from personal_harness.web.evidence.delivery import DeliveryEvidence
from personal_harness.web.evidence.reconciliation import json_stock_listing
from personal_harness.web.evidence.write_observation import remember_web_tool_attempt
from personal_harness.web.initial_reads import (
    prefetch_initial_inbox,
    remember_initial_web_page,
)
from personal_harness.web.runtime_state import StockEvidence, WebEvidence

ORIGIN = "http://fixture.test"
INBOX = ORIGIN + "/inbox"
LISTING = ORIGIN + "/records"
REPORT = "/app/output/report.json"
COOKIE = "/app/fixture.session"
DAY = date(2026, 8, 15)
ORDER = "OR-21"
DELIVERY = "DL-32"
SKU = "SKU-14"
WAREHOUSE = "WH-22"
STOCK_REVIEW = "BB-45"
CAPTURED = "/tmp/receipt-confirmation.json"
RECEIVE = ORIGIN + "/receipts/create"


def _run():
    web = WebEvidence()
    web.inbox_day = None
    web.helper = "/tmp/fixture-web"
    stock = StockEvidence()
    stock.write_scope = {"warehouse": WAREHOUSE, "reference": STOCK_REVIEW, "adjustment_url": LISTING}
    outputs = OutputProgress(output_check_current=True)
    outputs.expected_outputs = [REPORT]
    outputs.json_outputs = (REPORT,)
    outputs.json_requirements = {REPORT: {"container_key": "records", "key_prefix": "RE-"}}
    outputs.output_requirements = {REPORT: ["approved"]}
    return SimpleNamespace(
        web=web,
        stock=stock,
        desktop=DesktopEvidence(),
        delivery=DeliveryEvidence(),
        task=SimpleNamespace(
            approval_department=None,
            remote_desktop=None,
            web_task=SimpleNamespace(
                enabled=True,
                service_write=True,
                delivery_receipts=False,
                reconcile_xml=False,
                attachment_rows=False,
                mail_plan_day=None,
                package_path=None,
                sales=False,
                price_update=False,
            ),
        ),
        outputs=outputs,
        context=SimpleNamespace(metadata={}),
        gateway=SimpleNamespace(truncation_streak=0, pending_reminder=""),
        environment=object(),
        time=ControlledDeadline(360, clock=lambda: 20),
        instruction="Duyệt hồ sơ đang chờ duyệt của **Kho**.",
        run_tool=AsyncMock(),
    )


def _turn():
    turn = TurnState(index=2)
    return turn


def _tool(name, result, arguments=None):
    tool = ToolState(
        call=SimpleNamespace(id="call-1", function=SimpleNamespace(name=name)), assistant_call={}
    )
    tool.result = result
    tool.started_at = 19
    tool.arguments = arguments if arguments is not None else {}
    return tool


def _receipt_preview(quantity="3"):
    return {
        "page_url": RECEIVE,
        "form_url": RECEIVE,
        "captured_page": CAPTURED,
        "fields": {"warehouse_id": WAREHOUSE},
        "preview": [
            [
                ["Số chứng từ", ORDER],
                ["Số phiếu giao hàng", DELIVERY],
                ["Kho nhập", WAREHOUSE],
                [f"Số lượng nhập {SKU}", quantity],
            ]
        ],
    }


def _stage_receipt(run):
    fields = {"warehouse_id": WAREHOUSE, f"qty_{SKU}": "3"}
    arguments = {"page_url": ORIGIN + "/orders/" + ORDER, "form_url": RECEIVE, "fields": fields}
    run.task.web_task.delivery_receipts = True
    run.delivery.codes = {"partial": "PARTIAL"}
    run.delivery.plans[ORDER, DELIVERY] = {
        "page_url": arguments["page_url"],
        "form_arguments": arguments,
        "lines": {SKU: {"to_receive": 3}},
    }
    return arguments


def _inbox():
    return {
        "ok": True,
        "helper_dir": "/tmp/inbox-helper",
        "pages": [
            {
                "url": INBOX,
                "data_path": "/tmp/read/inbox.json",
                "tables": [
                    {
                        "index": 0,
                        "headers": ["Người gửi", "Tiêu đề", "Nhận lúc"],
                        "sample_rows": [["buyer@example.test", "Thông báo", "2026-08-15 14:35"]],
                    }
                ],
            }
        ],
    }


class WebWriteObservationTests(IsolatedAsyncioTestCase):
    async def test_stock_batch_keeps_basis_and_counts_only_scoped_manual_readbacks(self):
        run = _run()
        run.stock.batch_inputs = {"snapshot_path": "/tmp/stock/snapshot.json"}
        result = {
            "ok": True,
            "stock_basis_path": "/tmp/stock/basis.json",
            "stock_adjustments": {SKU: 3},
            "stock_saved_adjustments": [
                (WAREHOUSE, "saved", "5", STOCK_REVIEW),
                ("wrong", "foreign", "6", STOCK_REVIEW),
                (WAREHOUSE, "wrong-count", "7", "different-reference"),
            ],
        }
        batch = {
            "ok": True,
            "http_write_responses": {"total": 1},
            "read_back": {"saved": {SKU: 3}, "verified": True},
        }
        with patch(
            "personal_harness.web.workflows.stock.apply_saved_stock_count", return_value=batch
        ) as apply:
            await observe_tool_result(run, _tool("build_json", result))

        self.assertEqual(run.stock.basis_path, "/tmp/stock/basis.json")
        self.assertEqual(run.stock.report_adjustments, {SKU: 3})
        self.assertIsNone(run.stock.batch_inputs)
        self.assertEqual(run.stock.acknowledged_stock_adjustments, {SKU: 3, "saved": 5})
        self.assertEqual(apply.await_args.args[3]["scope"], run.stock.write_scope)
        self.assertEqual(apply.await_args.args[3]["basis_path"], run.stock.basis_path)
        self.assertEqual(run.context.metadata["stop_reason"], "stock_count_verified")
        self.assertFalse(run.outputs.output_check_current)
        self.assertEqual(result["http_write_responses"], {"total": 1})

    async def test_stock_batch_defers_at_reserve_and_partial_result_requests_readback(self):
        run = _run()
        run.stock.batch_inputs = {"snapshot_path": "/tmp/stock/snapshot.json"}
        result = {"ok": True, "stock_basis_path": "/tmp/stock/basis.json"}
        run.time.deadline = 100
        tool = _tool("build_json", result)
        partial = {"ok": True, "read_back": {"saved": {SKU: -2}, "verified": False}}
        with patch(
            "personal_harness.web.workflows.stock.apply_saved_stock_count", return_value=partial
        ) as apply:
            await observe_tool_result(run, tool)
            apply.assert_not_awaited()
            self.assertIsNotNone(run.stock.batch_inputs)
            run.time.deadline = 101
            await observe_tool_result(run, tool)
            await observe_tool_result(run, tool)
        apply.assert_awaited_once()
        self.assertEqual(run.stock.acknowledged_stock_adjustments, {SKU: -2})
        self.assertIn("Đọc phần đã lưu", run.gateway.pending_reminder)
        self.assertNotIn("stop_reason", run.context.metadata)

    async def test_verified_receipt_confirm_is_applied_once_and_remembers_observed_saved_fields(self):
        run = _run()
        arguments = _stage_receipt(run)
        preview = _receipt_preview()
        saved = {
            "ok": True,
            "url": ORIGIN + "/receipts/receipt-43",
            "captured_page": "/tmp/receipt-43.json",
            "forms": [{"method": "POST", "submit_labels": ["Hủy phiếu nhập"]}],
            "text": f"Phiếu gốc: {DELIVERY}\nĐơn mua: {ORDER}\nLoại: Nhập kho",
            "tables": [{"headers": ["SKU", "Số lượng"], "sample_rows": [[SKU, "3"]], "row_count": 1}],
            "http_write_responses": {"total": 1, "sample": ["confirmed"]},
        }
        run.run_tool.return_value = {}, saved
        initial = {
            "ok": True,
            "confirmation": preview,
            "http_write_responses": {"total": 1, "sample": ["preview"]},
        }
        await observe_tool_result(run, _tool("submit_web_form", initial, arguments))

        run.run_tool.assert_awaited_once()
        call = run.run_tool.await_args.args[1]
        self.assertEqual(json.loads(call.arguments)["captured_page"], CAPTURED)
        self.assertEqual(run.delivery.automatic_receipt_confirmations, {CAPTURED})
        self.assertIsNone(run.delivery.preview)
        self.assertEqual(run.delivery.saved_delivery_receipts, {(ORDER, DELIVERY): (saved["url"], {SKU: 3})})
        self.assertEqual(initial["http_write_responses"], {"total": 2, "sample": ["preview", "confirmed"]})
        await observe_tool_result(
            run, _tool("submit_web_form", {"ok": True, "confirmation": preview}, arguments)
        )
        run.run_tool.assert_awaited_once()

    async def test_receipt_confirmation_stays_pending_for_mismatch_timeout_and_failed_response(self):
        run = _run()
        arguments = _stage_receipt(run)
        mismatch = _receipt_preview("4")
        await observe_tool_result(
            run, _tool("submit_web_form", {"ok": True, "confirmation": mismatch}, arguments)
        )
        run.run_tool.assert_not_awaited()
        self.assertIs(run.delivery.preview, mismatch)

        run.time.deadline = 60
        valid = _receipt_preview()
        await observe_tool_result(
            run, _tool("submit_web_form", {"ok": True, "confirmation": valid}, arguments)
        )
        self.assertEqual(run.delivery.automatic_receipt_confirmations, set())
        run.time.deadline = 61
        run.run_tool.return_value = {}, {"ok": False, "error": "timeout"}
        for _ in range(2):
            await observe_tool_result(
                run, _tool("submit_web_form", {"ok": True, "confirmation": valid}, arguments)
            )
        run.run_tool.assert_awaited_once()
        self.assertIs(run.delivery.preview, valid)
        self.assertEqual(run.delivery.saved_delivery_receipts, {})

    async def test_receipt_confirmation_checks_reviewed_lines_and_keeps_only_readable_previews(self):
        run = _run()
        arguments = _stage_receipt(run)
        plan = run.delivery.plans[ORDER, DELIVERY]
        plan["form_arguments"]["fields"] = {"MOI[KHO]": WAREHOUSE, f"NHAP[{SKU}]": "4"}
        run.run_tool.return_value = {}, {"ok": False}
        malformed = _receipt_preview()
        malformed["preview"][0].append([None, "3"])
        truncated = dict(_receipt_preview(), preview_truncated=True)
        wrong_quantity = _receipt_preview("4")
        for confirmation, pending in [(malformed, None), (truncated, truncated), (wrong_quantity, wrong_quantity)]:
            with self.subTest(confirmation=confirmation):
                run.delivery.preview = None
                await observe_tool_result(
                    run, _tool("submit_web_form", {"ok": True, "confirmation": confirmation}, arguments)
                )
                run.run_tool.assert_not_awaited()
                self.assertIs(run.delivery.preview, pending)

        await observe_tool_result(
            run, _tool("submit_web_form", {"ok": True, "confirmation": _receipt_preview()}, arguments)
        )
        run.run_tool.assert_awaited_once()

    async def test_write_gate_notice_and_desktop_bookkeeping_keep_their_evidence(self):
        run = _run()
        run.web.record_build_attempted = True
        await observe_tool_result(run, _tool("submit_web_json", {"ok": False, "error": "web_plan_required"}))
        await observe_tool_result(run, _tool("build_json", {"ok": False, "error": "web_report_required"}))
        self.assertTrue(run.web.write_blocked_by_plan)
        self.assertFalse(run.web.record_build_attempted)

        result = {
            "ok": True,
            "outcomes": [
                {"before_row": "before", "after_row": "after", "action_error": True},
                {"before_row": "old", "after_row": "saved"},
            ],
        }
        tool = _tool("apply_screen_decisions", result)
        tool.before_undo = True
        await observe_tool_result(run, tool)
        self.assertIn("Hoàn tác", result["form_readback"])
        self.assertTrue(run.desktop.x11_saved_decision)
        run.task.remote_desktop = {"session": "fixture"}
        await observe_tool_result(
            run, _tool("view_image", {"ok": True}, {"region": [1, 2, 3, 4], "path": "/tmp/view.png"})
        )
        self.assertEqual(run.desktop.crop_reads, {"/tmp/view.png": 1})


class ObservedSourceTests(IsolatedAsyncioTestCase):
    async def test_initial_and_live_inbox_reads_share_selection_and_attachment_budget(self):
        for initial, deadline, index_attachments in (
            (True, 330, True),
            (False, 329, False),
            (False, 330, True),
        ):
            with self.subTest(initial=initial, deadline=deadline):
                run = _run()
                run.web.inbox_day = DAY
                run.time.deadline = deadline
                run.task.web_task.attachment_rows = True
                result = _inbox()
                observed = SimpleNamespace(result=result, arguments={"cookie_file": COOKIE})
                batch = {"arguments": {"rows": ["one"]}, "result": {"pages": []}}
                with patch(
                    "personal_harness.web.evidence.read_observation.prefetch_inbox_day", return_value=batch
                ) as fetch:
                    if initial:
                        await prefetch_initial_inbox(run, observed)
                        remember_initial_web_page(run, observed)
                    else:
                        await observe_source_reads(
                            run, _tool("read_web", result, observed.arguments)
                        )
                self.assertEqual(
                    fetch.await_args.args[2]["cell_prefix"], {"column": 2, "value": "2026-08-15"}
                )
                self.assertTrue(fetch.await_args.args[2]["download_attachments"])
                self.assertEqual(fetch.await_args.kwargs["index_attachments"], index_attachments)
                self.assertIs(run.web.prefetched_inbox, batch)
                self.assertIsNone(run.web.inbox_day)
                self.assertEqual(run.web.sources[INBOX]["mail_tables"], [0])

    async def test_read_updates_pending_scope_routes_and_fresh_batches_without_recaching_replays(self):
        run = _run()
        run.task.web_task.reconcile_xml = True
        inventory_page = {
            "url": ORIGIN + "/stock",
            "json_path": "/tmp/stock.json",
            "sample": json.dumps(
                {"items": [{"id": "ST-31", "type": "Nhập kho", "orderId": ORDER}], "total": 1}
            ),
        }
        listing = {
            "url": LISTING,
            "data_path": "/tmp/records.json",
            "tables": [{"index": 0, "headers": ["Bộ phận", "Tình trạng"], "sample_rows": [["RE-11", "Kho"]]}],
            "script_files": [
                {"url": ORIGIN + "/own.js", "routes": [{"route": "/records/update"}]},
                {"url": "http://other.test/outside.js", "routes": [{"route": "/other"}]},
            ],
        }
        result = {
            "ok": True,
            "helper_dir": "/tmp/web",
            "pages": [listing, inventory_page],
            "batch_index": {"path": "/tmp/batch.json", "count": 2},
        }
        tool = _tool("read_web_rows", result, {"cookie_file": COOKIE})
        await observe_source_reads(run, tool)
        self.assertFalse(run.outputs.output_check_current)
        self.assertTrue(run.outputs.outputs_changed)
        self.assertEqual(run.outputs.single_json_shape["listing_scope"]["scope_value"], "kho")
        self.assertEqual(run.web.reconciliation.stock_listing, "/tmp/stock.json")
        self.assertEqual(run.web.reconciliation.routes_for("http://fixture.test"), {"/records/update"})
        self.assertEqual(run.web.record_batches["/tmp/batch.json"]["count"], 2)
        self.assertIs(run.web.page_batches["/tmp/batch.json"]["result"], result)

        replay = {**result, "reused_prefetch": True, "batch_index": {"path": "/tmp/replay.json", "count": 2}}
        await observe_source_reads(run, _tool("read_web_rows", replay))
        self.assertNotIn("/tmp/replay.json", run.web.record_batches)
        self.assertNotIn("/tmp/replay.json", run.web.page_batches)

    def test_json_stock_listing_requires_the_declared_number_of_rows(self):
        items = [{"id": "ST-31", "type": "Nhập kho", "orderId": ORDER}]
        partial = {"json_path": "/tmp/partial.json", "sample": json.dumps({"items": items, "total": 2})}
        complete = {"json_path": "/tmp/complete.json", "sample": json.dumps({"items": items, "total": 1})}

        self.assertIsNone(json_stock_listing([partial]))
        self.assertEqual(json_stock_listing([partial, complete]), complete["json_path"])

    async def test_pdf_index_links_to_saved_batch_and_failed_index_lists_recent_downloads(self):
        run = _run()
        run.time.deadline = 179
        run.web.pdf_batches = {f"/tmp/pdf-{number}": {"count": number} for number in range(1, 9)}
        result = {"ok": True, "path": "/tmp/pdf-8", "index_path": "/tmp/index.json"}
        linked = {"path": "/tmp/attachment-index.json"}
        with patch(
            "personal_harness.web.evidence.read_observation.link_web_pdf_index", return_value=linked
        ) as join:
            await observe_source_reads(run, _tool("index_pdfs", result))
            self.assertFalse(join.await_args.kwargs["recognize_images"])
            run.time.deadline = 180
            await observe_source_reads(run, _tool("index_pdfs", result))
            self.assertTrue(join.await_args.kwargs["recognize_images"])
        self.assertIs(result["attachment_index"], linked)
        self.assertEqual(result["duration_ms"], 1000)
        self.assertEqual(join.await_args.args[1], {"count": 8})
        failed = {"ok": False, "error": "not_found"}
        await observe_source_reads(run, _tool("index_pdfs", failed))
        self.assertEqual([batch["count"] for batch in failed["downloaded_pdf_batches"]], [3, 4, 5, 6, 7, 8])

    async def test_saved_web_plan_and_repair_status_depend_on_the_reported_result(self):
        run = _run()
        turn = _turn()
        run.task.web_task.mail_plan_day = DAY.isoformat()
        run.context.metadata["mail_plan_repair_requested"] = True
        await observe_source_reads(
            run, _tool("record_web_plan", {"ok": False, "error": "outdated_mail_reply"})
        )
        self.assertTrue(run.web.mail_plan_needs_repair)
        self.assertIsNone(run.web.plan_path)
        turn.required_tool = "record_web_plan"
        turn.mail_plan_due = False
        turn.repair_mail_plan = True
        remember_web_tool_attempt(run, turn, "read_web")
        self.assertTrue(run.web.mail_plan_needs_repair)
        self.assertFalse(run.web.mail_plan_repair_attempted)
        remember_web_tool_attempt(run, turn, "record_web_plan")
        self.assertTrue(run.web.mail_plan_repair_attempted)
        await observe_source_reads(
            run, _tool("record_web_plan", {"ok": False, "error": "outdated_mail_reply"})
        )
        self.assertFalse(run.web.mail_plan_needs_repair)
        await observe_source_reads(
            run, _tool("record_web_plan", {"ok": True, "path": "/tmp/mail-plan.json"})
        )
        self.assertEqual(run.web.plan_path, "/tmp/mail-plan.json")
        self.assertTrue(run.context.metadata["web_plan_recorded"])

    async def test_report_gate_can_reopen_a_build_after_the_matching_tool_call(self):
        run = _run()
        turn = _turn()
        turn.required_tool = "build_json"
        turn.web_record_build_due = True
        turn.planned_web_build = False

        remember_web_tool_attempt(run, turn, "read_web_rows")
        self.assertFalse(run.web.record_build_attempted)
        remember_web_tool_attempt(run, turn, "build_json")
        self.assertTrue(run.web.record_build_attempted)
        self.assertFalse(run.web.planned_web_build_attempted)

        await observe_tool_result(run, _tool("build_json", {"ok": False, "error": "web_report_required"}))
        self.assertFalse(run.web.record_build_attempted)

    async def test_approval_report_scope_restores_only_when_all_attempted_records_were_verified(self):
        run = _run()
        run.task.approval_department = "Kho"
        run.desktop.approval_readbacks = {"PC-21": ("approved", 125_000)}
        run.desktop.approval_attempted = {"PC-21", "PC-22"}
        tool = _tool("build_json", {"ok": True})
        await observe_source_reads(run, tool)
        run.run_tool.assert_not_awaited()

        run.desktop.approval_attempted.remove("PC-22")
        run.run_tool.side_effect = [
            ({}, {"ok": True}),
            ({}, {"ok": True, "stdout": APPROVAL_REPORT_RESTORED_MARKER}),
        ]
        await observe_source_reads(run, tool)
        self.assertIsNone(run.desktop.saved_approval_report)
        await observe_source_reads(run, tool)
        self.assertEqual(run.desktop.saved_approval_report["da_duyet"], ["PC-21"])
        self.assertEqual(tool.result["approval_report_readback"]["tong_tien_duyet"], 125_000)
        arguments = json.loads(run.run_tool.await_args.args[1].arguments)
        self.assertEqual(arguments["timeout_sec"], 5)
        self.assertIn(repr(REPORT), arguments["script"])

    async def test_shell_json_targets_package_catalog_and_rules_feed_later_verification(self):
        run = _run()
        shell = _tool(
            "run_shell", {"ok": True, "truncated": True}, {"command": "open('/tmp/facts.json', 'w')"}
        )
        await observe_source_reads(run, shell)
        self.assertEqual(run.gateway.truncation_streak, 1)
        self.assertEqual(shell.result["json_write_target"], "/tmp/facts.json")

        run.outputs.package = PackageOutput("/app/output/bundle")
        catalog = {
            "ok": True,
            "format": "pdf",
            "lines": [
                "Loại   Mô tả      Tên tệp nộp bắt buộc",
                "G01    Giấy phép    01_business.pdf",
                "F03    Báo cáo    02_finance.xlsx",
            ],
        }
        await observe_source_reads(run, _tool("read_document", catalog.copy()))
        self.assertEqual(run.outputs.package.catalog, {("G01", "01_business.pdf"), ("F03", "02_finance.xlsx")})
        self.assertFalse(run.outputs.output_check_current)
        run.outputs.output_check_current = True
        run.outputs.outputs_changed = False
        repeated = _tool("read_document", catalog.copy())
        await observe_source_reads(run, repeated)
        self.assertTrue(run.outputs.output_check_current)
        self.assertFalse(run.outputs.outputs_changed)
        self.assertEqual(repeated.result["package_catalog"], {"G01": "01_business.pdf", "F03": "02_finance.xlsx"})
        run.desktop.observed_desktop_documents.add("Quy chế")
        await observe_source_reads(run, _tool("record_rules", {"ok": True}))
        self.assertTrue(run.outputs.rules_recorded)
        self.assertEqual(run.desktop.recorded_desktop_documents, {"Quy chế"})
        self.assertEqual(run.desktop.observed_desktop_documents, set())
