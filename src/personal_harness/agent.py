"""Harbor entry point for the personal Track 2 harness."""

import asyncio
import os

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.terminus_2.terminus_2 import Terminus2
from openai import AsyncOpenAI

from .output_progress import output_actions, output_progress_message, update_output_progress
from .prompts import CHECKPOINT_REMINDER, SYSTEM_PROMPT
from .tools import READ_OUTPUT_TOOL, SEARCH_OUTPUT_TOOL, SHELL_TOOL, run_tool
from .trajectory import add_step, record_usage, write_trajectory


MAX_TURNS = 12
TIME_BUDGET_SECONDS = 480
VNPT_MODELS = {
    "vnptai-hackathon-2026/v-flash",
    "vnptai-hackathon-2026/v-swift",
    "vnptai-hackathon-2026/v-pro",
}


class PersonalAgent(BaseAgent):
    MODEL_CONNECTION = Terminus2.MODEL_CONNECTION
    capabilities = AgentCapabilities(base_url=True)

    @staticmethod
    def name():
        return "vnpt-personal-harness"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        configured_models = {name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(",")}
        if model not in VNPT_MODELS or model not in configured_models:
            raise ValueError("Model được chọn phải thuộc danh sách VNPTAI_MODELS do BTC cấp.")
        if not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp API key hoặc URL gateway cho harness.")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": instruction},
        ]
        context.model_usage = {}
        context.metadata = {"responses_missing_usage": 0}
        trajectory_path = self.logs_dir / "trajectory.json"
        trajectory = {
            "schema_version": "ATIF-v1.8",
            "session_id": self.session_id,
            "agent": {"name": self.name(), "version": self.version(), "model_name": model},
            "steps": [],
        }
        add_step(trajectory, "user", instruction)
        write_trajectory(trajectory_path, trajectory, context, api_key)

        captures = {}
        output_states = {}
        deadline = asyncio.get_running_loop().time() + TIME_BUDGET_SECONDS
        stop_reason = "turn_limit"
        try:
            async with (
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url,
                    timeout=60, max_retries=0,
                ) as client,
                asyncio.timeout_at(deadline),
            ):
                for turn in range(MAX_TURNS):
                    if turn == MAX_TURNS // 2:
                        messages.append({"role": "user", "content": CHECKPOINT_REMINDER})
                    request_messages = messages
                    if output_states:
                        request_messages = [*messages, output_progress_message(output_states, MAX_TURNS - turn)]
                    response = await client.chat.completions.create(
                        model=model, messages=request_messages, tools=[SHELL_TOOL, READ_OUTPUT_TOOL, SEARCH_OUTPUT_TOOL],
                        stream=False, parallel_tool_calls=False, temperature=0, max_tokens=4096,
                    )
                    choice = response.choices[0] if response.choices else None
                    message = choice.message if choice else None
                    content = (message.content or "") if message else ""
                    finish_reason = choice.finish_reason if choice else None
                    step = add_step(
                        trajectory, "agent", content, model_name=model, llm_call_count=1,
                        metrics=record_usage(context, model, response.usage),
                        extra={"response_id": response.id, "finish_reason": finish_reason},
                    )
                    write_trajectory(trajectory_path, trajectory, context, api_key)

                    if message is None or finish_reason == "length":
                        stop_reason = "incomplete_response"
                        break
                    calls = [call for call in message.tool_calls or [] if call.type == "function"]
                    if not calls:
                        stop_reason = "model_finished"
                        break

                    messages.append({
                        "role": "assistant", "content": content,
                        "tool_calls": [call.model_dump(include={"id", "type", "function"}) for call in calls],
                    })
                    step["tool_calls"] = []
                    step["observation"] = {"results": []}
                    for call in calls:
                        arguments, output, output_stats = await run_tool(environment, call, deadline, captures)
                        actions = output_actions(arguments, call.function.name)
                        receipts = (output_stats or {}).get("receipts", {})
                        changes = update_output_progress(output_states, actions, receipts)
                        if changes:
                            step["extra"].setdefault("output_progress", []).append(
                                {"tool_call_id": call.id, "states": changes}
                            )
                        step["tool_calls"].append({
                            "tool_call_id": call.id, "function_name": call.function.name, "arguments": arguments,
                        })
                        step["observation"]["results"].append({"source_call_id": call.id, "content": output})
                        if output_stats is not None:
                            key = {"run_shell": "shell_outputs", "read_output": "read_outputs",
                                   "search_output": "search_outputs"}[call.function.name]
                            step["extra"].setdefault(key, []).append(
                                {"tool_call_id": call.id, **output_stats}
                            )
                        write_trajectory(trajectory_path, trajectory, context, api_key)
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
        except TimeoutError:
            stop_reason = "time_budget"
        context.metadata["stop_reason"] = stop_reason
