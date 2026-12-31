"""Record model usage and persist the Harbor trajectory with secrets redacted."""

import json
import re
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from harbor.models.agent.context import ModelUsage

if TYPE_CHECKING:
    from .run_state import RunState

SESSION_SECRET = re.compile(r"(?i)(\b(?:session|sessionid)\s*=\s*(?:\\?['\"])?)([A-Za-z0-9._~+/%=-]+)")
SESSION_MAPPING = re.compile(r"(?i)(\b(?:session|sessionid)\\?['\"]\s*:\s*\\?['\"])([A-Za-z0-9._~+/%=-]+)")
BEARER_SECRET = re.compile(r"(?i)(\bBearer[ \t]+)([A-Za-z0-9._~+/%=-]+)")


def add_step(trajectory, source, message, **fields):
    """Thêm một bước có số thứ tự và thời gian UTC vào bản ghi thực thi.

    Nhận `trajectory` là dict có danh sách `steps`, `source` xác định
    nguồn, `message` là nội dung và `fields` là các trường bổ sung cho bước.
    Trả về dict của bước vừa được thêm vào `trajectory["steps"]`.
    """
    step = {
        "step_id": len(trajectory["steps"]) + 1,
        "timestamp": datetime.now(UTC).isoformat(),
        "source": source,
        "message": message,
        **fields,
    }
    trajectory["steps"].append(step)
    return step


def record_source_step(run: "RunState", message: str, evidence: dict) -> None:
    add_step(run.history.trajectory, "system", message, extra=evidence)
    persist_trajectory(run)


def persist_trajectory(run: "RunState") -> None:
    history = run.history
    write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)


def redact_secrets(value, api_key):
    """Mask the gateway key, literal session cookies and bearer tokens in the log."""
    if isinstance(value, dict):
        return {redact_secrets(key, api_key): redact_secrets(item, api_key) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_secrets(item, api_key) for item in value]
    if isinstance(value, str):
        if api_key:
            value = value.replace(api_key, "[redacted]")
        value = SESSION_SECRET.sub(r"\1[redacted]", value)
        value = SESSION_MAPPING.sub(r"\1[redacted]", value)
        return BEARER_SECRET.sub(r"\1[redacted]", value)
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
    trajectory["extra"] = {"run_metadata": context.metadata}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(redact_secrets(trajectory, api_key), ensure_ascii=False), encoding="utf-8"
    )
    # Windows readers may briefly hold the destination without FILE_SHARE_DELETE.
    for attempt in range(4):
        try:
            temporary.replace(path)
            break
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) or attempt == 3:
                raise
            time.sleep(0.01 * (2**attempt))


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
    context.n_input_tokens = sum(record.n_input_tokens for record in context.model_usage.values())
    context.n_output_tokens = sum(record.n_output_tokens for record in context.model_usage.values())
    context.n_cache_tokens = sum(record.n_cache_tokens for record in context.model_usage.values())
    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "cached_tokens": cached_tokens,
    }
