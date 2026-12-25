"""Record model usage and persist the Harbor trajectory with secrets redacted."""

import json
from datetime import datetime, timezone

from harbor.models.agent.context import ModelUsage


def add_step(trajectory, source, message, **fields):
    """Thêm một bước có số thứ tự và thời gian UTC vào bản ghi thực thi.

    Nhận `trajectory` là dict có danh sách `steps`, `source` xác định
    nguồn, `message` là nội dung và `fields` là các trường bổ sung cho bước.
    Trả về dict của bước vừa được thêm vào `trajectory["steps"]`.
    """
    step = {
        "step_id": len(trajectory["steps"]) + 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "message": message,
        **fields,
    }
    trajectory["steps"].append(step)
    return step


def redact_key(value, api_key):
    """Che API key trong nội dung chuỗi và khóa dict, kể cả dữ liệu lồng nhau.

    Nhận `value` là giá trị cần xử lý. `api_key` là chuỗi cần che.
    Trả về giá trị đã thay mọi lần xuất hiện của khóa bằng `[redacted]`.
    Hàm tạo dict và list mới khi duyệt các cấu trúc này.
    """
    if isinstance(value, dict):
        return {key.replace(api_key, "[redacted]"): redact_key(item, api_key) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_key(item, api_key) for item in value]
    if isinstance(value, str):
        return value.replace(api_key, "[redacted]")
    return value


def write_trajectory(path, trajectory, context, api_key):
    """Cập nhật số liệu tổng kết và lưu bản ghi JSON đã che API key.

    Nhận `path` là `Path` đích, `trajectory` là dict bản ghi, `context`
    chứa số token và `api_key` là chuỗi cần che trước khi lưu.
    Trả về `None`. Hàm cập nhật `trajectory["final_metrics"]`, ghi ra tệp
    tạm rồi thay thế tệp đích bằng tệp đó.
    """
    trajectory["final_metrics"] = {
        "total_prompt_tokens": context.n_input_tokens,
        "total_completion_tokens": context.n_output_tokens,
        "total_cached_tokens": context.n_cache_tokens,
        "total_steps": len(trajectory["steps"]),
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(redact_key(trajectory, api_key), ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def record_usage(context, model, usage):
    """Cộng dồn lượng token theo model và cập nhật bộ đếm của Harbor.

    Nhận `context` là đối tượng Harbor lưu số liệu, `model` là ID model
    và `usage` là thống kê token của phản hồi API hoặc `None`.
    Trả về dict số token đầu vào, đầu ra và token đã cache của phản hồi.
    Nếu thiếu số liệu đầu vào hoặc đầu ra, hàm tăng bộ đếm thiếu số liệu
    và trả về `None`.
    """
    if usage is None or usage.prompt_tokens is None or usage.completion_tokens is None:
        context.metadata["responses_missing_usage"] += 1
        return None

    details = usage.prompt_tokens_details
    cached_tokens = (details.cached_tokens or 0) if details else 0
    total = context.model_usage.setdefault(model, ModelUsage())
    total.n_input_tokens += usage.prompt_tokens
    total.n_output_tokens += usage.completion_tokens
    total.n_cache_tokens += cached_tokens
    context.n_input_tokens = total.n_input_tokens
    context.n_output_tokens = total.n_output_tokens
    context.n_cache_tokens = total.n_cache_tokens
    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cached_tokens": cached_tokens,
    }
