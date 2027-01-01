import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from deadline_fixture import ControlledDeadline
from harbor.models.agent.context import AgentContext
from openai.types.chat import ChatCompletionMessageFunctionToolCall

from personal_harness.agent.run_state import (
    LoopAction,
    OutputProgress,
    ToolState,
    ToolTurnAction,
    TurnState,
)
from personal_harness.agent.tool_calls.completion import check_tool_completion
from personal_harness.agent.tool_calls.execution import (
    finish_tool_turn,
    process_tool_calls,
)
from personal_harness.agent.tool_calls.transcript import record_tool_result
from personal_harness.spreadsheets.review import NumericExpansionReview
from personal_harness.web.evidence.delivery import DeliveryEvidence
from personal_harness.web.runtime_state import ReviewedBatches, WebEvidence
from personal_harness.web.workflows.delivery import (
    apply_api_receipt_batch,
    apply_html_receipt_batch,
)

REPORT = "/app/output/report.json"
ORDER_URL = "http://fixture.test/orders/"
LISTING = "http://fixture.test/approval/pending"
COOKIE = "/app/fixture.session"
WORKBOOK = "/app/output/report.xlsx"
OUTPUT_CHECKS = [{"path": WORKBOOK, "status": "ok", "workbook_values_verified": True}]


def _run(directory):
    outputs = OutputProgress(output_check_current=True)
    outputs.expected_outputs = [WORKBOOK]
    outputs.json_outputs = (REPORT,)
    outputs.json_requirements = {
        REPORT: {"key_prefix": "RE-", "container_key": "records", "listing_scope": {"url": LISTING}},
    }
    outputs.output_requirements = {REPORT: ["report"]}
    return SimpleNamespace(
        context=AgentContext(metadata={}),
        instruction=f"Dùng phiên `{COOKIE}`. `Kết quả: APPROVED` `Mã: <RE-...>` `Lý do: <RULE_A | RULE_B>`",
        history=SimpleNamespace(
            messages=[],
            path=Path(directory) / "trajectory.json",
            trajectory={"steps": []},
        ),
        gateway=SimpleNamespace(api_key="fixture-gateway-key", pending_reminder=""),
        outputs=outputs,
        time=ControlledDeadline(200, clock=lambda: 20),
        task=SimpleNamespace(
            web_task=SimpleNamespace(
                enabled=True, delivery_receipts=False, reconcile_xml=False, service_write=False, verify_plan=False
            ),
            workbook=SimpleNamespace(plan=None, merged_group_steps=False),
        ),
        web=WebEvidence(helper="/tmp/fixture-web"),
        delivery=DeliveryEvidence(),
        sources=SimpleNamespace(prepared=[]),
        batches=ReviewedBatches(),
        environment=object(),
        run_tool=AsyncMock(),
    )


def _turn(run):
    turn = TurnState(index=0)
    turn.content = ""
    turn.remaining = 3
    turn.reviewing_expansion = False
    turn.step = {"tool_calls": [], "observation": {"results": []}, "extra": {}}
    run.history.trajectory["steps"].append(turn.step)
    return turn


def _call(name, id="call-1", arguments="{}"):
    return ChatCompletionMessageFunctionToolCall(
        id=id, type="function", function={"name": name, "arguments": arguments}
    )


def _tool(name, result, arguments=None):
    call = _call(name)
    tool = ToolState(call=call, assistant_call=call.model_dump())
    tool.result = result
    tool.arguments = arguments if arguments is not None else {}
    return tool


def _read_trace(run):
    return json.loads(run.history.path.read_text(encoding="utf-8"))


def _stage_delivery(run):
    run.task.web_task.delivery_receipts = True
    run.delivery.codes = {"partial": "PARTIAL"}
    run.delivery.sources = {"/tmp/receipt.png"}
    run.delivery.plans[("OR-21", "DL-20")] = {
        "image": "/tmp/receipt.png",
        "order": "OR-21",
        "delivery": "DL-20",
        "page_url": ORDER_URL + "OR-21",
        "html_order": {"order": "OR-21"},
        "form_arguments": {"line": "2"},
        "api_order": {"order": "OR-21"},
    }
    run.delivery.routes.add((ORDER_URL, "/receipts"))
    run.sources.prepared = [
        {"tool": "read_document", "result": {"lines": ["Không ghi gì về phần còn thiếu, thì không đóng."]}}
    ]


class ToolTranscriptTests(IsolatedAsyncioTestCase):
    async def test_recoverable_batch_result_skips_the_remaining_calls(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.calls = [_call("submit_web_form", "first"), _call("run_shell", "later")]

            async def request_repair(active, current, tool):
                tool.arguments = {}
                tool.result = {"ok": False, "error": "review_needed"}
                record_tool_result(active, current, tool)
                return ToolTurnAction.END_BATCH

            with patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=request_repair) as execute:
                await process_tool_calls(run, turn)

            execute.assert_awaited_once()
            step = _read_trace(run)["steps"][0]
            replies = [json.loads(result["content"]) for result in step["observation"]["results"]]
            self.assertEqual([reply["error"] for reply in replies], ["review_needed", "tool_call_skipped"])

    async def test_interrupted_readback_preserves_the_observed_result_and_skips_remaining_calls(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.calls = [_call("read_table", "done"), _call("submit_web_form", "active"), _call("run_shell", "pending")]
            failure = OSError("fixture private transport text")

            async def fail_after_submission(active, current, tool):
                tool.arguments = {"path": "/tmp/observed.json"}
                tool.result = {"ok": True}
                if tool.call.id == "active":
                    tool.result.update(accepted="R-1", preview={"image_base64": "fixture-pixels"})
                    raise failure
                record_tool_result(active, current, tool)

            with (
                patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=fail_after_submission),
                self.assertRaises(OSError) as raised,
            ):
                await process_tool_calls(run, turn)

            self.assertIs(raised.exception, failure)
            assistant, *replies = run.history.messages
            self.assertEqual([reply["tool_call_id"] for reply in replies], [call["id"] for call in assistant["tool_calls"]])
            saved = _read_trace(run)["steps"][0]["observation"]["results"]
            completed, interrupted, skipped = [json.loads(item["content"]) for item in saved]
            self.assertTrue(completed["ok"])
            self.assertEqual(interrupted["error"], "tool_call_interrupted")
            self.assertEqual(interrupted["tool_result"]["accepted"], "R-1")
            self.assertEqual(interrupted["error_type"], "OSError")
            self.assertNotIn("fixture-pixels", saved[1]["content"])
            self.assertNotIn(str(failure), saved[1]["content"])
            self.assertEqual(skipped["error"], "tool_call_skipped")

    async def test_cancellation_after_recording_a_tool_does_not_duplicate_its_reply(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.calls = [_call("build_json", "written"), _call("read_table", "pending")]
            processing = asyncio.Event()

            async def await_readback(active, current, tool):
                tool.arguments = {}
                tool.result = {"ok": True, "path": REPORT}
                record_tool_result(active, current, tool)
                processing.set()
                await asyncio.Future()

            with patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=await_readback):
                task = asyncio.create_task(process_tool_calls(run, turn))
                async with asyncio.timeout(2):
                    await processing.wait()
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task

            step = _read_trace(run)["steps"][0]
            self.assertEqual([entry["source_call_id"] for entry in step["observation"]["results"]], ["written", "pending"])
            self.assertEqual(step["extra"]["tool_call_interruption"], {
                "tool_call_id": "written", "error_type": "CancelledError", "result_recorded": True,
            })

    async def test_trajectory_io_failure_preserves_the_tool_error_and_in_memory_replies(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.calls = [_call("write_outputs", "active", "{invalid-json"), _call("read_table", "pending")]
            failure = TimeoutError("fixture operation timed out")
            with (
                patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=failure),
                patch("personal_harness.agent.trajectory.write_trajectory", side_effect=PermissionError),
                self.assertRaises(TimeoutError) as raised,
            ):
                await process_tool_calls(run, turn)

            self.assertIs(raised.exception, failure)
            self.assertEqual(raised.exception.__notes__, ["Không lưu được trajectory (PermissionError)."])
            assistant, *replies = run.history.messages
            self.assertEqual([reply["tool_call_id"] for reply in replies], [call["id"] for call in assistant["tool_calls"]])
            active = json.loads(replies[0]["content"])
            self.assertEqual(active["error"], "tool_call_interrupted")
            self.assertNotIn("tool_result", active)
            self.assertEqual(turn.step["tool_calls"][0]["arguments"], {})

    async def test_unserializable_partial_result_still_records_the_entire_interrupted_turn(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.calls = [_call("write_outputs", "active"), _call("read_table", "pending")]
            failure = OSError("fixture readback error")

            async def fail_after_write(active, current, tool):
                tool.result = {"ok": True, "diagnostic": object()}
                raise failure

            with (
                patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=fail_after_write),
                self.assertRaises(OSError) as raised,
            ):
                await process_tool_calls(run, turn)

            self.assertIs(raised.exception, failure)
            step = _read_trace(run)["steps"][0]
            interrupted, skipped = [json.loads(entry["content"]) for entry in step["observation"]["results"]]
            self.assertEqual(interrupted["error"], "tool_call_interrupted")
            self.assertEqual(interrupted["tool_result_unavailable"], "TypeError")
            self.assertEqual(skipped["error"], "tool_call_skipped")
            self.assertEqual([reply["tool_call_id"] for reply in run.history.messages[1:]], ["active", "pending"])

    async def test_excessively_nested_arguments_do_not_interrupt_the_record_of_skipped_calls(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            depth = 200
            nested = '{"inner":' * depth + '"fixture-omitted-value"' + "}" * depth
            turn.calls = [_call("read_table", "active"), _call("read_table", "deep", nested), _call("read_table", "later")]

            async def finish(active, current, tool):
                tool.result = {"ok": True}
                tool.arguments = {}
                record_tool_result(active, current, tool)
                return ToolTurnAction.END_BATCH

            with patch("personal_harness.agent.tool_calls.execution.process_tool", side_effect=finish) as execute:
                await process_tool_calls(run, turn)

            execute.assert_awaited_once()
            step = _read_trace(run)["steps"][0]
            self.assertEqual([call["tool_call_id"] for call in step["tool_calls"]], ["active", "deep", "later"])
            arguments = json.dumps(step["tool_calls"][1]["arguments"])
            self.assertIn("[omitted: nesting limit]", arguments)
            self.assertNotIn("fixture-omitted-value", arguments)
            self.assertEqual([reply["tool_call_id"] for reply in run.history.messages[1:]], ["active", "deep", "later"])

    async def test_compacts_model_reply_while_saving_full_redacted_observation(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            pages = [{"url": LISTING}, *[{"url": f"{LISTING}/{number}"} for number in range(9)]]
            result = {
                "ok": True,
                "pages": pages,
                "diagnostic": "fixture-gateway-key Bearer fixture-token",
                "inbox_batch": {
                    "ok": True,
                    "pages": 9,
                    "batch_index": {"path": "/tmp/inbox.json", "count": 9},
                },
            }
            tool = _tool("read_web", result, {"url": LISTING})

            record_tool_result(run, turn, tool)

            reply = run.history.messages[0]
            self.assertEqual(reply["tool_call_id"], tool.call.id)
            self.assertEqual(json.loads(reply["content"])["pages"], pages[:2])
            self.assertEqual(
                json.loads(reply["content"])["inbox_batch"]["batch_index"]["path"], "/tmp/inbox.json"
            )
            observed = _read_trace(run)["steps"][0]["observation"]["results"][0]
            self.assertEqual(json.loads(observed["content"])["pages"], pages)
            self.assertEqual(observed["extra"]["sent_chars"], len(reply["content"]))
            self.assertNotIn("fixture-gateway-key", observed["content"])
            self.assertNotIn("fixture-token", observed["content"])

    async def test_early_workbook_review_stop_replies_to_every_call_without_running_the_rest(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.task.workbook.plan = "numeric_expansion"
            turn.calls = [
                _call("write_outputs", "write"),
                _call("submit_web_form", "pending-write", '{"fields": {"value": "x"}}'),
                _call("read_web", "pending-read", "{malformed"),
            ]

            async def write_first(active, current, tool):
                tool.arguments = {"numeric_expansion": {"column": "B"}}
                tool.result = {
                    "ok": True,
                    "output_checks": OUTPUT_CHECKS,
                    "stdout": '{"note_examples":["keep","review"]}',
                }
                record_tool_result(active, current, tool)
                return await check_tool_completion(active, current, tool)

            with patch(
                "personal_harness.agent.tool_calls.execution.process_tool",
                new=AsyncMock(side_effect=write_first),
            ) as execute:
                action = await process_tool_calls(run, turn)

            execute.assert_awaited_once()
            self.assertIsNone(action)
            self.assertEqual(run.outputs.expansion_review, NumericExpansionReview({"column": "B"}, ("keep", "review")))
            assistant, *replies = run.history.messages
            self.assertEqual(
                [call["id"] for call in assistant["tool_calls"]], [reply["tool_call_id"] for reply in replies]
            )
            self.assertTrue(json.loads(replies[0]["content"])["ok"])
            self.assertEqual(
                [json.loads(reply["content"])["error"] for reply in replies[1:]], ["tool_call_skipped"] * 2
            )
            step = _read_trace(run)["steps"][0]
            self.assertEqual(
                [result["source_call_id"] for result in step["observation"]["results"]],
                ["write", "pending-write", "pending-read"],
            )
            self.assertEqual(step["tool_calls"][-1]["arguments"], {})

    async def test_reviewed_approval_branch_records_replies_and_fields_before_trajectory_persistence(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.batches.shop_batch = None
            run.batches.order_batch = None
            run.batches.approval_batch = {"review_path": "/tmp/list.json", "policy_checks": {}}
            run.batches.approval_cookie = COOKIE
            turn.calls = [_call("apply_approval_batch", arguments='{"entries":[]}')]
            with patch(
                "personal_harness.agent.tool_calls.batches.run_approval",
                return_value={"ok": True, "verified": 1},
            ):
                action = await process_tool_calls(run, turn)
            self.assertIs(action, LoopAction.BREAK)
            self.assertEqual(run.context.metadata["stop_reason"], "web_records_verified")
            trace = _read_trace(run)
            result = trace["steps"][0]["observation"]["results"][0]
            self.assertEqual(json.loads(result["content"]), {"ok": True, "verified": 1})
            self.assertEqual(trace["extra"]["run_metadata"]["verified_approval_records"], 1)
            self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "web_records_verified")

    async def test_reviewed_approval_terminal_result_ends_run_and_records_the_reason(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            run.task.web_task.service_write = True
            turn = _turn(run)
            run.batches.approval_batch = {"review_path": "/tmp/list.json", "policy_checks": {}}
            run.batches.approval_cookie = COOKIE
            turn.calls = [_call("apply_approval_batch", arguments='{"entries":[]}'), _call("read_web", id="pending")]
            result = {
                "ok": False, "terminal": True, "message": "Trạng thái đã đổi.",
                "http_write_responses": {"total": 1, "sample": ["POST /decisions HTTP 201"]},
            }

            with patch("personal_harness.agent.tool_calls.batches.run_approval", return_value=result):
                self.assertIs(await process_tool_calls(run, turn), LoopAction.BREAK)

            trace = _read_trace(run)
            self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "approval_state_mismatch")
            self.assertEqual(trace["extra"]["run_metadata"]["service_write_responses"], 1)
            self.assertIn("Đọc lại trạng thái", run.gateway.pending_reminder)
            completed, skipped = trace["steps"][0]["observation"]["results"]
            self.assertEqual(json.loads(completed["content"]), result)
            self.assertEqual(json.loads(skipped["content"])["error"], "tool_call_skipped")

    async def test_reviewed_approval_rejects_malformed_arguments_before_calling_the_writer(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.batches.shop_batch = None
            run.batches.order_batch = None
            run.batches.approval_batch = {"review_path": "/tmp/list.json", "policy_checks": {}}
            run.batches.approval_cookie = COOKIE
            turn.calls = [_call("apply_approval_batch", arguments='{"entries":')]

            with patch("personal_harness.agent.tool_calls.batches.run_approval", return_value={"ok": False}) as write:
                await process_tool_calls(run, turn)

            write.assert_not_awaited()
            step = _read_trace(run)["steps"][0]
            self.assertEqual(step["tool_calls"][0]["arguments"], {})
            self.assertFalse(json.loads(step["observation"]["results"][0]["content"])["ok"])


class VerifiedArtifactTests(IsolatedAsyncioTestCase):
    async def test_workbook_completion_requires_verified_values_on_the_actual_destination(self):
        for checks in (
            None,
            [None],
            [{**OUTPUT_CHECKS[0], "path": REPORT}],
            [{**OUTPUT_CHECKS[0], "status": "unreadable_file"}],
            [{**OUTPUT_CHECKS[0], "workbook_values_verified": 1}],
            [*OUTPUT_CHECKS, *OUTPUT_CHECKS],
        ):
            with self.subTest(checks=checks), TemporaryDirectory() as directory:
                run = _run(directory)
                turn = _turn(run)
                run.task.workbook.plan = "reviewed_updates"
                run.outputs.output_check_current = False
                tool = _tool("write_outputs", {"ok": True, "output_checks": checks}, {"reviewed_updates": {}})

                self.assertIsNone(await check_tool_completion(run, turn, tool))
                self.assertFalse(run.outputs.output_check_current)
                self.assertNotIn("stop_reason", run.context.metadata)

    async def test_workbook_completion_requires_readback_and_respects_group_steps(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.task.workbook.plan = "reviewed_updates"
            run.task.workbook.merged_group_steps = True
            run.outputs.output_check_current = False
            tool = _tool("write_outputs", {"ok": True}, {"reviewed_updates": {}})

            self.assertIsNone(await check_tool_completion(run, turn, tool))
            self.assertFalse(run.outputs.output_check_current)
            tool.result["output_checks"] = OUTPUT_CHECKS
            self.assertIsNone(await check_tool_completion(run, turn, tool))
            self.assertTrue(run.outputs.output_check_current)
            self.assertNotIn("stop_reason", run.context.metadata)
            run.task.workbook.merged_group_steps = False
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_BATCH)
            self.assertEqual(run.context.metadata["stop_reason"], "workbook_values_verified")

    async def test_workbook_review_respects_fifty_second_reserve(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.task.workbook.plan = "numeric_expansion"
            run.time.deadline = 69
            tool = _tool(
                "write_outputs",
                {"ok": True, "output_checks": OUTPUT_CHECKS, "stdout": '{"note_examples":["check"]}'},
                {"numeric_expansion": {"column": "B"}},
            )
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_BATCH)
            self.assertIsNone(run.outputs.expansion_review)

            run.time.deadline = 70
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_BATCH)
            self.assertEqual(run.outputs.expansion_review, NumericExpansionReview({"column": "B"}, ("check",)))
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_BATCH)
            self.assertEqual(run.context.metadata["numeric_expansion_review"], "verified")
            self.assertIsNone(run.outputs.expansion_review)

    def test_failed_expansion_revision_does_not_claim_stale_workbook_evidence(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            turn.reviewing_expansion = True
            run.outputs.expansion_review = NumericExpansionReview({}, ("check",))
            run.context.metadata["output_checks"] = OUTPUT_CHECKS
            run.outputs.output_check_current = False

            self.assertIs(finish_tool_turn(run, turn), LoopAction.BREAK)

            self.assertEqual(run.context.metadata["numeric_expansion_review"], "write_failed")
            self.assertEqual(run.context.metadata["stop_reason"], "output_unverified")
            self.assertIsNone(run.outputs.expansion_review)

    async def test_reconciliation_updates_only_observed_form_pages_and_persists_confirmation(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            form_page = "http://fixture.test/approval/RE-12"
            run.web.sources = {
                form_page: {"data_path": "/tmp/record.json", "forms": [{"method": "POST"}]},
                LISTING: {"data_path": "/tmp/list.json", "forms": [{"method": "GET"}]},
            }
            run.web.record_batches["/tmp/verified-invoices.json"] = {"invoices": True}
            run.context.metadata["service_write_responses"] = 1
            run.run_tool.return_value = (
                {"report": REPORT},
                {
                    "ok": True,
                    "http_write_responses": {"total": 2},
                    "verified_report_records": 3,
                },
            )
            tool = _tool("build_reconciliation_report", {"ok": True})
            record_tool_result(run, turn, tool)

            action = await check_tool_completion(run, turn, tool)

            self.assertIs(action, ToolTurnAction.END_RUN)
            operation = run.run_tool.await_args.args[1]
            self.assertEqual(operation.name, "update_web_state")
            script = json.loads(operation.arguments)["script"]
            self.assertIn(f"for url in [{form_page!r}]", script)
            self.assertNotIn(LISTING, script)
            self.assertEqual(
                run.run_tool.await_args.kwargs["reconciliation_sources"],
                {"invoice_batches": ("/tmp/verified-invoices.json",)},
            )
            trace = _read_trace(run)
            self.assertEqual(trace["steps"][1]["extra"]["arguments"], {"report": REPORT})
            self.assertEqual(trace["extra"]["run_metadata"]["verified_report_records"], 3)
            self.assertEqual(trace["extra"]["run_metadata"]["service_write_responses"], 3)
            self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "web_records_verified")

    async def test_reconciliation_json_uses_only_routes_for_listing_origin_and_reports_unverified_write(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.outputs.single_json_shape["listing_scope"]["format"] = "json_items"
            run.web.reconciliation.observe_routes([
                {"url": origin, "script_files": [{"url": f"{origin}/app.js", "routes": [
                    {"route": route} for route in routes
                ]}]}
                for origin, routes in (
                    ("http://fixture.test", ("/route-z", "/route-a")),
                    ("http://other.test", ("/foreign",)),
                )
            ])
            run.run_tool.return_value = (
                {},
                {"ok": False, "http_write_responses": {"total": 1}, "stdout": "x" * 700 + "END"},
            )
            tool = _tool("build_reconciliation_report", {"ok": True})
            self.assertIsNone(await check_tool_completion(run, turn, tool))
            script = json.loads(run.run_tool.await_args.args[1].arguments)["script"]
            self.assertIn("['/route-a', '/route-z']", script)
            self.assertNotIn("/foreign", script)
            self.assertEqual(run.context.metadata["service_write_responses"], 1)
            self.assertNotIn("stop_reason", run.context.metadata)
            self.assertTrue(run.gateway.pending_reminder.endswith("x" * 647 + "END"))
            self.assertNotIn("x" * 648, run.gateway.pending_reminder)

    async def test_reconciliation_does_not_update_service_without_a_listing_scope(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            del run.outputs.single_json_shape["listing_scope"]
            tool = _tool("build_reconciliation_report", {"ok": True})

            self.assertIsNone(await check_tool_completion(run, turn, tool))

            run.run_tool.assert_not_awaited()
            self.assertNotIn("stop_reason", run.context.metadata)

    async def test_direct_reconciliation_verification_requires_observed_service_writes(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            run.task.web_task.reconcile_xml = True
            tool = _tool("update_web_state", {"ok": True, "verified_report_records": 2})
            self.assertIsNone(await check_tool_completion(run, turn, tool))

            run.context.metadata["service_write_responses"] = 2
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_RUN)
            self.assertEqual(run.context.metadata["verified_report_records"], 2)
            self.assertEqual(_read_trace(run)["extra"]["run_metadata"]["stop_reason"], "web_records_verified")
            run.run_tool.assert_not_awaited()

    async def test_reconciliation_ignores_failed_or_invalid_readback_evidence(self):
        for automatic in (False, True):
            for receipt in (
                {"ok": False, "verified_report_records": 2},
                {"ok": True, "verified_report_records": True},
                {"ok": True, "verified_report_records": -2},
                {"ok": True, "verified_report_records": "2"},
            ):
                with self.subTest(automatic=automatic, receipt=receipt), TemporaryDirectory() as directory:
                    run = _run(directory)
                    turn = _turn(run)
                    run.task.web_task.reconcile_xml = True
                    run.context.metadata["service_write_responses"] = 1
                    if automatic:
                        run.run_tool.return_value = {}, {**receipt, "http_write_responses": {"total": 2}}
                        tool = _tool("build_reconciliation_report", {"ok": True})
                    else:
                        tool = _tool("update_web_state", receipt)

                    self.assertIsNone(await check_tool_completion(run, turn, tool))
                    self.assertNotIn("verified_report_records", run.context.metadata)
                    self.assertNotIn("stop_reason", run.context.metadata)
                    self.assertEqual(run.context.metadata["service_write_responses"], 3 if automatic else 1)


class DeliveryBatchReadbackTests(IsolatedAsyncioTestCase):
    async def test_html_batch_is_visible_in_model_result_before_the_verified_stop(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn(run)
            _stage_delivery(run)
            run.run_tool.return_value = {}, {"ok": True, "http_write_responses": {"total": 1}}
            tool = _tool("read_web", {"ok": True})

            await apply_html_receipt_batch(run, tool)
            record_tool_result(run, turn, tool)

            self.assertTrue(run.delivery.html_attempted)
            self.assertEqual(json.loads(run.history.messages[0]["content"])["receipt_html_batch"]["ok"], True)
            self.assertFalse(run.outputs.output_check_current)
            self.assertIs(await check_tool_completion(run, turn, tool), ToolTurnAction.END_RUN)
            arguments = json.loads(run.run_tool.await_args.args[1].arguments)
            self.assertEqual(arguments["timeout_sec"], 60)
            self.assertIn("apply_receipt_html_batch", arguments["script"])

    async def test_partial_api_batch_stores_writes_before_fallback_and_blocks_an_html_retry(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            _stage_delivery(run)
            run.run_tool.return_value = {}, {"ok": False, "http_write_responses": {"total": 1}}
            tool = _tool("record_image_text", {"ok": True})

            await apply_api_receipt_batch(run, tool)
            await apply_html_receipt_batch(run, tool)

            run.run_tool.assert_awaited_once()
            self.assertTrue(run.delivery.api_attempted)
            self.assertEqual(run.context.metadata["service_write_responses"], 1)
            self.assertNotIn("stop_reason", run.context.metadata)
            self.assertIn("Lô nhập API", run.gateway.pending_reminder)
            self.assertFalse(tool.result["receipt_api_batch"]["ok"])
            self.assertTrue(run.outputs.output_check_current)
            arguments = json.loads(run.run_tool.await_args.args[1].arguments)
            self.assertEqual(arguments["timeout_sec"], 55)

    async def test_html_batch_leaves_source_and_attempt_state_when_budget_is_at_reserve(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            _stage_delivery(run)
            run.time.deadline = 105
            tool = _tool("record_image_text", {"ok": True})

            await apply_html_receipt_batch(run, tool)

            self.assertEqual(tool.result, {"ok": True})
            self.assertFalse(run.delivery.html_attempted)
            run.run_tool.assert_not_awaited()
