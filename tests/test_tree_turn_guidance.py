from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from personal_harness.agent.model_request import ModelPrompt
from personal_harness.agent.run_state import RunState, TurnState
from personal_harness.agent.turns.guidance import _output_creation_reminder
from personal_harness.operations.skills import VerifiedPlan
from personal_harness.operations.tree.archive_manifest import ArchiveManifest
from personal_harness.operations.tree.configuration import check_config_changes
from personal_harness.operations.tree.overlap import check_report_overlap
from personal_harness.operations.tree.turn_guidance import add_tree_guidance

FOLDER = "/app/output/tree"
REPORT = "/app/output/report.json"


def tree_turn(*tools, index, verified=False, review=False, seconds_left=60, repeated_root=False):
    run = RunState(None, "Chuẩn bị cây đầu ra", object(), None, None, None)
    run.task.tree_workflow = True
    run.sources.directories = [FOLDER]
    run.outputs.json_outputs = [REPORT]
    run.history.trajectory = {"steps": []}
    run.history.available_tools = [
        {"function": {"name": name, "parameters": {"properties": {}}}} for name in tools
    ]
    turn = TurnState(index)
    turn.verified_outputs = verified
    turn.review_now = review
    turn.planned_seconds_left = seconds_left
    turn.repeated_root = repeated_root
    turn.config_written = False
    turn.reminders = []
    prompt = ModelPrompt([], run.history.available_tools.copy(), 0)
    return run, turn, prompt


class TreeTurnGuidanceTests(IsolatedAsyncioTestCase):
    async def test_repeated_root_mentions_only_available_writer(self):
        for index, writer in ((4, "select_versions"), (7, "run_shell")):
            with self.subTest(index=index):
                run, turn, prompt = tree_turn(
                    "run_shell",
                    "write_outputs",
                    "select_versions",
                    "view_image",
                    index=index,
                    repeated_root=True,
                )
                run.tree.plan_writer = "select_versions"
                run.tree.version_groups = "duplicates"

                await add_tree_guidance(run, turn, prompt)

                names = [tool["function"]["name"] for tool in prompt.tools]
                self.assertIn(writer, turn.reminders[0])
                if index == 4:
                    self.assertEqual(turn.tree_writer_required, writer)
                    self.assertEqual(names, ["select_versions", "view_image"])
                    self.assertFalse(any("script" in message for message in turn.reminders))
                    reminder = _output_creation_reminder([REPORT], turn.tree_writer_required)
                    self.assertIn(writer, reminder)
                    self.assertNotIn("script", reminder)
                else:
                    self.assertIsNone(turn.tree_writer_required)
                    self.assertEqual(names, ["run_shell", "write_outputs", "select_versions", "view_image"])
                    self.assertIn("script Python", turn.reminders[1])

    async def test_saved_archive_keeps_specialized_writer_after_opening_turns(self):
        run, turn, prompt = tree_turn(
            "run_shell", "restore_layers", "view_image", index=7, verified=True, review=True
        )
        run.tree.archive_manifest = ArchiveManifest("/app/source/manifest.csv", [], [], {})
        run.tree.plan_saved = True
        run.tree.plan_writer = "restore_layers"

        await add_tree_guidance(run, turn, prompt)

        self.assertEqual(turn.tree_writer_required, "restore_layers")
        self.assertEqual(
            [tool["function"]["name"] for tool in prompt.tools], ["restore_layers", "view_image"]
        )
        self.assertIn("Đã kiểm hash toàn cây", turn.reminders[0])
        self.assertFalse(turn.general_review)

    async def test_verified_plan_exposes_read_tools_and_revision_schema(self):
        run, turn, prompt = tree_turn(
            "run_shell",
            "write_outputs",
            "classify_tree",
            "read_document",
            index=7,
            verified=True,
            review=True,
            repeated_root=True,
        )
        run.tree.protected_plan = VerifiedPlan("classify_tree", {})

        await add_tree_guidance(run, turn, prompt)

        writer, reader = (tool["function"] for tool in prompt.tools)
        self.assertEqual(turn.tree_writer_required, "classify_tree")
        self.assertEqual(writer["parameters"]["required"], ["revision_evidence"])
        self.assertEqual(reader["name"], "read_document")
        self.assertIn("classify_tree", turn.reminders[0])
        self.assertFalse(turn.general_review)

    async def test_tree_readbacks_preserve_order_and_reserve(self):
        for seconds_left in (45, 46):
            with self.subTest(seconds_left=seconds_left):
                run, turn, prompt = tree_turn(
                    "run_shell", "select_versions", index=8, review=True, seconds_left=seconds_left
                )
                run.tree.plan_writer = "select_versions"
                run.tree.config_note = "Hướng dẫn kiểm cấu hình"
                run.tree.config_source = "/app/source"
                run.tree.inventory = {"text_files": ["settings.ini"]}
                run.tree.config_candidates = [{"key": "enabled", "value": "yes"}]
                checks = Mock(
                    check_report_overlap=AsyncMock(return_value="Tệp trùng"),
                    check_config_changes=AsyncMock(return_value="Cấu hình đã đổi"),
                    check_config_assignments=AsyncMock(
                        return_value=[{"key": "enabled", "value": "yes", "found": "no"}]
                    ),
                )
                with patch.multiple(
                    "personal_harness.operations.tree.turn_guidance",
                    check_report_overlap=checks.check_report_overlap,
                    check_config_changes=checks.check_config_changes,
                    check_config_assignments=checks.check_config_assignments,
                ):
                    await add_tree_guidance(run, turn, prompt)

                steps = run.history.trajectory["steps"]
                names = [call[0] for call in checks.mock_calls]
                if seconds_left == 45:
                    self.assertEqual(names, [])
                    self.assertEqual(steps, [])
                else:
                    self.assertEqual(
                        names, ["check_report_overlap", "check_config_changes", "check_config_assignments"]
                    )
                    self.assertEqual(
                        turn.reminders[:3], ["Tệp trùng", "Cấu hình đã đổi", run.tree.config_note]
                    )
                    self.assertEqual(steps[-1]["extra"]["config_assignment_pending"], run.tree.config_pending)
                self.assertIn(run.tree.config_note, turn.reminders)


class TreeReadbackTests(IsolatedAsyncioTestCase):
    async def test_optional_tree_readbacks_expiring_leave_the_turn_available(self):
        environment = SimpleNamespace(exec=AsyncMock(side_effect=TimeoutError))
        folder = "/app/output/tree"

        overlap = await check_report_overlap(
            environment, "/tmp/index.json", ["/app/source"], folder, "/app/output/report.json"
        )
        config = await check_config_changes(environment, "/app/source", folder, ["settings.ini"])

        self.assertEqual((overlap, config), ("", ""))
        self.assertEqual(environment.exec.await_count, 2)
