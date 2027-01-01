import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from deadline_fixture import ControlledDeadline
from harbor.models.agent.context import AgentContext

from personal_harness.agent.gateway.completion import ModelReply
from personal_harness.agent.output_review import has_verified_outputs
from personal_harness.agent.run_state import (
    GatewayState,
    LoopAction,
    OutputProgress,
    TurnState,
)
from personal_harness.agent.turns.response import handle_completion
from personal_harness.desktop.runtime_state import (
    CorrespondenceEvidence,
    CreditEvidence,
    DesktopEvidence,
)
from personal_harness.documents.runtime_state import DocumentEvidence
from personal_harness.operations.runtime_state import TreeEvidence
from personal_harness.spreadsheets.review import NumericExpansionReview
from personal_harness.tools.output.package import PackageOutput
from personal_harness.web.runtime_state import (
    ReviewedBatches,
    StockEvidence,
    WebEvidence,
)

REPORT = "/app/output/report.json"
OTHER = "/app/output/other.json"
GOOD_CHECK = {"path": REPORT, "status": "ok"}
MISSING_CHECK = {"path": REPORT, "status": "missing"}
IMAGE = "/app/data/receipt.png"
TEXT_REPLY = ModelReply("Đã đối chiếu.", "stop", ())


def _run(remaining_time=200):
    outputs = OutputProgress()
    outputs.expected_outputs = []
    outputs.json_outputs = ()
    outputs.json_requirements = {}
    outputs.output_requirements = {}
    return SimpleNamespace(
        context=SimpleNamespace(metadata={}),
        environment=object(),
        time=ControlledDeadline(remaining_time, clock=Mock(return_value=0)),
        task=SimpleNamespace(
            local_desktop=False,
            customer_correspondence=False,
            remote_json_workflow=False,
            web_task=SimpleNamespace(enabled=False, reconcile_xml=False, service_write=False),
        ),
        gateway=GatewayState(),
        outputs=outputs,
        tree=TreeEvidence(),
        web=WebEvidence(),
        desktop=DesktopEvidence(),
        correspondence=CorrespondenceEvidence(),
        credit=CreditEvidence(),
        documents=DocumentEvidence(),
        batches=ReviewedBatches(),
        stock=StockEvidence(),
        history=SimpleNamespace(messages=[], trajectory={"steps": []}),
    )


def _tool(name, arguments=None, *, call_id=None):
    return SimpleNamespace(
        id=name if call_id is None else call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments or {})),
    )


def _turn(*, remaining=2):
    turn = TurnState(index=1)
    turn.step = {"extra": {}}
    turn.remaining = remaining
    turn.local_build = False
    turn.credit_request_for = None
    turn.required_tool = None
    turn.mail_plan_due = False
    turn.repair_mail_plan = False
    turn.web_record_build_due = False
    turn.planned_web_build = False
    turn.transcribe_now = False
    turn.document_visual_review = False
    turn.resolve_payers = False
    turn.pending_payers = ()
    turn.refine_payers = ()
    turn.refine_reasons = ()
    turn.read_reasons = False
    turn.pending_reasons = ()
    turn.crop_candidates = []
    turn.correspondence_report_due = False
    turn.stock_adjustments_without_ack = False
    return turn


class ModelResponseTests(IsolatedAsyncioTestCase):
    async def test_ambiguous_tool_ids_reject_the_entire_reply_before_dispatch(self):
        for call_id, remaining, expected in (("same", 2, LoopAction.CONTINUE), ("", 0, LoopAction.BREAK)):
            with self.subTest(call_id=call_id), TemporaryDirectory() as directory:
                run = _run()
                run.gateway.api_key = "fixture-key"
                run.context = AgentContext(metadata={})
                run.history.path = Path(directory) / "trajectory.json"
                turn = _turn(remaining=remaining)
                reply = ModelReply("", "tool_calls", (
                    _tool("run_shell", call_id=call_id), _tool("write_outputs", call_id=call_id),
                ))
                run.history.trajectory["steps"].append(turn.step)

                self.assertIs(await handle_completion(run, turn, reply), expected)

                self.assertEqual(turn.calls, [])
                self.assertEqual(run.history.messages, [])
                trace = json.loads(run.history.path.read_text(encoding="utf-8"))
                self.assertEqual(trace["steps"][0]["extra"]["tool_calls_rejected"], {
                    "reason": "invalid_call_ids", "count": 2,
                })
                if remaining:
                    self.assertIn("chưa chạy", run.gateway.pending_reminder)
                else:
                    self.assertEqual(run.context.metadata["stop_reason"], "incomplete_response")

    async def test_truncation_switches_to_short_web_execution_at_reserve_and_stops_after_retry(self):
        run = _run(190)
        run.task.web_task.enabled = run.task.web_task.service_write = True
        turn = _turn()
        reply = ModelReply("", "length", (_tool("submit_web_form"),))
        turn.local_build = True
        turn.transcribe_now = True

        self.assertIs(await handle_completion(run, turn, reply), LoopAction.CONTINUE)
        self.assertTrue(run.gateway.local_execution_without_reasoning)
        self.assertTrue(run.gateway.web_execution_without_reasoning)
        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertEqual(turn.calls, [])
        self.assertEqual(run.history.messages, [])
        self.assertIs(await handle_completion(run, turn, reply), LoopAction.BREAK)
        self.assertEqual(run.context.metadata["stop_reason"], "incomplete_response")
        run.time.clock.assert_called_once()

    async def test_incomplete_credit_response_keeps_the_calculation_pending(self):
        run = _run()
        run.credit.calculation_for = "KH-21"
        run.credit.calculation_attempts = 2
        turn = _turn()
        reply = ModelReply("", "length", (_tool("check_credit_ledger"),))
        turn.credit_request_for = "KH-21"
        self.assertIs(await handle_completion(run, turn, reply), LoopAction.CONTINUE)
        self.assertTrue(run.gateway.recovering_length)
        self.assertEqual(run.credit.calculation_for, "KH-21")
        self.assertEqual(run.credit.calculation_attempts, 2)
        run.time.clock.assert_not_called()

    async def test_workbook_review_requires_a_complete_valid_call_before_retry_or_dispatch(self):
        plan = {"target_sheet": "Report"}
        for finish, arguments in (
            ("length", {"numeric_expansion": {"keep_notes": ["note"], "exclude_notes": []}}),
            ("stop", {"numeric_expansion": {"keep_notes": ["unknown"], "exclude_notes": []}}),
            ("stop", {"numeric_expansion": {"keep_notes": ["note"], "exclude_notes": ["note"]}}),
            ("stop", {"numeric_expansion": {"keep_notes": [], "exclude_notes": ["note"], "target_sheet": "Source"}}),
            ("stop", {"numeric_expansion": {"keep_notes": [], "exclude_notes": ["note"]}, "timeout_sec": True}),
        ):
            with self.subTest(finish=finish, arguments=arguments):
                run = _run()
                run.outputs.expansion_review = NumericExpansionReview(plan, ("note",))
                run.outputs.expected_outputs = ["/app/output/report.xlsx"]
                run.outputs.output_check_current = True
                run.context.metadata["output_checks"] = [{
                    "path": run.outputs.expected_outputs[0], "status": "ok", "workbook_values_verified": True,
                }]
                turn = _turn()
                reply = ModelReply("", finish, (_tool("write_outputs", arguments),))
                self.assertIs(await handle_completion(run, turn, reply), LoopAction.BREAK)
                self.assertEqual(run.context.metadata["stop_reason"], "workbook_values_verified")
                self.assertEqual(run.context.metadata["numeric_expansion_review"], "incomplete")
                self.assertIsNone(run.outputs.expansion_review)

        run = _run()
        run.outputs.expansion_review = NumericExpansionReview(plan, ("note",))
        turn = _turn()
        writer = _tool("write_outputs", {"numeric_expansion": {"keep_notes": ["note"], "exclude_notes": []}})
        self.assertIsNone(await handle_completion(run, turn, ModelReply("", "tool_calls", (writer,))))
        self.assertEqual(turn.reviewed_expansion_arguments, {
            "numeric_expansion": {**plan, "keep_notes": ["note"], "exclude_notes": []},
        })

    async def test_unrelated_tool_reply_preserves_pending_reviews_and_clears_gateway_recovery(self):
        run = _run()
        run.gateway.recovering_length = run.gateway.recovering_timeout = True
        run.gateway.timed_out_models.add("v-flash")
        run.web.mail_plan_needs_repair = True
        run.credit.calculation_attempts = 3
        run.credit.calculation_for = "KH-21"
        call = _tool("check_credit_ledger")
        turn = _turn()
        reply = ModelReply("", "tool_calls", (call, SimpleNamespace(type="custom")))
        turn.required_tool = "record_web_plan"
        turn.repair_mail_plan = turn.mail_plan_due = True
        turn.credit_request_for = "KH-21"
        turn.transcribe_now = turn.read_reasons = turn.resolve_payers = True
        turn.pending_payers = turn.pending_reasons = (IMAGE,)
        turn.refine_payers = turn.refine_reasons = (IMAGE,)

        self.assertIsNone(await handle_completion(run, turn, reply))
        self.assertEqual(turn.calls, [call])
        self.assertFalse(
            run.gateway.recovering_length or run.gateway.recovering_timeout or run.gateway.timed_out_models
        )
        self.assertFalse(run.web.mail_plan_attempted)
        self.assertTrue(run.web.mail_plan_needs_repair)
        self.assertIsNone(run.credit.calculation_for)
        self.assertEqual(run.credit.calculation_attempts, 0)
        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertFalse(run.documents.receipt_review_attempted)
        self.assertFalse(run.documents.receipt_refinement_attempted)
        self.assertFalse(run.documents.receipt_reason_crop_attempted)
        self.assertFalse(run.documents.receipt_reason_attempted)


class NoToolResponseTests(IsolatedAsyncioTestCase):
    async def test_pending_configuration_and_visual_review_take_priority_over_output_check(self):
        run = _run()
        run.tree.config_pending = [{"path": "/app/output/settings.env"}]
        run.outputs.expected_outputs = [REPORT]
        run.documents.disputed_payers = {IMAGE: {}, "/tmp/another.png": {}}
        turn = _turn()
        turn.resolve_payers = True
        turn.pending_payers = (IMAGE,)
        turn.required_tool = "record_image_text"
        with patch("personal_harness.agent.output_review.check_outputs") as inspect:
            self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
            self.assertTrue(run.tree.config_review_retried)
            self.assertIn("settings.env", run.gateway.pending_reminder)
            self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
        inspect.assert_not_awaited()

    async def test_text_reply_keeps_a_requested_transcription_pending(self):
        run = _run()
        turn = _turn()
        turn.required_tool = "record_image_text"
        turn.transcribe_now = True

        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)

        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertEqual(turn.calls, [])

    async def test_unavailable_crop_tool_does_not_prevent_reviewing_existing_outputs(self):
        run = _run()
        run.outputs.expected_outputs = [REPORT]
        run.outputs.output_check_current = run.outputs.output_review_used = True
        run.context.metadata["output_checks"] = [GOOD_CHECK]
        turn = _turn()
        turn.crop_candidates = [(IMAGE, 1, ())]

        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.BREAK)

        self.assertEqual(run.context.metadata["stop_reason"], "model_finished")

    async def test_output_inspection_precedes_repair_and_correspondence_readback(self):
        run = _run()
        run.outputs.expected_outputs = [REPORT]
        run.task.customer_correspondence = True
        run.correspondence.inbox = {"a": {"record": "ML-73"}}
        turn = _turn()
        with (
            patch(
                "personal_harness.agent.output_review.check_outputs",
                return_value=[MISSING_CHECK],
            ) as inspect,
            patch("personal_harness.agent.trajectory.persist_trajectory") as persist,
        ):
            self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
            self.assertTrue(run.outputs.output_repair_used)
            self.assertFalse(run.correspondence.resume_requested)
            self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
            self.assertTrue(run.correspondence.resume_requested)
        inspect.assert_awaited_once_with(run.environment, [REPORT], {})
        persist.assert_called_once_with(run)
        self.assertEqual(run.history.messages, [{"role": "assistant", "content": turn.content}])
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.BREAK)
        self.assertEqual(run.context.metadata["stop_reason"], "output_incomplete")

    async def test_stock_readback_is_bounded_and_credit_and_desktop_take_priority(self):
        run = _run(46)
        run.task.remote_json_workflow = True
        run.credit.pending_orders["OR-31"] = {}
        run.desktop.progress["PC-31"] = {"to_do": "Xem trạng thái"}
        turn = _turn()
        turn.stock_adjustments_without_ack = True
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
        self.assertTrue(run.credit.resume_requested)
        self.assertFalse(run.desktop.pending_review_used)
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
        self.assertTrue(run.desktop.pending_review_used)
        self.assertFalse(run.stock.resume_requested)
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
        self.assertTrue(run.stock.resume_requested)
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.BREAK)

    async def test_missing_partial_or_unavailable_checks_cannot_trigger_web_readback(self):
        for checks in (None, [], [GOOD_CHECK], [GOOD_CHECK, {"path": OTHER, "status": "check_unavailable"}]):
            with self.subTest(checks=checks):
                run = _run()
                turn = _turn()
                run.outputs.expected_outputs = [REPORT]
                run.outputs.json_outputs = (REPORT,)
                run.outputs.json_requirements = {REPORT: {"listing_scope": {}}}
                run.outputs.package = PackageOutput(OTHER, catalog={("R1", "output.json")})
                run.outputs.output_check_current = True
                if checks is not None:
                    run.context.metadata["output_checks"] = checks
                run.web.helper = "/tmp/web-fixture"
                run.web.record_batches["/tmp/batch.json"] = {}
                run.task.web_task.reconcile_xml = run.task.web_task.service_write = True

                self.assertFalse(has_verified_outputs(run))
                self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.BREAK)
                self.assertFalse(run.web.readback_retry_used)

    async def test_unavailable_output_check_is_reported_without_requesting_a_rewrite(self):
        run = _run()
        run.outputs.expected_outputs = [REPORT]
        run.environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout='[]')))

        with patch("personal_harness.agent.trajectory.persist_trajectory"):
            self.assertIs(await handle_completion(run, _turn(), TEXT_REPLY), LoopAction.BREAK)

        self.assertEqual(run.context.metadata["stop_reason"], "output_unverified")
        self.assertEqual(run.context.metadata["output_checks"], [{"path": REPORT, "status": "check_unavailable"}])
        self.assertFalse(run.outputs.output_repair_used)

    def test_verified_files_do_not_cover_an_unchecked_declared_package(self):
        run = _run()
        run.outputs.expected_outputs = [REPORT]
        run.outputs.package = PackageOutput(OTHER, catalog={("R1", "report.pdf")})
        run.outputs.output_check_current = True
        run.context.metadata["output_checks"] = [GOOD_CHECK]

        self.assertFalse(has_verified_outputs(run))

        run.context.metadata["output_checks"].append({"path": OTHER, "status": "ok"})
        self.assertTrue(has_verified_outputs(run))

    async def test_verified_web_report_prompts_for_readback_once(self):
        run = _run(131)
        run.outputs.expected_outputs = [REPORT]
        run.outputs.json_outputs = (REPORT,)
        run.outputs.json_requirements = {REPORT: {"listing_scope": {}}}
        run.outputs.output_check_current = True
        run.outputs.output_review_used = True
        run.context.metadata["output_checks"] = [GOOD_CHECK]
        run.web.helper = "/tmp/web-fixture"
        run.web.record_batches["/tmp/batch.json"] = {}
        run.web.state_update_attempted = True
        turn = _turn()
        run.task.web_task.reconcile_xml = run.task.web_task.service_write = True

        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.CONTINUE)
        self.assertTrue(run.web.readback_retry_used)
        self.assertFalse(run.web.state_update_attempted)
        self.assertIn("verified_records", run.gateway.pending_reminder)
        self.assertIs(await handle_completion(run, turn, TEXT_REPLY), LoopAction.BREAK)
        self.assertEqual(len(run.history.messages), 1)
