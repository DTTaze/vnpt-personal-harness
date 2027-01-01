"""Read reported token usage for quota and trajectory accounting."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harbor.models.agent.context import ModelUsage

if TYPE_CHECKING:
    from harbor.models.agent.context import AgentContext
    from openai.types import CompletionUsage


def reported_token_counts(usage: CompletionUsage | None) -> tuple[int, int] | None:
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    if type(prompt) is int and type(completion) is int and prompt >= 0 and completion >= 0:
        return prompt, completion
    return None


def record_usage(context: AgentContext, model: str, usage: CompletionUsage | None) -> dict | None:
    counts = reported_token_counts(usage)
    if counts is None:
        metadata = context.metadata
        metadata["responses_missing_usage"] = metadata.get("responses_missing_usage", 0) + 1
        return None

    prompt, completion = counts
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None)
    cached = cached if type(cached) is int and 0 <= cached <= prompt else 0
    total = context.model_usage.setdefault(model, ModelUsage())
    total.n_input_tokens += prompt
    total.n_output_tokens += completion
    total.n_cache_tokens += cached
    records = context.model_usage.values()
    context.n_input_tokens = sum(record.n_input_tokens for record in records)
    context.n_output_tokens = sum(record.n_output_tokens for record in records)
    context.n_cache_tokens = sum(record.n_cache_tokens for record in records)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "cached_tokens": cached}
