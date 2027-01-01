import asyncio
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from personal_harness.agent.gateway.budget import (
    GatewayBudget,
    estimate_tokens,
    shared_budget,
)

MODELS = {"v-flash", "v-swift", "v-pro"}


class GatewayBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_instances_sharing_one_gateway_key_share_the_budget(self):
        budget = shared_budget("https://example.invalid/v1", "example-key", MODELS)
        self.assertIs(budget, shared_budget("https://example.invalid/v1/", "example-key", MODELS))
        self.assertIsNot(budget, shared_budget("https://example.invalid/v1", "other-key", MODELS))

    async def test_rate_limit_cooldown_applies_to_all_models_for_the_key(self):
        budget = GatewayBudget(MODELS)
        budget.defer(60)
        reservation, delay = budget.reserve(budget.cooldown - 45, "v-flash", 1000)
        self.assertIsNone(reservation)
        self.assertEqual(delay, 45)

    async def test_shared_model_limits_include_models_registered_by_later_trials(self):
        endpoint = "https://example.invalid/v1"
        budget = shared_budget(endpoint, "same-team", ["vnptai-hackathon-2026/v-pro"])
        self.assertIsNotNone(budget.reserve(0, "v-pro", 50_000)[0])
        self.assertIs(budget, shared_budget(endpoint, "same-team", ["vnptai-hackathon-2026/v-flash"]))
        self.assertIs(budget, shared_budget(endpoint, "same-team", ["vnptai-hackathon-2026/v-swift"]))

        self.assertEqual(budget.reserve(10, "v-pro", 5000), (None, 50))
        self.assertIs(budget, shared_budget(endpoint, "same-team", ["vnptai-hackathon-2026/v-pro"]))
        self.assertEqual(budget.reserve(11, "v-pro", 5000), (None, 49))

    async def test_usage_update_wakes_waiting_trials_without_polling(self):
        clock = asyncio.get_running_loop().time
        budget = GatewayBudget(MODELS)
        first, _ = budget.reserve(clock(), "v-pro", 50_000)
        waiting = asyncio.Event()
        try_reserve = budget.reserve

        def observe_wait(*args):
            outcome = try_reserve(*args)
            if outcome[0] is None:
                waiting.set()
            return outcome

        with (
            patch.object(budget, "reserve", side_effect=observe_wait),
            patch("personal_harness.agent.gateway.budget.asyncio.sleep", side_effect=AssertionError),
        ):
            async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(budget.acquire(("v-pro",), 40_000, clock() + 30))
                await waiting.wait()
                self.assertFalse(pending.done())
                usage = SimpleNamespace(prompt_tokens=7000, completion_tokens=3000)
                budget.record_usage(first, usage)
                admitted = await pending
        self.assertEqual(admitted.model_tokens_at_admission, 50_000)

    async def test_releasing_an_unsent_request_wakes_waiters_without_touching_another_reservation(self):
        clock = asyncio.get_running_loop().time
        budget = GatewayBudget(MODELS)
        started = clock()
        first, _ = budget.reserve(started, "v-pro", 25_000)
        unsent, _ = budget.reserve(started, "v-pro", 25_000)
        waiting = asyncio.Event()
        reserve = budget.reserve

        def observe_wait(*args):
            result = reserve(*args)
            if result[0] is None:
                waiting.set()
            return result

        budget.release_unsent(replace(unsent))
        with patch.object(budget, "reserve", side_effect=observe_wait):
            async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(budget.acquire(("v-pro",), 27_000, clock() + 30))
                await waiting.wait()
                self.assertFalse(pending.done())
                budget.release_unsent(unsent)
                admitted = await pending

        budget.release_unsent(unsent)
        self.assertEqual(admitted.model_tokens_at_admission, 52_000)
        self.assertIsNone(budget.reserve(clock(), "v-pro", 2_000)[0])
        budget.record_usage(first, SimpleNamespace(prompt_tokens=5_000, completion_tokens=0))
        self.assertIsNotNone(budget.reserve(clock(), "v-pro", 2_000)[0])

    async def test_cancelling_one_waiter_does_not_consume_another_waiters_capacity(self):
        clock = asyncio.get_running_loop().time
        budget = GatewayBudget(MODELS)
        first, _ = budget.reserve(clock(), "v-pro", 50_000)
        both_waiting = asyncio.Event()
        reserve = budget.reserve
        blocked_requests = 0

        def count_blocked(*args):
            nonlocal blocked_requests
            outcome = reserve(*args)
            if outcome[0] is None:
                blocked_requests += 1
                if blocked_requests == 2:
                    both_waiting.set()
            return outcome

        with patch.object(budget, "reserve", side_effect=count_blocked):
            async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
                cancelled, pending = (
                    tasks.create_task(budget.acquire(("v-pro",), 40_000, clock() + 30)) for _ in range(2)
                )
                await both_waiting.wait()
                cancelled.cancel()
                budget.record_usage(first, SimpleNamespace(prompt_tokens=7000, completion_tokens=3000))
                admitted = await pending

        self.assertTrue(cancelled.cancelled())
        self.assertEqual(admitted.model_tokens_at_admission, 50_000)
        self.assertEqual(budget._waiters, set())

    async def test_released_tokens_do_not_override_a_gateway_cooldown(self):
        clock = asyncio.get_running_loop().time
        budget = GatewayBudget(MODELS)
        first, _ = budget.reserve(clock(), "v-pro", 50_000)
        waiting = asyncio.Event()
        deferred = asyncio.Event()
        reserve = budget.reserve

        def observe_retry(*args):
            outcome = reserve(*args)
            if outcome[0] is None:
                if budget.cooldown:
                    deferred.set()
                else:
                    waiting.set()
            return outcome

        with patch.object(budget, "reserve", side_effect=observe_retry):
            async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
                pending = tasks.create_task(budget.acquire(("v-pro",), 40_000, clock() + 30))
                await waiting.wait()
                budget.defer(15)
                latest_retry = budget.cooldown
                budget.defer(3)
                budget.record_usage(first, SimpleNamespace(prompt_tokens=7000, completion_tokens=3000))
                await deferred.wait()
                self.assertFalse(pending.done())
                self.assertEqual(budget.cooldown, latest_retry)
                pending.cancel()

    def test_requests_across_models_share_the_20_request_window(self):
        budget = GatewayBudget(MODELS)
        for number in range(20):
            reservation, _ = budget.reserve(number, "v-pro" if number % 2 else "v-swift", 800)
            self.assertIsNotNone(reservation)
        self.assertEqual(budget.reserve(20, "v-flash", 800), (None, 40))
        self.assertIsNotNone(budget.reserve(60, "v-flash", 800)[0])

    def test_model_token_reservation_uses_gateway_usage_to_release_capacity(self):
        budget = GatewayBudget(MODELS)
        reservation, _ = budget.reserve(0, "v-pro", 30_000)
        self.assertEqual(budget.reserve(10, "v-pro", 30_000), (None, 50))
        self.assertIsNotNone(budget.reserve(10, "v-swift", 30_000)[0])
        budget.record_usage(reservation, SimpleNamespace(prompt_tokens=12_000, completion_tokens=2_000))
        self.assertIsNotNone(budget.reserve(10, "v-pro", 30_000)[0])

    def test_missing_and_invalid_usage_keep_the_reserved_tokens(self):
        budget = GatewayBudget(MODELS)
        first, _ = budget.reserve(0, "v-pro", 50_000)
        for usage in (
            None,
            SimpleNamespace(completion_tokens=0),
            SimpleNamespace(prompt_tokens=None, completion_tokens=0),
            SimpleNamespace(prompt_tokens=-1, completion_tokens=0),
            SimpleNamespace(prompt_tokens=True, completion_tokens=0),
        ):
            budget.record_usage(first, usage)
            self.assertEqual(budget.reserve(10, "v-pro", 4000), (None, 50))

    async def test_acquisition_expires_without_releasing_other_requests(self):
        clock = asyncio.get_running_loop().time
        budget = GatewayBudget(MODELS)
        self.assertIsNotNone(budget.reserve(clock(), "v-pro", 50_000)[0])
        self.assertIsNone(await budget.acquire(("v-pro",), 4000, clock() + 0.05))
        self.assertIsNone(budget.reserve(clock(), "v-pro", 4000)[0])
        self.assertFalse(budget._waiters)

    def test_image_data_is_estimated_as_pixels_and_not_base64_text(self):
        prompt = [{"role": "user", "content": [{"type": "text", "text": "Đọc tài liệu."}]}]
        text_only = estimate_tokens(prompt, [], 4096)
        prompt[0]["content"].append(
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + "a" * 50_000}}
        )
        self.assertEqual(estimate_tokens(prompt, [], 4096) - text_only, 4100)
