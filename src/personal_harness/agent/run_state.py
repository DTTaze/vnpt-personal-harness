"""Own mutable evidence for a single Harbor run, model turn, or tool call."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from harbor.agents.agent_auth_resolution import ResolvedModelConnection
from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageFunctionToolCall

from personal_harness.desktop.runtime_state import (
    CorrespondenceEvidence,
    CreditEvidence,
    DesktopEvidence,
    QuotationEvidence,
)
from personal_harness.documents.task_profile import DocumentTask
from personal_harness.operations.runtime_state import TreeEvidence
from personal_harness.spreadsheets.task_profile import WorkbookTask
from personal_harness.web.evidence.delivery import DeliveryEvidence
from personal_harness.web.runtime_state import (
    ReviewedBatches,
    StockEvidence,
    WebEvidence,
)
from personal_harness.web.task_profile import WebTask

from .deadline import RunDeadline
from .gateway.budget import GatewayBudget


class LoopAction(Enum):
    BREAK = auto()
    CONTINUE = auto()


@dataclass(slots=True, repr=False)
class GatewayState:
    """Keep the connection, per-task routing and bounded retry state together."""

    api_key: str = field(init=False)
    budget: GatewayBudget = field(init=False)
    client: AsyncOpenAI = field(init=False)
    connection: ResolvedModelConnection = field(init=False)
    consecutive_gateway_errors: int = 0
    initial_reason: str = field(init=False)
    local_execution_without_reasoning: bool = False
    model: str = field(init=False)
    pending_reminder: str = ""
    recovering_length: bool = False
    recovering_timeout: bool = False
    recovery_models: tuple[str, ...] = field(init=False)
    specialist: str | None = field(init=False)
    timed_out_models: set = field(default_factory=set)
    truncation_streak: int = 0
    web_execution_without_reasoning: bool = False


@dataclass(slots=True, repr=False)
class TaskProfile:
    """Retain the workflow and output choices derived from the instruction."""

    app_write: bool = field(init=False)
    approval_department: str | None = field(init=False)
    credit_pending_status: str | None = field(init=False)
    credit_review: bool = field(init=False)
    customer_correspondence: bool = field(init=False)
    department_approval: bool = field(init=False)
    desktop: bool = field(init=False)
    desktop_pending_review: bool = field(init=False)
    display: re.Match[str] | None = field(init=False)
    document_task: DocumentTask = field(init=False)
    excluded_tools: set = field(init=False)
    image_transcription: bool = field(init=False)
    irreversible_menu: bool = field(init=False)
    local_desktop: bool = field(init=False)
    planned_keys: tuple = field(init=False)
    quotations: bool = field(init=False)
    remote_desktop: dict | None = field(init=False)
    remote_json_workflow: bool = field(init=False)
    remote_only: bool = field(init=False)
    screen_decisions: bool = field(init=False)
    task_text: str = field(init=False)
    tree_workflow: bool = field(init=False)
    uses_reason_codes: bool = field(init=False)
    verified_credit_report: bool = field(init=False)
    web_task: WebTask = field(init=False)
    workbook: WorkbookTask = field(init=False)
    x11_reason_codes: Any = field(init=False)
    x11_ui_report: bool = field(init=False)


@dataclass(slots=True, repr=False)
class Conversation:
    available_tools: list[dict] = field(init=False)
    batch_report_requested: bool = False
    batch_write_confirmed: bool = False
    last_shell_arguments: Any = None
    messages: list[dict] = field(init=False)
    path: Path = field(init=False)
    repeat_blocked: bool = False
    system_prompt: str = field(init=False)
    trajectory: dict = field(init=False)


@dataclass(slots=True, repr=False)
class OutputProgress:
    expansion_review: Any = None
    expected_outputs: list[str] = field(init=False)
    json_builder_succeeded: bool = False
    json_outputs: tuple[str, ...] = field(init=False)
    json_requirements: Any = field(init=False)
    maxima_notes_complete: bool = False
    output_check_current: bool = False
    output_issues: list = field(default_factory=list)
    output_repair_used: bool = False
    output_requirements: dict = field(init=False)
    output_review_used: bool = False
    outputs_changed: bool = False
    package_names: set = field(init=False)
    package_output: tuple = field(init=False)
    rules_recorded: bool = False
    shape: Any = field(init=False)

    @property
    def has_single_json_report(self) -> bool:
        return len(self.expected_outputs) == len(self.json_outputs) == 1


@dataclass(slots=True, repr=False)
class SourceReads:
    detail_images: list[str] = field(default_factory=list)
    directories: list[str] = field(init=False)
    initial_picture: bool = field(init=False)
    named_pdfs: int = field(init=False)
    prepared: list[dict] = field(default_factory=list)
    single_pdf: bool = field(init=False)
    source_images: list = field(init=False)
    source_names: set[str] = field(init=False)


@dataclass(slots=True, repr=False)
class DocumentEvidence:
    disputed_payers: dict = field(default_factory=dict)
    document_crop_rounds: int = 0
    document_name_crops: dict = field(default_factory=dict)
    document_name_crops_before_request: int = 0
    document_review_frames: dict = field(default_factory=dict)
    document_review_used: bool = False
    image_observed: bool = False
    image_text_paths: list = field(default_factory=list)
    last_image_turn: int = 0
    listed_handwritten_images: set = field(default_factory=set)
    opened_handwritten_images: set = field(default_factory=set)
    read_retail_images: set = field(default_factory=set)
    receipt_payer_sources: dict = field(default_factory=dict)
    receipt_reason_attempted: set = field(default_factory=set)
    receipt_reason_crop_attempted: set = field(default_factory=set)
    receipt_reason_crops: dict = field(default_factory=dict)
    receipt_reasons: dict = field(default_factory=dict)
    receipt_refined_crops: dict = field(default_factory=dict)
    receipt_refinement_attempted: set = field(default_factory=set)
    receipt_review_attempted: set = field(default_factory=set)
    receipt_review_written: set = field(default_factory=set)
    receipt_source_numbers: dict = field(default_factory=dict)
    retail_images: set = field(default_factory=set)
    retail_transcriptions: dict = field(default_factory=dict)
    transcription_requested: bool = False


@dataclass(slots=True, repr=False)
class TurnState:
    """Hold the plan, request and response for one model turn."""

    index: int
    app_state_pending: Any = field(init=False)
    assistant_calls: list[dict] = field(init=False)
    batch_report_due: Any = field(init=False)
    build_now: Any = field(init=False)
    calls: list[ChatCompletionMessageFunctionToolCall] = field(init=False)
    choice: Any = field(init=False)
    close_action: tuple | None = field(init=False)
    compacted: Any = field(init=False)
    completion_options: dict = field(init=False)
    config_written: Any = field(init=False)
    content: Any = field(init=False)
    correspondence_action: Any = field(init=False)
    correspondence_report_due: Any = field(init=False)
    credit_queue_departure: tuple | None = field(init=False)
    credit_request_for: Any = field(init=False)
    crop_candidates: list = field(init=False)
    document_visual_review: Any = field(init=False)
    execution_mode: bool = field(init=False)
    execution_request: Any = field(init=False)
    finish_reason: Any = field(init=False)
    function_name: Any = field(init=False)
    general_review: Any = field(init=False)
    image_limit: int = field(init=False)
    images: list[dict] = field(init=False)
    invoice_batches: tuple = field(init=False)
    local_build: Any = field(init=False)
    mail_plan_due: Any = field(init=False)
    max_tokens: int = field(init=False)
    model_order: tuple[str, ...] = field(init=False)
    pages_with_crops: Any = field(init=False)
    pending_payers: Any = field(init=False)
    pending_reasons: Any = field(init=False)
    phase: str = field(init=False)
    plan_now: Any = field(init=False)
    planned_web_build: Any = field(init=False)
    quotation_report_due: Any = field(init=False)
    read_reasons: bool = field(init=False)
    reconciliation_ready: Any = field(init=False)
    reconciliation_repair: Any = field(init=False)
    reconciliation_rules_due: Any = field(init=False)
    reconciliation_sources: dict = field(init=False)
    reconciliation_verified: bool = field(init=False)
    recovering_response: Any = field(init=False)
    refine_payers: Any = field(init=False)
    refine_reasons: Any = field(init=False)
    remaining: int = field(init=False)
    reminders: list = field(init=False)
    repair_mail_plan: Any = field(init=False)
    repeated_root: Any = field(init=False)
    report_images: Any = field(init=False)
    report_shape: Any = field(init=False)
    request_history: Any = field(init=False)
    request_messages: list[dict] = field(init=False)
    request_model: Any = field(init=False)
    request_timeout: int = field(init=False)
    request_tools: list[dict] = field(init=False)
    require_labels: Any = field(init=False)
    required_tool: str | None = field(init=False)
    resolve_payers: bool = field(init=False)
    review_image_paths: tuple = field(init=False)
    review_now: Any = field(init=False)
    reviewing_expansion: bool = field(init=False)
    route_reason: Any = field(init=False)
    saved_checkpoints: Any = field(init=False)
    seconds_left: int = field(init=False)
    service_report_due: Any = field(init=False)
    started: Any = field(init=False)
    step: dict = field(init=False)
    stock_adjustments_without_ack: Any = field(init=False)
    stock_draft_due: bool = field(init=False)
    stock_report_due: Any = field(init=False)
    structured_correspondence_tool: Any = field(init=False)
    structured_stock_due: bool = field(init=False)
    thinking_allowed: Any = field(init=False)
    tool_chars: Any = field(init=False)
    transcribe_now: Any = field(init=False)
    unread_handwritten: Any = field(init=False)
    verified_outputs: Any = field(init=False)
    verify_web_report: Any = field(init=False)
    web_json_due: Any = field(init=False)
    web_plan_required: Any = field(init=False)
    web_record_build_due: Any = field(init=False)
    web_state_update: Any = field(init=False)
    web_write_review: Any = field(init=False)
    write_due: Any = field(init=False)
    x11_batch_due: Any = field(init=False)
    x11_form_edited: bool = field(init=False)


@dataclass(slots=True, repr=False)
class ToolState:
    """Track one model tool call through validation, execution and readback."""

    assistant_call: dict
    call: ChatCompletionMessageFunctionToolCall | SimpleNamespace
    arguments: dict = field(init=False)
    before_undo: bool = False
    correspondence_error: dict | None = None
    credit_arguments: Any = None
    credit_check: dict | None = None
    draft_pending: bool = False
    execution_function: Any = field(init=False)
    manual_reply_submit: Any = None
    planned_reply: Any = None
    planned_ticket_row_save: Any = None
    pointer: Any = None
    proposed: dict | None = field(init=False)
    quotation_inputs: Any = field(init=False)
    rejection: str = field(init=False)
    remote_call: bool = False
    repeated_confirmation: tuple[dict, dict] | None = None
    replay: bool = False
    report: Any = field(init=False)
    requested: Any = field(init=False)
    result: dict = field(init=False)
    screen_connection: dict | None = field(init=False)
    shell_call: bool = field(init=False)
    valid_review_crop: bool = True
    verified_correspondence_plan: Any = field(init=False)
    web_report_required: Any = field(init=False)
    x11_action: dict | None = None
    x11_call: bool = False
    x11_write_blocked: bool = False

    def replace_function(self, name: str, arguments_json: str) -> None:
        function = {"name": name, "arguments": arguments_json}
        self.assistant_call["function"] = function
        self.call = SimpleNamespace(id=self.call.id, function=SimpleNamespace(**function))

    def replace_arguments(self, arguments: dict) -> None:
        self.replace_function(self.call.function.name, json.dumps(arguments, ensure_ascii=False))


@dataclass(slots=True, repr=False)
class RunState:
    """Own session resources and evidence shared by consecutive turns."""

    agent: BaseAgent
    instruction: str
    environment: BaseEnvironment
    context: AgentContext
    run_tool: Callable[..., Awaitable[tuple[dict, dict]]]
    time: RunDeadline
    gateway: GatewayState = field(default_factory=GatewayState)
    task: TaskProfile = field(default_factory=TaskProfile)
    history: Conversation = field(default_factory=Conversation)
    outputs: OutputProgress = field(default_factory=OutputProgress)
    sources: SourceReads = field(default_factory=SourceReads)
    tree: TreeEvidence = field(default_factory=TreeEvidence)
    web: WebEvidence = field(default_factory=WebEvidence)
    batches: ReviewedBatches = field(default_factory=ReviewedBatches)
    stock: StockEvidence = field(default_factory=StockEvidence)
    delivery: DeliveryEvidence = field(default_factory=DeliveryEvidence)
    documents: DocumentEvidence = field(default_factory=DocumentEvidence)
    desktop: DesktopEvidence = field(default_factory=DesktopEvidence)
    credit: CreditEvidence = field(default_factory=CreditEvidence)
    correspondence: CorrespondenceEvidence = field(default_factory=CorrespondenceEvidence)
    quotations: QuotationEvidence = field(default_factory=QuotationEvidence)
