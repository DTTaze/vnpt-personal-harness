import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from personal_harness.tools.context import (
    OutputToolContext,
    ToolContext,
    WebToolContext,
    WebWriteContext,
    WebWriteGate,
)
from personal_harness.tools.runtime import run_tool


class ToolContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_report_requirement_precedes_plan_requirement_before_a_write(self):
        environment = SimpleNamespace(exec=AsyncMock())
        function = SimpleNamespace(name="submit_web_json", arguments='{"url":"http://records.local"}')
        gate = WebWriteGate.from_requirements(report_required=True, plan_required=True)
        context = ToolContext(web=WebToolContext(writes=WebWriteContext(gate=gate)))

        typed = await run_tool(environment, function, tool_context=context)
        legacy = await run_tool(environment, function, web_report_required=True, web_plan_required=True)

        self.assertEqual(typed, legacy)
        self.assertEqual(typed[1]["error"], "web_report_required")
        environment.exec.assert_not_awaited()

    async def test_a_plan_requirement_allows_reading_observed_sources(self):
        environment = SimpleNamespace(exec=AsyncMock())
        function = SimpleNamespace(name="read_web", arguments='{"urls":["http://records.local/items"]}')
        sources = {"http://records.local": {"cookie_file": "/tmp/session.txt"}}
        context = ToolContext(
            web=WebToolContext(sources=sources, writes=WebWriteContext(gate=WebWriteGate.PLAN_REQUIRED))
        )
        result = {"ok": True, "helper_dir": "/tmp/harness-web-source", "pages": []}
        with patch("personal_harness.web.transport.reads.collect_web_pages", return_value=result) as collect:
            arguments, observation = await run_tool(environment, function, tool_context=context)

        expected = {"urls": ["http://records.local/items"], "cookie_file": "/tmp/session.txt"}
        self.assertEqual(arguments, expected)
        self.assertTrue(observation["ok"])
        collect.assert_awaited_once_with(environment, expected)

    async def test_invalid_arguments_are_returned_without_container_work(self):
        environment = SimpleNamespace(exec=AsyncMock())
        function = SimpleNamespace(name="run_shell", arguments='["unsupported argument array"]')
        context = ToolContext(web=WebToolContext(writes=WebWriteContext(gate=WebWriteGate.REPORT_REQUIRED)))

        arguments, result = await run_tool(environment, function, tool_context=context)

        self.assertEqual(arguments, {})
        self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()

    async def test_record_rules_reads_the_declared_json_requirement(self):
        path = "/app/output/report.json"
        function = SimpleNamespace(name="record_rules", arguments='{"total":"Sum the verified rows."}')
        outputs = OutputToolContext(json_paths=(path,), requirements={path: ("total",)})

        _, result = await run_tool(SimpleNamespace(), function, tool_context=ToolContext(outputs=outputs))

        self.assertEqual(result, {"ok": True, "rules": {"total": ["Sum the verified rows."]}})

    async def test_unknown_legacy_options_are_rejected(self):
        call = SimpleNamespace(name="read_web", arguments="{}")

        with self.assertRaisesRegex(TypeError, "unknown_scope"):
            await run_tool(SimpleNamespace(), call, unknown_scope={})

    async def test_typed_context_and_legacy_options_cannot_be_mixed(self):
        call = SimpleNamespace(name="read_web", arguments="{}")

        with self.assertRaisesRegex(TypeError, "tool_context"):
            await run_tool(SimpleNamespace(), call, tool_context=ToolContext(), web_helper="/tmp/helper")
