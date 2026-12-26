"""Harbor agent that plans with the model and executes inside the task container."""

import asyncio
import json
import os
import re
import shlex
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from types import SimpleNamespace

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.agents.terminus_2.terminus_2 import Terminus2
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, InternalServerError, RateLimitError
from pydantic import Field

from .file_tools import SCREEN_TOOL
from .gateway_budget import estimate_tokens, shared_budget
from .tool_runtime import (
    IMAGE_TEXT_TOOL, TOOLS, check_outputs, excerpt, json_output_requirements, json_tool_for, output_paths,
    output_writer_tool_for, rules_tool_for, run_tool,
)
from .trajectory import add_step, record_usage, write_trajectory


MAX_TURNS = 16
TIME_BUDGET_SECONDS = 600
TIMEOUT_CLEANUP_SECONDS = 5
MODEL_REQUEST_TIMEOUT_SECONDS = 60
RECOVERY_REQUEST_TIMEOUT_SECONDS = 40
SERVICE_OUTPUT_RESERVE_SECONDS = 130
TOOL_CONTEXT_CHARS = 24_000
GATEWAY_RETRIES = 2
THINKING_MODELS = {"v-flash", "v-swift"}
FLASH_MODEL = "vnptai-hackathon-2026/v-flash"
SWIFT_MODEL = "vnptai-hackathon-2026/v-swift"
PRO_MODEL = "vnptai-hackathon-2026/v-pro"
VNPT_MODELS = {FLASH_MODEL, SWIFT_MODEL, PRO_MODEL}
SYSTEM_PROMPT = (
    "Thực hiện đề trong container bằng dữ liệu và dịch vụ nhiệm vụ cấp. Không đọc bộ chấm hoặc lời giải mẫu. "
    "Xác định tất cả tệp đích, định dạng, thao tác trên dịch vụ và tiêu chí kiểm tra. "
    "Khảo sát ngắn: gọi các công cụ đọc nguồn độc lập cùng lượt, kiểm tra tên tệp, sheet, cột, link và form. "
    "Đọc đủ tài liệu quy ước; mở PDF lần đầu bằng read_document với max_pages=4 và OCR tắt. "
    "Chỉ bật OCR nếu thiếu lớp chữ. Khi có next_args, chép từng trường của nó vào lần gọi tiếp theo cùng path. "
    "Khi đề cho bảng mã, "
    "dùng read_text với encodings để so mẫu ngay cho mọi tệp nguồn, rồi kiểm bảng mã đã chọn trên toàn tệp; "
    "nếu phải dùng bảng ánh xạ riêng, trích bằng pdftotext -layout. Nhiều tệp có thể dùng chung một bảng mã. "
    "Khớp chuỗi byte dài trước và giữ số dòng gốc. Khi đã có bảng ánh xạ và quy tắc, chạy script "
    "chuyển đổi end-to-end trên toàn bộ tệp, ghi đầu ra và đối chiếu tổng số dòng đầu vào, hợp lệ và bị loại. "
    "Dùng view_image trước với ảnh có bảng, chữ viết tay hoặc dấu chọn. Dùng OCR để đối chiếu, chọn vùng theo "
    "kích thước ảnh khi cần. Nếu chữ nhỏ hoặc mờ, lấy một nhóm vùng gồm tiêu đề, dòng cần đọc và tổng; "
    "đối chiếu cột số bằng phép tính từ các cột liên quan khi có. Nếu tăng tương phản chưa đủ, thử lọc nền cục bộ. "
    "Khi đọc nhiều ảnh, ghi ngay các dòng đã đọc vào tệp tạm có tên nguồn và số dòng, giữ riêng từng cột. "
    "Đọc lại vùng còn nghi ngờ và làm phép tính trên dữ liệu đã ghi. "
    "Dùng read_web lấy các trang liên quan theo nhóm, truyền cookie_file trong đề. "
    "Tải link đính kèm bằng read_web(download=true) và đọc file_path. Đọc form và các trường bắt buộc "
    "trước khi cập nhật; chỉ gửi thao tác được yêu cầu. Với curl, truyền nội dung file cookie một dòng bằng "
    "header Cookie, không in cookie. Sau khi gửi, GET lại trạng thái thật và kiểm số bản ghi đã cập nhật. "
    "Nếu bảng trống hoặc chỉ có khung động, dùng read_web(download=true) cho JavaScript cùng origin mà "
    "trang dẫn để tìm các yêu cầu giao diện thực sự gửi nếu chưa có script_files. Dùng dòng gợi ý để đọc "
    "đúng đoạn gọi và thân yêu cầu, dùng GET mẫu để xác nhận lược đồ. Với form HTML, đọc action, trường ẩn và tên input "
    "chính xác của từng dòng. Dùng submit_form cho form POST đã xác nhận để giữ trường ẩn. "
    "fetch_page trả dict có các khóa text, forms và tables. "
    "Khi đã biết mã và cách mở chi tiết, lấy thẳng các bản ghi đó. "
    "Nếu phải tìm qua danh sách, dùng bộ lọc thật hoặc đi hết phân trang trong phạm vi cần dùng. "
    "Một URL phỏng đoán trả 404 chưa xác nhận bản ghi không tồn tại. Đối chiếu đường dẫn giao diện "
    "và dùng fetch_json_pages khi lược đồ cho biết trường con trỏ trang. "
    "Với cập nhật theo lô, lập danh sách khớp duy nhất và các giá trị trước/sau từ nguồn, kiểm danh sách "
    "trước khi gửi, rồi đọc lại từng mục sau khi lưu. Giữ khóa của từng chứng từ cùng mọi dòng thuộc về nó "
    "khi nối với dữ liệu ứng dụng. Lọc và tính theo từng dòng bằng script, ghi kế hoạch đã tính vào /tmp. "
    "Đọc lại chính tệp kế hoạch để gửi thay đổi và lập báo cáo, tránh gõ lại số đã tính. "
    "Với nhiều chứng từ, kiểm từng chứng từ đều có kết quả xử lý trong kế hoạch. "
    "Nếu đề yêu cầu ghi lý do, nêu đầy đủ điều kiện thực tế và chứng từ làm căn cứ. "
    "Kiểm tra giới hạn và công thức từng dòng trước khi gửi, dừng mục đó nếu một bất biến không đúng. "
    "Nếu tài liệu đã đọc đủ trang và quy định rõ, áp dụng phần đã nêu; chỉ đọc lại khi có dấu hiệu thiếu trang, "
    "lỗi trích xuất hoặc thông tin mâu thuẫn cụ thể. Số mục nhảy cóc trong bản đủ trang không tự nó là dấu hiệu "
    "thiếu văn bản. Không suy diễn ngoại lệ hay mã chưa được nêu. "
    "Nếu lần ghi lỗi hoặc hết giờ, đọc trạng thái trước khi thử lại để tránh gửi trùng. "
    "Các hàm web lưu phản hồi POST giống hệt trong lượt. Chỉ cho phép gửi lặp khi trạng thái đã đọc lại và đề yêu cầu. "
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
APP_WRITE = re.compile(r"\b(?:cập nhật|lập phiếu|đóng đơn|gửi thư|thay đổi|điền|lưu|chỉnh sửa|xóa)\b")
TASK_URL = re.compile(r"https?://[\w.-]+\.local(?![\w-]|\.[\w-])(?::[0-9]+)?(?:/[^\s`'\"<>]*)?")
SOURCE_PDF = re.compile(r"`(/app/files/[^`\r\n]+\.pdf)`|(/app/files/[^\s`<>]+\.pdf)\b", re.IGNORECASE)
SOURCE_IMAGE = re.compile(
    r"`(/app/files/[^`\r\n]+\.(?:png|jpe?g|tiff?|webp|bmp))`|"
    r"(/app/files/[^\s`<>]+\.(?:png|jpe?g|tiff?|webp|bmp))\b", re.IGNORECASE,
)
SOURCE_DOCUMENT_DIRECTORY = re.compile(r"`(/app/files/[^`\r\n]*/)`|(/app/files/[^\s`'\"<>]*/)(?=$|[\s`'\"<>.,;:)])")
DOCUMENT_SOURCE_DESCRIPTION = re.compile(r"\b(?:ảnh|scan|chụp|photo|image|screenshot|pdf|chứng từ)\b", re.IGNORECASE)
LIST_SOURCE_DOCUMENTS = """
import json
import sys
from pathlib import Path

root = Path('/app/files').resolve()
extensions = {'.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp'}
sources = []
for directory in json.loads(sys.argv[1]):
    path = Path(directory).resolve()
    if not path.is_relative_to(root) or not path.is_dir():
        continue
    for child in sorted(path.iterdir()):
        if child.suffix.casefold() in extensions and child.is_file() and child.resolve().is_relative_to(root):
            sources.append(str(child))
print(json.dumps(list(dict.fromkeys(sources))[:24], ensure_ascii=False))
"""
COOKIE_PATH = re.compile(r"`(/app/[^`\r\n]*\.(?:session|cookie))`")
LOCAL_DISPLAY = re.compile(r"\bDISPLAY\s*=\s*['\"]?(:[0-9]{1,4}(?:\.[0-9]{1,2})?)\b", re.IGNORECASE)
SOLVE_CONTEXT_TOOLS = {
    "read_document", "read_web", "read_text", "read_table", "ocr_image", "view_image", "record_image_text",
    "record_rules", "build_json",
}


def bounded_messages(messages, *, image_limit=4):
    """Shorten older tool results while keeping each tool call and response paired."""
    indices = [index for index, message in enumerate(messages) if message["role"] == "tool"]
    size = sum(len(messages[index]["content"]) for index in indices)
    compacted = list(messages)
    images_left = image_limit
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
    # Keep a complete bounded document before shortening exploratory tool results.
    def is_reference(index):
        message = messages[index]
        name = tool_names.get(message["tool_call_id"])
        limit = 7000 if name == "read_document" else 4000
        return name in {"read_document", "read_text", "record_rules"} and len(message["content"]) <= limit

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


def requires_web_write(instruction):
    """Identify instructions that require service changes as well as a file."""
    text = instruction.casefold()
    if not re.search(r"https?://", text):
        return False
    for clause in re.split(r"[\n.!?;]", text):
        prefix = clause.strip(" -*\t")
        if prefix.startswith(("không ", "nếu ", "đừng ")) or "/app/output/" in clause:
            continue
        if APP_WRITE.search(clause):
            return True
    return False


def initial_reads(instruction):
    """Seed the model with explicitly named sources and the task's entry pages."""
    source_lines = tuple(line for line in instruction.splitlines()
                         if not re.search(r"\b(?:không|đừng)\s+(?:mở|đọc|dùng|truy cập)\b", line, re.I))
    docs = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines for match in SOURCE_PDF.finditer(line)))[:3]
    images = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines for match in SOURCE_IMAGE.finditer(line)))[:4]
    directories = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines
                                      if DOCUMENT_SOURCE_DESCRIPTION.search(line)
                                      for match in SOURCE_DOCUMENT_DIRECTORY.finditer(line)))[:3]
    urls = tuple(dict.fromkeys(match[0].rstrip('.,;)') for line in source_lines for match in TASK_URL.finditer(line)))[:3]
    if not urls or not (docs or images or directories):
        return []
    reads = [("read_document", {"path": path, "max_pages": 4}) for path in docs]
    cookie = COOKIE_PATH.search(instruction)
    if cookie:
        reads.append(("read_web", {"urls": list(urls), "cookie_file": cookie[1], "inspect_scripts": True}))
    reads.extend(("view_image", {"path": path}) for path in images)
    if directories and (len(images) < 4 or len(docs) < 3):
        command = shlex.join(["python3", "-X", "utf8", "-c", LIST_SOURCE_DOCUMENTS, json.dumps(directories)])
        reads.append(("run_shell", {"command": command, "timeout_sec": 12}))
    return [SimpleNamespace(name=name, arguments=json.dumps(arguments)) for name, arguments in reads]


def saved_web_sources(pages, cookie_file):
    sources = {}
    for page in pages:
        paths = {key: page[key] for key in ("data_path", "json_path") if key in page}
        if paths:
            sources[page["url"]] = {**paths, "cookie_file": cookie_file}
    return sources


async def inspect_outputs(environment, paths, requirements, context, trajectory):
    results = await check_outputs(environment, paths, requirements)
    context.metadata["output_checks"] = results
    add_step(trajectory, "system", "Kiểm tra tệp đầu ra trong container.", extra={"output_checks": results})
    return [entry for entry in results if entry["status"] not in {"ok", "check_unavailable"}]


class MinimalAgentOptions(AgentOptions):
    max_turns: int = Field(default=MAX_TURNS, gt=0, strict=True)
    enable_thinking: bool = True
    specialist_model: str | None = None
    initial_model: str | None = None
    allow_model_fallback: bool = True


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
        return "0.24.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
        if model not in models or not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")

        task_text = instruction.casefold()
        display = LOCAL_DISPLAY.search(instruction)
        desktop = bool(display or "xdotool" in task_text)
        app_write = requires_web_write(instruction)

        initial_reason = "gateway_default"
        if self.options.initial_model:
            model = self.options.initial_model
            if model not in models:
                raise ValueError("initial_model phải thuộc danh sách VNPTAI_MODELS.")
            initial_reason = "configured_initial_model"
        elif desktop and PRO_MODEL in models:
            model, initial_reason = PRO_MODEL, "desktop_visual_workflow"
        elif app_write and SWIFT_MODEL in models:
            model, initial_reason = SWIFT_MODEL, "web_service_workflow"
        specialist = self.options.specialist_model
        if specialist and specialist not in models:
            raise ValueError("specialist_model phải thuộc danh sách VNPTAI_MODELS.")
        if specialist is None and app_write and self.options.allow_model_fallback and PRO_MODEL in models:
            specialist = PRO_MODEL
        recovery_models = (model,)
        if self.options.allow_model_fallback:
            alternates = (SWIFT_MODEL, FLASH_MODEL, PRO_MODEL) if desktop else (FLASH_MODEL, SWIFT_MODEL, PRO_MODEL)
            recovery_models = tuple(dict.fromkeys((model, *(name for name in alternates if name in models))))
        budget = shared_budget(connection.resolved_base_url, api_key, models)
        system_prompt = SYSTEM_PROMPT
        if desktop:
            system_prompt = (
                "Thực hiện đề bằng dữ liệu và dịch vụ được cấp trong container. Dùng view_screen để xem màn hình X11 "
                "theo DISPLAY của đề. Có thể gọi công cụ chụp ngay sau "
                "lệnh thao tác đã biết tọa độ. Dùng nút điều hướng nhìn thấy trên ảnh để chụp từng trang. "
                "Dùng tọa độ center của nhãn OCR tương ứng để bấm nút, rồi chụp và so sánh trang sau khi bấm. "
                "Thước bao quanh ảnh toàn màn hình hiển thị tọa độ thật. Với region, xác định vị trí theo tỷ lệ "
                "trong chiều rộng và chiều cao của vùng gốc rồi cộng tọa độ đầu vùng để bấm. "
                "Đọc đủ dòng, ghi thành bảng và tính bằng script. "
                "Dùng clipboard X11 để dán chữ Unicode khi cần. Khi gọi xclip để giữ nội dung clipboard, "
                "chuyển stdout và stderr vào /dev/null để tiến trình nền không chặn lệnh shell. "
                "Với trường yêu cầu số nguyên, ưu tiên chữ số ASCII, áp dụng đúng đơn vị và quy tắc làm tròn của đề. "
                "Có thể chuyển ô bằng Tab sau khi xác nhận ô đang được chọn. Chụp lại để kiểm tra đủ nội dung từng ô "
                "trước khi bấm lưu, rồi chụp lại trạng thái đã lưu. Nếu đề yêu cầu tệp, ghi và mở lại để kiểm tra."
            )
        if app_write:
            system_prompt += (
                " Nếu đề cần cả sửa trên dịch vụ và nộp tệp, dùng một script để thực hiện các thay đổi đã tính, "
                "đọc lại kết quả và ghi báo cáo tương ứng. Ghi báo cáo trong cùng lượt công cụ với thao tác dịch vụ. "
                "Nếu dịch vụ đã cập nhật, kiểm bằng kết quả đọc lại và ghi tệp ngay trong cùng lệnh kiểm tra."
            )
        messages = [
            {"role": "system", "content": system_prompt},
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
            "initial_model_reason": initial_reason,
            "requests_by_model": {},
        }
        path = self.logs_dir / "trajectory.json"
        expected_outputs = output_paths(instruction)
        uses_reason_codes = "reason_code" in task_text or "mã lý do" in task_text
        json_outputs = tuple(output for output in expected_outputs if output.lower().endswith(".json"))
        json_requirements = json_output_requirements(instruction, json_outputs)
        available_tools = list(TOOLS)
        if json_outputs:
            available_tools.append(json_tool_for(json_outputs, json_requirements))
        if desktop:
            available_tools.append(SCREEN_TOOL)
        image_transcription = bool(expected_outputs) and not desktop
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
        timed_out_models = set()
        local_execution_without_reasoning = False
        output_repair_used = False
        output_check_current = False
        output_issues = []
        output_review_used = False
        consecutive_gateway_errors = 0
        outputs_changed = False
        pending_reminder = ""
        web_helper = ""
        web_tables = set()
        web_sources = {}
        json_builder_succeeded = False
        rules_recorded = False
        image_observed = False
        last_image_turn = 0
        transcription_requested = False
        image_text_paths = []
        last_shell_arguments = None
        repeat_blocked = False
        batch_write_confirmed = False
        batch_report_requested = False
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url,
                    timeout=MODEL_REQUEST_TIMEOUT_SECONDS, max_retries=0,
                ) as client,
            ):
                prepared = []
                source_images = []
                reads = initial_reads(instruction) if app_write else []
                source_names = {json.loads(read.arguments)["path"] for read in reads
                                if read.name in ("read_document", "view_image")}
                named_pdfs = sum(path.casefold().endswith('.pdf') for path in source_names)
                named_images = len(source_names) - named_pdfs
                for read in reads:
                    arguments, result = await run_tool(environment, read)
                    if read.name == "run_shell" and result.get("ok"):
                        try:
                            paths = json.loads(result["stdout"])
                        except (KeyError, ValueError):
                            paths = []
                        context.metadata["source_document_batch_size"] = len(paths)
                        unread = [path for path in paths if path not in source_names]
                        pdfs = [path for path in unread if path.casefold().endswith('.pdf')]
                        images = [path for path in unread if not path.casefold().endswith('.pdf')]
                        for source in pdfs[:3 - named_pdfs]:
                            reads.append(SimpleNamespace(name="read_document", arguments=json.dumps({"path": source, "max_pages": 4})))
                        for source in images[:4 - named_images]:
                            reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": source})))
                        result = {"ok": True, "source_paths": paths}
                    encoded = result.pop("image_base64", None)
                    if encoded:
                        source_images.extend([
                            {"type": "text", "text": f"Ảnh nguồn được chỉ định trong đề: {result['path']}."},
                            {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                        ])
                    step_data = {"tool": read.name, "arguments": arguments, "result": result}
                    add_step(trajectory, "system", "Đọc nguồn được chỉ định trong đề.", extra={"initial_read": step_data})
                    write_trajectory(path, trajectory, context, api_key)
                    if not result.get("ok"):
                        continue
                    prepared.append(step_data)
                    if read.name == "read_web":
                        web_helper = result["helper_dir"]
                        web_sources.update(saved_web_sources(result["pages"], arguments.get("cookie_file")))
                if prepared:
                    observations = json.dumps(prepared, ensure_ascii=False)
                    messages[1] = {"role": "user", "content": instruction + "\n\nNguồn đã đọc trong container. "
                                   "Dùng các kết quả và đường dẫn này để tránh mở lại cùng nguồn.\n" + observations}
                if source_images:
                    messages.append({"role": "user", "content": source_images})
                    image_observed = True
                initial_picture = bool(source_images)
                if display:
                    screenshot = SimpleNamespace(name="view_screen", arguments=json.dumps({
                        "display": display[1], "coordinates": True, "prepare_ocr": True,
                    }))
                    arguments, result = await run_tool(environment, screenshot)
                    encoded = result.pop("image_base64", None)
                    if encoded:
                        initial_picture = True
                        width, height = result["size"]
                        description = f"Ảnh màn hình nhiệm vụ trước khi thao tác, {width} × {height} pixel."
                        if result.get("coordinates"):
                            description += " Các vạch ở viền là tọa độ gốc dùng được với xdotool."
                        if labels := result.get("labels"):
                            description += " Nhãn OCR và tọa độ tâm theo pixel: " + json.dumps(labels, ensure_ascii=False)
                        messages.append({"role": "user", "content": [
                            {"type": "text", "text": description},
                            {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                        ]})
                    add_step(trajectory, "system", "Chụp màn hình được chỉ định trong đề.", extra={
                        "initial_read": {"tool": screenshot.name, "arguments": arguments, "result": result},
                    })
                    write_trajectory(path, trajectory, context, api_key)
                for turn in range(1, self.max_turns + 1):
                    remaining = self.max_turns - turn
                    write_reserve_started = app_write and deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS
                    if (remaining <= 4 or outputs_changed or turn == 10 or write_reserve_started) and (
                        expected_outputs and not output_check_current
                    ):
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
                        and not verified_outputs and not app_write
                    )
                    plan_now = ready_to_build and bool(planned_keys) and not rules_recorded and remaining >= 3
                    build_now = ready_to_build and not plan_now
                    local_build = (bool(expected_outputs) and not verified_outputs and not web_sources
                                   and not image_observed and not app_write and not desktop)
                    batch_report_due = batch_write_confirmed and not batch_report_requested
                    service_report_due = app_write and bool(output_issues) and (
                        batch_report_due or remaining <= 2 or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    write_due = service_report_due or (
                        local_build and bool(output_issues) and (repeat_blocked or turn >= 10)
                    )
                    transcribe_now = (
                        image_transcription and image_observed and not transcription_requested and not write_due
                        and not verified_outputs and remaining >= 3 and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                        and consecutive_gateway_errors < 2
                    )
                    phase = "work"
                    if transcribe_now:
                        phase = "transcribe"
                    elif plan_now:
                        phase = "plan"
                    elif build_now:
                        phase = "build"
                    elif write_due:
                        phase = "write"
                    elif review_now:
                        phase = "review"

                    recent_picture = (turn == 1 and initial_picture) or (
                        last_image_turn > 0 and turn - last_image_turn == 1
                    )
                    use_specialist = specialist and (recent_picture or phase != "work")
                    request_model = specialist if use_specialist else model
                    route_reason = initial_reason
                    if use_specialist:
                        route_reason = "specialist_for_observed_image" if recent_picture else f"specialist_for_{phase}"
                    model_order = (request_model,)
                    if self.options.allow_model_fallback:
                        model_order = tuple(dict.fromkeys((request_model, *recovery_models)))
                    if recovering_timeout:
                        if self.options.allow_model_fallback and specialist:
                            model_order = tuple(dict.fromkeys((request_model, specialist, *model_order)))
                        remaining_models = tuple(name for name in model_order if name not in timed_out_models)
                        if remaining_models:
                            model_order = remaining_models
                            if request_model != model_order[0]:
                                request_model, route_reason = model_order[0], "gateway_timeout_fallback"
                    execution_mode = local_build and local_execution_without_reasoning
                    recovering_response = recovering_length or recovering_timeout
                    execution_request = recovering_response or execution_mode or transcribe_now
                    thinking_allowed = self.options.enable_thinking and not execution_request
                    request_history = solving_messages(messages) if build_now and rules_recorded else messages
                    has_saved_source_text = context.metadata.get("image_transcription_saved", False)
                    image_limit = 0 if has_saved_source_text and turn - last_image_turn > 3 else 4
                    if recovering_timeout:
                        image_limit = min(image_limit, 2 if consecutive_gateway_errors == 1 else 0)
                    request_messages, compacted, tool_chars = bounded_messages(
                        request_history, image_limit=image_limit,
                    )
                    request_tools = available_tools
                    if image_transcription and image_observed:
                        request_tools = [*available_tools, IMAGE_TEXT_TOOL]
                    if pending_reminder:
                        reminders.append(pending_reminder)
                    if uses_reason_codes and turn > 1:
                        reminders.append(
                            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
                            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
                        )
                    if review_now:
                        reminders.append(OUTPUT_REVIEW)
                        if app_write and not context.metadata.get("service_write_responses"):
                            reminders.append(
                                "Tiện ích web chưa ghi nhận phản hồi HTTP cho thao tác ghi. Dùng GET đọc lại các bản ghi "
                                "trong phạm vi đề và đối chiếu với kế hoạch. Áp dụng phần thay đổi còn thiếu nếu có. "
                                "Nếu nguồn dẫn tới không có thay đổi hợp lệ, kiểm lại từng bản ghi làm căn cứ."
                            )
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
                    if app_write and (turn in (4, 8) or review_now):
                        reminders.append(
                            "Kiểm tiến độ cập nhật dịch vụ. Nếu dữ liệu nguồn và trường gửi đã rõ, thực thi "
                            "ngay nhóm thay đổi đã xác minh, đọc lại trạng thái, rồi lưu báo cáo tương ứng."
                        )
                    if service_report_due:
                        reminders.append(
                            "Lượt này phải tạo tệp đích bằng write_outputs. Thực hiện các thay đổi còn thiếu và ghi báo cáo "
                            "trong cùng script. Nếu các thao tác đã xong, viết tệp ngay từ kết quả đã đọc lại. "
                            "Không gửi lại thao tác đã thành công."
                        )
                    if transcribe_now:
                        reminders.append(
                            "Dùng record_image_text ngay để lưu dữ liệu nguồn vừa nhìn thấy. Tách từng tài liệu. "
                            "Ghi mỗi hàng cùng mã, tiêu đề cột và số liệu; giữ ô trống, đánh dấu số còn mơ hồ. "
                            "Sau đó dùng chính tệp này khi nối với dữ liệu ứng dụng hoặc đối chiếu số liệu."
                        )
                    if image_text_paths and expected_outputs and not verified_outputs and (
                        turn in (last_image_turn + 3, max(2, self.max_turns // 2)) or write_due
                    ):
                        reminders.append(
                            "Bản chép nguồn đã lưu ở " + ", ".join(image_text_paths) + ". "
                            "Đọc tệp này trong script để dùng lại đúng mã và số lượng. Chỉ mở lại vùng ảnh có ô mơ hồ."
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
                        request_messages[0] = {"role": "system", "content": " ".join([system_prompt, *reminders])}
                    request_timeout = RECOVERY_REQUEST_TIMEOUT_SECONDS if recovering_timeout else MODEL_REQUEST_TIMEOUT_SECONDS
                    if service_report_due and seconds_left <= 75:
                        request_timeout = min(request_timeout, 22)
                    completion_options = {"timeout": min(request_timeout, max(1, seconds_left - 15))}
                    if transcribe_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_image_text"}}
                    elif plan_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
                    elif build_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif write_due:
                        request_tools = [*request_tools, output_writer_tool_for(expected_outputs)]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "write_outputs"}}
                    elif remaining == 0 and output_issues:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
                    max_tokens = 8192 if thinking_allowed or execution_request else 4096
                    queued = clock()
                    estimate = estimate_tokens(request_messages, request_tools, max_tokens)
                    families = tuple(name.rsplit("/", 1)[-1] for name in model_order)
                    reserved = await budget.acquire(families, estimate, deadline - 15)
                    if reserved is None:
                        context.metadata["stop_reason"] = "gateway_budget"
                        add_step(trajectory, "system", "Không còn ngân sách gateway cho yêu cầu này.", extra={
                            "model": request_model, "model_route": route_reason, "estimated_tokens": estimate,
                            "quota_wait_ms": round((clock() - queued) * 1000),
                        })
                        break
                    family = reserved.model
                    allocated_model = model_order[families.index(family)]
                    preferred_model = request_model
                    if request_model != allocated_model:
                        request_model, route_reason = allocated_model, "shared_model_quota_fallback"
                    thinking = thinking_allowed and family in THINKING_MODELS
                    reasoning_effort = None
                    if thinking:
                        completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    if thinking_allowed and family == "v-pro":
                        reasoning_effort = "low" if local_build or service_report_due or deadline - clock() <= 100 else "medium"
                        completion_options["reasoning_effort"] = reasoning_effort
                    completion_options["timeout"] = min(request_timeout, max(1, int(deadline - clock()) - 15))
                    started = clock()
                    request_trace = {"model_route": route_reason, "quota_wait_ms": round((started - queued) * 1000),
                                     "estimated_tokens": estimate, "preferred_model": preferred_model,
                                     "quota_admitted_monotonic_ms": round(reserved.started * 1000),
                                     "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
                                     "quota_total_tokens_reserved": reserved.total_tokens_at_admission}
                    context.metadata["model_requests"] += 1
                    requests_by_model = context.metadata["requests_by_model"]
                    requests_by_model[request_model] = requests_by_model.get(request_model, 0) + 1
                    try:
                        response = await client.chat.completions.create(
                            model=request_model, messages=request_messages, tools=request_tools, stream=False,
                            parallel_tool_calls=True, temperature=0.7 if thinking else 0,
                            max_tokens=max_tokens,
                            **completion_options,
                        )
                    except (APIConnectionError, InternalServerError, RateLimitError) as error:
                        delay = retry_delay(error)
                        if isinstance(error, RateLimitError):
                            budget.defer(delay)
                        retry = (
                            remaining > 0 and consecutive_gateway_errors < GATEWAY_RETRIES
                            and clock() + delay + 10 < deadline
                        )
                        add_step(trajectory, "system", "Lỗi gọi model.", extra={
                            "request": turn, "model": request_model, "phase": phase, "error_type": type(error).__name__,
                            "retry_in_sec": delay if retry else None,
                            "model_duration_ms": round((clock() - started) * 1000),
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
                        })
                        if not retry:
                            context.metadata["stop_reason"] = "gateway_error"
                            if verified_outputs:
                                break  # Let Harbor grade outputs already stored in the container.
                            raise  # Let Harbor handle gateway failures after local retries are exhausted.
                        if isinstance(error, APITimeoutError):
                            recovering_timeout = True
                            timed_out_models.add(request_model)
                            local_execution_without_reasoning |= local_build
                            pending_reminder = (
                                "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
                                "đầu ra ngay với các dữ liệu đã đọc. Khi thiếu chi tiết ảnh cũ, mở lại đúng vùng cần đọc."
                            )
                        context.metadata["gateway_retries"] += 1
                        consecutive_gateway_errors += 1
                        write_trajectory(path, trajectory, context, api_key)
                        await asyncio.sleep(delay)
                        continue
                    reserved.record_usage(response.usage)
                    consecutive_gateway_errors = 0
                    pending_reminder = ""
                    if review_now:
                        output_review_used = True
                        context.metadata["output_review_requested"] = True
                    if service_report_due and batch_report_due:
                        batch_report_requested = True
                        context.metadata["report_requested_after_batch_write"] = True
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
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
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
                    timed_out_models.clear()
                    if transcribe_now:
                        transcription_requested = True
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
                        if app_write and (write_responses := result.get("http_write_responses")):
                            context.metadata["service_write_responses"] = (
                                context.metadata.get("service_write_responses", 0) + write_responses["total"]
                            )
                            if result.get("ok") and context.metadata.get("source_document_batch_size", 0) > 1:
                                batch_write_confirmed = True
                            elif not result.get("ok"):
                                pending_reminder = (
                                    "Script vừa lỗi sau khi ít nhất một yêu cầu ghi đã nhận HTTP 2xx. Đọc lại trạng thái "
                                    "đích theo từng bản ghi trước khi gửi thêm. Áp dụng chỉ các thay đổi còn thiếu từ kế hoạch "
                                    "và tạo báo cáo từ kết quả đã đối soát."
                                )
                        if call.function.name in {"view_image", "view_screen"} and (encoded := result.pop("image_base64", None)):
                            image_observed = True
                            last_image_turn = turn
                            description = (f"Ảnh từ {call.function.name} {call.id}: {result['path']}, "
                                           f"vùng {result['region'] or 'toàn ảnh'}.")
                            if result.get("coordinates"):
                                description += " Các vạch ở viền là tọa độ gốc trên màn hình."
                            images.extend([
                                {"type": "text", "text": description},
                                {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                            ])
                        if call.function.name == "run_shell":
                            truncation_streak = truncation_streak + 1 if result.get("truncated") else 0
                        if call.function.name == "read_web" and result.get("ok"):
                            web_helper = result["helper_dir"]
                            web_tables.update(page["url"] for page in result["pages"] if page.get("tables"))
                            web_sources.update(saved_web_sources(result["pages"], arguments.get("cookie_file")))
                        if call.function.name == "build_json":
                            context.metadata["json_builder_used"] = True
                            json_builder_succeeded |= result.get("ok", False)
                        if call.function.name == "record_rules" and result.get("ok"):
                            rules_recorded = True
                            context.metadata["rules_recorded"] = True
                        if call.function.name == "record_image_text" and result.get("ok"):
                            image_text_paths.append(result["path"])
                            context.metadata["image_transcription_saved"] = True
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
