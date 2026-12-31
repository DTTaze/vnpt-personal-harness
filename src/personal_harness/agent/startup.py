"""Identify workflows and initialize the model conversation and trajectory."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.guards import declared_body_enums
from personal_harness.desktop.interaction.tool_schemas import (
    INSPECT_LINKS_TOOL,
    REMOTE_SCREEN_TOOL,
)
from personal_harness.desktop.remote import declared_desktop
from personal_harness.desktop.workflow_guidance import desktop_system_prompt
from personal_harness.desktop.workflows.approval_reports import (
    approval_report_department,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    correspondence_task,
)
from personal_harness.desktop.workflows.credit.evidence import quoted_pending_status
from personal_harness.desktop.workflows.credit.ledger import CREDIT_LEDGER_TOOL
from personal_harness.desktop.workflows.progress import DESKTOP_PROGRESS_TOOL
from personal_harness.desktop.workflows.quotations import quotation_task
from personal_harness.documents.guidance import document_system_prompt
from personal_harness.documents.task_profile import analyze_document_task
from personal_harness.documents.tool_schema import IMAGE_TEXT_TOOL
from personal_harness.operations.tree.index import source_roots
from personal_harness.spreadsheets.task_profile import (
    analyze_workbook,
    workbook_system_prompt,
)
from personal_harness.spreadsheets.tool_schemas import output_writer_tool_for
from personal_harness.tools.catalog import TOOLS
from personal_harness.tools.files import (
    PDF_INDEX_TOOL,
    PDF_MATCHES_TOOL,
    SCREEN_DECISIONS_TOOL,
    SCREEN_TOOL,
)
from personal_harness.tools.output.requirements import (
    json_output_requirements,
    output_directories,
    output_paths,
    package_report_code_fields,
)
from personal_harness.tools.output.tool_schemas import json_tool_for, rules_tool_for
from personal_harness.web.task_profile import analyze_web_task
from personal_harness.web.transport.tool_schemas import (
    WEB_FORM_TOOL,
    WEB_JSON_TOOL,
    WEB_PLAN_TOOL,
    WEB_ROWS_TOOL,
)
from personal_harness.web.workflow_guidance import web_system_prompt

from .gateway.budget import shared_budget
from .gateway.routing import VNPT_MODELS, select_models
from .task_sources import (
    LOCAL_DISPLAY,
    LOCAL_SOURCE_FILE,
    TASK_URL,
    X11_RECORD_PREVIEW,
    X11_UI_ONLY,
    requires_web_write,
)
from .trajectory import add_step, write_trajectory

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


def configure_task(run: RunState) -> None:
    gateway = run.gateway
    outputs = run.outputs
    task = run.task
    gateway.connection = run.agent.model_connection
    gateway.api_key = gateway.connection.api_key
    gateway.model = gateway.connection.model_id
    models = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
    if gateway.model not in models or not gateway.api_key or not gateway.connection.resolved_base_url:
        raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")

    task.task_text = run.instruction.casefold()
    task.display = LOCAL_DISPLAY.search(run.instruction)
    task.remote_desktop = declared_desktop(run.instruction)
    if task.remote_desktop and (body_enums := declared_body_enums(run.instruction)):
        task.remote_desktop["body_enums"] = body_enums
    task.local_desktop = bool(task.display or "xdotool" in task.task_text)
    task.desktop = task.local_desktop or task.remote_desktop is not None
    task.app_write = not task.remote_desktop and requires_web_write(run.instruction)
    outputs.expected_outputs = output_paths(run.instruction)
    outputs.json_outputs = tuple(
        output for output in outputs.expected_outputs if output.lower().endswith(".json")
    )
    task.web_task = analyze_web_task(
        run.instruction,
        outputs.expected_outputs,
        outputs.json_outputs,
        desktop=task.desktop,
        app_write=task.app_write,
    )
    outputs.package_names = set()
    run.web.inbox_day = task.web_task.inbox_day
    run.stock.write_scope = task.web_task.stock_write_scope
    task.x11_ui_report = (
        task.local_desktop
        and len(outputs.json_outputs) == len(outputs.expected_outputs)
        and bool(outputs.json_outputs and X11_UI_ONLY.search(task.task_text))
    )
    task.x11_reason_codes = (
        set(re.findall(r"`([A-Z0-9]+(?:_[A-Z0-9]+)+)`", run.instruction)) if task.x11_ui_report else set()
    )
    task.screen_decisions = len(task.x11_reason_codes) >= 2 and bool(
        X11_RECORD_PREVIEW.search(task.task_text)
    )
    task.irreversible_menu = (
        bool(task.x11_reason_codes)
        and not task.screen_decisions
        and bool(re.search(r"\bkhông\s+(?:thể\s+)?(?:sửa\s+lại|hoàn\s+tác)\b", task.task_text))
    )
    run.desktop.x11_decision_panel = None
    run.desktop.x11_running_balance = False
    run.desktop.x11_reject_marks = []
    run.desktop.x11_document_field = None
    package_reports = {
        path: fields
        for path in outputs.json_outputs
        if task.web_task.package_path and (fields := package_report_code_fields(run.instruction, path))
    }
    unique_package_contents = bool(
        task.web_task.package_path
        and re.search(
            r"\b(?:bản|tệp)\s+trùng\s+nội dung[^.\n]{0,100}\bchỉ\s+(?:nộp|sao chép|giữ)\s+một\b",
            run.instruction,
            re.IGNORECASE,
        )
    )
    outputs.package_output = (
        task.web_task.package_path,
        outputs.package_names,
        package_reports,
        unique_package_contents,
    )
    task.tree_workflow = False
    if (
        not task.desktop
        and not task.app_write
        and not re.search(r"https?://", run.instruction, re.IGNORECASE)
        and len(outputs.json_outputs) == len(outputs.expected_outputs) == 1
    ):
        run.sources.directories = output_directories(run.instruction)
        task.tree_workflow = bool(
            run.sources.directories
            or re.search(r"\.(?:gz|log)\b", task.task_text)
            or (source_roots(run.instruction) and re.search(r"\b(?:nhật ký|logs?)\b", task.task_text))
        )
        outputs.expected_outputs.extend(run.sources.directories)
    task.workbook = analyze_workbook(
        run.instruction,
        outputs.expected_outputs,
        desktop=task.desktop,
        app_write=task.app_write,
    )
    task.document_task = analyze_document_task(
        run.instruction,
        outputs.expected_outputs,
        desktop=task.desktop,
        workbook_reads=task.workbook.reads,
    )
    task.remote_only = False
    if task.remote_desktop:
        origin = task.remote_desktop["origin"]
        task.remote_only = all(
            url == origin or url.startswith(origin + "/") for url in TASK_URL.findall(run.instruction)
        )
    task.remote_json_workflow = (
        task.remote_only
        and bool(outputs.json_outputs)
        and len(outputs.json_outputs) == len(outputs.expected_outputs)
    )
    task.desktop_pending_review = task.remote_json_workflow and bool(
        re.search(r"\bđang\s+chờ\s+duyệt\b", task.task_text)
    )
    task.customer_correspondence = task.remote_json_workflow and correspondence_task(run.instruction)
    task.quotations = task.remote_json_workflow and quotation_task(run.instruction)
    if task.customer_correspondence or task.quotations:
        task.remote_desktop["compose_fields"] = True
    task.credit_review = task.remote_json_workflow and all(
        term in task.task_text for term in ("hóa đơn", "khoản thu", "hạn mức")
    )
    task.credit_pending_status = quoted_pending_status(run.instruction) if task.credit_review else None

    gateway.model, gateway.initial_reason, gateway.specialist, gateway.recovery_models = select_models(
        gateway.model,
        models,
        run.agent.options,
        desktop=task.desktop,
        local_desktop=task.local_desktop,
        app_write=task.app_write,
    )
    gateway.budget = shared_budget(gateway.connection.resolved_base_url, gateway.api_key, models)


def start_trajectory(run: RunState) -> None:
    history = run.history
    outputs = run.outputs
    task = run.task
    history.system_prompt = workbook_system_prompt(task.workbook, outputs.expected_outputs, task.task_text)
    history.system_prompt = web_system_prompt(history.system_prompt, task.web_task, task.task_text)
    history.system_prompt = document_system_prompt(
        history.system_prompt,
        outputs.expected_outputs,
        tree_workflow=task.tree_workflow,
        document_workflow=task.document_task.enabled,
        handwritten=task.document_task.handwritten,
        standard_csv=task.document_task.standard_csv,
    )
    history.system_prompt = desktop_system_prompt(
        history.system_prompt,
        screen_decisions=task.screen_decisions,
        desktop_pending_review=task.desktop_pending_review,
        retail_receipts=task.document_task.retail_receipts,
        app_write=task.app_write,
        web_workflow=task.web_task.enabled,
        local_desktop=task.local_desktop,
        remote_desktop=task.remote_desktop,
        remote_json_workflow=task.remote_json_workflow,
        x11_ui_report=task.x11_ui_report,
        irreversible_menu=task.irreversible_menu,
        customer_correspondence=task.customer_correspondence,
        quotations=task.quotations,
        credit_review=task.credit_review,
    )
    history.messages = [
        {"role": "system", "content": history.system_prompt},
        {"role": "user", "content": run.instruction},
    ]
    run.context.model_usage = {}
    run.context.metadata = {
        "responses_missing_usage": 0,
        "stop_reason": "turn_limit",
        "model_requests": 0,
        "gateway_retries": 0,
        "max_turns": run.agent.max_turns,
        "enable_thinking": run.agent.options.enable_thinking,
        "specialist_model": run.gateway.specialist,
        "initial_model_reason": run.gateway.initial_reason,
        "requests_by_model": {},
    }
    history.path = run.agent.logs_dir / "trajectory.json"
    task.uses_reason_codes = "reason_code" in task.task_text or "mã lý do" in task.task_text
    outputs.json_requirements = json_output_requirements(
        run.instruction,
        outputs.json_outputs,
        allow_examples=task.tree_workflow,
        dynamic_maps=task.web_task.enabled,
    )
    outputs.output_requirements = {**outputs.json_requirements, **task.workbook.requirements}
    if task.document_task.standard_csv:
        outputs.output_requirements[outputs.expected_outputs[0]] = {"standard_csv": True}
    task.excluded_tools = set()
    if task.remote_only or task.local_desktop and not TASK_URL.search(run.instruction):
        task.excluded_tools.add("read_web")
    if task.remote_json_workflow:
        task.excluded_tools.add("run_shell")
        if not LOCAL_SOURCE_FILE.search(run.instruction):
            task.excluded_tools.update(("read_document", "read_table"))
    if task.x11_ui_report:
        task.excluded_tools.add("run_shell")
    history.available_tools = [tool for tool in TOOLS if tool["function"]["name"] not in task.excluded_tools]
    if task.web_task.enabled:
        history.available_tools.extend(
            (WEB_ROWS_TOOL, WEB_FORM_TOOL, WEB_JSON_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL)
        )
    if task.web_task.verify_plan:
        history.available_tools.append(WEB_PLAN_TOOL)
    if task.workbook.reads or task.document_task.enabled or task.tree_workflow:
        history.available_tools.append(
            output_writer_tool_for(
                outputs.expected_outputs,
                workbook_edits=task.workbook.edits,
                workbook_plan=task.workbook.plan
                if task.workbook.reviewed_updates or task.workbook.monthly_maxima
                else None,
            )
        )
    if outputs.json_outputs:
        history.available_tools.append(json_tool_for(outputs.json_outputs, outputs.json_requirements))
    if task.local_desktop:
        history.available_tools.extend((SCREEN_TOOL, DESKTOP_PROGRESS_TOOL))
        if task.screen_decisions:
            history.available_tools.insert(0, SCREEN_DECISIONS_TOOL)
    elif task.remote_desktop:
        history.available_tools[:0] = (REMOTE_SCREEN_TOOL, INSPECT_LINKS_TOOL)
        if task.remote_json_workflow:
            history.available_tools.extend((IMAGE_TEXT_TOOL, DESKTOP_PROGRESS_TOOL))
            if task.credit_review:
                history.available_tools.append(CREDIT_LEDGER_TOOL)
    task.image_transcription = bool(outputs.expected_outputs) and not task.desktop
    task.planned_keys = (
        outputs.json_requirements.get(outputs.json_outputs[0], ()) if len(outputs.json_outputs) == 1 else ()
    )
    if isinstance(task.planned_keys, dict):
        task.planned_keys = ()
    task.department_approval = task.remote_json_workflow and {
        "da_duyet",
        "tu_choi",
        "tong_tien_duyet",
    } <= set(task.planned_keys)
    task.approval_department = (
        approval_report_department(run.instruction)
        if task.department_approval
        and len(outputs.expected_outputs) == 1
        and len(set(task.planned_keys)) == 3
        else None
    )
    task.verified_credit_report = (
        task.credit_review
        and len(outputs.expected_outputs) == 1
        and set(task.planned_keys) == {"da_duyet", "tu_choi"}
    )
    if task.planned_keys and not task.local_desktop:
        history.available_tools.append(rules_tool_for(task.planned_keys))
    history.trajectory = {
        "schema_version": "ATIF-v1.8",
        "session_id": run.agent.session_id,
        "agent": {"name": run.agent.name(), "version": run.agent.version(), "model_name": run.gateway.model},
        "steps": [],
    }
    add_step(history.trajectory, "user", run.instruction)
    write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
