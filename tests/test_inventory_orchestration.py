import asyncio
import json
import unittest

from personal_harness.agent.gateway.budget import GatewayBudget
from personal_harness.minimal_harness import initial_reads


class InventoryOrchestrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_quota_uses_the_next_eligible_model_without_waiting_a_minute(self):
        clock = asyncio.get_running_loop().time
        models = ('v-pro', 'v-swift', 'v-flash')
        budget = GatewayBudget(models)
        self.assertIsNotNone(budget.reserve(clock(), 'v-pro', 50_000)[0])
        self.assertIsNotNone(budget.reserve(clock(), 'v-swift', 65_000)[0])
        reservation = await budget.acquire(models, 10_000, clock() + 1)
        self.assertEqual(reservation.model, 'v-flash')

    def test_preflight_reads_only_explicit_task_sources_and_reuses_the_cookie_path(self):
        task = (
            'Cập nhật các bản ghi ở https://app.local:8443/admin theo `/app/files/quy định.pdf` và /app/files/data.pdf.\n'
            'Dùng phiên trong `/app/.session`.\n'
            'Ảnh chứng từ nằm ở `/app/files/form 1.png`.\n'
            'Không đọc `/app/files/old.pdf`.\n'
            'Đừng truy cập https://ignored.local.\n'
            'Các trang https://outside.example.test và https://external.local.example.test không liên quan.'
        )
        arguments = [(tool.name, json.loads(tool.arguments)) for tool in initial_reads(task)]
        self.assertEqual(arguments, [
            ('read_document', {'path': '/app/files/quy định.pdf', 'max_pages': 4}),
            ('read_document', {'path': '/app/files/data.pdf', 'max_pages': 4}),
            ('read_web', {'urls': ['https://app.local:8443/admin'], 'cookie_file': '/app/.session', 'inspect_scripts': True}),
            ('view_image', {'path': '/app/files/form 1.png'}),
        ])

    def test_preflight_excludes_a_session_on_a_line_the_instruction_disallows(self):
        instruction = (
            'Mở https://app.local/admin.\n'
            'Không dùng phiên trong `/app/old.session`.\n'
            'Đọc dữ liệu từ `/app/files/source.pdf`.\n'
        )
        for web_workflow in (False, True):
            with self.subTest(web_workflow=web_workflow):
                reads = initial_reads(instruction, web_workflow=web_workflow)
                self.assertEqual([tool.name for tool in reads], ['read_document'])

                reads = initial_reads(instruction + 'Dùng `/app/active.session`.', web_workflow=web_workflow)
                self.assertEqual([tool.name for tool in reads], ['read_document', 'read_web'])
                self.assertEqual(json.loads(reads[1].arguments)['cookie_file'], '/app/active.session')
