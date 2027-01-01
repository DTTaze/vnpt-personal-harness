import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from personal_harness.agent.run_state import SourceReads
from personal_harness.agent.source_reads import InitialObservation, read_initial_sources
from personal_harness.documents.runtime_state import DocumentEvidence
from personal_harness.web.evidence.reconciliation_sources import ReconciliationSources
from personal_harness.web.initial_reads import (
    observe_initial_reconciliation,
    read_initial_reconciliation_details,
)
from personal_harness.web.runtime_state import WebEvidence


class InitialWebReadsTests(unittest.IsolatedAsyncioTestCase):
    async def test_tender_index_uses_expanded_options_without_modifying_the_scheduled_call(self):
        original = {"path": "/app/files/tender/", "max_pages": 3}
        scheduled = SimpleNamespace(name="index_pdfs", arguments=json.dumps(original))
        expanded = {**original, "row_layout": True, "max_pages": 6}
        result = {"ok": True, "index_path": "/tmp/tender-index.json"}
        transaction = SimpleNamespace(kind="tender", scope={"directory": "/app/files/tender"})
        run = SimpleNamespace(
            task=SimpleNamespace(
                local_desktop=False, app_write=False, screen_decisions=False,
                document_task=SimpleNamespace(enabled=False, retail_receipts=None),
                web_task=SimpleNamespace(
                    enabled=True, stock_count_window=None, reconcile_xml=False, shop_transaction=transaction,
                ),
            ),
            tree=SimpleNamespace(contact_sheets={}),
            sources=SourceReads(), documents=DocumentEvidence(), instruction="Đọc hồ sơ dự thầu.",
            environment=object(), run_tool=AsyncMock(return_value=(expanded, result)),
        )
        with (
            patch("personal_harness.agent.source_reads.initial_reads", return_value=[scheduled]),
            patch("personal_harness.agent.source_reads.record_initial_frames"),
            patch("personal_harness.agent.source_reads.record_system_step") as trace,
        ):
            self.assertIsNone(await read_initial_sources(run))

        dispatched = run.run_tool.await_args.args[1]
        self.assertEqual(json.loads(dispatched.arguments), expanded)
        self.assertEqual(json.loads(scheduled.arguments), original)
        self.assertEqual(trace.call_args.args[2]["initial_read"]["arguments"], expanded)

    def test_reconciliation_keeps_a_complete_order_index_after_an_incomplete_observation(self):
        web = WebEvidence()
        run = SimpleNamespace(web=web, task=SimpleNamespace(web_task=SimpleNamespace(reconcile_xml=True)))
        incomplete = {"index_path": "/tmp/partial.json", "unindexed_files": ["order.pdf"]}
        observe_initial_reconciliation(run, InitialObservation("index_pdfs", {}, incomplete))
        self.assertTrue(web.reconciliation.has_observed_order_index)
        self.assertIsNone(web.reconciliation.order_index)

        complete = {
            "index_path": "/tmp/orders.json",
            "documents": [{"file": "order.pdf", "unread": [2]}],
            "duplicates": {"order.pdf": ["copy.pdf"]},
            "checkpoints": [{"panels": [{"file": "order.pdf", "page": 2}]}],
        }
        observe_initial_reconciliation(run, InitialObservation("index_pdfs", {}, complete))
        expected = {
            "pdf_index": "/tmp/orders.json",
            "indexed_order_files": ["order.pdf", "copy.pdf"],
            "visual_order_files": ["order.pdf"],
        }
        sources = ReconciliationSources.from_observations(web.reconciliation, web.record_batches)
        self.assertEqual(sources.tool_arguments(), expected)

        no_preview = {**complete, "index_path": "/tmp/no-preview.json", "checkpoints": []}
        observe_initial_reconciliation(run, InitialObservation("index_pdfs", {}, no_preview))
        later_sources = ReconciliationSources.from_observations(web.reconciliation, web.record_batches)
        self.assertEqual(later_sources.tool_arguments(), expected)
        complete["duplicates"]["order.pdf"].append("later.pdf")
        self.assertEqual(sources.tool_arguments(), expected)

    async def test_prefetch_keeps_only_successful_batches_and_marks_complete_listings(self):
        index_path = "/tmp/receipts.json"
        other_path = "/tmp/inbox.json"
        batch_path = "/tmp/details.json"
        warehouse_url = "https://records.test/warehouse"
        item_url = f"{warehouse_url}/item-1"
        pages = [
            {
                "data_path": index_path,
                "tables": [
                    {
                        "index": 0,
                        "headers": ["Số chứng từ", "Loại", "Đơn bán"],
                        "row_count": 2,
                        "first_row_links": [{"url": item_url}],
                    }
                ],
            },
            {
                "data_path": other_path,
                "tables": [
                    {
                        "index": 0,
                        "headers": ["Người gửi", "Tiêu đề", "Tệp kèm"],
                        "row_count": 3,
                        "first_row_links": [{"url": "https://records.test/inbox/1"}],
                    }
                ],
            },
        ]
        web = WebEvidence()
        web.reconciliation.observe_order_index({"index_path": "/tmp/orders.json"})
        run = SimpleNamespace(
            web=web,
            outputs=SimpleNamespace(single_json_shape={}),
            environment=object(),
            sources=SimpleNamespace(prepared=[]),
        )
        saved = {
            "ok": True,
            "cookie_file": "/tmp/session.txt",
            "batch_index": {"path": batch_path, "count": 2},
            "pages": [
                {"url": item_url, "data_path": "/tmp/first.json"},
                {"url": f"{warehouse_url}/item-2", "data_path": "/tmp/second.json"},
            ],
        }
        failed = {"ok": False, "error": "timeout", "batch_index": {"path": "/tmp/incomplete.json"}}

        with (
            patch(
                "personal_harness.web.initial_reads.read_observed_rows",
                AsyncMock(side_effect=[saved, failed]),
            ) as read_rows,
            patch("personal_harness.web.initial_reads.record_system_step") as trace,
        ):
            await read_initial_reconciliation_details(run, pages)

        first_read, second_read = read_rows.await_args_list
        request = first_read.args[0]
        self.assertEqual(request.arguments, {"data_path": index_path, "table_index": 0})
        self.assertEqual(first_read.kwargs["cell_filters"], [])
        self.assertTrue(request.context.web.inherit_listing_fields)
        self.assertEqual(second_read.kwargs["cell_filters"], [("tệp kèm", "contains", ".xml")])
        self.assertEqual(
            [call.args[2]["initial_read"]["result"] for call in trace.call_args_list], [saved, failed]
        )
        self.assertEqual(set(web.record_batches), {batch_path})
        self.assertTrue(web.record_batches[batch_path]["full_listing"])
        self.assertEqual(web.sources[item_url]["cookie_file"], "/tmp/session.txt")
        self.assertEqual(list(web.page_batches), [batch_path])
        (prepared,) = run.sources.prepared
        self.assertEqual(prepared["arguments"], {"data_path": index_path, "table_index": 0})
        self.assertEqual(prepared["result"]["batch_index"]["path"], batch_path)
