"""Minimal Harbor agent for establishing a Track 2 baseline."""

import asyncio
import json
import os

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.terminus_2.terminus_2 import Terminus2
from openai import AsyncOpenAI

from .file_tools import FILE_TOOL_PROPERTIES, FILE_TOOLS, run_file_tool
from .trajectory import add_step, record_usage, write_trajectory


MAX_TURNS = 16
TIME_BUDGET_SECONDS = 600
TIMEOUT_CLEANUP_SECONDS = 5
SYSTEM_PROMPT = (
    "Thực hiện yêu cầu trong container. Ưu tiên tool đọc phù hợp cho văn bản, bảng tính, PDF/DOCX "
    "và ảnh chứa chữ. Dùng run_shell để tính toán, ghi tệp hoặc thao tác với dịch vụ. "
    "Chỉ dùng dữ liệu và dịch vụ của nhiệm vụ. Không truy cập bộ chấm hoặc lời giải mẫu. "
    "Ghi và kiểm tra kết quả theo đường dẫn, định dạng hoặc thao tác lưu mà đề bài yêu cầu trước khi kết thúc."
)
SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": "Chạy lệnh shell trong container. Đầu ra dài sẽ bị cắt.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}
TOOLS = [SHELL_TOOL, *FILE_TOOLS]


def preview(stream, limit):
    stream = stream or ""
    if len(stream) > limit:
        return stream[:limit] + "\n[Đầu ra bị cắt. Hãy lọc kết quả rồi chạy lại lệnh đọc.]"
    return stream


async def run_shell(environment, arguments):
    command = arguments.get("command")
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        return "command phải là chuỗi lệnh hợp lệ."
    try:
        result = await environment.exec(command, timeout_sec=60)
    except TimeoutError:
        return "Lệnh hết thời gian chờ. Kiểm tra trạng thái trước khi thực hiện lại."
    return (
        f"exit={result.return_code}\n"
        f"stdout:\n{preview(result.stdout, 12000)}\n"
        f"stderr:\n{preview(result.stderr, 2000)}"
    )


async def run_tool(environment, function):
    try:
        arguments = json.loads(function.arguments)
    except ValueError:
        return {}, "Tham số phải là JSON hợp lệ."
    if not isinstance(arguments, dict):
        return {}, "Tham số phải là một đối tượng JSON."
    if function.name == "run_shell":
        return arguments, await run_shell(environment, arguments)
    if function.name in FILE_TOOL_PROPERTIES:
        return arguments, await run_file_tool(environment, function.name, arguments)
    return arguments, "Công cụ không được hỗ trợ."


class MinimalAgent(BaseAgent):
    MODEL_CONNECTION = Terminus2.MODEL_CONNECTION
    capabilities = AgentCapabilities(base_url=True)

    def __init__(self, *args, max_turns: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_turns = MAX_TURNS if max_turns is None else max_turns
        if type(self.max_turns) is not int or self.max_turns < 1:
            raise ValueError("max_turns phải là số nguyên dương.")

    @staticmethod
    def name():
        return "vnpt-personal-minimal"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = {name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(",") if name.strip()}
        if model not in models or not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": instruction},
        ]
        context.model_usage = {}
        context.metadata = {"responses_missing_usage": 0, "stop_reason": "turn_limit"}
        path = self.logs_dir / "trajectory.json"
        trajectory = {
            "schema_version": "ATIF-v1.8",
            "session_id": self.session_id,
            "agent": {"name": self.name(), "version": self.version(), "model_name": model},
            "steps": [],
        }
        add_step(trajectory, "user", instruction)
        write_trajectory(path, trajectory, context, api_key)

        # Give the client time to close before Harbor's 600-second agent timeout.
        timeout = asyncio.timeout(TIME_BUDGET_SECONDS - TIMEOUT_CLEANUP_SECONDS)
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url, timeout=60, max_retries=0,
                ) as client,
            ):
                for turn in range(self.max_turns):
                    remaining = self.max_turns - turn
                    if remaining <= 2:
                        messages[0]["content"] = (
                            f"{SYSTEM_PROMPT} Còn {remaining} lượt gọi model, kể cả lượt này. "
                            "Ưu tiên lưu kết quả đã xác minh và kiểm tra đầu ra theo đề."
                        )
                    response = await client.chat.completions.create(
                        model=model, messages=messages, tools=TOOLS, stream=False,
                        parallel_tool_calls=False, temperature=0, max_tokens=4096,
                    )
                    choice = response.choices[0] if response.choices else None
                    content = (choice.message.content or "") if choice else ""
                    finish_reason = choice.finish_reason if choice else None
                    step = add_step(
                        trajectory, "agent", content, model_name=model, llm_call_count=1,
                        metrics=record_usage(context, model, response.usage),
                        extra={"response_id": response.id, "finish_reason": finish_reason},
                    )
                    write_trajectory(path, trajectory, context, api_key)

                    if choice is None or finish_reason == "length":
                        context.metadata["stop_reason"] = "incomplete_response"
                        break
                    calls = [call for call in choice.message.tool_calls or [] if call.type == "function"]
                    if not calls:
                        context.metadata["stop_reason"] = "model_finished"
                        break

                    messages.append({
                        "role": "assistant",
                        "content": content,
                        "tool_calls": [call.model_dump(include={"id", "type", "function"}) for call in calls],
                    })
                    step["tool_calls"] = []
                    step["observation"] = {"results": []}
                    for call in calls:
                        arguments, output = await run_tool(environment, call.function)
                        step["tool_calls"].append({
                            "tool_call_id": call.id, "function_name": call.function.name, "arguments": arguments,
                        })
                        step["observation"]["results"].append({"source_call_id": call.id, "content": output})
                        write_trajectory(path, trajectory, context, api_key)
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
        except TimeoutError:
            if not timeout.expired():
                raise
            context.metadata["stop_reason"] = "time_budget"
