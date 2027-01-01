import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import LoopAction, OutputProgress, TurnState
from personal_harness.agent.turns.planning import plan_turn
from personal_harness.operations.runtime_state import TreeEvidence
from personal_harness.web.evidence.reconciliation import requires_reconciliation_report
from personal_harness.web.evidence.reconciliation_sources import ReconciliationSources
from personal_harness.web.runtime_state import StockEvidence, WebEvidence

REPORT = "/app/output/report.json"
INVOICE_BATCH = "/tmp/invoices.json"
STOCK_BATCH = "/tmp/stock.json"
ORDER_INDEX = "/tmp/orders.json"


def planning_run(seconds, **web_options):
    outputs = OutputProgress()
    outputs.json_outputs = (REPORT,)
    outputs.expected_outputs = [REPORT]
    outputs.output_requirements = {}
    outputs.json_requirements = {}
    outputs.output_check_current = True
    web = WebEvidence()
    web_task = SimpleNamespace(
        **{
            "enabled": False,
            "reconcile_xml": False,
            "service_write": False,
            "stock_count": False,
            "stock_count_window": None,
            "record_batch": False,
            "verify_plan": False,
            "mail_plan_day": None,
            **web_options,
        }
    )
    return SimpleNamespace(
        agent=SimpleNamespace(max_turns=16),
        environment=object(),
        time=ControlledDeadline(seconds, clock=Mock(return_value=0)),
        outputs=outputs,
        stock=StockEvidence(),
        tree=TreeEvidence(),
        web=web,
        task=SimpleNamespace(
            web_task=web_task,
            document_task=SimpleNamespace(enabled=False),
            tree_workflow=False,
            desktop=False,
            planned_keys=(),
        ),
        history=SimpleNamespace(
            batch_write_confirmed=False,
            batch_report_requested=False,
            repeat_blocked=False,
            path=None,
            trajectory={"steps": []},
        ),
        context=SimpleNamespace(metadata={"output_checks": [{"path": REPORT, "status": "ok"}]}),
        quotations=SimpleNamespace(reply_verified=False),
        documents=SimpleNamespace(image_observed=False),
        gateway=SimpleNamespace(api_key="mock", recovering_length=False),
    )


class TurnPlanningTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_batch_metadata_does_not_block_a_turn_without_ready_sources(self):
        run = planning_run(200, enabled=True, service_write=True, reconcile_xml=True)
        run.outputs.json_requirements[REPORT] = {"dated_references": {}, "listing_scope": {}}
        run.context.metadata["output_checks"] = [{"path": REPORT, "status": "missing_file"}]
        run.web.reconciliation.observe_order_index({"index_path": ORDER_INDEX})
        run.web.record_batches = {INVOICE_BATCH: {"invoices": True, "xml_attachments": True}}
        turn = TurnState(1)

        with patch("personal_harness.agent.output_review.check_outputs", return_value=[
            {"path": REPORT, "status": "missing_file"},
        ]), patch("personal_harness.agent.trajectory.persist_trajectory"):
            self.assertIsNone(await plan_turn(run, turn))

        self.assertFalse(turn.reconciliation_rules_due)
        self.assertFalse(turn.web_record_build_due)
        self.assertEqual(run.outputs.single_json_shape["invoice_indexes"], (INVOICE_BATCH,))

    async def test_new_invoice_batch_invalidates_an_earlier_output_check_before_planning_write(self):
        run = planning_run(300, enabled=True, service_write=True, reconcile_xml=True)
        shape = {"listing_scope": {}, "dated_references": {}}
        run.outputs.json_requirements[REPORT] = shape
        run.web.record_batches[INVOICE_BATCH] = {"invoices": True, "fields": [], "table_headers": []}
        turn = TurnState(1)
        issues = [{"path": REPORT, "status": "missing_observed_records"}]

        async def inspect(environment, paths, requirements):
            self.assertIs(environment, run.environment)
            self.assertEqual(paths, [REPORT])
            self.assertEqual(requirements, {})
            self.assertEqual(shape["invoice_indexes"], (INVOICE_BATCH,))
            self.assertFalse(run.outputs.output_check_current)
            return issues

        with (
            patch("personal_harness.agent.output_review.check_outputs", side_effect=inspect) as check,
            patch("personal_harness.agent.trajectory.persist_trajectory") as trace,
        ):
            action = await plan_turn(run, turn)

        self.assertIsNone(action)
        check.assert_awaited_once()
        trace.assert_called_once_with(run)
        self.assertEqual(run.outputs.output_issues, issues)
        self.assertFalse(run.outputs.outputs_changed)
        self.assertFalse(turn.verified_outputs)
        self.assertTrue(requires_reconciliation_report(run))
        self.assertTrue(turn.reconciliation_repair)

    async def test_time_reserve_only_stops_a_turn_with_verified_outputs(self):
        for seconds, status, expected in (
            (15, "ok", LoopAction.BREAK),
            (16, "ok", None),
            (15, "missing_file", None),
        ):
            with self.subTest(seconds=seconds, status=status):
                run = planning_run(seconds)
                run.context.metadata["output_checks"] = [{"path": REPORT, "status": status}]

                self.assertIs(await plan_turn(run, TurnState(1)), expected)

                self.assertEqual(run.context.metadata.get("stop_reason"), "time_budget" if expected else None)
                run.time.synchronize.assert_called_once()

    async def test_tree_write_uses_time_remaining_after_checking_outputs(self):
        for elapsed, write_due in ((9.5, False), (10, True), (10.5, True)):
            with self.subTest(elapsed=elapsed):
                run = planning_run(140)
                run.task.tree_workflow = True
                run.outputs.note_output_change()
                turn = TurnState(6)

                async def inspect(*args, clock=run.time.clock, finished_at=elapsed):
                    clock.return_value = finished_at
                    return [{"path": REPORT, "status": "missing_file"}]

                with (
                    patch("personal_harness.agent.output_review.check_outputs", side_effect=inspect),
                    patch("personal_harness.agent.trajectory.persist_trajectory"),
                ):
                    self.assertIsNone(await plan_turn(run, turn))

                self.assertEqual(turn.write_due, write_due)
                self.assertEqual(turn.planned_seconds_left, int(140 - elapsed))
                self.assertEqual(run.time.synchronize.call_count, 2)

    async def test_mail_plan_respects_wall_time_and_remaining_turns(self):
        for seconds, index, blocked, due in (
            (225, 12, False, True),
            (226, 12, False, False),
            (226, 12, True, True),
            (130, 12, True, False),
            (131, 12, True, True),
            (225, 13, False, False),
        ):
            with self.subTest(seconds=seconds, index=index, blocked=blocked):
                run = planning_run(
                    seconds, enabled=True, service_write=True, verify_plan=True, mail_plan_day="2026-08-05"
                )
                run.web.prefetched_inbox = {"result": {}}
                run.web.write_blocked_by_plan = blocked
                turn = TurnState(index)

                await plan_turn(run, turn)

                self.assertEqual(turn.mail_plan_due, due)

    async def test_reconciliation_rules_require_a_complete_stock_listing(self):
        for complete, full_listing, due in ((True, True, True), (False, True, False), (True, False, False)):
            with self.subTest(complete=complete, full_listing=full_listing):
                run = planning_run(300, enabled=True, service_write=True, reconcile_xml=True)
                run.outputs.json_requirements[REPORT] = {
                    "listing_scope": {},
                    "dated_references": {},
                    "invoice_indexes": (INVOICE_BATCH,),
                    "entry_integers": ("amount",),
                    "root_lists": ("records",),
                }
                run.context.metadata["output_checks"] = [{"path": REPORT, "status": "missing_file"}]
                run.web.reconciliation.observe_order_index({"index_path": ORDER_INDEX})
                run.web.record_batches = {
                    INVOICE_BATCH: {
                        "invoices": True,
                        "xml_attachments": True,
                        "fields": [],
                        "table_headers": [],
                    },
                    STOCK_BATCH: {
                        "fields": ["Chứng từ"],
                        "table_headers": [["Mã hàng", "Số lượng"]],
                        "complete": complete,
                        "full_listing": full_listing,
                    },
                }
                turn = TurnState(1)

                await plan_turn(run, turn)

                sources = ReconciliationSources.from_observations(run.web.reconciliation, run.web.record_batches)
                self.assertEqual(sources.stock_batches, (STOCK_BATCH,))
                self.assertEqual(sources.has_complete_stock_listing, due)
                self.assertEqual(turn.reconciliation_rules_due, due)
