import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from harbor.models.agent.context import AgentContext

from personal_harness.documents.runtime_state import DocumentEvidence
from personal_harness.web.batch_preparation import prepare_shop_batch
from personal_harness.web.runtime_state import ReviewedBatches
from personal_harness.web.task_profile import ShopTransaction
from personal_harness.web.workflows.tenders import prepare_tender
from personal_harness.web.workflows.warranties import WARRANTY_PROMPT, WARRANTY_TOOL

CAPTURES = [
    {"path": "/tmp/first.pdf", "page": 1, "label": "Tem thứ nhất"},
    {"path": "/tmp/second.pdf", "page": 2, "label": "Tem thứ hai"},
]


def warranty_run(directory, image_results):
    scope = {"entry": "https://shop.example.invalid/", "output": "/app/output/report.json"}
    batch = {
        "ok": True,
        "source": "/tmp/warranty.json",
        "evidence": {"serials_to_read": ["FIRST", "SECOND"]},
        "images": CAPTURES,
    }
    transaction = ShopTransaction(
        kind="warranty", scope=scope, run_operation=AsyncMock(return_value=batch),
        tool=WARRANTY_TOOL, prompt=WARRANTY_PROMPT,
    )
    return SimpleNamespace(
        instruction="Đọc sổ bảo hành với cookie `/app/.session`.",
        task=SimpleNamespace(web_task=SimpleNamespace(shop_transaction=transaction)),
        web=SimpleNamespace(helper="/tmp/web"),
        batches=ReviewedBatches(),
        documents=DocumentEvidence(),
        sources=SimpleNamespace(
            prepared=[{"tool": "read_table", "result": {"snapshot_path": "/tmp/ledger.json"}}],
            source_images=[{"type": "text", "text": "Ảnh nguồn ban đầu"}],
        ),
        environment=object(),
        run_tool=AsyncMock(side_effect=[
            ({"path": candidate["path"], "page": candidate["page"]}, {**result})
            for candidate, result in zip(CAPTURES, image_results, strict=True)
        ]),
        history=SimpleNamespace(path=Path(directory) / "trajectory.json", trajectory={"steps": []}),
        gateway=SimpleNamespace(api_key="fixture-key"),
        context=AgentContext(metadata={}),
    )


class ShopBatchPreparationTests(IsolatedAsyncioTestCase):
    async def test_warranty_publishes_a_batch_with_all_verified_image_observations(self):
        with TemporaryDirectory() as directory:
            image = {"ok": True, "media_type": "image/png", "image_base64": "Zml4dHVyZQ=="}
            run = warranty_run(directory, [image, image])

            await prepare_shop_batch(run)

            shop = run.batches.shop_batch
            self.assertEqual(shop.source_path, "/tmp/warranty.json")
            self.assertEqual(shop.cookie_file, "/app/.session")
            self.assertIs(run.sources.source_images, shop.images)
            self.assertEqual(shop.images[::2], [{"type": "text", "text": item["label"]} for item in CAPTURES])
            self.assertTrue(all(part["image_url"]["url"].startswith("data:image/png;") for part in shop.images[1::2]))
            self.assertIn("serials_to_read", shop.prompt_source)
            self.assertNotIn(image["image_base64"], run.history.path.read_text(encoding="utf-8"))

    async def test_warranty_preserves_initial_evidence_when_the_second_image_is_unusable(self):
        templates = (
            {"ok": True, "media_type": "application/pdf", "image_base64": "aW52YWxpZA=="},
            {"ok": False, "media_type": "image/png", "image_base64": "aW52YWxpZA=="},
        )
        for invalid in templates:
            with self.subTest(invalid=invalid), TemporaryDirectory() as directory:
                image = {"ok": True, "media_type": "image/png", "image_base64": "Zml4dHVyZQ=="}
                run = warranty_run(directory, [image, invalid])
                initial = run.sources.source_images

                await prepare_shop_batch(run)

                self.assertIsNone(run.batches.shop_batch)
                self.assertIs(run.sources.source_images, initial)
                self.assertEqual(run.run_tool.await_count, 2)
                raw = run.history.path.read_text(encoding="utf-8")
                self.assertNotIn(invalid["image_base64"], raw)
                self.assertEqual(json.loads(raw)["steps"][1]["extra"]["label"], CAPTURES[1]["label"])

    async def test_tender_discards_invalid_image_metadata_before_handing_evidence_to_the_model(self):
        reads = [
            {"tool": "read_web", "result": {"pages": [{"url": "https://shop.example.invalid/"}]}},
            {
                "tool": "index_pdfs", "arguments": {"path": "/app/input/"},
                "result": {
                    "ok": True, "index_path": "/tmp/index.json", "source_hashes_recorded": True,
                    "documents": [{"file": "contract.pdf"}],
                },
            },
        ]
        capture = {"path": "/tmp/note.pdf", "page": 1, "role": "Phụ lục", "name": "Ghi chú", "mail": "M1"}
        batch = {"ok": True, "source": "/tmp/tender.json", "images": [capture]}
        image = {"ok": True, "media_type": "application/pdf", "image_base64": "aW52YWxpZA=="}
        traces = []

        with (
            patch("personal_harness.web.workflows.tenders.run_tenders", return_value=batch),
            patch("personal_harness.web.workflows.tenders.run_tool", return_value=({}, image)),
        ):
            prepared = await prepare_tender(
                object(), "/tmp/web", {"directory": "/app/input/"}, reads, "/app/.session",
                lambda message, result: traces.append((message, result)),
            )

        self.assertEqual(prepared, (None, []))
        self.assertEqual(traces[-1][1]["mail"], "M1")
        self.assertNotIn("image_base64", traces[-1][1])

    async def test_tender_refreshes_an_old_or_filtered_index_before_collecting_mail(self):
        old = {"ok": True, "index_path": "/tmp/old-index.json", "documents": [{"file": "contract.pdf"}]}
        fresh = {**old, "source_hashes_recorded": True, "index_path": "/tmp/new-index.json"}
        for previous, index_args in ((old, {}), (fresh, {"file_pattern": "contract*.pdf"})):
            with self.subTest(index_args=index_args):
                read = {
                    "tool": "index_pdfs",
                    "arguments": {"path": "/app/input/", "visual_check": True, **index_args},
                    "result": previous,
                }
                reads = [{"tool": "read_web", "result": {"pages": [{"url": "https://shop.example.invalid/"}]}}, read]
                batch = {"ok": True, "source": "/tmp/tender.json", "images": []}
                with (
                    patch("personal_harness.web.workflows.tenders.run_tool", return_value=({}, fresh)) as index,
                    patch("personal_harness.web.workflows.tenders.run_tenders", return_value=batch) as collect,
                ):
                    prepared, images = await prepare_tender(
                        object(), "/tmp/web", {"directory": "/app/input/"}, reads, "/app/.session",
                        lambda message, result: None,
                    )

                self.assertEqual(prepared["source"], batch["source"])
                self.assertEqual(images, [])
                index.assert_awaited_once()
                self.assertEqual(
                    json.loads(index.await_args.args[1].arguments),
                    {"path": "/app/input/", "visual_check": True, "ocr": True},
                )
                self.assertEqual(collect.await_args.kwargs["pdf_index"], fresh["index_path"])
