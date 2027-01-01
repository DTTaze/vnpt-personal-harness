import ast
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from personal_harness.agent.run_state import RunState, ToolState, TurnState
from personal_harness.agent.tool_calls.dispatch import execute_tool
from personal_harness.agent.tool_calls.request import prepare_tool_request
from personal_harness.desktop.workflows.correspondence.observation import (
    observe_correspondence,
)
from personal_harness.operations.skills import VerifiedPlan
from personal_harness.operations.tree.archive_manifest import ArchiveManifest
from personal_harness.tools.context import WebWriteGate
from personal_harness.tools.runtime import run_tool
from personal_harness.web.evidence.read_observation import observe_web_read

REPORT = "/app/output/report.json"
INBOX = {"result": {"inbox_batch": {"count": 2}}}
LISTINGS = {"/tmp/pages.json": {"count": 2}}


def observed_run(tool_runner):
    run = RunState(
        None, "", SimpleNamespace(exec=AsyncMock()), SimpleNamespace(metadata={}), tool_runner, None
    )
    run.outputs.expected_outputs = [REPORT]
    run.outputs.json_outputs = (REPORT,)
    run.outputs.json_requirements = {}
    run.outputs.output_requirements = {}
    run.outputs.output_check_current = True
    run.task.remote_desktop = None
    run.task.remote_json_workflow = False
    run.task.local_desktop = False
    run.task.credit_review = False
    run.task.excluded_tools = set()
    run.task.document_task = SimpleNamespace(enabled=False, handwritten=False, retail_receipts=False)
    run.task.web_task = SimpleNamespace(
        visual_marks=False,
        attachment_rows=False,
        delivery_receipts=False,
        reconcile_xml=False,
        service_write=False,
        mail_labels=(),
        mail_plan_day=None,
    )
    run.desktop.x11_decision_panel = None
    run.desktop.x11_reject_marks = []
    run.desktop.x11_document_field = None
    run.stock.write_scope = None
    run.web.inbox_day = None
    run.web.prefetched_inbox = INBOX.copy()
    run.web.page_batches = LISTINGS.copy()
    return run


def dispatch_turn(*, plan_required=False):
    turn = TurnState(1)
    turn.verified_outputs = False
    turn.structured_stock_due = False
    turn.structured_correspondence_tool = None
    turn.reviewing_expansion = False
    turn.web_plan_required = plan_required
    turn.review_image_paths = ()
    turn.local_build = False
    turn.images = []
    return turn


def model_tool(name, arguments):
    function = SimpleNamespace(name=name, arguments=json.dumps(arguments))
    return ToolState(call=SimpleNamespace(id="call-1", function=function), assistant_call={})


def correspondence_run(writer):
    run = observed_run(writer)
    run.instruction = (
        "- `Kết quả cập nhật: ACCEPT | DENY`\n"
        "- `Mã khách hàng: <mã hồ sơ>`\n"
        "- `Mã lý do: KHONG | INVALID`\n"
        "- `Địa chỉ mới: <địa chỉ>`"
    )
    run.task.customer_correspondence = True
    run.correspondence.tickets["TK-12"] = {"customer": "AC-22", "registration": "0112345678"}
    run.correspondence.inbox["AC-22"] = {"record": "ML-12", "sender": "x@example.test"}
    run.correspondence.frames["ML-12"] = {"certificate_seen": True}
    turn = dispatch_turn()
    turn.structured_correspondence_tool = {"function": {"name": "build_json"}}
    return run, turn


class ToolDispatchTests(IsolatedAsyncioTestCase):
    async def test_correspondence_only_replaces_the_reply_plan_and_draft_after_publication(self):
        for result in ({"ok": False, "error": "write_failed"}, {"ok": "ok"}, {"ok": True}):
            with self.subTest(result=result):
                writer = AsyncMock(return_value=({}, {**result}))
                run, turn = correspondence_run(writer)
                original = {"ML-12": ["x@example.test", "Hồ sơ", "ML-12", "Địa chỉ mới: Địa chỉ cũ"]}
                run.correspondence.plan = original
                run.correspondence.draft = "ML-12"
                arguments = {"cases": [{"customer": "AC-22", "ket_qua": "ACCEPT", "dia_chi_moi": "Phố Huế"}]}
                tool = model_tool("build_json", arguments)
                prepare_tool_request(run, turn, tool)

                await execute_tool(run, turn, tool)
                await observe_correspondence(run, tool)

                operation = writer.await_args.args[1]
                program = ast.parse(json.loads(operation.arguments)["script"])
                report = ast.literal_eval(program.body[0].value)
                self.assertEqual(tool.arguments, arguments)
                self.assertEqual(writer.await_args.kwargs["json_outputs"], (REPORT,))
                self.assertEqual(report["khach_hang"]["AC-22"]["dia_chi_moi"], "Phố Huế")
                if result["ok"] is True:
                    self.assertIsNotNone(tool.published_correspondence_plan)
                    self.assertIn("Phố Huế", run.correspondence.plan["ML-12"][3])
                    self.assertIsNone(run.correspondence.draft)
                    self.assertEqual(run.correspondence.accepted, {"TK-12"})
                else:
                    self.assertIsNone(tool.published_correspondence_plan)
                    self.assertIs(run.correspondence.plan, original)
                    self.assertEqual(run.correspondence.draft, "ML-12")

    async def test_correspondence_rejects_missing_targets_invalid_cases_and_rewrites_after_sending(self):
        valid = {"cases": [{"customer": "AC-22", "ket_qua": "DENY", "reason_code": "INVALID"}]}
        long_address = {"cases": [{"customer": "AC-22", "ket_qua": "ACCEPT", "dia_chi_moi": "ạ" * 501}]}
        for arguments, paths, sent in ((valid, (), False), (long_address, (REPORT,), False), (valid, (REPORT,), True)):
            with self.subTest(paths=paths, sent=sent):
                writer = AsyncMock()
                run, turn = correspondence_run(writer)
                run.outputs.json_outputs = paths
                if sent:
                    run.correspondence.send_attempts.add("ML-12")
                tool = model_tool("build_json", arguments)
                prepare_tool_request(run, turn, tool)

                await execute_tool(run, turn, tool)

                self.assertEqual(tool.result["error"], "invalid_correspondence_report")
                self.assertIsNone(tool.published_correspondence_plan)
                writer.assert_not_awaited()

    async def test_transcription_requires_observed_tree_and_retail_sources(self):
        source = '/app/source.png'
        arguments = {'sources': [{'path': source, 'text': 'Mã 0004'}]}
        saved = SimpleNamespace(
            return_code=0, stdout='{"ok":true,"path":"/tmp/image-text-test.json"}', stderr='',
        )
        for workflow in ('tree', 'retail'):
            for observed in (False, True):
                with self.subTest(workflow=workflow, observed=observed):
                    run = observed_run(run_tool)
                    run.environment.exec.return_value = saved
                    if workflow == 'tree':
                        run.tree.config_source = '/app/input.conf'
                        if observed:
                            run.tree.contact_sheets['/tmp/sheet.png'] = [(source, 1)]
                            run.tree.remember_image_source('/tmp/sheet.png')
                    else:
                        run.task.document_task.retail_receipts = True
                        if observed:
                            run.documents.read_retail_images.add(source)
                    turn = dispatch_turn()
                    tool = model_tool('record_image_text', arguments)

                    prepare_tool_request(run, turn, tool)
                    await execute_tool(run, turn, tool)

                    self.assertEqual(tool.result['ok'], observed)
                    if observed:
                        run.environment.exec.assert_awaited_once()
                    else:
                        self.assertEqual(tool.result['error'], 'unobserved_source')
                        run.environment.exec.assert_not_awaited()

    async def test_tree_writer_restrictions_match_the_current_review_window(self):
        for writer, index, saved, allowed in (
            ("select_versions", 5, False, False),
            ("select_versions", 6, False, True),
            ("restore_layers", 6, False, True),
            ("restore_layers", 6, True, False),
        ):
            with self.subTest(writer=writer, index=index, saved=saved):
                runner = AsyncMock(return_value=({}, {"ok": True}))
                run = observed_run(runner)
                run.tree.plan_writer = writer
                run.tree.plan_saved = saved
                if writer == "restore_layers":
                    run.tree.archive_manifest = ArchiveManifest("/app/source/manifest.csv", [], [], {})
                else:
                    run.tree.version_groups = "duplicates"
                turn = dispatch_turn()
                turn.index = index
                tool = model_tool("run_shell", {"command": "echo diagnostic"})

                prepare_tool_request(run, turn, tool)
                await execute_tool(run, turn, tool)

                self.assertEqual(tool.result["ok"], allowed)
                if allowed:
                    runner.assert_awaited_once()
                else:
                    runner.assert_not_awaited()
                    self.assertIn(writer, tool.result["message"])

    async def test_rejected_tree_write_preserves_saved_web_reads(self):
        runner = AsyncMock()
        run = observed_run(runner)
        run.tree.protected_plan = VerifiedPlan("save_copies", {})
        turn = dispatch_turn()
        tool = model_tool("submit_web_json", {"url": "https://example.test/save", "body": {"done": True}})

        prepare_tool_request(run, turn, tool)
        await execute_tool(run, turn, tool)

        self.assertEqual(tool.result["error"], "verified_plan_protected")
        self.assertEqual(run.web.prefetched_inbox, INBOX)
        self.assertEqual(run.web.page_batches, LISTINGS)
        runner.assert_not_awaited()

    async def test_report_and_plan_gates_preserve_saved_reads(self):
        for plan_required, report_required, gate in (
            (False, True, WebWriteGate.REPORT_REQUIRED),
            (True, False, WebWriteGate.PLAN_REQUIRED),
            (True, True, WebWriteGate.REPORT_REQUIRED),
        ):
            with self.subTest(gate=gate, plan_required=plan_required):
                run = observed_run(run_tool)
                turn = dispatch_turn(plan_required=plan_required)
                if report_required:
                    run.task.web_task.reconcile_xml = run.task.web_task.service_write = True
                    run.outputs.json_requirements = {REPORT: {"listing_scope": {}}}
                tool = model_tool("submit_web_json", {"url": "https://example.test/save", "body": {}})

                prepare_tool_request(run, turn, tool)
                await execute_tool(run, turn, tool)

                self.assertEqual(tool.result["error"], gate.value)
                self.assertEqual(run.web.prefetched_inbox, INBOX)
                self.assertEqual(run.web.page_batches, LISTINGS)
                run.environment.exec.assert_not_awaited()

    async def test_listing_learned_by_a_read_gates_a_write_in_the_same_turn(self):
        run = observed_run(run_tool)
        run.instruction = "Duyệt hồ sơ đang chờ duyệt của **Kho**."
        run.task.web_task.reconcile_xml = run.task.web_task.enabled = run.task.web_task.service_write = True
        shape = {"container_key": "records", "key_prefix": "RE-"}
        run.outputs.json_requirements = {REPORT: shape}
        turn = dispatch_turn()
        reading = model_tool("read_web_rows", {})
        reading.arguments = {}
        reading.result = {
            "ok": True,
            "helper_dir": "/tmp/web",
            "pages": [{
                "url": "https://example.test/list",
                "data_path": "/tmp/list.json",
                "tables": [{"index": 0, "headers": ["Bộ phận", "Tình trạng"], "sample_rows": [["RE-12", "Kho"]]}],
            }],
        }

        await observe_web_read(run, reading)
        writing = model_tool("submit_web_json", {"url": "https://example.test/save", "body": {}})
        prepare_tool_request(run, turn, writing)
        await execute_tool(run, turn, writing)

        self.assertEqual(shape["listing_scope"]["scope_value"], "kho")
        self.assertEqual(writing.result["error"], WebWriteGate.REPORT_REQUIRED.value)
        run.environment.exec.assert_not_awaited()

    async def test_a_new_invoice_index_invalidates_a_verified_report_before_the_next_write(self):
        run = observed_run(run_tool)
        run.task.web_task.reconcile_xml = run.task.web_task.enabled = run.task.web_task.service_write = True
        prior, new = "/tmp/old-invoices.json", "/tmp/new-invoices.json"
        shape = {"listing_scope": {}, "dated_references": {}, "invoice_indexes": (prior,)}
        run.outputs.json_requirements = {REPORT: shape}
        run.web.record_batches[prior] = {"invoices": True}
        turn = dispatch_turn()
        turn.verified_outputs = True
        reading = model_tool("read_web_rows", {})
        reading.arguments = {}
        reading.result = {
            "ok": True,
            "helper_dir": "/tmp/web",
            "batch_index": {"path": new, "count": 1},
            "pages": [{
                "url": "https://example.test/invoice",
                "attachments": [{"file_path": "/tmp/invoice.xml", "invoice": {"number": "INV-12"}}],
            }],
        }

        await observe_web_read(run, reading)
        writing = model_tool("submit_web_json", {"url": "https://example.test/save", "body": {}})
        prepare_tool_request(run, turn, writing)
        await execute_tool(run, turn, writing)

        self.assertEqual(shape["invoice_indexes"], (prior, new))
        self.assertEqual(writing.result["error"], WebWriteGate.REPORT_REQUIRED.value)
        run.environment.exec.assert_not_awaited()

        run.run_tool = AsyncMock(return_value=({}, {"ok": True}))
        report = model_tool("build_json", {"script": "result = {}"})
        prepare_tool_request(run, turn, report)
        await execute_tool(run, turn, report)

        sources = run.run_tool.await_args.kwargs["tool_context"].web.writes.reconciliation_sources
        self.assertEqual(sources["invoice_batches"], (prior, new))

    async def test_dispatched_web_write_expires_cached_listings_before_execution(self):
        runner = AsyncMock(return_value=({}, {"ok": False, "error": "timeout"}))
        run = observed_run(runner)
        turn = dispatch_turn()
        tool = model_tool("submit_web_json", {"url": "https://example.test/save", "body": {}})

        prepare_tool_request(run, turn, tool)
        await execute_tool(run, turn, tool)

        runner.assert_awaited_once()
        context = runner.await_args.kwargs["tool_context"].web
        self.assertIsNone(context.prefetched_batch)
        self.assertEqual(context.observed_batches, {})
        self.assertIsNone(run.web.prefetched_inbox)
        self.assertEqual(run.web.page_batches, {})

    async def test_document_batch_counts_images_independently_of_captions(self):
        for image_count, caption_count in ((3, 6), (4, 0)):
            with self.subTest(image_count=image_count):
                runner = AsyncMock(return_value=({}, {"ok": True}))
                run = observed_run(runner)
                run.task.document_task.enabled = True
                turn = dispatch_turn()
                turn.images = [
                    *({"type": "image_url"} for _ in range(image_count)),
                    *({"type": "text"} for _ in range(caption_count)),
                ]
                tool = model_tool("view_image", {"path": "/app/input/receipt.png"})

                prepare_tool_request(run, turn, tool)
                await execute_tool(run, turn, tool)

                if image_count == 4:
                    self.assertEqual(tool.result["error"], "image_batch_limit")
                    runner.assert_not_awaited()
                else:
                    self.assertTrue(tool.result["ok"])
                    runner.assert_awaited_once()
