import unittest
from types import SimpleNamespace

from personal_harness.agent.gateway.budget import (
    GatewayBudget,
    estimate_tokens,
    shared_budget,
)

MODELS = {'v-flash', 'v-swift', 'v-pro'}


class GatewayBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_instances_sharing_one_gateway_key_share_the_budget(self):
        budget = shared_budget('https://example.invalid/v1', 'example-key', MODELS)
        self.assertIs(budget, shared_budget('https://example.invalid/v1/', 'example-key', MODELS))
        self.assertIsNot(budget, shared_budget('https://example.invalid/v1', 'other-key', MODELS))

    async def test_rate_limit_cooldown_applies_to_all_models_for_the_key(self):
        budget = GatewayBudget(MODELS)
        budget.defer(60)
        reservation, delay = budget.reserve(budget.cooldown - 45, 'v-flash', 1000)
        self.assertIsNone(reservation)
        self.assertEqual(delay, 45)

    def test_requests_across_models_share_the_20_request_window(self):
        budget = GatewayBudget(MODELS)
        for number in range(20):
            reservation, _ = budget.reserve(number, 'v-pro' if number % 2 else 'v-swift', 800)
            self.assertIsNotNone(reservation)
        self.assertEqual(budget.reserve(20, 'v-flash', 800), (None, 40))
        self.assertIsNotNone(budget.reserve(60, 'v-flash', 800)[0])

    def test_model_token_reservation_uses_gateway_usage_to_release_capacity(self):
        budget = GatewayBudget(MODELS)
        reservation, _ = budget.reserve(0, 'v-pro', 30_000)
        self.assertEqual(budget.reserve(10, 'v-pro', 30_000), (None, 50))
        self.assertIsNotNone(budget.reserve(10, 'v-swift', 30_000)[0])
        reservation.record_usage(SimpleNamespace(prompt_tokens=12_000, completion_tokens=2_000))
        self.assertIsNotNone(budget.reserve(10, 'v-pro', 30_000)[0])

    def test_image_data_is_estimated_as_pixels_and_not_base64_text(self):
        prompt = [{'role': 'user', 'content': [{'type': 'text', 'text': 'Đọc tài liệu.'}]}]
        text_only = estimate_tokens(prompt, [], 4096)
        prompt[0]['content'].append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + 'a' * 50_000}})
        self.assertEqual(estimate_tokens(prompt, [], 4096) - text_only, 4100)
