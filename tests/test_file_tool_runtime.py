import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from personal_harness.tools.runtime import run_tool


class FileToolRuntimeTests(IsolatedAsyncioTestCase):
    async def test_reader_reports_invalid_container_observations(self):
        for name, response in (
            ("read_table", "[]"),
            ("read_document", "null"),
            ("read_text", '"text"'),
            ("view_image", "not JSON"),
        ):
            with self.subTest(name=name, response=response):
                environment = SimpleNamespace(
                    exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=response, stderr=""))
                )
                arguments = {"path": "/app/source/input"}
                call = SimpleNamespace(name=name, arguments=json.dumps(arguments))

                requested, result = await run_tool(environment, call)

                self.assertEqual(requested, arguments)
                self.assertEqual(result["error"], "read_failed")
                self.assertFalse(result["ok"])
                environment.exec.assert_awaited_once()

    async def test_reader_keeps_timeout_and_execution_error_distinct(self):
        call = SimpleNamespace(name="read_text", arguments='{"path": "/app/source/input.txt"}')
        expired = AsyncMock(side_effect=RuntimeError("Command timed out after 120 seconds"))
        failed = AsyncMock(return_value=SimpleNamespace(return_code=2, stdout="", stderr="read error"))
        for runner, error, detail in (
            (expired, "timeout", "vượt thời gian"),
            (failed, "read_failed", "read error"),
        ):
            with self.subTest(error=error):
                _, result = await run_tool(SimpleNamespace(exec=runner), call)

                self.assertEqual(result["error"], error)
                self.assertIn(detail, result["message"])
                self.assertFalse(result["ok"])
                self.assertEqual(runner.await_args.kwargs["timeout_sec"], 120)
