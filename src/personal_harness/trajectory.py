"""Record model usage and persist the Harbor trajectory with secrets redacted."""

import json
from datetime import datetime, timezone

from harbor.models.agent.context import ModelUsage


def add_step(trajectory, source, message, **fields):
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
    if isinstance(value, dict):
        return {key.replace(api_key, "[redacted]"): redact_key(item, api_key) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_key(item, api_key) for item in value]
    if isinstance(value, str):
        return value.replace(api_key, "[redacted]")
    return value


def write_trajectory(path, trajectory, context, api_key):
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
