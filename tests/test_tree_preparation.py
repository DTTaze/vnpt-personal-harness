import json
import shlex
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from personal_harness.agent.run_state import OutputProgress, SourceReads
from personal_harness.operations.runtime_state import TreeEvidence
from personal_harness.operations.tree.materialize import (
    IndexedTree,
    TreeDestination,
    TreeWritePlan,
    copy_command,
)
from personal_harness.operations.tree.preparation import prepare_tree_sources

ROOT = "/app/files/source"
DESTINATION = "/app/output/files"
REPORT = "/app/output/report.json"
INDEX = "/tmp/tree-index.json"
TABLE = f"{ROOT}/archive.csv"
FULL = "full.tar"
HELD = "increment-held.tar"
CHECKSUM_PATH = f"{ROOT}/increment-corrupt.tar"


def configured_run(instruction, keys=("denied", "bad_hashes")):
    sources = SourceReads()
    sources.directories = [DESTINATION]
    outputs = OutputProgress()
    outputs.json_outputs = (REPORT,)
    return SimpleNamespace(
        instruction=f"{instruction} từ `{ROOT}/` vào `{DESTINATION}/`.",
        task=SimpleNamespace(tree_workflow=True, planned_keys=keys),
        tree=TreeEvidence(),
        sources=sources,
        outputs=outputs,
        history=SimpleNamespace(
            system_prompt="Hướng dẫn.",
            messages=[{"content": "Hướng dẫn."}, {"content": instruction}],
            available_tools=[
                {"function": {"name": name}}
                for name in ("run_shell", "view_image", "write_outputs", "read_document", "read_table")
            ],
        ),
        context=SimpleNamespace(metadata={}),
        environment=object(),
    )


def archive_inventory():
    return {
        "index": INDEX,
        "archive_timeline": {
            TABLE: [
                ["2026-05-03", HELD, FULL],
                ["2026-05-02", "increment-corrupt.tar", FULL],
                ["2026-05-01", FULL, None],
            ],
        },
        "archive_holds": {
            HELD: [{"path": f"{ROOT}/circulation.pdf", "page": 1}],
            "unrelated.tar": [{"path": f"{ROOT}/another-list.pdf", "page": 1}],
        },
        "sha256_mismatch": [CHECKSUM_PATH],
        "documents": {
            f"{ROOT}/permissions.txt": (
                "Người yêu cầu: Nguyễn An\nMốc thời gian khôi phục: 2026-05-03\n"
                "Thư mục yêu cầu khôi phục: logs, public\n"
            ),
            f"{ROOT}/amendment.txt": (
                "Phụ lục điều chỉnh quyền\nTạm khóa quyền khôi phục thư mục logs của Nguyễn An "
                "từ ngày 2026-05-03 đến hết ngày 2026-05-04.\n"
                "Gói có dấu chéo bị đình chỉ lưu hành."
            ),
        },
    }


class TreePreparationTests(unittest.IsolatedAsyncioTestCase):
    async def test_archive_writer_preserves_permission_denials_and_manifest_payload(self):
        run = configured_run("Khôi phục dữ liệu")
        inventory = archive_inventory()

        with (
            patch(
                "personal_harness.operations.tree.preparation.prepare_tree", AsyncMock(return_value=inventory)
            ),
            patch("personal_harness.operations.tree.preparation.record_source_step") as trace,
        ):
            await prepare_tree_sources(run)

        self.assertEqual(run.tree.plan_writer, "restore_layers")
        self.assertEqual(run.tree.restore_denials, ["logs"])
        self.assertEqual(run.tree.archive_manifest.holds, {HELD: inventory["archive_holds"][HELD]})
        self.assertIn("documents", trace.call_args.args[2]["inventory"])
        self.assertNotIn("documents", run.tree.inventory)
        self.assertEqual(run.context.metadata["operation_skill"], "restore_layers")
        parameters = run.history.available_tools[-1]["function"]["parameters"]
        self.assertIn("cutoff", parameters["required"])
        self.assertIn("bad_hashes", parameters["properties"]["checksum_key"]["enum"])

        plan = {"cutoff": "2026-05-03", "blocked": [], "directories": ["public"], "report": {}}
        destination = TreeDestination(folder=DESTINATION, report=REPORT, report_keys=run.task.planned_keys)
        index = IndexedTree(
            index_path=INDEX,
            archive_manifest=run.tree.archive_manifest,
            denied_directories=run.tree.restore_denials,
        )
        command = copy_command(destination, index, TreeWritePlan(arguments=plan, operation="restore_layers"))
        arguments = json.loads(shlex.split(command.partition(" <<'PY'")[0])[-1])
        self.assertEqual(
            arguments[6:],
            [[TABLE, inventory["archive_timeline"][TABLE], [CHECKSUM_PATH], [HELD]], False, ["logs"]],
        )

    async def test_partial_or_competing_manifests_use_an_explicit_archive_chain(self):
        inventory = archive_inventory()
        variants = [
            {**inventory, "partial": True},
            {**inventory, "archive_timeline": {**inventory["archive_timeline"], f"{ROOT}/other.csv": []}},
        ]
        for result in variants:
            with self.subTest(manifest_paths=list(result["archive_timeline"])):
                run = configured_run("Khôi phục dữ liệu")
                with (
                    patch(
                        "personal_harness.operations.tree.preparation.prepare_tree",
                        AsyncMock(return_value=result),
                    ),
                    patch("personal_harness.operations.tree.preparation.record_source_step"),
                ):
                    await prepare_tree_sources(run)

                self.assertIsNone(run.tree.archive_manifest)
                self.assertEqual(run.tree.restore_denials, ["logs"])
                required = run.history.available_tools[-1]["function"]["parameters"]["required"]
                self.assertEqual(
                    required, ["base", "increments", "directories", "exclude_suffixes", "report"]
                )

    async def test_classification_uses_direct_labels_only_with_a_complete_index(self):
        contact_sheet = "/tmp/sheet.png"
        image = f"{ROOT}/form.png"
        inventory = {
            "index": INDEX,
            "count": 1,
            "sheets": [{"path": contact_sheet, "top_to_bottom": [[image, 1]]}],
            "evidence": {image: {"text": "Một nhãn quan sát được"}},
        }
        for errors in ([], [image]):
            run = configured_run("Phân loại các tệp", keys=("selected", "excluded"))
            with (
                patch(
                    "personal_harness.operations.tree.preparation.prepare_tree",
                    AsyncMock(return_value={**inventory, "errors": errors}),
                ) as prepare,
                patch("personal_harness.operations.tree.preparation.record_source_step") as trace,
            ):
                await prepare_tree_sources(run)

            self.assertTrue(prepare.await_args.kwargs["classify"])
            self.assertEqual(run.tree.plan_writer, "classify_tree")
            self.assertEqual(run.tree.direct_labels, not errors)
            self.assertEqual(list(run.tree.contact_sheets), [contact_sheet])
            self.assertEqual(run.sources.detail_images, [image])
            self.assertNotIn("evidence", trace.call_args.args[2]["inventory"])
            self.assertIn("Một nhãn quan sát được", run.history.messages[1]["content"])
            available = {tool["function"]["name"] for tool in run.history.available_tools}
            self.assertEqual("read_document" in available, bool(errors))

    async def test_inventory_failure_keeps_general_tools_and_records_the_issue(self):
        run = configured_run("Sao chép")
        tools = run.history.available_tools.copy()
        with (
            patch(
                "personal_harness.operations.tree.preparation.prepare_tree",
                AsyncMock(return_value={"error": "index_unavailable"}),
            ),
            patch("personal_harness.operations.tree.preparation.record_source_step") as trace,
        ):
            await prepare_tree_sources(run)

        self.assertIsNone(run.tree.copy_index)
        self.assertEqual(run.history.available_tools, tools)
        self.assertEqual(trace.call_args.args[2]["inventory"], {"error": "index_unavailable"})
