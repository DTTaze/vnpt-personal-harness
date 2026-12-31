import errno
import hashlib
import io
import json
import os
import re
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from personal_harness.agent.run_state import RunState, ToolState
from personal_harness.operations.tree.execution import execute_tree_plan
from personal_harness.operations.tree.materialize import COPY_PROGRAM


class TreePublicationTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.root / "copies" / "tree"
        self.report = self.root / "reports" / "report.json"
        self.folder.mkdir(parents=True)
        self.report.parent.mkdir()
        (self.folder / "old.txt").write_bytes(b"old files")
        self.before = b'{"items":["old.txt"]}'
        self.report.write_bytes(self.before)
        source = self.root / "source.txt"
        source.write_bytes(b"new files")
        self.index = self.root / "index.json"
        self.index.write_text(
            json.dumps({str(source): {"sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}),
            encoding="utf-8",
        )
        self.plan = {
            "files": [{"source": str(source), "target": "new.txt"}],
            "report": {"items": ["new.txt"]},
        }
        self.scope = {}
        exec(COPY_PROGRAM, self.scope)  # noqa: S102 - Execute the bundled tree writer.

    def publish(self):
        with redirect_stdout(io.StringIO()) as stdout:
            self.scope["materialize"](self.index, self.folder, self.report, self.plan, ["items"])
        return json.loads(stdout.getvalue())

    def test_report_staging_uses_the_destination_filesystem(self):
        replace = os.replace

        def same_filesystem(source, destination):
            if Path(destination) == self.report and Path(source).parent.parent != self.report.parent:
                raise OSError(errno.EXDEV, "Report draft belongs to a different filesystem")
            return replace(source, destination)

        with patch("os.replace", side_effect=same_filesystem):
            result = self.publish()

        self.assertEqual(result, {"verified": ["new.txt"], "keys": ["items"]})
        self.assertEqual((self.folder / "new.txt").read_bytes(), b"new files")
        self.assertEqual(json.loads(self.report.read_bytes()), self.plan["report"])

    def test_successful_publication_discards_only_the_temporary_backup(self):
        with patch.object(tempfile, "tempdir", str(self.root)):
            self.publish()

        self.assertEqual(
            {path.name for path in self.root.iterdir()}, {"copies", "reports", "index.json", "source.txt"}
        )
        self.assertEqual(list(self.folder.parent.iterdir()), [self.folder])
        self.assertEqual(list(self.report.parent.iterdir()), [self.report])

    def test_report_commit_failure_restores_the_previous_tree(self):
        replace = os.replace

        def fail_report(source, destination):
            if Path(destination) == self.report:
                raise OSError(errno.EACCES, "Cannot publish report")
            return replace(source, destination)

        with (
            patch("os.replace", side_effect=fail_report),
            self.assertRaisesRegex(OSError, "Cannot publish report"),
        ):
            self.publish()

        self.assertEqual((self.folder / "old.txt").read_bytes(), b"old files")
        self.assertEqual(self.report.read_bytes(), self.before)
        self.assertEqual(list(self.folder.parent.iterdir()), [self.folder])
        self.assertEqual(list(self.report.parent.iterdir()), [self.report])

    def test_rollback_failure_leaves_the_report_backup_and_restores_the_tree(self):
        replace, read = os.replace, Path.read_text

        def fail_report_rollback(source, destination):
            if Path(destination) == self.report and Path(source).name == "previous-report":
                raise OSError(errno.EACCES, "Cannot restore report")
            return replace(source, destination)

        def fail_report_verification(path, *args, **kwargs):
            return "{}" if path == self.report else read(path, *args, **kwargs)

        with (
            patch("os.replace", side_effect=fail_report_rollback),
            patch.object(Path, "read_text", fail_report_verification),
            self.assertRaisesRegex(OSError, re.escape(str(self.report.parent))),
        ):
            self.publish()

        self.assertEqual((self.folder / "old.txt").read_bytes(), b"old files")
        backups = list(self.report.parent.rglob("previous-report"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.before)


class VersionExecutionTests(IsolatedAsyncioTestCase):
    async def test_initial_version_plan_validates_cutoffs_before_dispatch(self):
        result = {
            "ok": True,
            "stdout": json.dumps({"review_unparsed": [], "selection": [["2028-02-28", "a", "b"]]}),
        }
        runner = AsyncMock(return_value=({}, result))
        run = RunState(None, "", object(), None, runner, None)
        run.task.planned_keys = ("items",)
        run.outputs.expected_outputs = ["/app/output/tree/", "/app/output/result.json"]
        run.outputs.json_outputs = ("/app/output/result.json",)
        run.outputs.json_requirements = {}
        run.sources.directories = ["/app/output/tree/"]
        run.tree.copy_index = "/tmp/tree-index.json"
        run.tree.plan_writer = "select_versions"

        def requested_plan(day):
            arguments = json.dumps({"cutoffs": {"group": day}, "report": {"items": []}})
            call = SimpleNamespace(function=SimpleNamespace(name="select_versions", arguments=arguments))
            return ToolState(assistant_call={}, call=call)

        rejected = requested_plan("2028-02-30")
        await execute_tree_plan(run, rejected)
        self.assertEqual(rejected.result["error"], "invalid_copy_plan")
        self.assertIsNone(run.tree.protected_plan)
        runner.assert_not_awaited()

        valid = requested_plan("2028-02-29")
        await execute_tree_plan(run, valid)
        self.assertEqual(valid.result["verified_plan"], "select_versions")
        self.assertEqual(run.tree.protected_plan.arguments["cutoffs"], {"group": "2028-02-29"})
        runner.assert_awaited_once()
