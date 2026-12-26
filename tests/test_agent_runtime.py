import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from harbor.models.agent.context import AgentContext
from openai import APITimeoutError, RateLimitError

from personal_harness.minimal_harness import MinimalAgent, bounded_messages, solving_messages
from personal_harness.tool_runtime import BUILD_JSON, json_output_requirements, json_tool_for, output_paths, run_shell, run_tool
from personal_harness.trajectory import record_usage, redact_secrets


class ToolRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_image_transcription_requires_a_seen_source_when_tracking_is_enabled(self):
        path = '/app/files/form.png'
        notes = SimpleNamespace(return_code=0, stdout='{"path":"/tmp/notes.json"}', stderr='')
        environment = SimpleNamespace(exec=AsyncMock(return_value=notes))
        call = SimpleNamespace(name='record_image_text', arguments=json.dumps({
            'sources': [{'path': path, 'text': 'Mã: 0004'}],
        }))

        _, rejected = await run_tool(environment, call, observed_image_paths=set())
        self.assertEqual(rejected['error'], 'unobserved_source')
        self.assertEqual(rejected['paths'], [path])
        environment.exec.assert_not_awaited()
        _, accepted = await run_tool(environment, call, observed_image_paths={path})
        self.assertEqual(accepted['path'], '/tmp/notes.json')
        environment.exec.assert_awaited_once()

    async def test_failed_script_preserves_prior_web_write_responses(self):
        script_result = SimpleNamespace(return_code=1, stdout='',
                                        stderr='HARNESS_WEB_WRITE=POST /records HTTP 201\nNameError: bad name\n')
        environment = SimpleNamespace(exec=AsyncMock(return_value=script_result))
        result = await run_shell(environment, {'command': 'update rows'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['http_write_responses'], {'total': 1, 'sample': ['POST /records HTTP 201']})
        self.assertEqual(result['stderr'], 'NameError: bad name\n')

    async def test_harbor_docker_timeout_is_available_as_a_tool_result(self):
        environment = SimpleNamespace(exec=AsyncMock(side_effect=RuntimeError('Command timed out after 60 seconds')))
        result = await run_shell(environment, {'command': 'probe'})
        self.assertEqual(result['error'], 'timeout')
        self.assertIn('kiểm tra trạng thái', result['message'])

    async def test_large_shell_result_preserves_samples_and_error(self):
        stdout = "head" + "x" * 10_000 + "tail"
        result = SimpleNamespace(stdout=stdout, stderr="request failed", return_code=3)
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))

        output = await run_shell(environment, {"command": "show-data"})

        self.assertEqual(output["exit_code"], 3)
        self.assertEqual(output["stdout_chars"], len(stdout))
        self.assertEqual(output["truncated"], ["stdout"])
        self.assertTrue(output["stdout"].startswith("head"))
        self.assertTrue(output["stdout"].endswith("tail"))
        self.assertEqual(output["stderr"], "request failed")

    async def test_json_builder_only_writes_declared_outputs(self):
        path = "/app/output/report.json"
        result = SimpleNamespace(stdout="saved", stderr="", return_code=0)
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))
        call = SimpleNamespace(name="build_json", arguments=json.dumps({"script": "result = {}", "path": path}))

        _, rejected = await run_tool(environment, call, json_outputs=("/app/output/other.json",))
        self.assertFalse(rejected["ok"])
        environment.exec.assert_not_awaited()
        call.arguments = json.dumps({"script": "result = {}"})
        _, accepted = await run_tool(environment, call, json_outputs=(path,))
        self.assertTrue(accepted["ok"])
        self.assertIn("result = {}", environment.exec.await_args.args[0])
        self.assertEqual(json_tool_for((path,))["function"]["parameters"]["required"], ["script"])

    def test_json_builder_preserves_the_saved_data_and_can_read_live_state(self):
        url = 'https://example.test/rows'
        fetch = MagicMock(return_value={'amount': 6})
        helper = SimpleNamespace(fetch_json=fetch, fetch_json_pages=MagicMock(), fetch_page=MagicMock(), submit_form=MagicMock(),
                                 origin=lambda url: 'example.test')
        with tempfile.TemporaryDirectory() as directory:
            output_root = Path(directory)
            source = output_root / 'source.json'
            output = output_root / 'report.json'
            source.write_text('{"amount": 4}', encoding='utf-8')
            sources = {url: {'json_path': str(source), 'cookie_file': '/app/.session'}}
            script = f'result = {{"before": load_json({url!r})["amount"], "after": fetch_json({url!r})["amount"]}}'
            args = ['build_json', str(output), directory, script, json.dumps(sources), '["before", "after"]']
            program = BUILD_JSON.replace("Path('/app/output')", f"Path({directory!r})")
            with patch.dict(sys.modules, {'task_web': helper}), patch.object(sys, 'argv', args), patch.object(sys, 'path', sys.path.copy()):
                exec(program, {})
            self.assertEqual(json.loads(output.read_bytes()), {'before': 4, 'after': 6})
        fetch.assert_called_once_with(url, cookie_file='/app/.session', method='GET', body=None, allow_repeat=False)

    def test_paths_are_taken_from_the_instruction(self):
        instruction = (
            "Lưu `/app/output/báo cáo.json` và /app/output/table.csv. "
            "Kiểm tra `/app/output/`, /app/output/*.csv, /app/input.json và `/app/output/../input.json`."
        )
        self.assertEqual(output_paths(instruction), ["/app/output/báo cáo.json", "/app/output/table.csv"])

    def test_json_key_contract_comes_from_the_output_paragraph(self):
        path = "/app/output/report.json"
        prompt = f"Ghi `{path}`, dùng các khóa (`item`, `total`).\n\nDữ liệu nguồn có các khóa (`raw`, `id`)."
        self.assertEqual(json_output_requirements(prompt, [path]), {path: ("item", "total")})
        self.assertEqual(json_output_requirements("Chỉ đọc các khóa (`raw`, `id`).", [path]), {})

    def test_json_contract_uses_top_level_keys_in_fenced_template(self):
        path = '/app/output/result.json'
        prompt = (
            f'Ghi vào `{path}` theo cấu trúc sau.\n\n'
            '```json\n{"items": [{"id": "<mã>", "value": <số>}], "total": <số nguyên>}\n```\n'
        )
        self.assertEqual(json_output_requirements(prompt, [path]), {path: ('items', 'total')})

    def test_context_preserves_call_ids_and_recent_messages(self):
        messages = [{"role": "system", "content": "instructions"}]
        for number in range(8):
            messages.append({"role": "assistant", "tool_calls": [{"id": str(number)}]})
            messages.append({"role": "tool", "tool_call_id": str(number), "content": "x" * 5000})

        compacted, count, size = bounded_messages(messages)

        self.assertGreater(count, 0)
        self.assertLessEqual(size, 24_000)
        self.assertEqual(len(compacted), len(messages))
        self.assertEqual(compacted[-6:], messages[-6:])
        self.assertEqual(compacted[2]["tool_call_id"], "0")
        self.assertEqual(len(messages[2]["content"]), 5000)

    def test_context_keeps_short_policy_document_before_large_shell_output(self):
        messages = [{"role": "system", "content": "instructions"}]
        for number, name in enumerate(("read_document", *("run_shell",) * 5)):
            call_id = str(number)
            messages.extend([
                {"role": "assistant", "tool_calls": [{"id": call_id, "function": {"name": name}}]},
                {"role": "tool", "tool_call_id": call_id, "content": "policy" if number == 0 else "x" * 5000},
            ])
        messages[2]["content"] = "policy" * 740

        compacted, _, size = bounded_messages(messages)

        self.assertEqual(compacted[2], messages[2])
        self.assertLess(len(compacted[4]["content"]), len(messages[4]["content"]))
        self.assertLessEqual(size, 24_000)

    def test_timeout_context_keeps_recent_images_and_earlier_image_labels(self):
        messages = [{'role': 'system', 'content': 'instructions'}, {'role': 'user', 'content': 'task'}]
        for number in range(3):
            messages.append({'role': 'user', 'content': [
                {'type': 'text', 'text': f'Image {number}'},
                {'type': 'image_url', 'image_url': {'url': f'old-data-{number}'}},
            ]})

        compacted, _, _ = bounded_messages(messages, image_limit=2)

        self.assertEqual(compacted[2]['content'], 'Image 0')
        self.assertEqual(compacted[3:], messages[3:])
        self.assertEqual(messages[2]['content'][1]['image_url']['url'], 'old-data-0')

    def test_solving_context_keeps_source_and_rule_observations(self):
        messages = [{"role": "system", "content": "instructions"}, {"role": "user", "content": "task"}]
        for name in ("read_document", "run_shell", "record_rules", "build_json"):
            messages.extend([
                {"role": "assistant", "tool_calls": [{"id": name, "function": {"name": name}}]},
                {"role": "tool", "tool_call_id": name, "content": name},
            ])

        retained = solving_messages(messages)

        self.assertEqual([m["tool_call_id"] for m in retained if m["role"] == "tool"],
                         ["read_document", "record_rules", "build_json"])
        self.assertEqual(retained[:2], messages[:2])

    async def test_record_rules_uses_keys_declared_in_the_task(self):
        path = "/app/output/report.json"
        rules = {"total": ["Sum verified input amounts."]}
        call = SimpleNamespace(name="record_rules", arguments=json.dumps(rules))
        _, result = await run_tool(None, call, json_outputs=(path,), json_requirements={path: ("total",)})
        self.assertEqual(result, {"ok": True, "rules": rules})

    async def test_output_writer_checks_files_even_when_a_script_exits_successfully(self):
        path = "/app/output/report.csv"
        results = [{"path": path, "status": "missing_file"}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout="diagnostics only", stderr=""),
            SimpleNamespace(return_code=0, stdout=json.dumps(results)),
        ]))
        call = SimpleNamespace(name="write_outputs", arguments='{"command":"echo diagnostics only"}')

        _, result = await run_tool(environment, call, expected_outputs=[path])

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "output_incomplete")
        self.assertEqual(result["output_checks"], results)

    async def test_output_writer_returns_a_reusable_script_after_failure(self):
        path = '/tmp/harness-write-Ab12Cd34.sh'
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=1, stdout=f'HARNESS_SCRIPT={path}\ncalculating\n', stderr='NameError: missing value',
        )))
        call = SimpleNamespace(name='write_outputs', arguments=json.dumps({'command': "python3 -c 'print(missing)'"}))

        _, result = await run_tool(environment, call, expected_outputs=['/app/output/report.csv'])

        self.assertFalse(result['ok'])
        self.assertEqual(result['script_path'], path)
        self.assertEqual(result['stdout'], 'calculating\n')
        self.assertIn('bash "$script"', environment.exec.await_args.args[0])

    def test_logging_masks_credentials(self):
        value = "session=app-cookie, Authorization: Bearer shared-token, key=team-secret"
        self.assertEqual(redact_secrets(value, "team-secret"),
                         "session=[redacted], Authorization: Bearer [redacted], key=[redacted]")
        self.assertEqual(redact_secrets('cookies = {"session": "app-cookie"}', "team-secret"),
                         'cookies = {"session": "[redacted]"}')

    def test_usage_totals_include_every_model(self):
        context = AgentContext(model_usage={})
        first = SimpleNamespace(prompt_tokens=100, completion_tokens=10, prompt_tokens_details=None)
        second = SimpleNamespace(prompt_tokens=25, completion_tokens=7,
                                 prompt_tokens_details=SimpleNamespace(cached_tokens=5))
        record_usage(context, "first", first)
        record_usage(context, "second", second)

        self.assertEqual((context.n_input_tokens, context.n_output_tokens, context.n_cache_tokens), (125, 17, 5))
        self.assertEqual(context.model_usage["second"].n_input_tokens, 25)


class AgentLoopTests(unittest.IsolatedAsyncioTestCase):
    def test_harbor_accepts_the_requested_turn_limit(self):
        self.assertEqual(MinimalAgent.parse_options({"max_turns": 3}).max_turns, 3)
        self.assertEqual(MinimalAgent.parse_options().max_turns, 16)

    @staticmethod
    def response(content="Done", finish_reason="stop", tool_calls=()):
        return SimpleNamespace(id="test-response", usage=None, choices=[SimpleNamespace(
            finish_reason=finish_reason, message=SimpleNamespace(content=content, tool_calls=tool_calls),
        )])

    async def run_agent(self, responses, environment, *, turns, instruction,
                        model="vnptai-hackathon-2026/v-flash", specialist=None, additional_models=()):
        client = MagicMock()
        client.__aenter__.return_value = client
        client.chat.completions.create = AsyncMock(side_effect=responses)
        context = AgentContext()
        with tempfile.TemporaryDirectory() as directory:
            agent = SimpleNamespace(
                max_turns=turns, logs_dir=Path(directory), session_id="test", name=lambda: "agent",
                version=lambda: "test", options=MinimalAgent.parse_options({"specialist_model": specialist}),
                model_connection=SimpleNamespace(
                    model_id=model, api_key="secret", resolved_base_url="https://example.invalid",
                ),
            )
            models = ",".join(filter(None, (model, specialist, *additional_models)))
            with patch.dict("os.environ", {"VNPTAI_MODELS": models}), patch(
                "personal_harness.minimal_harness.AsyncOpenAI", return_value=client,
            ):
                await MinimalAgent.run(agent, instruction, environment, context)
            trajectory = json.loads((agent.logs_dir / "trajectory.json").read_text(encoding="utf-8"))
        return client.chat.completions.create, trajectory

    async def test_review_can_use_a_specialist_within_the_same_turn_budget(self):
        path = "/app/output/report.json"
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "ok"}]),
        )))
        requests, trace = await self.run_agent(
            [self.response(), self.response()], environment, turns=8,
            instruction=f"Ghi `{path}`.", specialist="vnptai-hackathon-2026/v-pro",
        )

        self.assertEqual([request.kwargs["model"] for request in requests.await_args_list],
                         ["vnptai-hackathon-2026/v-flash", "vnptai-hackathon-2026/v-pro"])
        self.assertEqual(requests.await_args.kwargs["reasoning_effort"], "medium")
        self.assertEqual(trace["extra"]["run_metadata"]["requests_by_model"],
                         {"vnptai-hackathon-2026/v-flash": 1, "vnptai-hackathon-2026/v-pro": 1})

    async def test_swift_requests_use_the_gateway_thinking_option(self):
        requests, trace = await self.run_agent(
            [self.response()], SimpleNamespace(), turns=1, instruction="Đọc dữ liệu.", model="vnptai-hackathon-2026/v-swift",
        )

        self.assertEqual(requests.await_args.kwargs["extra_body"], {"chat_template_kwargs": {"enable_thinking": True}})
        self.assertEqual(requests.await_args.kwargs["max_tokens"], 8192)
        self.assertTrue(trace["extra"]["run_metadata"]["enable_thinking"])

    async def test_workbook_sources_and_saved_writer_are_available_before_first_model_request(self):
        output = '/app/output/result.xlsx'
        workbook = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'sheets': ['Data'], 'overview': [{'columns_total': 44}],
        }))
        rules = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'lines': ['Policy last clause']}))
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[workbook, rules, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Dùng `/app/files/source.xlsx` và `/app/files/policy.pdf`. Lưu vào `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertIn('Policy last clause', kwargs['messages'][1]['content'])
        self.assertIn('"columns_total": 44', kwargs['messages'][1]['content'])
        self.assertEqual([tool['function']['name'] for tool in kwargs['tools']].count('write_outputs'), 1)
        prefetch = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual(prefetch[0]['arguments'], {'path': '/app/files/source.xlsx', 'overview': True})
        self.assertEqual(prefetch[1]['arguments'], {'path': '/app/files/policy.pdf', 'max_pages': 4})

    async def test_saved_workbook_requests_an_executable_audit_before_finishing(self):
        output = '/app/output/result.xlsx'
        workbook = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'sheets': ['Data']}))
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[workbook, check]))
        requests, _ = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Tính bảng từ `/app/files/source.xlsx`. Lưu vào `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertEqual(kwargs['tool_choice']['function']['name'], 'run_shell')
        self.assertIn('phép tính độc lập', kwargs['messages'][0]['content'])

    async def test_local_image_extraction_lists_the_directory_and_prefetches_a_bounded_batch(self):
        output = '/app/output/rows.csv'
        sources = [f'/app/files/scans/{number}.png' for number in range(5)]
        listing = SimpleNamespace(return_code=0, stdout=json.dumps(sources), stderr='')
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'media_type': 'image/png', 'region': None,
            'size': [800, 600], 'image_base64': f'frame-{number}',
        })) for number, source in enumerate(sources[:4])]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[listing, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Đọc ảnh trong `/app/files/scans/` và ghi `{output}`.',
        )

        kwargs = requests.await_args.kwargs
        self.assertIn('/app/files/scans/4.png', kwargs['messages'][1]['content'])
        pictures = [part for part in kwargs['messages'][-1]['content'] if part['type'] == 'image_url']
        self.assertEqual(len(pictures), 4)
        self.assertEqual([tool['function']['name'] for tool in kwargs['tools']].count('write_outputs'), 1)
        self.assertNotIn('frame-0', json.dumps(trace))

    async def test_local_scanned_pdf_prefetches_and_labels_the_boundary_pages(self):
        source = '/app/files/source.pdf'
        output = '/app/output/extract.txt'
        text_layer = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page_count': 6, 'lines': [], 'hint': 'Không có lớp chữ.',
        }))
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page': page, 'media_type': 'image/png',
            'region': None, 'size': [1200, 1600], 'image_base64': f'pdf-frame-{page}',
        })) for page in (1, 6)]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[text_layer, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1,
            instruction=f'Trích thông tin trong `{source}` và ghi vào `{output}`.',
        )

        parts = requests.await_args.kwargs['messages'][-1]['content']
        self.assertEqual([part['text'] for part in parts if part['type'] == 'text'],
                         [f'Ảnh nguồn được chỉ định trong đề: {source}, trang {page}.' for page in (1, 6)])
        reads = [step['extra']['initial_read'] for step in trace['steps'] if 'initial_read' in step.get('extra', {})]
        self.assertEqual([read['arguments'].get('page') for read in reads], [None, 1, 6])
        self.assertNotIn('pdf-frame', json.dumps(trace))

    async def test_handwritten_sources_are_recorded_one_full_image_at_a_time(self):
        first, second = '/app/files/form-a.png', '/app/files/form-b.png'
        output = '/app/output/extract.csv'

        def frame(source, content):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'path': source, 'media_type': 'image/png', 'region': None,
                'size': [800, 600], 'image_base64': content,
            }))

        def call(call_id, name, arguments):
            entry = MagicMock(id=call_id, type='function')
            entry.function.name, entry.function.arguments = name, json.dumps(arguments)
            entry.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': name, 'arguments': entry.function.arguments,
            }}
            return entry

        recorded = SimpleNamespace(return_code=0, stdout='{"path":"/tmp/observations.json"}', stderr='')
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        reads = [call('first', 'record_image_text', {'sources': [{'path': first, 'text': 'Mã: 0004'}]}),
                 call('view', 'view_image', {'path': second}),
                 call('second', 'record_image_text', {'sources': [{'path': second, 'text': 'Mã: 0005'}]})]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            frame(first, 'image-a'), recorded, frame(second, 'image-b'), recorded, check,
        ]))
        requests, trace = await self.run_agent(
            [*(self.response(tool_calls=[read]) for read in reads), self.response()], environment, turns=8,
            instruction=f'Đọc biểu mẫu viết tay trong `{first}` và `{second}`. Ghi `{output}`.',
        )

        for turn, expected, old in ((0, 'image-a', 'image-b'), (2, 'image-b', 'image-a')):
            request = requests.await_args_list[turn].kwargs
            self.assertEqual(request['tool_choice']['function']['name'], 'record_image_text')
            self.assertIn(f'base64,{expected}', json.dumps(request['messages']))
            self.assertNotIn(f'base64,{old}', json.dumps(request['messages']))
        self.assertEqual(trace['steps'][1]['extra']['initial_read']['arguments'], {'path': first})
        self.assertTrue(trace['extra']['run_metadata']['image_transcription_saved'])

    async def test_document_tool_batch_reports_when_a_fifth_image_is_deferred(self):
        source = '/app/files/source.pdf'
        output = '/app/output/extract.txt'
        text_layer = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page_count': 5, 'lines': ['Nội dung'],
        }))
        calls = []
        for page in range(1, 6):
            call_id = f'image-{page}'
            args = json.dumps({'path': source, 'page': page})
            call = MagicMock(id=call_id, type='function')
            call.function.name, call.function.arguments = 'view_image', args
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': 'view_image', 'arguments': args,
            }}
            calls.append(call)
        frames = [SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'page': page, 'region': None, 'media_type': 'image/png',
            'image_base64': f'frame-{page}',
        })) for page in range(1, 5)]
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[text_layer, *frames, check]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=calls), self.response()], environment, turns=6,
            instruction=f'Trích thông tin trong `{source}` và ghi vào `{output}`.',
        )

        second = requests.await_args_list[1].kwargs['messages']
        self.assertEqual(sum(part['type'] == 'image_url' for part in second[-1]['content']), 4)
        result = json.loads(trace['steps'][2]['observation']['results'][-1]['content'])
        self.assertEqual(result['error'], 'image_batch_limit')
        self.assertEqual(environment.exec.await_count, 6)

    async def test_desktop_routes_the_initial_screen_to_pro(self):
        image = "test-encoded-screen"
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            "ok": True, "path": "màn hình :42", "size": [640, 480], "media_type": "image/png",
            "coordinates": True, "image_base64": image,
        }))
        environment = SimpleNamespace(exec=AsyncMock(return_value=screenshot))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1, instruction="Thao tác trên `DISPLAY=:42`.",
            additional_models=("vnptai-hackathon-2026/v-pro",),
        )

        request = requests.await_args.kwargs
        self.assertEqual(request["model"], "vnptai-hackathon-2026/v-pro")
        self.assertEqual(request["messages"][-1]["content"][-1]["image_url"]["url"], f"data:image/png;base64,{image}")
        self.assertEqual(trace["extra"]["run_metadata"]["initial_model_reason"], "desktop_visual_workflow")
        self.assertTrue(trace["steps"][1]["extra"]["initial_read"]["arguments"]["coordinates"])
        self.assertNotIn(image, json.dumps(trace))

    async def test_remote_desktop_replay_requires_a_changed_screen_or_a_different_action(self):
        def tool_call(key, action):
            function = {'name': 'view_remote_screen', 'arguments': json.dumps({'actions': [action]})}
            call = MagicMock(id=key, type='function', function=SimpleNamespace(**function))
            call.model_dump.return_value = {'id': key, 'type': 'function', 'function': function}
            return call

        def screenshot(fingerprint, applied):
            return SimpleNamespace(return_code=0, stdout=json.dumps({
                'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
                'image_base64': 'test-image', 'media_type': 'image/png',
                'frame_sha256': fingerprint, 'actions_applied': applied,
            }))

        click = {'type': 'click', 'x': 25, 'y': 40}
        calls = (tool_call('click', click), tool_call('replay', click), tool_call('back', {'type': 'back'}))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot('A', 0), screenshot('A', 1), screenshot('B', 1)]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]) for call in calls], environment, turns=3,
            instruction='Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`).',
        )
        results = [json.loads(result['content']) for step in trace['steps']
                   for result in (step.get('observation') or {}).get('results', [])]
        self.assertEqual(environment.exec.await_count, 3)
        first = requests.await_args_list[0].kwargs
        self.assertEqual(first['tool_choice']['function']['name'], 'view_remote_screen')
        self.assertEqual(first['max_tokens'], 4096)
        self.assertNotIn('read_web', [tool['function']['name'] for tool in first['tools']])
        self.assertIn('screen_notice', results[0])
        self.assertEqual(results[1]['error'], 'unchanged_screen')
        self.assertNotIn('screen_notice', results[2])

    async def test_remote_checkpoints_reach_the_model_and_trajectory_excludes_the_pixels(self):
        output = '/app/output/report.json'
        actions = [{'type': 'visit_links', 'values': ['HS-14'], 'text': 'Danh sách'}]
        function = {'name': 'view_remote_screen', 'arguments': json.dumps({'actions': actions})}
        call = MagicMock(id='visit', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'visit', 'type': 'function', 'function': function}
        base = {'ok': True, 'path': '/tmp/current.png', 'size': [1280, 720], 'region': None,
                'media_type': 'image/png', 'image_base64': 'base-pixels', 'frame_sha256': 'same-frame'}
        labels = [{'text': text, 'center': [50, 100 + index * 24]}
                  for index, text in enumerate(('Hồ sơ số 14', 'Ngày lập 01/02/2026', 'Dấu xác nhận'))]
        checkpoint = {**base, 'path': '/tmp/checkpoint.png', 'after_action': 1, 'image_base64': 'checkpoint-pixels',
                      'target_label': 'HS-14', 'labels': labels}
        finished = {**base, 'actions_applied': 4, 'checkpoints': [checkpoint]}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(view))
            for view in (base, [{'path': output, 'status': 'ok'}], finished)
        ]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        messages = requests.await_args_list[1].kwargs['messages']
        self.assertIn('data:image/png;base64,checkpoint-pixels', str(messages[-1]['content']))
        evidence = next(m['content'] for m in messages if m['role'] == 'user' and isinstance(m['content'], str)
                        and m['content'].startswith('Ảnh đã lấy sau khi mở'))
        self.assertIn('Dấu xác nhận', evidence)
        self.assertIn('/tmp/checkpoint.png', str(trace))
        self.assertNotIn('checkpoint-pixels', str(trace))
        self.assertNotIn('screen_notice', str(trace))

    async def test_standalone_browser_action_is_normalized_and_keeps_its_image(self):
        original = {'name': 'switch_tab', 'arguments': '{"index":"1"}'}
        call = MagicMock(id='tab', type='function', function=SimpleNamespace(**original))
        call.model_dump.return_value = {'id': 'tab', 'type': 'function', 'function': original}
        view = {'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
                'image_base64': 'screen-pixels', 'media_type': 'image/png', 'frame_sha256': 'frame'}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0, stdout=json.dumps(view))))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction='Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`).',
        )
        messages = requests.await_args_list[1].kwargs['messages']
        routed = next(message['tool_calls'][0]['function'] for message in messages if message.get('tool_calls'))
        self.assertEqual(routed['name'], 'view_remote_screen')
        self.assertEqual(json.loads(routed['arguments']), {'actions': [{'type': 'switch_tab', 'index': 1}]})
        self.assertIn('data:image/png;base64,screen-pixels', str(messages[-1]['content']))
        self.assertNotIn('screen-pixels', str(trace))

    async def test_desktop_progress_is_reused_in_later_model_requests(self):
        output = '/app/output/report.json'
        function = {'name': 'record_desktop_progress', 'arguments': json.dumps({'items': [
            {'item': 'Mục đang xem', 'observed': 'Mã gốc 024', 'to_do': 'Lưu và xác minh'},
        ]})}
        call = MagicMock(id='progress', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'progress', 'type': 'function', 'function': function}
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': '/tmp/screen.png', 'size': [1280, 720], 'region': None,
            'image_base64': 'screen-pixels', 'media_type': 'image/png', 'frame_sha256': 'frame',
        }))
        output_check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot, output_check]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        following_messages = requests.await_args_list[1].kwargs['messages']
        saved = next(message for message in following_messages if message['role'] == 'user'
                     and isinstance(message['content'], str)
                     and message['content'].startswith('Bảng theo dõi'))
        self.assertIn('Mã gốc 024', saved['content'])
        self.assertIn('Lưu và xác minh', saved['content'])
        self.assertIn('record_desktop_progress', str(trace))

    async def test_remote_json_uses_desktop_for_app_and_json_builder_for_report(self):
        output = '/app/output/answer.json'
        screenshot = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': '/tmp/current.png', 'size': [1280, 720], 'region': None,
            'media_type': 'image/png', 'image_base64': 'base-pixels', 'frame_sha256': 'frame',
        }))
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': output, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[screenshot, missing, missing]))
        function = {'name': 'run_shell', 'arguments': '{"command":"check"}'}
        call = MagicMock(id='shell', type='function', function=SimpleNamespace(**function))
        call.model_dump.return_value = {'id': 'shell', 'type': 'function', 'function': function}
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment, turns=2,
            instruction=f'Dùng màn hình desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        tools = {tool['function']['name'] for tool in requests.await_args_list[0].kwargs['tools']}
        self.assertTrue({'view_remote_screen', 'record_image_text', 'build_json'} <= tools)
        self.assertFalse({'read_web', 'run_shell', 'read_document', 'read_table'} & tools)
        self.assertEqual(requests.await_args_list[1].kwargs['tool_choice']['function']['name'], 'build_json')
        self.assertIn('desktop_json_workflow', str(trace))
        self.assertEqual(environment.exec.await_count, 3)

    async def test_web_update_keeps_service_actions_available_after_reading_multiple_tables(self):
        call = MagicMock(id='read-pages', type='function')
        call.function.name = 'read_web'
        call.function.arguments = '{"urls":["https://example.test/a","https://example.test/b"]}'
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': {
            'name': 'read_web', 'arguments': call.function.arguments,
        }}
        pages = [{'url': f'https://example.test/{name}', 'tables': [{}]} for name in ('a', 'b')]
        web_result = SimpleNamespace(return_code=0, stdout=json.dumps({'ok': True, 'helper_dir': '/tmp/web',
                                                                      'pages': pages}))
        path = '/app/output/result.json'
        file_check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[*([web_result] * 3), file_check, *([web_result] * 3)]))
        requests, _ = await self.run_agent(
            [*([self.response(tool_calls=[call])] * 6), self.response(), self.response()], environment, turns=8,
            instruction=f'Cập nhật bản ghi trên https://example.test/a. Sau đó ghi `{path}`.',
        )
        self.assertNotIn('tool_choice', requests.await_args_list[4].kwargs)
        self.assertIn('Ghi báo cáo trong cùng lượt', requests.await_args_list[4].kwargs['messages'][0]['content'])
        end = requests.await_args_list[5].kwargs
        self.assertEqual(end['tool_choice']['function']['name'], 'write_outputs')
        self.assertIn('Không gửi lại thao tác đã thành công', end['messages'][0]['content'])

    async def test_web_report_is_requested_when_remaining_time_reaches_the_write_reserve(self):
        path = '/app/output/result.json'
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        ok = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'ok'}]))
        call = MagicMock(id='write', type='function')
        call.function.name = 'write_outputs'
        call.function.arguments = '{"command":"write report"}'
        call.model_dump.return_value = {'id': call.id, 'type': 'function', 'function': {
            'name': call.function.name, 'arguments': call.function.arguments,
        }}
        shell = SimpleNamespace(return_code=0, stdout='', stderr='')
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[missing, shell, ok, ok]))
        with patch('personal_harness.minimal_harness.TIME_BUDGET_SECONDS', 125):
            requests, _ = await self.run_agent(
                [self.response(tool_calls=[call]), self.response()], environment, turns=5,
                instruction=f'Cập nhật bản ghi trên https://example.test/a. Sau đó ghi `{path}`.',
            )
        self.assertEqual(requests.await_args_list[0].kwargs['tool_choice']['function']['name'], 'write_outputs')

    async def test_partial_service_write_prompts_state_verification_before_retry(self):
        path = '/app/output/result.json'
        mutation = MagicMock(id='save', type='function')
        mutation.function.name = 'run_shell'
        mutation.function.arguments = json.dumps({'command': "fetch_json(url, method='POST', body=payload)"})
        mutation.model_dump.return_value = {'id': mutation.id, 'type': 'function', 'function': {
            'name': 'run_shell', 'arguments': mutation.function.arguments,
        }}
        shell = SimpleNamespace(return_code=1, stdout='', stderr='HARNESS_WEB_WRITE=POST /records HTTP 201\nNameError\n')
        missing = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': path, 'status': 'missing_file'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[shell, missing]))

        requests, _ = await self.run_agent(
            [self.response(tool_calls=[mutation]), self.response(), self.response()], environment, turns=10,
            instruction=f'Cập nhật bản ghi trên https://example.test. Sau đó ghi `{path}`.',
        )

        next_request = requests.await_args_list[1].kwargs
        self.assertIn('Đọc lại trạng thái đích theo từng bản ghi trước khi gửi thêm', next_request['messages'][0]['content'])
        self.assertNotIn('tool_choice', next_request)

    async def test_successful_service_write_in_document_batch_requests_early_report(self):
        paths = ['/app/files/source/a.png', '/app/files/source/b.png']
        output = '/app/output/result.json'

        def call(call_id, name, arguments):
            function = {'name': name, 'arguments': json.dumps(arguments)}
            tool = MagicMock(id=call_id, type='function', function=SimpleNamespace(**function))
            tool.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': function}
            return tool

        def result(content, stderr=''):
            return SimpleNamespace(return_code=0, stdout=content, stderr=stderr)

        images = [result(json.dumps({'ok': True, 'path': path, 'region': None,
                                    'media_type': 'image/png', 'image_base64': 'image-data'})) for path in paths]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            result(json.dumps(paths)), *images, result('{"path":"/tmp/source.json"}'),
            result('', 'HARNESS_WEB_WRITE=POST /records HTTP 201\n'),
            result(json.dumps([{'path': output, 'status': 'missing_file'}])),
        ]))
        notes = call('notes', 'record_image_text', {'sources': [{'path': path, 'text': 'Input row'} for path in paths]})
        submit = call('submit', 'run_shell', {'command': 'apply selected records'})
        responses = [self.response(tool_calls=[notes]), self.response(tool_calls=[submit]), self.response(), self.response()]
        requests, trace = await self.run_agent(
            responses, environment, turns=10,
            instruction=f'Cập nhật https://example.local từ ảnh trong `/app/files/source/`. Ghi `{output}`.',
        )

        self.assertEqual(requests.await_args_list[2].kwargs['tool_choice']['function']['name'], 'write_outputs')
        self.assertTrue(trace['extra']['run_metadata']['report_requested_after_batch_write'])

    async def test_image_reaches_specialist_without_being_written_to_trajectory(self):
        call = MagicMock(id="image-call", type="function")
        call.function.name = "view_image"
        call.function.arguments = '{"path":"/app/input/image.png"}'
        call.model_dump.return_value = {"id": call.id, "type": "function", "function": {
            "name": call.function.name, "arguments": call.function.arguments,
        }}
        image = "base64-test-image"
        result = SimpleNamespace(return_code=0, stdout=json.dumps({
            "ok": True, "path": "/app/input/image.png", "region": None,
            "media_type": "image/png", "image_base64": image,
        }))
        environment = SimpleNamespace(exec=AsyncMock(return_value=result))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[call]), self.response()], environment,
            turns=2, instruction="Đọc ảnh.", specialist="vnptai-hackathon-2026/v-pro",
        )

        request = requests.await_args.kwargs
        self.assertEqual(request["model"], "vnptai-hackathon-2026/v-pro")
        self.assertEqual([message["role"] for message in request["messages"]],
                         ["system", "user", "assistant", "tool", "user"])
        self.assertEqual(request["messages"][-1]["content"][-1]["image_url"]["url"],
                         f"data:image/png;base64,{image}")
        self.assertNotIn(image, json.dumps(trace))

    async def test_agent_captures_image_data_before_continuing_a_file_workflow(self):
        def tool_call(call_id, name, arguments):
            call = MagicMock(id=call_id, type='function')
            call.function.name = name
            call.function.arguments = json.dumps(arguments)
            call.model_dump.return_value = {'id': call_id, 'type': 'function', 'function': {
                'name': name, 'arguments': call.function.arguments,
            }}
            return call

        source = '/app/files/source.png'
        target = '/app/output/report.json'
        view = tool_call('view', 'view_image', {'path': source})
        notes = tool_call('transcribe', 'record_image_text', {'sources': [{'path': source, 'text': 'ID | Qty\nA | 4'}]})
        probe = tool_call('probe', 'read_text', {'path': '/tmp/image-text-test.json'})
        image = SimpleNamespace(return_code=0, stdout=json.dumps({
            'ok': True, 'path': source, 'region': None, 'media_type': 'image/png', 'image_base64': 'test-image',
        }))
        saved = SimpleNamespace(return_code=0, stdout='{"ok":true,"path":"/tmp/image-text-test.json"}', stderr='')
        check = SimpleNamespace(return_code=0, stdout=json.dumps([{'path': target, 'status': 'ok'}]))
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[image, saved, saved, saved, check, saved]))
        requests, trace = await self.run_agent(
            [self.response(tool_calls=[view]), self.response(tool_calls=[notes]),
             *([self.response(tool_calls=[probe])] * 3), self.response()],
            environment, turns=9, instruction=f'Đọc bảng trong ảnh và ghi số liệu vào `{target}`.',
        )
        self.assertEqual(requests.await_args_list[1].kwargs['tool_choice']['function']['name'], 'record_image_text')
        self.assertNotIn('extra_body', requests.await_args_list[1].kwargs)
        self.assertNotIn('tool_choice', requests.await_args_list[2].kwargs)
        self.assertTrue(trace['extra']['run_metadata']['image_transcription_saved'])
        self.assertIn('data:image/png;base64,test-image', json.dumps(requests.await_args_list[3].kwargs['messages']))
        self.assertIn('/tmp/image-text-test.json', requests.await_args_list[3].kwargs['messages'][0]['content'])
        self.assertNotIn('data:image/png;base64,test-image', json.dumps(requests.await_args_list[4].kwargs['messages']))

    async def test_agent_gets_one_chance_to_repair_missing_output(self):
        path = "/app/output/report.json"

        def file_check(status):
            return SimpleNamespace(return_code=0, stdout=json.dumps([{"path": path, "status": status}]))

        call = MagicMock(id="safe-call", type="function")
        call.function.name = "run_shell"
        call.function.arguments = '{"command":"write file"}'
        call.model_dump.return_value = {"id": call.id, "type": "function", "function": {
            "name": "run_shell", "arguments": call.function.arguments,
        }}
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            file_check("missing_file"), SimpleNamespace(return_code=0, stdout="", stderr=""), file_check("ok"),
        ]))
        requests, trace = await self.run_agent(
            [self.response(), self.response(tool_calls=[call]), self.response()], environment,
            turns=3, instruction=f"Ghi kết quả vào `{path}`.",
        )

        self.assertEqual(requests.await_count, 3)
        repair = requests.await_args_list[1].kwargs["messages"][0]["content"]
        self.assertIn("missing_file", repair)
        final_review = requests.await_args_list[-1].kwargs["messages"][0]["content"]
        self.assertIn("Đối soát tệp đầu ra", final_review)
        self.assertTrue(trace["extra"]["run_metadata"]["output_review_requested"])
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_gateway_retry_and_length_recovery_share_request_budget(self):
        response = httpx.Response(429, headers={"Retry-After": "0"}, request=httpx.Request("POST", "https://example.invalid"))
        rate_limit = RateLimitError("temporarily unavailable", response=response, body=None)
        requests, trace = await self.run_agent(
            [rate_limit, self.response(finish_reason="length"), self.response()],
            SimpleNamespace(), turns=3, instruction="Đọc dữ liệu.",
        )

        self.assertEqual(requests.await_count, 3)
        self.assertEqual(trace["extra"]["run_metadata"]["gateway_retries"], 1)
        self.assertEqual(trace["extra"]["run_metadata"]["model_requests"], 3)
        self.assertIn("chưa chạy", requests.await_args_list[-1].kwargs["messages"][0]["content"])
        self.assertNotIn("extra_body", requests.await_args.kwargs)
        self.assertEqual(requests.await_args.kwargs["max_tokens"], 8192)
        self.assertEqual(sum(message["role"] == "system" for message in requests.await_args.kwargs["messages"]), 1)

    async def test_local_work_disables_reasoning_after_a_gateway_timeout(self):
        path = "/app/output/report.json"
        error = APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "missing_file"}]),
        )))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=0):
            requests, trace = await self.run_agent(
                [error, self.response(), self.response()], environment, turns=3,
                instruction=f"Ghi `{path}`.", model="vnptai-hackathon-2026/v-pro",
            )

        self.assertEqual(requests.await_args_list[0].kwargs["reasoning_effort"], "low")
        for request in requests.await_args_list[1:]:
            self.assertNotIn("reasoning_effort", request.kwargs)
            self.assertEqual(request.kwargs["max_tokens"], 8192)
        self.assertEqual(trace["extra"]["run_metadata"]["gateway_retries"], 1)

    async def test_timeout_recovery_uses_the_other_configured_model(self):
        error = APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=0):
            requests, trace = await self.run_agent(
                [error, error, self.response()], SimpleNamespace(), turns=3, instruction="Đọc dữ liệu.",
                model="vnptai-hackathon-2026/v-swift", specialist="vnptai-hackathon-2026/v-pro",
                additional_models=("vnptai-hackathon-2026/v-flash",),
            )
        self.assertEqual([request.kwargs['model'] for request in requests.await_args_list], [
            'vnptai-hackathon-2026/v-swift', 'vnptai-hackathon-2026/v-pro', 'vnptai-hackathon-2026/v-flash',
        ])
        for request in requests.await_args_list[1:]:
            self.assertNotIn('reasoning_effort', request.kwargs)
            self.assertNotIn('extra_body', request.kwargs)
            self.assertEqual(request.kwargs['timeout'], 40)
        self.assertEqual([step['extra']['image_limit'] for step in trace['steps'] if 'image_limit' in step.get('extra', {})],
                         [4, 2, 0])

    async def test_gateway_error_after_outputs_exist_allows_harbor_to_grade(self):
        path = "/app/output/report.json"
        response = httpx.Response(429, request=httpx.Request("POST", "https://example.invalid"))
        error = RateLimitError("temporarily unavailable", response=response, body=None)
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "ok"}]),
        )))
        with patch("personal_harness.minimal_harness.retry_delay", return_value=1000):
            _, trace = await self.run_agent(
                [self.response(), error], environment, turns=6, instruction=f"Ghi `{path}`.",
            )

        self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "gateway_error")
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_last_desktop_timeout_preserves_application_artifacts_for_harbor(self):
        output = '/app/output/report.json'
        screenshot = {'ok': True, 'size': [1280, 720], 'region': None, 'frame_sha256': 'frame'}
        missing = [{'path': output, 'status': 'missing_file'}]
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            SimpleNamespace(return_code=0, stdout=json.dumps(value)) for value in (screenshot, missing)
        ]))
        error = APITimeoutError(request=httpx.Request('POST', 'https://example.invalid'))
        requests, trace = await self.run_agent(
            [error], environment, turns=1,
            instruction=f'Dùng desktop ảo (`http://screen.local`, token ở `/app/.screen_token`). Ghi `{output}`.',
        )
        self.assertEqual(requests.await_count, 1)
        self.assertEqual(trace['extra']['run_metadata']['stop_reason'], 'gateway_error')
        self.assertEqual(trace['extra']['run_metadata']['output_checks'], missing)
        self.assertEqual(trace['steps'][-1]['extra']['error_type'], 'APITimeoutError')

    async def test_repeated_local_probe_moves_to_output_writer(self):
        path = "/app/output/report.csv"

        def function_call(call_id, name, command):
            call = MagicMock(id=call_id, type="function")
            call.function.name = name
            call.function.arguments = json.dumps({"command": command})
            call.model_dump.return_value = {"id": call_id, "type": "function", "function": {
                "name": name, "arguments": call.function.arguments,
            }}
            return call

        def check(status):
            return SimpleNamespace(return_code=0, stdout=json.dumps([{"path": path, "status": status}]))

        successful_shell = SimpleNamespace(return_code=0, stdout="", stderr="")
        environment = SimpleNamespace(exec=AsyncMock(side_effect=[
            check("missing_file"), successful_shell, check("missing_file"), check("missing_file"),
            successful_shell, check("ok"), check("ok"),
        ]))
        requests, trace = await self.run_agent([
            self.response(tool_calls=[function_call("probe", "run_shell", "probe input")]),
            self.response(tool_calls=[function_call("repeat", "run_shell", "probe input")]),
            self.response(tool_calls=[function_call("write", "write_outputs", "write output")]),
            self.response(),
        ], environment, turns=5, instruction=f"Ghi `{path}`.")

        commands = [call.args[0] for call in environment.exec.await_args_list]
        self.assertEqual(sum("probe input" in command for command in commands), 1)
        self.assertEqual(requests.await_args_list[2].kwargs["tool_choice"]["function"]["name"], "write_outputs")
        self.assertEqual(trace["extra"]["run_metadata"]["output_checks"], [{"path": path, "status": "ok"}])

    async def test_last_request_checks_for_missing_output_before_asking_the_model(self):
        path = "/app/output/report.json"
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout=json.dumps([{"path": path, "status": "missing_file"}]),
        )))
        requests, trace = await self.run_agent(
            [self.response()], environment, turns=1, instruction=f"Ghi kết quả vào `{path}`.",
        )

        self.assertIn("missing_file", requests.await_args.kwargs["messages"][0]["content"])
        self.assertEqual(requests.await_args.kwargs["tool_choice"]["function"]["name"], "run_shell")
        self.assertEqual(trace["extra"]["run_metadata"]["stop_reason"], "output_incomplete")
