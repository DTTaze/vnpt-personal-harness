import json
import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from deadline_fixture import ControlledDeadline
from harbor.models.agent.context import AgentContext

from personal_harness.agent.final_outputs import finalize_outputs
from personal_harness.agent.run_state import OutputProgress
from personal_harness.desktop.workflows.credit.decisions import (
    CREDIT_REPORT_REVIEW_MARKER,
)
from personal_harness.tools.output.package import PackageOutput

REPORT = "/app/output/report.json"
RECEIPTS = "/app/output/receipts.csv"
STOCK_BASIS = "/tmp/deltas.json"


def finalization_run(seconds, directory):
    outputs = OutputProgress()
    outputs.expected_outputs = [RECEIPTS, REPORT]
    outputs.json_outputs = (REPORT,)
    outputs.json_requirements = {REPORT: ("records",)}
    outputs.output_requirements = {REPORT: {"root_keys": ("records",)}}
    outputs.output_check_current = True
    return SimpleNamespace(
        delivery=SimpleNamespace(
            report_script=Mock(return_value="result = {}"), saved_delivery_receipts={"receipt": 1}
        ),
        history=SimpleNamespace(trajectory={"steps": []}, path=Path(directory) / "trajectory.json"),
        gateway=SimpleNamespace(api_key="fixture-log-key"),
        outputs=outputs,
        time=ControlledDeadline(seconds, clock=lambda: 0),
        stock=SimpleNamespace(basis_path=STOCK_BASIS),
        context=AgentContext(metadata={}),
        task=SimpleNamespace(web_task=SimpleNamespace(delivery_receipts=True), verified_credit_report=True),
        web=SimpleNamespace(helper="/tmp/web"),
        credit=SimpleNamespace(
            pending_orders={"ORD-01": {"ordered_at": "2026-08-01T12:00"}},
            saved_decisions={"ORD-01": ("approved", None)},
        ),
        documents=SimpleNamespace(
            receipt_source_numbers={"first": "1"}, receipt_reasons={"first": {"Đã đối chiếu"}}
        ),
        environment=object(),
        run_tool=AsyncMock(return_value=({}, {"ok": True})),
    )


class FinalOutputTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name

    async def test_completed_write_is_persisted_before_a_later_writer_fails(self):
        run = finalization_run(30, self.directory)
        run.run_tool.side_effect = [({}, {"ok": True}), OSError("fixture unavailable")]

        with self.assertRaisesRegex(OSError, "fixture unavailable"):
            await finalize_outputs(run)

        saved = json.loads(run.history.path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved["steps"]), 1)
        self.assertEqual(saved["steps"][0]["extra"], {"stock_report_basis": STOCK_BASIS, "ok": True})

    async def test_verified_receipt_correction_satisfies_the_final_readback(self):
        run = finalization_run(16, self.directory)
        run.stock.basis_path = None
        run.task.verified_credit_report = False
        run.task.web_task.delivery_receipts = False
        checks = [{"path": path, "status": "ok"} for path in run.outputs.expected_outputs]
        run.run_tool.return_value = {}, {"ok": True, "output_checks": checks}

        with patch("personal_harness.agent.output_review.check_outputs") as inspect:
            await finalize_outputs(run)

        run.run_tool.assert_awaited_once()
        inspect.assert_not_awaited()
        self.assertTrue(run.outputs.output_check_current)
        self.assertEqual(run.context.metadata["output_checks"], checks)
        self.assertTrue(run.history.trajectory["steps"][-1]["extra"]["receipt_reason_readback"]["ok"])

    async def test_final_readback_checks_a_package_without_a_report(self):
        run = finalization_run(10, self.directory)
        package = "/app/output/package"
        run.stock.basis_path = None
        run.task.web_task.delivery_receipts = False
        run.task.verified_credit_report = False
        run.outputs.expected_outputs = []
        run.outputs.json_outputs = ()
        run.outputs.package = PackageOutput(package, catalog={("R1", "report.pdf")})
        run.outputs.output_check_current = False
        missing = [{"path": package, "status": "missing_directory"}]
        run.environment = SimpleNamespace(
            exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=json.dumps(missing))),
        )

        await finalize_outputs(run)

        command = shlex.split(run.environment.exec.await_args.args[0])
        self.assertEqual(command[-1], package)
        self.assertEqual(json.loads(command[-2])[package], {"allowed_filenames": ["report.pdf"]})
        self.assertEqual(run.context.metadata["output_checks"], missing)
        self.assertEqual(run.outputs.output_issues, missing)
        self.assertTrue(run.outputs.output_check_current)
        saved = json.loads(run.history.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][-1]["extra"]["output_checks"], missing)
        self.assertEqual(saved["extra"]["run_metadata"]["output_checks"], missing)

    async def test_final_readback_retries_an_unavailable_check_when_time_allows(self):
        for seconds, should_retry in ((8, False), (9, True)):
            with self.subTest(seconds=seconds):
                run = finalization_run(seconds, self.directory)
                run.stock.basis_path = None
                run.task.verified_credit_report = False
                run.task.web_task.delivery_receipts = False
                run.documents.receipt_reasons.clear()
                prior_check = {"path": RECEIPTS, "status": "ok", "row_count": 42}
                run.context.metadata["output_checks"] = [
                    prior_check,
                    {"path": REPORT, "status": "check_unavailable"},
                ]
                report_check = {"path": REPORT, "status": "ok"}
                run.environment = SimpleNamespace(
                    exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=json.dumps([report_check]))),
                )

                await finalize_outputs(run)

                self.assertEqual(run.environment.exec.await_count, int(should_retry))
                run.run_tool.assert_not_awaited()
                if should_retry:
                    command = shlex.split(run.environment.exec.await_args.args[0])
                    self.assertEqual(command[6:], [REPORT])
                    checks = [prior_check, report_check]
                    self.assertEqual(run.context.metadata["output_checks"], checks)
                    saved = json.loads(run.history.path.read_text(encoding="utf-8"))
                    self.assertEqual(saved["steps"][-1]["extra"]["output_checks"], checks)
                else:
                    self.assertEqual(run.context.metadata["output_checks"][-1]["status"], "check_unavailable")

    async def test_unavailable_final_readback_records_uncertainty_after_one_attempt(self):
        run = finalization_run(20, self.directory)
        run.stock.basis_path = None
        run.task.verified_credit_report = False
        run.task.web_task.delivery_receipts = False
        run.documents.receipt_reasons.clear()
        unavailable = [{"path": path, "status": "check_unavailable"} for path in run.outputs.expected_outputs]
        run.context.metadata["output_checks"] = unavailable
        run.environment = SimpleNamespace(
            exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout="[]")),
        )

        await finalize_outputs(run)

        run.environment.exec.assert_awaited_once()
        run.run_tool.assert_not_awaited()
        self.assertEqual(run.outputs.output_issues, [])
        saved = json.loads(run.history.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][-1]["extra"]["output_checks"], unavailable)

    async def test_final_checks_follow_all_writes_and_use_the_declared_output_contract(self):
        run = finalization_run(30, self.directory)
        run.documents.receipt_source_numbers.update(second="2", second_copy="2", third="3")
        run.documents.receipt_reasons.update(second={"Bản trùng"}, third={"Lý do 1", "Lý do 2"})
        run.run_tool.side_effect = [
            ({}, {"ok": True}),
            ({}, {"ok": False, "error": "write_failed"}),
            ({}, {"ok": True, "stdout": CREDIT_REPORT_REVIEW_MARKER}),
            ({}, {"ok": True}),
        ]

        async def inspect(environment, paths, requirements):
            self.assertIs(environment, run.environment)
            self.assertEqual(paths, run.outputs.expected_outputs)
            self.assertEqual(requirements, run.outputs.output_requirements)
            self.assertEqual(run.run_tool.await_count, 4)
            self.assertFalse(run.outputs.output_check_current)
            return [{"path": path, "status": "ok"} for path in paths]

        with patch("personal_harness.agent.output_review.check_outputs", side_effect=inspect) as check:
            await finalize_outputs(run)

        calls = run.run_tool.await_args_list
        self.assertEqual(
            [call.args[1].name for call in calls], ["build_json", "build_json", "build_json", "write_outputs"]
        )
        self.assertEqual([json.loads(call.args[1].arguments)["timeout_sec"] for call in calls], [3, 6, 5, 10])
        self.assertEqual(calls[1].kwargs["web_helper"], "/tmp/web")
        for call in calls[:3]:
            self.assertIs(call.kwargs["json_requirements"], run.outputs.output_requirements)
        csv_call = calls[-1]
        self.assertIs(csv_call.kwargs["json_requirements"], run.outputs.output_requirements)
        writer = shlex.split(json.loads(csv_call.args[1].arguments)["command"])
        self.assertEqual(json.loads(writer[-1]), {"1": "Đã đối chiếu"})
        stock, receipt, credit, correction, readback = [step["extra"] for step in run.history.trajectory["steps"]]
        self.assertEqual(stock["stock_report_basis"], STOCK_BASIS)
        self.assertFalse(receipt["receipt_report"]["ok"])
        self.assertFalse(credit["credit_report_readback"]["written"])
        self.assertEqual(correction["receipt_reason_readback"]["numbers"], ["1"])
        self.assertTrue(run.outputs.output_check_current)
        self.assertEqual(readback["output_checks"], run.context.metadata["output_checks"])
        check.assert_awaited_once()

    async def test_finalization_respects_each_remaining_time_threshold(self):
        for seconds, expected, checks in (
            (4, 0, 0),
            (8, 1, 0),
            (9, 3, 1),
            (15, 3, 1),
            (16, 4, 1),
        ):
            with self.subTest(seconds=seconds):
                run = finalization_run(seconds, self.directory)
                with patch(
                    "personal_harness.agent.output_review.check_outputs", return_value=[]
                ) as check:
                    await finalize_outputs(run)

                self.assertEqual(run.run_tool.await_count, expected)
                self.assertEqual(check.await_count, checks)

    async def test_a_verified_stock_count_and_incomplete_credit_scope_are_not_rewritten(self):
        run = finalization_run(90, self.directory)
        run.context.metadata["stop_reason"] = "stock_count_verified"
        run.task.web_task.delivery_receipts = False
        run.credit.saved_decisions.clear()
        run.documents.receipt_reasons.clear()
        with patch("personal_harness.agent.output_review.check_outputs") as check:
            await finalize_outputs(run)

        run.run_tool.assert_not_awaited()
        check.assert_not_awaited()
        self.assertEqual(run.history.trajectory["steps"], [])
