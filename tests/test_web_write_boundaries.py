import json
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

from personal_harness.tools.runtime import run_tool
from personal_harness.web.workflows.execution import WorkflowProgram
from personal_harness.web.workflows.refunds import run_refunds
from personal_harness.web.workflows.tenders import run_tenders
from personal_harness.web.workflows.warranties import run_warranties

PLAN_PATH = "/tmp/web-plan-test.json"


class WebWriteBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_web_plan_counts_the_utf8_payload_and_only_saves_at_or_below_limit(self):
        payload = {
            "changes": [
                {"source_key": "item", "action": "update", "values": {"note": ""}, "basis": "reviewed"}
            ],
            "checks": ["Matched the source."],
        }
        available = 40_000 - len(json.dumps(payload, ensure_ascii=False))
        note = "ả" * (available // 3) + "x" * (available % 3)
        environment = SimpleNamespace(
            exec=AsyncMock(
                return_value=SimpleNamespace(return_code=0, stdout=json.dumps({"ok": True, "path": PLAN_PATH}), stderr="")
            )
        )
        for text, expected in ((note, True), (note + "x", False)):
            with self.subTest(expected=expected):
                payload["changes"][0]["values"]["note"] = text
                call = SimpleNamespace(name="record_web_plan", arguments=json.dumps(payload))
                _, result = await run_tool(environment, call)
                self.assertEqual(result["ok"], expected)
                if expected:
                    self.assertEqual(result["path"], PLAN_PATH)
                else:
                    self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_awaited_once()

    async def test_json_payload_limit_counts_utf8_bytes_after_adding_cookie(self):
        url = "https://inventory.test/records"
        cookie_file = "/tmp/session.txt"
        sources = {url: {"cookie_file": cookie_file}}
        response = SimpleNamespace(return_code=0, stdout='{"ok": true}')
        environment = SimpleNamespace(exec=AsyncMock(return_value=response))
        arguments = {"url": url, "body": {"note": ""}}
        wrapper_size = len(json.dumps({**arguments, "cookie_file": cookie_file}, ensure_ascii=False))
        content_size = 48_000 - wrapper_size
        note = "é" * (content_size // 2) + "x" * (content_size % 2)
        call = SimpleNamespace(name="submit_web_json")

        for value, expected in ((note, True), (note + "x", False)):
            with self.subTest(expected=expected):
                call.arguments = json.dumps({**arguments, "body": {"note": value}})
                _, result = await run_tool(environment, call, web_helper="/tmp/web", web_sources=sources)
                self.assertEqual(result["ok"], expected)
                if not expected:
                    self.assertEqual(result["error"], "invalid_arguments")

        environment.exec.assert_awaited_once()

    async def test_form_action_on_a_different_origin_is_rejected_before_execution(self):
        url = "https://inventory.test/records"
        arguments = {"page_url": url, "form_url": "https://another.test/submit", "fields": {}}
        call = SimpleNamespace(name="submit_web_form", arguments=json.dumps(arguments))
        environment = SimpleNamespace(exec=AsyncMock())

        _, result = await run_tool(environment, call, web_helper="/tmp/web", web_sources={url: {}})

        self.assertEqual(result["error"], "invalid_arguments")
        environment.exec.assert_not_awaited()

    async def test_web_plan_checks_reply_freshness_when_every_sender_is_covered(self):
        sender = "buyer@example.test"
        latest = {"id": "M-43", "tied_ids": ["M-43", "M-42"]}
        inbox = {"attachment_index": {"mail_timeline": {"latest_by_sender": {sender: latest}}}}
        batch = {"result": {"inbox_batch": inbox}}
        environment = SimpleNamespace(
            exec=AsyncMock(
                return_value=SimpleNamespace(return_code=0, stdout=json.dumps({"ok": True, "path": PLAN_PATH}), stderr="")
            )
        )
        for reply_to, expected in (("M-41", False), ("M-42", True)):
            with self.subTest(reply_to=reply_to):
                change = {
                    "source_key": "order-8",
                    "action": "reply",
                    "values": {"to": sender, "in_reply_to": reply_to, "body": "Total: 2000"},
                    "basis": "The customer requested a total.",
                }
                arguments = {"changes": [change], "checks": ["Checked the thread for M-43."]}
                call = SimpleNamespace(name="record_web_plan", arguments=json.dumps(arguments))
                _, result = await run_tool(
                    environment, call, mail_plan_day="2026-06-05", prefetched_web_batch=batch
                )

                self.assertIs(result["ok"], expected)
                if expected:
                    self.assertEqual(result["path"], PLAN_PATH)
                else:
                    self.assertEqual(result["error"], "outdated_mail_reply")
                    self.assertEqual(
                        result["changes"],
                        [
                            {
                                "source_key": "order-8",
                                "recipient": sender,
                                "reply_to": "M-41",
                                "later_messages": ["M-43", "M-42"],
                            }
                        ],
                    )
                    environment.exec.assert_not_awaited()
        environment.exec.assert_awaited_once()

    async def test_replayed_form_does_not_supply_a_new_form_or_stock_evidence(self):
        observed_url = "https://inventory.test/records"
        response_url = f"{observed_url}/next"
        sources = {observed_url: {"cookie_file": "/tmp/session.txt"}}
        arguments = {"page_url": observed_url, "form_url": "/submit", "fields": {}}
        payload = {
            "ok": True,
            "url": response_url,
            "forms": [{"method": "POST", "url": f"{response_url}/confirm"}],
            "stock_saved_adjustments": [["warehouse", "SKU", 1, "reference"]],
        }
        response = SimpleNamespace(
            return_code=0,
            stdout=f"HARNESS_WEB_REPLAY=POST /submit\n{json.dumps(payload)}",
            stderr="HARNESS_WEB_WRITE=POST /other HTTP 200\n",
        )
        call = SimpleNamespace(name="submit_web_form", arguments=json.dumps(arguments))
        environment = SimpleNamespace(exec=AsyncMock(return_value=response))

        _, result = await run_tool(
            environment,
            call,
            web_helper="/tmp/web",
            web_sources=sources,
            stock_write_scope={"warehouse": "A"},
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["http_write_replays"]["total"], 1)
        self.assertEqual(result["http_write_responses"]["total"], 1)
        self.assertNotIn("stock_saved_adjustments", result)
        self.assertNotIn(response_url, sources)

    async def test_malformed_form_response_retains_receipts_without_remembering_a_form(self):
        page = "https://inventory.test/records"
        next_page = f"{page}/42"
        sources = {page: {"cookie_file": "/tmp/session.txt"}}
        arguments = {"page_url": page, "form_url": "/submit", "fields": {}}
        call = SimpleNamespace(name="submit_web_form", arguments=json.dumps(arguments))
        form = {"url": f"{next_page}/confirm", "method": "POST", "fields": []}
        for reported in ({"url": next_page}, {"ok": "true", "url": next_page, "forms": [form]}):
            with self.subTest(reported=reported):
                environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
                    return_code=0,
                    stdout=json.dumps(reported),
                    stderr="HARNESS_WEB_WRITE=POST /submit HTTP 201\n",
                )))

                _, result = await run_tool(environment, call, web_helper="/tmp/web", web_sources=sources)

                self.assertIs(result["ok"], False)
                self.assertEqual(result["error"], "write_failed")
                self.assertEqual(result["http_write_responses"], {"total": 1, "sample": ["POST /submit HTTP 201"]})
                self.assertNotIn(next_page, sources)
                environment.exec.assert_awaited_once()

    async def test_workflow_reads_structured_rejection_alongside_write_and_replay_receipts(self):
        response = {"ok": False, "message": "Readback differed.", "verified": ["A-1"]}
        process = SimpleNamespace(
            return_code=0,
            stdout=(
                "HARNESS_WEB_WRITE=POST /records HTTP 201\n"
                "HARNESS_WEB_REPLAY=POST /records\n"
                f"{json.dumps(response)}\n"
            ),
            stderr="",
        )
        environment = SimpleNamespace(exec=AsyncMock(return_value=process))

        self.assertEqual(await run_refunds(environment, "/tmp/web", "apply"), response)

    async def test_workflow_stops_when_reader_installation_has_no_workflow_path(self):
        cases = (
            (run_tenders, {"ok": False, "error": "tender_reader_install_failed"}),
            (run_warranties, {"ok": False, "message": "Không nạp được công cụ đọc tem trong container."}),
        )
        for run, expected in cases:
            for stdout in (None, "/tmp/reader.py\n"):
                with self.subTest(workflow=run.__name__, stdout=stdout):
                    process = SimpleNamespace(return_code=0, stdout=stdout)
                    environment = SimpleNamespace(exec=AsyncMock(return_value=process))

                    self.assertEqual(await run(environment, "/tmp/web", "collect"), expected)
                    environment.exec.assert_awaited_once()


class WebWorkflowProgramTests(unittest.TestCase):
    def test_launcher_loads_the_reader_before_dispatching_the_named_operation(self):
        program = WorkflowProgram(
            "def collect(record):\n"
            "    return {'ok': True, 'record': record, 'session': session, 'reader': tender_reader['marker']}\n",
            {"collect": "collect"},
            reader_kind="tender",
        )
        record = {"description": "Đợt 'A'\nDòng 2"}
        with TemporaryDirectory(prefix="workflow test ") as directory:
            helper = Path(directory, "task_web.py")
            helper.write_text("session = 'test session'\n", encoding="utf-8")
            reader = Path(directory, "tender-reader-sample.py")
            reader.write_text("marker = 'reader loaded'\n", encoding="utf-8")
            invocation = program.command(directory, "collect", {"record": record}, reader_path=str(reader))
            _, *arguments = shlex.split(invocation)

            result = subprocess.run(
                [sys.executable, *arguments], check=True, capture_output=True, encoding="utf-8", timeout=10,
            )

        self.assertEqual(
            json.loads(result.stdout),
            {"ok": True, "record": record, "session": "test session", "reader": "reader loaded"},
        )
