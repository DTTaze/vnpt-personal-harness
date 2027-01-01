"""Apply a reviewed reconciliation report and record the observed result."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.settings import (
    SERVICE_OUTPUT_RESERVE_SECONDS,
    WEB_RECORDS_VERIFIED,
)
from personal_harness.agent.trajectory import persist_trajectory, record_system_step

from ..evidence.forms import observed_forms
from ..evidence.reconciliation_sources import ReconciliationSources
from ..evidence.sources import reconciliation_reply_options
from ..evidence.write_observation import (
    record_service_write_responses,
    service_write_count,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState

    from ..runtime_state import WebEvidence

RECONCILIATION_FAILURE_EXCERPT = 650


async def finish_reconciliation_write(run: RunState, tool: ToolState) -> bool:
    name = tool.call.function.name
    if name == "build_reconciliation_report" and tool.result.get("ok") is True:
        return await _apply_built_report(run)
    if name != "update_web_state" or not run.task.web_task.reconcile_xml or not service_write_count(run):
        return False
    if not _remember_verified_records(run, tool.result):
        return False
    persist_trajectory(run)
    return True


async def _apply_built_report(run: RunState) -> bool:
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
    return await _apply_reviewed_update(run, script)


async def _apply_reviewed_update(run: RunState, script: str) -> bool:
    operation = SimpleNamespace(name="update_web_state", arguments=json.dumps({"script": script}))
    outputs = run.outputs
    web = run.web
    sources = ReconciliationSources.from_observations(web.reconciliation, web.record_batches)
    submitted, execution = await run.run_tool(
        run.environment,
        operation,
        json_outputs=outputs.json_outputs,
        web_helper=web.helper,
        web_sources=web.sources,
        json_requirements=outputs.json_requirements,
        reconciliation_sources=sources.tool_arguments(),
    )
    record_service_write_responses(run, execution)
    verified = _remember_verified_records(run, execution)
    if not verified:
        _request_reconciliation_readback(run, execution)
    record_system_step(
        run,
        "Thực thi báo cáo đã kiểm qua giao diện đã quan sát.",
        {"tool": operation.name, "arguments": submitted, "result": execution},
    )
    return verified


def _request_reconciliation_readback(run: RunState, execution: dict) -> None:
    diagnostic = execution.get("stderr") or execution.get("stdout") or ""
    run.gateway.pending_reminder = (
        "Đã thử cập nhật từ báo cáo. Đọc lại trạng thái và thư đã gửi trước khi thử phần thiếu. "
        + diagnostic[-RECONCILIATION_FAILURE_EXCERPT:]
    )


def _remember_verified_records(run: RunState, execution: dict) -> bool:
    records = execution.get("verified_report_records")
    if execution.get("ok") is not True or type(records) is not int or records <= 0:
        return False
    run.context.metadata["verified_report_records"] = records
    run.context.metadata["stop_reason"] = WEB_RECORDS_VERIFIED
    return True


def _reviewed_update_script(web: WebEvidence, report: dict, reply: tuple[list[str], str]) -> str | None:
    entries = f"report[{report['container_key']!r}]"
    listing = report["listing_scope"]
    if listing.get("format") == "json_items":
        url = listing.get("url")
        if not isinstance(url, str) or not url:
            return None
        routes = sorted(web.reconciliation.routes_for(url))
        return (
            "from task_web import apply_reviewed_json_approvals\n"
            f"verified_records = apply_reviewed_json_approvals({entries}, {url!r}, {routes!r})"
        )
    labels, value = reply
    form_pages = [
        url
        for url, source in web.sources.items()
        if source.get("data_path") and any(form["method"] == "POST" for form in observed_forms(source.get("forms")))
    ]
    return (
        "from task_web import apply_reviewed_forms\n"
        f"pages = {{url: load_page(url) for url in {form_pages!r}}}\n"
        f"verified_records = apply_reviewed_forms({entries}, pages, source_data['invoices'], {labels!r}, {value!r})"
    )
