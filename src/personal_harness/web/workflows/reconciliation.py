"""Apply a reviewed reconciliation report and record the observed result."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.trajectory import add_step, persist_trajectory

from ..evidence.reconciliation_sources import ReconciliationSources
from ..evidence.sources import reconciliation_reply_options

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

    from ..runtime_state import WebEvidence

RECONCILIATION_FAILURE_EXCERPT = 650


async def finish_reconciliation_write(run: RunState, turn: TurnState, tool: ToolState) -> bool:
    name = tool.call.function.name
    if name == "build_reconciliation_report" and tool.result.get("ok") is True:
        return await _apply_built_report(run, turn)
    if (
        run.task.web_task.reconcile_xml
        and name == "update_web_state"
        and tool.result.get("verified_report_records")
        and run.context.metadata.get("service_write_responses")
    ):
        _mark_verified(run, turn, tool.result["verified_report_records"])
        return True
    return False


async def _apply_built_report(run: RunState, turn: TurnState) -> bool:
    if run.time.deadline - run.time.clock() <= SERVICE_OUTPUT_RESERVE_SECONDS:
        return False
    shape = run.outputs.single_json_shape
    if shape is None or not isinstance(listing := shape.get("listing_scope"), dict) or not listing:
        return False
    prefix, container = shape.get("key_prefix"), shape.get("container_key")
    if not all(isinstance(value, str) and value for value in (prefix, container)):
        return False
    reply = reconciliation_reply_options(run.instruction, prefix)
    if reply is None:
        return False
    script = _reviewed_update_script(run.web, shape, reply)
    if script is None:
        return False
    await _apply_reviewed_update(run, turn, script)
    return turn.reconciliation_verified


async def _apply_reviewed_update(run: RunState, turn: TurnState, script: str) -> None:
    operation = SimpleNamespace(name="update_web_state", arguments=json.dumps({"script": script}))
    outputs = run.outputs
    web = run.web
    submitted, execution = await run.run_tool(
        run.environment,
        operation,
        json_outputs=outputs.json_outputs,
        web_helper=web.helper,
        web_sources=web.sources,
        json_requirements=outputs.json_requirements,
        reconciliation_sources=ReconciliationSources.from_observations(web).tool_arguments(),
    )
    add_step(
        run.history.trajectory,
        "system",
        "Thực thi báo cáo đã kiểm qua giao diện đã quan sát.",
        extra={"tool": operation.name, "arguments": submitted, "result": execution},
    )
    _record_update_result(run, turn, execution)
    persist_trajectory(run)


def _record_update_result(run: RunState, turn: TurnState, execution: dict) -> None:
    metadata = run.context.metadata
    if updates := execution.get("http_write_responses", {}).get("total", 0):
        metadata["service_write_responses"] = metadata.get("service_write_responses", 0) + updates
    if records := execution.get("verified_report_records"):
        _mark_verified(run, turn, records)
    else:
        diagnostic = execution.get("stderr") or execution.get("stdout") or ""
        run.gateway.pending_reminder = (
            "Đã thử form từ báo cáo. Đọc lại trạng thái và thư đã gửi trước khi thử phần thiếu. "
            + diagnostic[-RECONCILIATION_FAILURE_EXCERPT:]
        )


def _mark_verified(run: RunState, turn: TurnState, records: int) -> None:
    run.context.metadata["verified_report_records"] = records
    turn.reconciliation_verified = True


def _reviewed_update_script(web: WebEvidence, report: dict, reply: tuple[list[str], str]) -> str | None:
    entries = f"report[{report['container_key']!r}]"
    listing = report["listing_scope"]
    if listing.get("format") == "json_items":
        url = listing.get("url")
        if not isinstance(url, str) or not url:
            return None
        routes = sorted(web.reconciliation_routes.get(urlsplit(url)[:2], ()))
        return (
            "from task_web import apply_reviewed_json_approvals\n"
            f"verified_records = apply_reviewed_json_approvals({entries}, {url!r}, {routes!r})"
        )
    labels, value = reply
    form_pages = [
        url
        for url, source in web.sources.items()
        if source.get("data_path") and any(form["method"] == "POST" for form in source.get("forms", ()))
    ]
    return (
        "from task_web import apply_reviewed_forms\n"
        f"pages = {{url: load_page(url) for url in {form_pages!r}}}\n"
        f"verified_records = apply_reviewed_forms({entries}, pages, source_data['invoices'], {labels!r}, {value!r})"
    )
