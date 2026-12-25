"""Harbor agent that plans with the model and executes inside the task container."""

import asyncio
import json
import os
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.agents.terminus_2.terminus_2 import Terminus2
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, InternalServerError, RateLimitError
from pydantic import Field

from .tool_runtime import (
    TOOLS, check_outputs, excerpt, json_output_requirements, json_tool_for, output_paths,
    output_writer_tool_for, rules_tool_for, run_tool,
)
from .trajectory import add_step, record_usage, write_trajectory


MAX_TURNS = 16
TIME_BUDGET_SECONDS = 600
TIMEOUT_CLEANUP_SECONDS = 5
TOOL_CONTEXT_CHARS = 24_000
GATEWAY_RETRIES = 2
THINKING_MODELS = {"v-flash", "v-swift"}
VNPT_MODELS = {f"vnptai-hackathon-2026/{family}" for family in (*THINKING_MODELS, "v-pro")}
SYSTEM_PROMPT = (
    "Thực hiện đề trong container bằng dữ liệu và dịch vụ nhiệm vụ cấp. Không đọc bộ chấm hoặc lời giải mẫu. "
    "Xác định tất cả tệp đích, định dạng, thao tác trên dịch vụ và tiêu chí kiểm tra. "
    "Khảo sát ngắn: gọi các công cụ đọc nguồn độc lập cùng lượt, kiểm tra tên tệp, sheet, cột, link và form. "
    "Đọc đủ tài liệu quy ước; PDF có chữ dùng read_document với max_pages=4. Khi đề cho bảng mã, "
    "dùng read_text với encodings để so mẫu ngay cho mọi tệp nguồn, rồi kiểm bảng mã đã chọn trên toàn tệp; "
    "nếu phải dùng bảng ánh xạ riêng, trích bằng pdftotext -layout. Nhiều tệp có thể dùng chung một bảng mã. "
    "khớp chuỗi byte dài trước và giữ số dòng gốc. Khi đã có bảng ánh xạ và quy tắc, chạy script "
    "chuyển đổi end-to-end trên toàn bộ tệp, ghi đầu ra và đối chiếu tổng số dòng đầu vào, hợp lệ và bị loại. "
    "Dùng view_image ngay với ảnh có bảng, chữ mờ hoặc dấu chọn. Dùng OCR để đối chiếu, chọn vùng theo "
    "kích thước ảnh khi cần. Nếu chữ nhỏ hoặc mờ, lấy một nhóm vùng gồm tiêu đề, dòng cần đọc và tổng; "
    "đối chiếu cột số bằng phép tính từ các cột liên quan khi có. Nếu tăng tương phản chưa đủ, thử lọc nền cục bộ. "
    "Dùng read_web lấy các trang liên quan theo nhóm, truyền cookie_file trong đề. "
    "Tải link đính kèm bằng read_web(download=true) và đọc file_path. Đọc form và các trường bắt buộc "
    "trước khi cập nhật; chỉ gửi thao tác được yêu cầu. Với curl, truyền nội dung file cookie một dòng bằng "
    "header Cookie, không in cookie. Sau khi gửi, GET lại trạng thái thật và kiểm số bản ghi đã cập nhật. "
    "Nếu lần ghi lỗi hoặc hết giờ, đọc trạng thái trước khi thử lại để tránh gửi trùng. "
    "Khi có lược đồ và vài mẫu, chạy script đầy đủ ngay, có import, ghi các tệp đích và mở lại để đối soát. "
    "Với bài nhiều bước, lưu script có thể chạy lại trong /tmp, triển khai và ghi sớm phần đã xác minh. "
    "Khi có bài toán xếp lịch hoặc phân bổ nhỏ, liệt kê phương án hợp lệ theo từng mục, thử các tổ hợp "
    "bằng script, rồi kiểm tra ràng buộc và tiêu chí tối ưu trước khi cập nhật dịch vụ. "
    "Dùng build_json khi đã sẵn sàng ghi JSON và gán biến result; dùng run_shell cho thăm dò hoặc tệp khác. "
    "Trong build_json dùng load_page(url) cho bảng đã tải, dùng fetch_page(url) để kiểm tra trạng thái mới; "
    "các hàm dùng cookie theo origin của bảng đã biết. Ưu tiên thư viện chuẩn hoặc phụ thuộc đã có trong container. "
    "Với giao dịch và các bản ghi liên quan, nối đủ dữ liệu bằng khóa gốc rồi áp dụng điều kiện của từng kết quả. "
    "Phân kỳ từng sự kiện theo quy ước trước khi lọc kỳ báo cáo. Một sự kiện thuộc kỳ báo cáo có thể tham chiếu "
    "bản ghi gốc từ kỳ khác; khi tính tổng theo kỳ, giữ bảng tra cứu gốc đủ phạm vi và đối soát các nhóm này. "
    "Dùng ngày hoặc thời điểm đúng theo ranh giới quy định. Lưu dữ liệu thô ở /tmp, chỉ in số dòng, mẫu ngắn "
    "hoặc số liệu kiểm tra. Đọc lỗi và sửa nguyên nhân trước lần gọi mới. "
    "Chỉ kết thúc sau khi kiểm tra đủ mọi tệp và trạng thái dịch vụ theo đề."
)
OUTPUT_REVIEW = (
    "Đối soát tệp đầu ra với quy ước và đặc tả đã ghi. Kiểm tra từng nhánh được nêu trong tài liệu, "
    "kể cả các trường hợp biên và bản ghi liên quan ngoài phạm vi lọc chính. "
    "Đối chiếu các trường mã hoặc enum với giá trị nguyên văn trong nguồn, kể cả hoa thường. "
    "Nếu cần sửa, chạy script hoàn chỉnh và ghi lại tệp ngay trong cùng lần gọi. "
    "Đối chiếu tất cả thao tác dịch vụ đề yêu cầu bằng trạng thái đọc lại. Chỉ kết thúc khi đã kiểm đủ."
)
SOLVE_CONTEXT_TOOLS = {
    "read_document", "read_web", "read_text", "read_table", "ocr_image", "view_image", "record_rules", "build_json",
}


def bounded_messages(messages):
    """Shorten older tool results while keeping each tool call and response paired."""
    indices = [index for index, message in enumerate(messages) if message["role"] == "tool"]
    size = sum(len(messages[index]["content"]) for index in indices)
    compacted = list(messages)
    images_left = 4
    for index in range(len(messages) - 1, 1, -1):
        message = messages[index]
        if message["role"] != "user" or not isinstance(message["content"], list):
            continue
        content = []
        for part in message["content"]:
            if part["type"] == "text":
                content.append(part)
            elif images_left:
                content.append(part)
                images_left -= 1
        compacted[index] = {**message, "content": content}
        if len(content) == 1:
            compacted[index]["content"] = content[0]["text"]
    count = 0
    tool_names = {
        call["id"]: call.get("function", {}).get("name")
        for message in messages
        for call in message.get("tool_calls", ())
    }
    # Keep short sources intact before compacting the larger diagnostic results.
    def is_reference(index):
        message = messages[index]
        return tool_names.get(message["tool_call_id"]) in {"read_document", "read_text", "record_rules"} and (
            len(message["content"]) <= 4000
        )

    for index in sorted(indices[:-3], key=is_reference):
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
        if message["role"] == "user":
            selected.append(message)
            continue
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
        return "0.16.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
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
        task_text = instruction.casefold()
        uses_reason_codes = "reason_code" in task_text or "mã lý do" in task_text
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
        recovering_length = False
        recovering_timeout = False
        local_execution_without_reasoning = False
        output_repair_used = False
        output_check_current = False
        output_issues = []
        output_review_used = False
        outputs_changed = False
        pending_reminder = ""
        web_helper = ""
        web_tables = set()
        web_sources = {}
        json_builder_succeeded = False
        rules_recorded = False
        specialist_active = False
        image_observed = False
        last_shell_arguments = None
        repeat_blocked = False
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url, timeout=60, max_retries=0,
                ) as client,
            ):
                for turn in range(1, self.max_turns + 1):
                    remaining = self.max_turns - turn
                    if (remaining <= 4 or outputs_changed or turn == 10) and expected_outputs and not output_check_current:
                        output_issues = await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
                        output_check_current = True
                        outputs_changed = False
                        write_trajectory(path, trajectory, context, api_key)
                    verified_outputs = output_check_current and all(
                        entry["status"] == "ok" for entry in context.metadata["output_checks"]
                    )
                    review_now = verified_outputs and not output_review_used
                    seconds_left = max(0, int(deadline - clock()))
                    if seconds_left <= 15 and verified_outputs:
                        context.metadata["stop_reason"] = "time_budget"
                        break
                    reminders = []
                    ready_to_build = (
                        len(expected_outputs) == len(json_outputs) == 1 and len(web_tables) >= 2
                        and turn >= min(5, max(2, self.max_turns - 2)) and not json_builder_succeeded
                        and not verified_outputs
                    )
                    plan_now = ready_to_build and bool(planned_keys) and not rules_recorded and remaining >= 3
                    build_now = ready_to_build and not plan_now
                    # Preserve the structured build handoff for multi-table reports. Other workflows
                    # can use the specialist before a file exists, once source gathering is underway.
                    needs_specialist = image_observed or (
                        turn >= 4 and bool(expected_outputs) and not verified_outputs and len(web_tables) < 2
                    )
                    if specialist and (plan_now or build_now or review_now or needs_specialist):
                        specialist_active = True
                    phase = "plan" if plan_now else "build" if build_now else "review" if review_now else (
                        "finish" if specialist_active else "work"
                    )
                    request_model = specialist if specialist_active else model
                    family = request_model.rsplit("/", 1)[-1]
                    local_build = bool(expected_outputs) and not verified_outputs and not web_sources and not image_observed
                    write_due = local_build and bool(output_issues) and (repeat_blocked or turn >= 10)
                    if write_due:
                        phase = "write"
                    execution_mode = local_build and local_execution_without_reasoning
                    recovering_response = recovering_length or recovering_timeout
                    thinking_allowed = self.options.enable_thinking and not (recovering_response or execution_mode)
                    thinking = thinking_allowed and family in THINKING_MODELS
                    reasoning_effort = None
                    if thinking_allowed and family == "v-pro":
                        reasoning_effort = "low" if local_build or seconds_left <= 100 else "medium"
                    request_history = solving_messages(messages) if build_now and rules_recorded else messages
                    request_messages, compacted, tool_chars = bounded_messages(request_history)
                    request_tools = available_tools
                    if pending_reminder:
                        reminders.append(pending_reminder)
                    if uses_reason_codes and turn > 1:
                        reminders.append(
                            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
                            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
                        )
                    if review_now:
                        reminders.append(OUTPUT_REVIEW)
                    if expected_outputs and not verified_outputs and (
                        turn in {4, max(2, self.max_turns // 2)} or local_build and turn >= 6
                    ):
                        reminders.append(
                            "Tệp đích cần tạo: " + ", ".join(expected_outputs) + ". "
                            "Nếu đã có dữ liệu và quy tắc, chuyển sang script thực thi ngay. Script phải ghi tệp, "
                            "mở lại để kiểm tra và in số liệu đối soát. Với nguồn còn thiếu, lấy các nguồn còn lại cùng lượt."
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
                    completion_options = {"timeout": min(100 if reasoning_effort else 60, max(1, seconds_left - 15))}
                    if thinking:
                        completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    if reasoning_effort:
                        completion_options["reasoning_effort"] = reasoning_effort
                    if plan_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
                    elif build_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif write_due:
                        request_tools = [*available_tools, output_writer_tool_for(expected_outputs)]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "write_outputs"}}
                    elif remaining == 0 and output_issues:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
                    started = clock()
                    context.metadata["model_requests"] += 1
                    requests_by_model = context.metadata["requests_by_model"]
                    requests_by_model[request_model] = requests_by_model.get(request_model, 0) + 1
                    try:
                        response = await client.chat.completions.create(
                            model=request_model, messages=request_messages, tools=request_tools, stream=False,
                            parallel_tool_calls=True, temperature=0.7 if thinking else 0,
                            max_tokens=8192 if thinking or reasoning_effort or recovering_response or execution_mode else 4096,
                            **completion_options,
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
                            "model_duration_ms": round((clock() - started) * 1000),
                        })
                        if not retry:
                            context.metadata["stop_reason"] = "gateway_error"
                            if verified_outputs:
                                break  # Let Harbor grade outputs already stored in the container.
                            raise  # Let Harbor handle gateway failures after local retries are exhausted.
                        if isinstance(error, APITimeoutError):
                            recovering_timeout = True
                            local_execution_without_reasoning |= local_build
                            pending_reminder = (
                                "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
                                "đầu ra ngay với các dữ liệu đã đọc."
                            )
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
                            "model_duration_ms": round((clock() - started) * 1000),
                            "reasoning_effort": reasoning_effort, "length_recovery": recovering_length,
                            "timeout_recovery": recovering_timeout, "execution_without_reasoning": execution_mode,
                        },
                    )
                    write_trajectory(path, trajectory, context, api_key)

                    if choice is None or finish_reason in {"length", "content_filter"}:
                        if finish_reason == "length" and remaining and not recovering_length:
                            recovering_length = True
                            local_execution_without_reasoning |= local_build
                            pending_reminder = (
                                "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
                                "Dùng lượt này để thực thi: gọi công cụ với một script ngắn, ghi ngay đầu ra đã tính "
                                "và in kết quả kiểm tra. Tách script lớn thành các phần có thể chạy và xác minh."
                            )
                            continue
                        context.metadata["stop_reason"] = "incomplete_response"
                        break
                    recovering_length = False
                    recovering_timeout = False
                    calls = [call for call in choice.message.tool_calls or [] if call.type == "function"]
                    if not calls:
                        if expected_outputs and not output_check_current:
                            output_issues = await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
                            output_check_current = True
                            write_trajectory(path, trajectory, context, api_key)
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
                    images = []
                    for call in calls:
                        started = clock()
                        if call.function.name in {"build_json", "run_shell", "write_outputs"}:
                            output_check_current = False
                            outputs_changed = True
                        shell_call = call.function.name == "run_shell"
                        if (
                            local_build and shell_call and last_shell_arguments is not None
                            and call.function.arguments == last_shell_arguments
                        ):
                            repeat_blocked = True
                            arguments = json.loads(last_shell_arguments)
                            result = {
                                "ok": False, "error": "repeated_command",
                                "message": "Lệnh này đã chạy thành công. Dùng kết quả đã có để tiến tới ghi và kiểm tra đầu ra.",
                            }
                        else:
                            arguments, result = await run_tool(
                                environment, call.function, expected_outputs=expected_outputs, json_outputs=json_outputs,
                                web_helper=web_helper, json_requirements=json_requirements, web_sources=web_sources,
                            )
                            last_shell_arguments = call.function.arguments if shell_call and result.get("ok") else None
                        result["duration_ms"] = round((clock() - started) * 1000)
                        if call.function.name == "view_image" and (encoded := result.pop("image_base64", None)):
                            image_observed = True
                            images.extend([
                                {"type": "text", "text": f"Ảnh từ view_image {call.id}: {result['path']}, "
                                 f"vùng {result['region'] or 'toàn ảnh'}."},
                                {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                            ])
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
                    if images:
                        messages.append({"role": "user", "content": images})
                if expected_outputs and not output_check_current and deadline - clock() > 8:
                    await inspect_outputs(environment, expected_outputs, json_requirements, context, trajectory)
        except TimeoutError:
            if not timeout.expired():
                raise
            context.metadata["stop_reason"] = "time_budget"
        finally:
            write_trajectory(path, trajectory, context, api_key)
