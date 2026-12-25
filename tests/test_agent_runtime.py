import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from harbor.models.agent.context import AgentContext
from openai import APITimeoutError, RateLimitError

from personal_harness.minimal_harness import MinimalAgent, bounded_messages, solving_messages
from personal_harness.tool_runtime import json_output_requirements, json_tool_for, output_paths, run_shell, run_tool
from personal_harness.trajectory import record_usage, redact_secrets


class ToolRuntimeTests(unittest.IsolatedAsyncioTestCase):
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
        messages[2]["content"] = "policy" * 600

        compacted, _, size = bounded_messages(messages)

        self.assertEqual(compacted[2], messages[2])
        self.assertLess(len(compacted[4]["content"]), len(messages[4]["content"]))
        self.assertLessEqual(size, 24_000)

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
                        model="vnptai-hackathon-2026/v-flash", specialist=None):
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
            models = ",".join(filter(None, (model, specialist)))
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
