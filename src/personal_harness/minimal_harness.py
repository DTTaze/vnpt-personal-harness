"""Harbor agent that plans with the model and executes inside the task container."""

import asyncio
import json
import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.agents.terminus_2.terminus_2 import Terminus2
from openai import APIConnectionError, AsyncOpenAI, InternalServerError, RateLimitError
from pydantic import Field

from .tool_runtime import (
    TOOLS, check_outputs, excerpt, json_output_requirements, json_tool_for, output_paths, rules_tool_for, run_tool,
)
from .trajectory import add_step, record_usage, write_trajectory


MAX_TURNS = 16
TIME_BUDGET_SECONDS = 600
TIMEOUT_CLEANUP_SECONDS = 5
TOOL_CONTEXT_CHARS = 24_000
GATEWAY_RETRIES = 2
THINKING_MODELS = {"v-flash", "v-swift"}
SYSTEM_PROMPT = (
    "Thực hiện đề trong container bằng dữ liệu và dịch vụ nhiệm vụ cấp. Không đọc bộ chấm hoặc lời giải mẫu. "
    "Đọc đủ tài liệu quy ước; với PDF có chữ có thể dùng read_document cùng max_pages=4. "
    "Với website, ưu tiên read_web để khám phá link và lấy các bảng liên quan theo nhóm. "
    "Truyền đường dẫn cookie_file trong đề ngay vào read_web. Toàn bộ bảng được lưu vào data_path, "
    "nên dùng JSON đã parse và hàm fetch_page được cung cấp để lấy trang chi tiết. "
    "Khi đã có lược đồ và vài mẫu, chạy một script Python hoàn chỉnh, có đủ import: "
    "đọc dữ liệu đã tải, lọc trước khi lấy chi tiết, tính tất cả kết quả, ghi tệp đích và đọc lại kiểm tra. "
    "Nếu có build_json, dùng tool này và gán biến result bằng toàn bộ nội dung JSON. "
    "Script có thể gọi load_page(url) để dùng bảng đã tải hoặc lấy trang liên quan. "
    "Gộp các phép đếm, thống kê và đối soát vào script đó để dành lượt sau cho sửa lỗi hoặc xác minh. "
    "Với giao dịch và các bản ghi liên quan, nối đủ dữ liệu bằng khóa gốc rồi áp dụng điều kiện của từng kết quả. "
    "Phân kỳ từng sự kiện theo quy ước trước khi lọc kỳ báo cáo. Một sự kiện thuộc kỳ báo cáo có thể tham chiếu "
    "bản ghi gốc từ kỳ khác; khi tính tổng theo kỳ, giữ bảng tra cứu gốc đủ phạm vi và đối soát các nhóm này. "
    "Dùng ngày hoặc thời điểm đúng theo ranh giới quy định. Lưu dữ liệu thô ở /tmp, chỉ in số dòng, mẫu ngắn "
    "hoặc số liệu kiểm tra. "
    "Kiểm tra trạng thái sau thao tác ghi khi đề cho phép cập nhật dịch vụ. Hoàn tất đầu ra trước khi trả lời."
)
OUTPUT_REVIEW = (
    "Đối soát tệp đầu ra với quy ước và đặc tả đã ghi. Kiểm tra từng nhánh được nêu trong tài liệu, "
    "kể cả các trường hợp biên và bản ghi liên quan ngoài phạm vi lọc chính. "
    "Nếu cần sửa, chạy script hoàn chỉnh và ghi lại tệp ngay trong cùng lần gọi. "
    "Chỉ kết thúc khi tệp chứa kết quả đã đối soát."
)
SOLVE_CONTEXT_TOOLS = {"read_document", "read_web", "read_text", "read_table", "ocr_image", "record_rules", "build_json"}


def bounded_messages(messages):
    """Shorten older tool results while keeping each tool call and response paired."""
    indices = [index for index, message in enumerate(messages) if message["role"] == "tool"]
    size = sum(len(messages[index]["content"]) for index in indices)
    compacted = list(messages)
    count = 0
    for index in indices[:-3]:
        if size <= TOOL_CONTEXT_CHARS:
            break
        content = messages[index]["content"]
        shortened = excerpt(content, 650)
        if len(shortened) < len(content):
            compacted[index] = {**messages[index], "content": shortened}
            size -= len(content) - len(shortened)
            count += 1
    return compacted, count, size


def solving_messages(messages):
    """Keep source observations and build attempts, dropping exploratory shell turns."""
    selected = list(messages[:2])
    call_ids = set()
    for message in messages[2:]:
        calls = message.get("tool_calls", ())
        if any(call["function"]["name"] in SOLVE_CONTEXT_TOOLS for call in calls):
            selected.append(message)
            call_ids.update(call["id"] for call in calls)
        elif message.get("tool_call_id") in call_ids:
            selected.append(message)
    return selected


def retry_delay(error):
    default = 60 if isinstance(error, RateLimitError) else 5
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if not header:
        return default
    try:
        seconds = float(header)
        if 0 <= seconds < float("inf"):
            return seconds
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
        except (OverflowError, TypeError, ValueError):
            pass
    return default


async def inspect_outputs(environment, paths, requirements, context, trajectory):
    results = await check_outputs(environment, paths, requirements)
    context.metadata["output_checks"] = results
    add_step(trajectory, "system", "Kiểm tra tệp đầu ra trong container.", extra={"output_checks": results})
    return [entry for entry in results if entry["status"] not in {"ok", "check_unavailable"}]


class MinimalAgentOptions(AgentOptions):
    max_turns: int = Field(default=MAX_TURNS, gt=0, strict=True)
    enable_thinking: bool = True
    specialist_model: str | None = None


class MinimalAgent(BaseAgent):
    MODEL_CONNECTION = Terminus2.MODEL_CONNECTION
    capabilities = AgentCapabilities(base_url=True)
    options_model = MinimalAgentOptions
    options: MinimalAgentOptions

    def __init__(self, *args, max_turns: int | None = None, **kwargs):
        if max_turns is not None:
            kwargs["max_turns"] = max_turns
        super().__init__(*args, **kwargs)

    @property
    def max_turns(self):
        return self.options.max_turns

    @staticmethod
    def name():
        return "vnpt-personal-minimal"

    def version(self):
        return "0.11.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = {name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(",") if name.strip()}
        if model not in models or not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")
        specialist = self.options.specialist_model
        if specialist and specialist not in models:
            raise ValueError("specialist_model phải thuộc danh sách VNPTAI_MODELS.")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": instruction},
        ]
        context.model_usage = {}
        context.metadata = {
            "responses_missing_usage": 0,
            "stop_reason": "turn_limit",
            "model_requests": 0,
            "gateway_retries": 0,
            "max_turns": self.max_turns,
            "enable_thinking": self.options.enable_thinking,
            "specialist_model": specialist,
            "requests_by_model": {},
        }
        path = self.logs_dir / "trajectory.json"
        expected_outputs = output_paths(instruction)
        json_outputs = tuple(output for output in expected_outputs if output.lower().endswith(".json"))
        json_requirements = json_output_requirements(instruction, json_outputs)
        available_tools = [*TOOLS, json_tool_for(json_outputs, json_requirements)] if json_outputs else TOOLS
        planned_keys = json_requirements.get(json_outputs[0], ()) if len(json_outputs) == 1 else ()
        if planned_keys:
            available_tools.append(rules_tool_for(planned_keys))
        trajectory = {
            "schema_version": "ATIF-v1.8",
            "session_id": self.session_id,
            "agent": {"name": self.name(), "version": self.version(), "model_name": model},
            "steps": [],
        }
        add_step(trajectory, "user", instruction)
        write_trajectory(path, trajectory, context, api_key)

        # Give the client time to close before Harbor's 600-second agent timeout.
        clock = asyncio.get_running_loop().time
        deadline = clock() + TIME_BUDGET_SECONDS - TIMEOUT_CLEANUP_SECONDS
        timeout = asyncio.timeout_at(deadline)
        truncation_streak = 0
        response_recovery_used = False
        output_repair_used = False
        output_check_current = False
        output_issues = []
        output_review_used = False
        pending_reminder = ""
        web_helper = ""
        web_tables = set()
        web_sources = {}
        json_builder_succeeded = False
        rules_recorded = False
        specialist_active = False
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url, timeout=60, max_retries=0,
                ) as client,
            ):
                for turn in range(1, self.max_turns + 1):
                    remaining = self.max_turns - turn
                    if (remaining <= 4 or json_builder_succeeded) and expected_outputs and not output_check_current:
                        output_issues = await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
                        output_check_current = True
                    verified_outputs = output_check_current and all(
                        entry["status"] == "ok" for entry in context.metadata["output_checks"]
                    )
                    review_now = verified_outputs and not output_review_used
                    seconds_left = max(0, int(deadline - clock()))
                    reminders = []
                    ready_to_build = (
                        len(expected_outputs) == len(json_outputs) == 1 and len(web_tables) >= 2
                        and turn >= min(5, max(2, self.max_turns - 2)) and not json_builder_succeeded
                        and not verified_outputs
                    )
                    plan_now = ready_to_build and bool(planned_keys) and not rules_recorded and remaining >= 3
                    build_now = ready_to_build and not plan_now
                    if specialist and (plan_now or build_now or review_now):
                        specialist_active = True
                    phase = "plan" if plan_now else "build" if build_now else "review" if review_now else (
                        "finish" if specialist_active else "work"
                    )
                    request_model = specialist if specialist_active else model
                    family = request_model.rsplit("/", 1)[-1]
                    thinking = self.options.enable_thinking and family in THINKING_MODELS
                    reasoning_effort = "medium" if self.options.enable_thinking and family == "v-pro" else None
                    request_history = solving_messages(messages) if build_now and rules_recorded else messages
                    request_messages, compacted, tool_chars = bounded_messages(request_history)
                    if pending_reminder:
                        reminders.append(pending_reminder)
                    if review_now:
                        reminders.append(OUTPUT_REVIEW)
                    if expected_outputs and turn == max(2, self.max_turns // 2):
                        reminders.append(
                            "Đã tới giữa ngân sách lượt. Khi đã biết cấu trúc dữ liệu, ưu tiên viết và chạy "
                            "script hoàn chỉnh để lưu tệp theo đề; dùng lượt sau để sửa nếu script báo lỗi."
                        )
                    if remaining <= 2 or seconds_left <= 75:
                        reminders.append(
                            f"Còn {remaining + 1} lượt gọi model kể cả lượt này và khoảng {seconds_left} giây. "
                            "Ưu tiên lưu và kiểm tra kết quả đã xác minh."
                        )
                    if remaining <= 2 and output_issues:
                        reminders.append(
                            "Kiểm tra tệp đầu ra phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                            + ". Tính, ghi và kiểm tra tệp cần thiết ngay trong lượt gọi kế tiếp."
                        )
                    if build_now:
                        reminders.append(
                            f"Đã có mẫu các bảng. Hoàn thành {json_outputs[0]} bằng build_json ngay lượt này. "
                            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
                            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
                            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
                            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
                        )
                        if json_outputs[0] in json_requirements:
                            reminders.append(f"result phải chứa các khóa {list(json_requirements[json_outputs[0]])}.")
                    if plan_now:
                        reminders.append(
                            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
                            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
                        )
                    if truncation_streak >= 2:
                        reminders.append(
                            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
                            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
                        )
                    if reminders:
                        request_messages[0] = {"role": "system", "content": " ".join([SYSTEM_PROMPT, *reminders])}
                    completion_options = {}
                    if thinking:
                        completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    if reasoning_effort:
                        completion_options["reasoning_effort"] = reasoning_effort
                        completion_options["timeout"] = 100
                    if plan_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
                    elif build_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif remaining == 0 and output_issues:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
                    context.metadata["model_requests"] += 1
                    requests_by_model = context.metadata["requests_by_model"]
                    requests_by_model[request_model] = requests_by_model.get(request_model, 0) + 1
                    try:
                        response = await client.chat.completions.create(
                            model=request_model, messages=request_messages, tools=available_tools, stream=False,
                            parallel_tool_calls=True, temperature=0.7 if thinking else 0,
                            max_tokens=8192 if thinking or reasoning_effort else 4096, **completion_options,
                        )
                    except (APIConnectionError, InternalServerError, RateLimitError) as error:
                        delay = retry_delay(error)
                        retry = (
                            remaining > 0 and context.metadata["gateway_retries"] < GATEWAY_RETRIES
                            and clock() + delay + 10 < deadline
                        )
                        add_step(trajectory, "system", "Lỗi gọi model.", extra={
                            "request": turn, "model": request_model, "phase": phase, "error_type": type(error).__name__,
                            "retry_in_sec": delay if retry else None,
                        })
                        if not retry:
                            context.metadata["stop_reason"] = "gateway_error"
                            raise  # Let Harbor handle gateway failures after local retries are exhausted.
                        context.metadata["gateway_retries"] += 1
                        write_trajectory(path, trajectory, context, api_key)
                        await asyncio.sleep(delay)
                        continue
                    pending_reminder = ""
                    if review_now:
                        output_review_used = True
                        context.metadata["output_review_requested"] = True
                    choice = response.choices[0] if response.choices else None
                    content = (choice.message.content or "") if choice else ""
                    finish_reason = choice.finish_reason if choice else None
                    step = add_step(
                        trajectory, "agent", content, model_name=request_model, llm_call_count=1,
                        metrics=record_usage(context, request_model, response.usage),
                        extra={
                            "response_id": response.id, "finish_reason": finish_reason,
                            "request": turn, "compacted_tool_results": compacted, "tool_context_chars": tool_chars,
                            "excluded_messages": len(messages) - len(request_history),
                            "output_review": review_now, "phase": phase,
                        },
                    )
                    write_trajectory(path, trajectory, context, api_key)

                    if choice is None or finish_reason in {"length", "content_filter"}:
                        if finish_reason == "length" and remaining and not response_recovery_used:
                            response_recovery_used = True
                            pending_reminder = (
                                "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
                                "Hãy gửi lời gọi ngắn hơn hoặc chia script thành các bước có thể kiểm tra."
                            )
                            continue
                        context.metadata["stop_reason"] = "incomplete_response"
                        break
                    calls = [call for call in choice.message.tool_calls or [] if call.type == "function"]
                    if not calls:
                        if expected_outputs and not output_check_current:
                            output_issues = await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
                            output_check_current = True
                        if output_issues and remaining and not output_repair_used:
                            output_repair_used = True
                            messages.append({"role": "assistant", "content": content})
                            pending_reminder = (
                                "Kiểm tra đầu ra trước khi dừng phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                                + ". Đối chiếu yêu cầu và lưu hoặc sửa tệp cần thiết, rồi kiểm tra lại."
                            )
                            continue
                        if (
                            expected_outputs and remaining and not output_review_used
                            and all(entry["status"] == "ok" for entry in context.metadata["output_checks"])
                        ):
                            messages.append({"role": "assistant", "content": content})
                            continue
                        context.metadata["stop_reason"] = "output_incomplete" if output_issues else "model_finished"
                        break

                    messages.append({
                        "role": "assistant",
                        "content": content,
                        "tool_calls": [call.model_dump(include={"id", "type", "function"}) for call in calls],
                    })
                    step["tool_calls"] = []
                    step["observation"] = {"results": []}
                    for call in calls:
                        started = clock()
                        output_check_current = False
                        arguments, result = await run_tool(
                            environment, call.function, json_outputs=json_outputs, web_helper=web_helper,
                            json_requirements=json_requirements, web_sources=web_sources,
                        )
                        result["duration_ms"] = round((clock() - started) * 1000)
                        if call.function.name == "run_shell":
                            truncation_streak = truncation_streak + 1 if result.get("truncated") else 0
                        if call.function.name == "read_web" and result.get("ok"):
                            web_helper = result["helper_dir"]
                            web_tables.update(page["url"] for page in result["pages"] if page.get("tables"))
                            web_sources.update({
                                page["url"]: {"data_path": page["data_path"], "cookie_file": arguments.get("cookie_file")}
                                for page in result["pages"] if "data_path" in page
                            })
                        if call.function.name == "build_json":
                            context.metadata["json_builder_used"] = True
                            json_builder_succeeded |= result.get("ok", False)
                        if call.function.name == "record_rules" and result.get("ok"):
                            rules_recorded = True
                            context.metadata["rules_recorded"] = True
                        output = json.dumps(result, ensure_ascii=False)
                        step["tool_calls"].append({
                            "tool_call_id": call.id, "function_name": call.function.name, "arguments": arguments,
                        })
                        step["observation"]["results"].append({
                            "source_call_id": call.id, "content": output, "extra": {"sent_chars": len(output)},
                        })
                        write_trajectory(path, trajectory, context, api_key)
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
                if expected_outputs and not output_check_current and deadline - clock() > 8:
                    await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
        except TimeoutError:
            if not timeout.expired():
                raise
            context.metadata["stop_reason"] = "time_budget"
        finally:
            write_trajectory(path, trajectory, context, api_key)
