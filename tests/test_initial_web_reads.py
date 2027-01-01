import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from personal_harness.web.initial_reads import read_initial_reconciliation_details
from personal_harness.web.runtime_state import WebEvidence


class InitialWebReadsTests(unittest.IsolatedAsyncioTestCase):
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
        web.reconciliation_pdf_seen = True
        run = SimpleNamespace(
            web=web,
            outputs=SimpleNamespace(json_outputs=("/app/output/report.json",), shape={}),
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
