"""Record and persist Harbor trajectory steps with credentials redacted."""

from __future__ import annotations

import json
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from .trajectory_redaction import redact_secrets

if TYPE_CHECKING:
    from harbor.models.agent.context import AgentContext

    from .run_state import RunState

_WINDOWS_REPLACE_RETRY_DELAYS = (0.01, 0.02, 0.04)
_WINDOWS_SHARING_ERRORS = (5, 32)


def initialize_run_trajectory(run: RunState) -> None:
    history = run.history
    models = run.gateway.model_configuration
    run.context.model_usage = {}
    run.context.metadata = {
        "responses_missing_usage": 0,
        "stop_reason": "turn_limit",
        "model_requests": 0,
        "gateway_retries": 0,
        "max_turns": run.agent.max_turns,
        "enable_thinking": run.agent.options.enable_thinking,
        "specialist_model": models.specialist,
        "initial_model_reason": models.initial_reason,
        "requests_by_model": {},
    }
    history.path = run.agent.logs_dir / "trajectory.json"
    history.trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": run.agent.session_id,
        "agent": {"name": run.agent.name(), "version": run.agent.version(), "model_name": models.initial_model},
        "steps": [],
    }
    add_step(history.trajectory, "user", run.instruction)
    persist_trajectory(run)


def add_step(trajectory: dict, source: str, message: str, **fields: object) -> dict:
    """Append a numbered step with a UTC timestamp."""
    step = {
        "step_id": len(trajectory["steps"]) + 1,
        "timestamp": datetime.now(UTC).isoformat(),
        "source": source,
        "message": message,
        **fields,
    }
    trajectory["steps"].append(step)
    return step


def record_system_step(run: RunState, message: str, evidence: dict) -> None:
    add_step(run.history.trajectory, "system", message, extra=evidence)
    persist_trajectory(run)


def persist_trajectory(run: RunState, *, original_error: BaseException | None = None) -> None:
    history = run.history
    try:
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
    except (OSError, TypeError, ValueError, RecursionError) as error:
        if original_error is None:
            raise
        original_error.add_note(f"Không lưu được trajectory ({type(error).__name__}).")


def write_trajectory(path: Path, trajectory: dict, context: AgentContext, api_key: str) -> None:
    """Publish a redacted snapshot after assembling the current run totals."""
    metrics = {
        "total_prompt_tokens": context.n_input_tokens,
        "total_completion_tokens": context.n_output_tokens,
        "total_cached_tokens": context.n_cache_tokens,
        "total_steps": len(trajectory["steps"]),
    }
    snapshot = {
        **trajectory,
        "final_metrics": metrics,
        "extra": {**trajectory.get("extra", {}), "run_metadata": context.metadata},
    }
    content = json.dumps(redact_secrets(snapshot, api_key), ensure_ascii=False)
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        _replace_snapshot(temporary, path)
    except BaseException:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
        raise


def _replace_snapshot(temporary: Path, path: Path) -> None:
    # Windows readers may briefly hold the destination without FILE_SHARE_DELETE.
    for delay in (*_WINDOWS_REPLACE_RETRY_DELAYS, None):
        try:
            temporary.replace(path)
            return
        except PermissionError as error:
            if delay is None or getattr(error, "winerror", None) not in _WINDOWS_SHARING_ERRORS:
                raise
            time.sleep(delay)
