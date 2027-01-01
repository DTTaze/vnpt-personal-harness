import ast
import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from personal_harness.tools.runtime import run_tool
from personal_harness.web.evidence.sources import observed_mail_table
from personal_harness.web.transport.reads import prefetch_reconciliation_json

LISTING = "/tmp/web/listing.json"
ROWS = {"data_path": LISTING, "table_index": 0, "row_indices": [1], "download_attachments": True}


def web_tool(name, arguments):
    return SimpleNamespace(name=name, arguments=json.dumps(arguments))


class WebReadRuntimeTests(IsolatedAsyncioTestCase):
    async def test_read_usage_example_limits_executable_requests_to_reads(self):
        url = "http://records.test/"
        response = {"ok": True, "helper_dir": "/tmp/web", "pages": [{"url": url}]}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps(response), stderr="",
        )))

        _, result = await run_tool(environment, web_tool("read_web", {"urls": [url]}))

        usage = ast.parse(result["python_usage"])
        calls = [node for node in ast.walk(usage) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
        self.assertEqual([call.func.id for call in calls], ["fetch_page", "fetch_json"])
        self.assertTrue(all([keyword.arg for keyword in call.keywords] == ["cookie_file"] for call in calls))

    async def test_prefetch_requires_valid_row_arguments_before_matching_cached_request(self):
        prefetched = {
            "arguments": ROWS,
            "result": {"ok": True, "helper_dir": "/tmp/web", "pages": []},
        }
        environment = SimpleNamespace(exec=AsyncMock())
        for key, value in (
            ("table_index", False),
            ("table_index", 0.0),
            ("row_indices", [True]),
            ("download_attachments", 1),
        ):
            with self.subTest(key=key, value=value):
                call = web_tool("read_web_rows", {**ROWS, key: value})
                _, result = await run_tool(environment, call, prefetched_web_batch=prefetched)

                self.assertEqual(result["error"], "invalid_arguments")
                self.assertNotIn("reused_prefetch", result)
        environment.exec.assert_not_awaited()

    async def test_malformed_page_batches_return_structured_errors(self):
        sources = {"http://records.test/": {"data_path": LISTING, "tables": [0]}}
        for name, arguments in (
            ("read_web", {"urls": ["http://records.test/"]}),
            ("read_web_rows", ROWS),
        ):
            for stdout in (
                "[]",
                "null",
                '{"ok": true, "pages": []}',
                '{"ok": true, "helper_dir": "/tmp"}',
                '{"ok": true, "helper_dir": "/tmp", "pages": [{}]}',
                '{"helper_dir": "/tmp", "pages": []}',
            ):
                with self.subTest(name=name, stdout=stdout):
                    environment = SimpleNamespace(
                        exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=stdout, stderr=""))
                    )
                    _, result = await run_tool(environment, web_tool(name, arguments), web_sources=sources)

                    self.assertEqual(result["error"], "read_failed")
                    self.assertFalse(result["ok"])
                    environment.exec.assert_awaited_once()

    async def test_reconciliation_prefetch_keeps_valid_batches_in_mixed_results(self):
        valid = {"ok": True, "helper_dir": "/tmp/web", "pages": [{"url": "http://records.test/"}]}
        incomplete = {"ok": True, "pages": []}
        environment = SimpleNamespace(
            exec=AsyncMock(
                return_value=SimpleNamespace(return_code=0, stdout=json.dumps([None, incomplete, valid]))
            )
        )
        requests = [("orders", "http://records.test/", None, None)]

        rejected, accepted = await prefetch_reconciliation_json(
            environment, "/tmp/web/task_web.py", requests, ""
        )

        self.assertEqual(rejected["error"], "read_failed")
        self.assertEqual(accepted, valid)

    def test_mail_table_observation_requires_a_path_and_integer_table_index(self):
        sources = {
            "http://records.test/": {
                "data_path": LISTING,
                "mail_tables": [0],
                "previous_tables": {"/tmp/old.json": {"mail_tables": [0]}},
            }
        }
        self.assertTrue(observed_mail_table({"data_path": "/tmp/old.json", "table_index": 0}, sources))
        for path, table in (([LISTING], 0), (None, 0), (LISTING, False), (LISTING, 0.0)):
            with self.subTest(path=path, table=table):
                self.assertFalse(observed_mail_table({"data_path": path, "table_index": table}, sources))
