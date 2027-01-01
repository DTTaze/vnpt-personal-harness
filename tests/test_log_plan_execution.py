import json
import shlex
import unicodedata
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from test_log_events import report_plan

from personal_harness.agent.run_state import RunState, ToolState
from personal_harness.operations.log_policy import LogPolicyEvidence
from personal_harness.operations.skills import VerifiedPlan
from personal_harness.operations.tree.execution import execute_tree_plan
from personal_harness.operations.tree.preparation import (
    TreeIndexEvidence,
    _prepare_log_writer,
)

REPORT = "/app/output/log-report.json"


class LogPlanExecutionTests(IsolatedAsyncioTestCase):
    async def test_invalid_log_rules_never_start_a_container_write(self):
        run = log_run()
        for field, invalid in (
            ("date", "2024-02-30"),
            ("offset", "+24:00"),
            ("aliases", {"old": ["new"]}),
            ("changes", [{"alias": "old", "target": "new", "from_time": "25:00"}]),
            ("exempt", {"worker": [24]}),
            ("levels", "ERROR"),
            ("ignore", [1]),
            ("gap_hours", 0),
            ("event_fields", ["service", "service", "at"]),
            ("gap_fields", ["service", "from"]),
        ):
            with self.subTest(field=field):
                tool = log_call({**report_plan(), field: invalid})
                await execute_tree_plan(run, tool)

                self.assertEqual(tool.result["error"], "invalid_log_plan")
                self.assertEqual(tool.result["field"], field)
                self.assertIn(field, tool.result["message"])
        run.run_tool.assert_not_awaited()
        self.assertFalse(run.tree.plan_saved)

    async def test_invalid_revision_leaves_the_saved_plan_available(self):
        run = log_run()
        saved = VerifiedPlan("summarize_logs", report_plan())
        run.tree.protected_plan = saved
        run.tree.plan_saved = True
        tool = log_call({"revision_evidence": "Đối chiếu lại mốc bàn giao.", "date": "2024-01-02"})

        await execute_tree_plan(run, tool)

        self.assertEqual(tool.result["error"], "invalid_log_plan")
        run.run_tool.assert_not_awaited()
        self.assertIs(run.tree.protected_plan, saved)
        self.assertTrue(run.tree.plan_saved)

    async def test_valid_plan_applies_observations_before_checking_and_serializing(self):
        run = log_run()
        run.tree.log_policy = LogPolicyEvidence(level="ERROR", maintenance={"worker": None, "other": [6]})
        run.tree.tree_transcriptions = {
            "/tmp/table.png": "| Tên phụ | Tên chuẩn | Áp dụng |\n| worker-old | worker | ✓ |",
        }
        tool = log_call(
            {
                **report_plan(),
                "aliases": {"worker-old": "unverified"},
                "changes": [{"alias": "worker-old", "target": "next", "from_time": "8:05"}],
                "exempt": {"worker": ["removed by cancellation"], "other": ["7"]},
                "levels": ["WARN"],
            }
        )

        await execute_tree_plan(run, tool)

        self.assertEqual(tool.result["verified_plan"], "summarize_logs")
        self.assertEqual(
            tool.result["approved_log_aliases"],
            {"worker-old": {"previous": "unverified", "approved": "worker"}},
        )
        call = run.run_tool.await_args.args[1]
        command = json.loads(call.arguments)["command"]
        _, target, planned = json.loads(shlex.split(command.splitlines()[0])[4])
        self.assertEqual(target, REPORT)
        self.assertEqual(planned["exempt"], {"worker": [], "other": [7, 6]})
        self.assertEqual(planned["levels"], ["ERROR"])
        self.assertEqual(planned["changes"][0]["from_time"], "08:05:00")
        self.assertEqual(planned["aliases"], {"worker-old": "worker"})

    async def test_conflicting_maintenance_is_reported_without_changing_the_selected_hours(self):
        run = log_run()
        run.history.system_prompt = ""
        run.history.available_tools = []
        _prepare_log_writer(
            run,
            TreeIndexEvidence(
                inventory={"index": run.tree.copy_index},
                documents={
                    "cancel.txt": "Hủy bảo trì dịch vụ jobs: Toàn bộ khung giờ bảo trì đối với jobs bị hủy.",
                    "extend.txt": (
                        "Gia hạn bảo trì dịch vụ jobs: jobs được gia hạn bảo trì thêm khung giờ 08:00.\n"
                        "Gia hạn bảo trì dịch vụ mail: mail được gia hạn bảo trì thêm khung giờ 09:00."
                    ),
                },
                classification={},
            ),
        )
        tool = log_call({**report_plan(), "exempt": {"jobs": [6], "mail": [7]}})

        await execute_tree_plan(run, tool)

        self.assertEqual(tool.arguments["exempt"], {"jobs": [6], "mail": [7, 9]})
        self.assertEqual(tool.result["conflicting_log_maintenance"], ["jobs"])
        self.assertIn('["jobs"]', run.history.system_prompt)

    async def test_alias_review_uses_normalized_headers_and_reports_conflicting_marks(self):
        run = log_run()
        headings = unicodedata.normalize("NFD", "| Hiệu lực | Tên chuẩn báo cáo | Tên phụ trong log |")
        run.tree.tree_transcriptions = {
            "/tmp/table.png": (
                f"{headings}\n| --- | --- | --- |\n"
                "| ✓ | jobs | old-jobs |\n"
                "| ✓ | first | competing |\n"
                "| ✓ | mail | disputed |\n"
                "| ✗ | stale | rejected |\n"
                "| ✓ | ignored | blank-row |\n\n"
                "| ✓ | wrong-section | detached |"
            ),
            "/tmp/supplement.png": (
                "| Tên phụ | Tên chuẩn | Áp dụng |\n| competing | second | ✓ |\n| disputed | mail | ✗ |"
            ),
        }
        tool = log_call(report_plan())

        await execute_tree_plan(run, tool)

        self.assertEqual(tool.arguments["aliases"], {"old-jobs": "jobs", "blank-row": "ignored"})
        self.assertEqual(
            tool.result["conflicting_log_aliases"],
            {
                "competing": {"approved": ["first", "second"], "rejected": []},
                "disputed": {"approved": ["mail"], "rejected": ["mail"]},
            },
        )


def log_run():
    runner = AsyncMock(return_value=({}, {"ok": True}))
    run = RunState(None, "", object(), None, runner, None)
    run.task.planned_keys = tuple("abcde")
    run.outputs.expected_outputs = [REPORT]
    run.outputs.json_outputs = (REPORT,)
    run.outputs.json_requirements = {}
    run.tree.copy_index = "/tmp/log-index.json"
    run.tree.plan_writer = "summarize_logs"
    return run


def log_call(plan):
    call = SimpleNamespace(function=SimpleNamespace(name="summarize_logs", arguments=json.dumps(plan)))
    return ToolState(assistant_call={}, call=call)
