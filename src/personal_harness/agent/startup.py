"""Identify workflows and initialize their conversation and trajectory."""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.interaction.guards import declared_body_enums
from personal_harness.desktop.remote import declared_desktop
from personal_harness.desktop.workflow_guidance import desktop_system_prompt
from personal_harness.desktop.workflows.approval_reports import (
    approval_report_department,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    correspondence_task,
)
from personal_harness.desktop.workflows.credit.evidence import quoted_pending_status
from personal_harness.desktop.workflows.quotations import quotation_task
from personal_harness.documents.guidance import document_system_prompt
from personal_harness.documents.task_profile import analyze_document_task
from personal_harness.operations.tree.guidance import tree_system_prompt
from personal_harness.operations.tree.index import source_roots
from personal_harness.spreadsheets.guidance import workbook_system_prompt
from personal_harness.spreadsheets.task_profile import analyze_workbook
from personal_harness.tools.output.package import PackageOutput
from personal_harness.tools.output.requirements import (
    json_output_requirements,
    output_directories,
    output_paths,
)
from personal_harness.web.task_profile import analyze_web_task
from personal_harness.web.workflow_guidance import web_system_prompt

from .gateway.budget import shared_budget
from .gateway.routing import VNPT_MODELS, select_models
from .startup_tools import excluded_initial_tools, initial_tool_catalog
from .task_sources import (
    LOCAL_DISPLAY,
    TASK_URL,
    X11_RECORD_PREVIEW,
    X11_UI_ONLY,
    requires_web_write,
)
from .trajectory import initialize_run_trajectory

if TYPE_CHECKING:
    from .run_state import OutputProgress, RunState, TaskProfile

_X11_REASON_CODES = re.compile(r"`([A-Z0-9]+(?:_[A-Z0-9]+)+)`")
_IRREVERSIBLE_DECISION = re.compile(r"\bkhông\s+(?:thể\s+)?(?:sửa\s+lại|hoàn\s+tác)\b")
_PENDING_DESKTOP_REVIEW = re.compile(r"\bđang\s+chờ\s+duyệt\b")


def configure_task(run: RunState) -> None:
    available_models = _bind_gateway(run)
    task, outputs = run.task, run.outputs
    instruction = run.instruction
    task.task_text = instruction.casefold()
    _configure_desktop_connection(task, instruction)
    task.app_write = not task.remote_desktop and requires_web_write(instruction)
    outputs.expected_outputs = output_paths(instruction)
    outputs.json_outputs = tuple(path for path in outputs.expected_outputs if path.lower().endswith(".json"))

    _configure_web_workflow(run)
    _configure_x11_decisions(task, outputs, instruction)
    _configure_tree_workflow(run)
    _configure_file_workflows(task, outputs, instruction)
    _configure_remote_workflow(task, outputs, instruction)
    _configure_model_routing(run, available_models)


def start_trajectory(run: RunState) -> None:
    task, outputs = run.task, run.outputs
    _initialize_conversation(run)
    _configure_output_requirements(task, outputs, run.instruction)
    _configure_report_workflows(task, outputs, run.instruction)
    task.excluded_tools = excluded_initial_tools(task, run.instruction)
    run.history.available_tools = initial_tool_catalog(task, outputs)
    initialize_run_trajectory(run)


def _bind_gateway(run: RunState) -> frozenset[str]:
    gateway = run.gateway
    gateway.connection = run.agent.model_connection
    gateway.api_key = gateway.connection.api_key
    available = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
    if gateway.connection.model_id not in available or not gateway.api_key or not gateway.connection.resolved_base_url:
        raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")
    return available


def _configure_desktop_connection(task: TaskProfile, instruction: str) -> None:
    task.display = LOCAL_DISPLAY.search(instruction)
    task.remote_desktop = declared_desktop(instruction)
    if task.remote_desktop and (body_enums := declared_body_enums(instruction)):
        task.remote_desktop["body_enums"] = body_enums
    task.local_desktop = bool(task.display or "xdotool" in task.task_text)
    task.desktop = task.local_desktop or task.remote_desktop is not None


def _configure_web_workflow(run: RunState) -> None:
    task, outputs = run.task, run.outputs
    web_task = analyze_web_task(
        run.instruction, outputs.expected_outputs, outputs.json_outputs,
        desktop=task.desktop, app_write=task.app_write,
    )
    task.web_task = web_task
    run.web.inbox_day = web_task.inbox_day
    run.stock.write_scope = web_task.stock_write_scope
    outputs.package = (
        PackageOutput.from_instruction(web_task.package_path, run.instruction, outputs.json_outputs)
        if web_task.package_path else None
    )


def _configure_x11_decisions(task: TaskProfile, outputs: OutputProgress, instruction: str) -> None:
    task.x11_ui_report = (
        task.local_desktop
        and len(outputs.json_outputs) == len(outputs.expected_outputs)
        and bool(outputs.json_outputs and X11_UI_ONLY.search(task.task_text))
    )
    task.x11_reason_codes = set(_X11_REASON_CODES.findall(instruction)) if task.x11_ui_report else set()
    task.screen_decisions = len(task.x11_reason_codes) >= 2 and bool(X11_RECORD_PREVIEW.search(task.task_text))
    task.irreversible_menu = (
        bool(task.x11_reason_codes)
        and not task.screen_decisions
        and bool(_IRREVERSIBLE_DECISION.search(task.task_text))
    )


def _configure_tree_workflow(run: RunState) -> None:
    task, outputs = run.task, run.outputs
    task.tree_workflow = False
    if (
        task.desktop
        or task.app_write
        or re.search(r"https?://", run.instruction, re.IGNORECASE)
        or not outputs.has_single_json_report
    ):
        return
    directories = output_directories(run.instruction)
    run.sources.directories = directories
    task.tree_workflow = bool(
        directories
        or re.search(r"\.(?:gz|log)\b", task.task_text)
        or (source_roots(run.instruction) and re.search(r"\b(?:nhật ký|logs?)\b", task.task_text))
    )
    outputs.expected_outputs.extend(directories)


def _configure_file_workflows(task: TaskProfile, outputs: OutputProgress, instruction: str) -> None:
    task.workbook = analyze_workbook(
        instruction, outputs.expected_outputs, desktop=task.desktop, app_write=task.app_write,
    )
    task.document_task = analyze_document_task(
        instruction, outputs.expected_outputs, desktop=task.desktop, workbook_reads=task.workbook.reads,
    )


def _configure_remote_workflow(task: TaskProfile, outputs: OutputProgress, instruction: str) -> None:
    task.remote_only = _uses_only_remote_desktop(task.remote_desktop, instruction)
    task.remote_json_workflow = (
        task.remote_only and bool(outputs.json_outputs) and len(outputs.json_outputs) == len(outputs.expected_outputs)
    )
    task.desktop_pending_review = task.remote_json_workflow and bool(_PENDING_DESKTOP_REVIEW.search(task.task_text))
    task.customer_correspondence = task.remote_json_workflow and correspondence_task(instruction)
    task.quotations = task.remote_json_workflow and quotation_task(instruction)
    if task.customer_correspondence or task.quotations:
        task.remote_desktop["compose_fields"] = True
    task.credit_review = task.remote_json_workflow and all(
        term in task.task_text for term in ("hóa đơn", "khoản thu", "hạn mức")
    )
    task.credit_pending_status = quoted_pending_status(instruction) if task.credit_review else None


def _uses_only_remote_desktop(desktop: dict | None, instruction: str) -> bool:
    if not desktop:
        return False
    origin = desktop["origin"]
    return all(url == origin or url.startswith(origin + "/") for url in TASK_URL.findall(instruction))


def _configure_model_routing(run: RunState, available_models: frozenset[str]) -> None:
    gateway, task = run.gateway, run.task
    gateway.model_configuration = select_models(
        gateway.connection.model_id,
        available_models,
        run.agent.options,
        desktop=task.desktop,
        local_desktop=task.local_desktop,
        app_write=task.app_write,
    )
    gateway.budget = shared_budget(gateway.connection.resolved_base_url, gateway.api_key, available_models)


def _initialize_conversation(run: RunState) -> None:
    task = run.task
    expected_outputs = run.outputs.expected_outputs
    prompt = workbook_system_prompt(task.workbook, expected_outputs, task.task_text)
    prompt = web_system_prompt(prompt, task.web_task, task.task_text)
    if task.tree_workflow:
        prompt = tree_system_prompt(expected_outputs)
    prompt = document_system_prompt(prompt, task.document_task)
    prompt = desktop_system_prompt(prompt, task)
    run.history.system_prompt = prompt
    run.history.messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": run.instruction},
    ]


def _configure_output_requirements(task: TaskProfile, outputs: OutputProgress, instruction: str) -> None:
    outputs.json_requirements = json_output_requirements(
        instruction, outputs.json_outputs, allow_examples=task.tree_workflow, dynamic_maps=task.web_task.enabled,
    )
    outputs.output_requirements = {**outputs.json_requirements, **task.workbook.requirements}
    if task.document_task.standard_csv:
        outputs.output_requirements[outputs.expected_outputs[0]] = {"standard_csv": True}


def _configure_report_workflows(task: TaskProfile, outputs: OutputProgress, instruction: str) -> None:
    task.uses_reason_codes = "reason_code" in task.task_text or "mã lý do" in task.task_text
    task.image_transcription = bool(outputs.expected_outputs) and not task.desktop
    task.planned_keys = (
        outputs.json_requirements.get(outputs.json_outputs[0], ()) if len(outputs.json_outputs) == 1 else ()
    )
    if isinstance(task.planned_keys, dict):
        task.planned_keys = ()
    planned = set(task.planned_keys)
    single_output = len(outputs.expected_outputs) == 1
    task.department_approval = task.remote_json_workflow and {"da_duyet", "tu_choi", "tong_tien_duyet"} <= planned
    task.approval_department = (
        approval_report_department(instruction) if task.department_approval and single_output and len(planned) == 3 else None
    )
    task.verified_credit_report = task.credit_review and single_output and planned == {"da_duyet", "tu_choi"}
