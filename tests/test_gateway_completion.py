import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

import httpx
from deadline_fixture import ControlledDeadline
from harbor.models.agent.context import AgentContext
from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
)

from personal_harness.agent.gateway.budget import Reservation
from personal_harness.agent.gateway.completion import ModelReply, request_completion
from personal_harness.agent.gateway.retry import retry_delay
from personal_harness.agent.gateway.routing import ModelRoute
from personal_harness.agent.model_request import ModelRequest
from personal_harness.agent.run_state import (
    GatewayState,
    LoopAction,
    OutputProgress,
    TurnState,
)
from personal_harness.agent.turns.response import handle_completion
from personal_harness.desktop.runtime_state import DesktopEvidence

PREFIX = "vnptai-hackathon-2026/"
FLASH = PREFIX + "v-flash"
PRO = PREFIX + "v-pro"
ROUTE = ModelRoute("configured_model", (PRO, FLASH))


def _run(directory, *, deadline=150):
    metadata = {
        "model_requests": 0,
        "requests_by_model": {},
        "gateway_retries": 0,
        "responses_missing_usage": 0,
    }
    gateway = GatewayState()
    gateway.api_key = "test-key"
    gateway.budget = SimpleNamespace(acquire=AsyncMock(), defer=Mock(), record_usage=Mock(), release_unsent=Mock())
    gateway.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock())))
    return SimpleNamespace(
        gateway=gateway,
        context=AgentContext(metadata=metadata, model_usage={}),
        time=ControlledDeadline(deadline, clock=Mock(return_value=10)),
        history=SimpleNamespace(
            trajectory={"steps": []},
            path=Path(directory) / "trajectory.json",
            messages=[{"role": "user", "content": "Đọc dữ liệu."}],
            batch_report_requested=False,
        ),
        outputs=OutputProgress(),
        desktop=DesktopEvidence(),
        agent=SimpleNamespace(options=SimpleNamespace(gateway_retries=1)),
        task=SimpleNamespace(web_task=SimpleNamespace(enabled=False)),
        web=SimpleNamespace(sources={}),
    )


def _turn():
    turn = TurnState(1)
    turn.remaining = 2
    turn.local_build = False
    turn.resolve_payers = False
    turn.reviewing_expansion = False
    turn.credit_request_for = None
    turn.report_images = []
    turn.x11_batch_due = False
    turn.review_now = False
    turn.service_report_due = False
    turn.batch_report_due = False
    turn.mail_plan_due = False
    turn.repair_mail_plan = False
    turn.web_record_build_due = False
    turn.planned_web_build = False
    turn.required_tool = None
    turn.app_state_pending = False
    turn.phase = "work"
    turn.planned_seconds_left = 100
    turn.verified_outputs = False
    return turn


def _request(*, thinking=True, parallel=True, checkpoint_chars=None):
    return ModelRequest(
        route=ROUTE,
        messages=[{"role": "user", "content": "Đọc dữ liệu."}],
        tools=[],
        image_limit=1,
        timeout_limit=60,
        max_tokens=8192,
        thinking_allowed=thinking,
        parallel_tool_calls=parallel,
        tool_choice=None,
        history_trace={
            "compacted_tool_results": 0,
            "tool_context_chars": 0,
            "excluded_messages": 0,
            "execution_without_reasoning": False,
        },
        desktop_checkpoint_chars=checkpoint_chars,
    )


def _response():
    return SimpleNamespace(
        id="fixture-response",
        choices=[SimpleNamespace(message=SimpleNamespace(content="Đã đọc.", tool_calls=None), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=150, completion_tokens=50, prompt_tokens_details=None),
    )


def _rate_limit(header):
    return RateLimitError(
        "Fixture rate limit",
        response=httpx.Response(
            429,
            headers={"Retry-After": header},
            request=httpx.Request("POST", "https://example.invalid"),
        ),
        body=None,
    )


class GatewayRequestTests(IsolatedAsyncioTestCase):
    async def test_missing_admission_stops_without_sending_or_counting_a_request(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn()
            run.gateway.budget.acquire.return_value = None

            self.assertIs(await request_completion(run, turn, _request()), LoopAction.BREAK)
            run.gateway.client.chat.completions.create.assert_not_awaited()
            self.assertEqual(run.context.metadata["model_requests"], 0)
            self.assertEqual(run.context.metadata["stop_reason"], "gateway_budget")
            families, estimate, deadline = run.gateway.budget.acquire.await_args.args
            self.assertEqual((families, deadline), (("v-pro", "v-flash"), 135))
            saved = json.loads(run.history.path.read_text(encoding="utf-8"))
            self.assertEqual(saved["steps"][0]["extra"]["estimated_tokens"], estimate)

    async def test_new_deadline_after_quota_wait_releases_the_unsent_reservation(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            reservation = Reservation(10, "v-flash", 9000, 9000, 9000)

            async def acquire(*_):
                run.time.deadline = 25.5
                return reservation

            run.gateway.budget.acquire.side_effect = acquire

            self.assertIs(await request_completion(run, _turn(), _request()), LoopAction.BREAK)

            run.gateway.budget.release_unsent.assert_called_once_with(reservation)
            run.gateway.client.chat.completions.create.assert_not_awaited()
            self.assertEqual(run.context.metadata["model_requests"], 0)
            saved = json.loads(run.history.path.read_text(encoding="utf-8"))
            self.assertEqual(saved["extra"]["run_metadata"]["stop_reason"], "gateway_budget")

    async def test_request_uses_the_minimum_timeout_when_the_live_reserve_allows_it(self):
        with TemporaryDirectory() as directory:
            run = _run(directory, deadline=26)
            run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
            run.gateway.client.chat.completions.create.return_value = _response()

            await request_completion(run, _turn(), _request())

            self.assertEqual(run.gateway.client.chat.completions.create.await_args.kwargs["timeout"], 1)
            run.gateway.budget.release_unsent.assert_not_called()

    async def test_quota_fallback_sends_options_for_allocated_model_and_corrects_reserved_tokens(self):
        with TemporaryDirectory() as directory:
            run = _run(directory, deadline=44)
            turn = _turn()
            turn.resolve_payers = True
            reservation = Reservation(11, "v-flash", 9000, 12_000, 14_000)
            run.gateway.budget.acquire.return_value = reservation
            run.gateway.client.chat.completions.create.return_value = _response()

            prepared = _request(parallel=False, checkpoint_chars=len("Dữ liệu"))
            self.assertEqual(await request_completion(run, turn, prepared), ModelReply("Đã đọc.", "stop", ()))
            request = run.gateway.client.chat.completions.create.await_args.kwargs
            self.assertEqual(request["model"], FLASH)
            self.assertEqual(request["timeout"], 19)
            self.assertFalse(request["parallel_tool_calls"])
            self.assertEqual(request["extra_body"], {"chat_template_kwargs": {"enable_thinking": True}})
            self.assertNotIn("reasoning_effort", request)
            run.gateway.budget.record_usage.assert_called_once()
            recorded_reservation, usage = run.gateway.budget.record_usage.call_args.args
            self.assertIs(recorded_reservation, reservation)
            self.assertEqual((usage.prompt_tokens, usage.completion_tokens), (150, 50))
            self.assertEqual(turn.step["extra"]["preferred_model"], PRO)
            self.assertEqual(turn.step["extra"]["model_route"], "shared_model_quota_fallback")
            self.assertEqual(turn.step["extra"]["desktop_checkpoint_chars"], len("Dữ liệu"))
            self.assertEqual(run.context.metadata["requests_by_model"], {FLASH: 1})
            self.assertTrue(run.history.path.exists())

    async def test_timeout_after_quota_fallback_records_the_model_that_received_the_call(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            run.gateway.budget.acquire.return_value = Reservation(10, "v-flash", 9000, 9000, 9000)
            run.gateway.client.chat.completions.create.side_effect = APITimeoutError(
                request=httpx.Request("POST", "https://example.invalid")
            )
            turn = _turn()
            turn.local_build = True

            with patch("personal_harness.agent.gateway.retry.asyncio.sleep", new_callable=AsyncMock) as wait:
                self.assertIs(await request_completion(run, turn, _request()), LoopAction.CONTINUE)

            wait.assert_awaited_once()
            self.assertEqual(run.gateway.timed_out_models, {FLASH})
            self.assertTrue(run.gateway.local_execution_without_reasoning)
            self.assertEqual(ROUTE.model, PRO)
            saved = json.loads(run.history.path.read_text(encoding="utf-8"))["steps"][0]["extra"]
            self.assertEqual((saved["model"], saved["preferred_model"]), (FLASH, PRO))

    async def test_response_without_choices_records_the_call_and_stops_as_incomplete(self):
        with TemporaryDirectory() as directory:
            run = _run(directory)
            turn = _turn()
            run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
            response = _response()
            response.choices = []
            run.gateway.client.chat.completions.create.return_value = response

            reply = await request_completion(run, turn, _request())
            self.assertIsNone(reply)
            self.assertIs(await handle_completion(run, turn, reply), LoopAction.BREAK)
            self.assertEqual(run.context.metadata["stop_reason"], "incomplete_response")
            self.assertEqual(turn.calls, [])
            self.assertEqual(len(run.history.messages), 1)
            self.assertEqual(turn.step["message"], "")
            self.assertEqual(turn.step["extra"]["response_id"], response.id)
            self.assertIsNone(turn.step["extra"]["finish_reason"])

    async def test_trajectory_tokens_use_the_same_validity_rules_as_quota(self):
        for prompt, completion, cached, expected in (
            (-1, 12, 0, None),
            (True, 12, 0, None),
            (0, 0, 0, {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}),
            (4, 2, 5, {"prompt_tokens": 4, "completion_tokens": 2, "cached_tokens": 0}),
            (4, 2, 3, {"prompt_tokens": 4, "completion_tokens": 2, "cached_tokens": 3}),
        ):
            with self.subTest(prompt=prompt, completion=completion, cached=cached), TemporaryDirectory() as directory:
                run = _run(directory)
                run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
                response = _response()
                response.usage = SimpleNamespace(
                    prompt_tokens=prompt,
                    completion_tokens=completion,
                    prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
                )
                run.gateway.client.chat.completions.create.return_value = response

                await request_completion(run, _turn(), _request())

                saved = json.loads(run.history.path.read_text(encoding="utf-8"))
                self.assertEqual(saved["steps"][0]["metrics"], expected)
                self.assertEqual(saved["steps"][0]["extra"]["response_id"], response.id)
                self.assertEqual(saved["extra"]["run_metadata"]["responses_missing_usage"], int(expected is None))
                counts = expected or dict.fromkeys(("prompt_tokens", "completion_tokens", "cached_tokens"))
                self.assertEqual(
                    saved["final_metrics"],
                    {"total_steps": 1, **{f"total_{name}": count for name, count in counts.items()}},
                )

    async def test_v_pro_switches_to_low_reasoning_at_exact_time_reserve(self):
        for deadline, effort in ((110, "low"), (111, "medium")):
            with TemporaryDirectory() as directory:
                run = _run(directory, deadline=deadline)
                run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
                run.gateway.client.chat.completions.create.return_value = _response()
                turn = _turn()
                self.assertEqual(await request_completion(run, turn, _request()), ModelReply("Đã đọc.", "stop", ()))
                request = run.gateway.client.chat.completions.create.await_args.kwargs
                self.assertEqual(request["reasoning_effort"], effort)
                self.assertNotIn("extra_body", request)
                self.assertEqual(turn.step["extra"]["reasoning_effort"], effort)

    async def test_rate_limit_defers_shared_budget_and_persists_diagnostic_before_retry(self):
        with TemporaryDirectory() as directory:
            run = _run(directory, deadline=29)
            run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
            run.gateway.client.chat.completions.create.side_effect = _rate_limit("3")
            turn = _turn()

            async def observe_sleep(delay):
                self.assertTrue(run.history.path.exists())
                self.assertEqual(delay, 3)

            with patch(
                "personal_harness.agent.gateway.retry.asyncio.sleep", side_effect=observe_sleep
            ) as wait:
                self.assertIs(await request_completion(run, turn, _request(thinking=False)), LoopAction.CONTINUE)
            wait.assert_awaited_once_with(3)
            run.gateway.budget.defer.assert_called_once_with(3)
            self.assertEqual(run.context.metadata["gateway_retries"], 1)
            self.assertEqual(run.history.trajectory["steps"][0]["extra"]["retry_in_sec"], 3)

    async def test_retry_at_deadline_propagates_original_error_without_artifacts(self):
        with TemporaryDirectory() as directory:
            run = _run(directory, deadline=30)
            run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
            error = APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))
            run.gateway.client.chat.completions.create.side_effect = error
            with self.assertRaises(APIConnectionError) as raised:
                await request_completion(run, _turn(), _request(thinking=False))
            self.assertIs(raised.exception, error)
            self.assertEqual(run.context.metadata["stop_reason"], "gateway_error")
            self.assertEqual(run.context.metadata["gateway_retries"], 0)
            saved = json.loads(run.history.path.read_text(encoding="utf-8"))
            self.assertIsNone(saved["steps"][0]["extra"]["retry_in_sec"])

    async def test_permanent_gateway_errors_record_safe_details_and_leave_verified_outputs_available(self):
        for status, error_type, payload, expected_code in (
            (403, PermissionDeniedError, {"code": "IDG-00000403", "message": "fixture-only header"}, "IDG-00000403"),
            (500, InternalServerError, {"error": {"code": "invalid_request", "message": "fixture-only header"}},
             "invalid_request"),
        ):
            with self.subTest(status=status), TemporaryDirectory() as directory:
                run = _run(directory)
                turn = _turn()
                turn.verified_outputs = True
                run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
                error = error_type(
                    "fixture-only header",
                    response=httpx.Response(status, request=httpx.Request("POST", "https://example.invalid")),
                    body=payload,
                )
                run.gateway.client.chat.completions.create.side_effect = error

                with patch("personal_harness.agent.gateway.retry.asyncio.sleep", new_callable=AsyncMock) as wait:
                    self.assertIs(await request_completion(run, turn, _request()), LoopAction.BREAK)

                wait.assert_not_awaited()
                raw = run.history.path.read_text(encoding="utf-8")
                self.assertNotIn("fixture-only header", raw)
                step = json.loads(raw)["steps"][0]["extra"]
                self.assertEqual((step["status_code"], step["error_code"]), (status, expected_code))
                self.assertIsNone(step["retry_in_sec"])
                self.assertEqual(run.context.metadata["gateway_retries"], 0)

    async def test_retryable_server_error_can_wait_at_the_exact_reserve_boundary(self):
        with TemporaryDirectory() as directory:
            run = _run(directory, deadline=31)
            run.gateway.budget.acquire.return_value = Reservation(10, "v-pro", 9000, 9000, 9000)
            run.gateway.client.chat.completions.create.side_effect = InternalServerError(
                "fixture temporarily unavailable",
                response=httpx.Response(503, request=httpx.Request("POST", "https://example.invalid")),
                body={"code": "internal_error"},
            )

            with patch("personal_harness.agent.gateway.retry.asyncio.sleep", new_callable=AsyncMock) as wait:
                self.assertIs(await request_completion(run, _turn(), _request()), LoopAction.CONTINUE)

            wait.assert_awaited_once_with(5)
            run.gateway.budget.defer.assert_not_called()
            saved = json.loads(run.history.path.read_text(encoding="utf-8"))
            step = saved["steps"][0]["extra"]
            self.assertEqual((step["status_code"], step["error_code"], step["retry_in_sec"]), (503, "internal_error", 5))


class RetryDelayTests(TestCase):
    def test_retry_after_accepts_seconds_and_http_dates_in_utc(self):
        with patch("personal_harness.agent.gateway.retry.datetime") as clock:
            clock.now.return_value = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
            self.assertEqual(retry_delay(_rate_limit("2.5")), 2.5)
            self.assertEqual(retry_delay(_rate_limit("Fri, 02 Jan 2026 12:00:20 GMT")), 20)
            self.assertEqual(retry_delay(_rate_limit("Fri Jan  2 12:00:20 2026")), 20)
            self.assertEqual(retry_delay(_rate_limit("Fri, 02 Jan 2026 11:59:00 GMT")), 0)

    def test_invalid_retry_after_uses_the_rate_limit_default(self):
        for header in ("", "NaN", "inf", "-1", "invalid-date"):
            with self.subTest(header=header):
                self.assertEqual(retry_delay(_rate_limit(header)), 60)
