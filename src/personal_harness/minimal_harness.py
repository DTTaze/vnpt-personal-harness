"""Harbor agent that plans with the model and executes inside the task container."""

import asyncio
import base64
import json
import os
import re
import shlex
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import PurePosixPath
from time import time
from types import SimpleNamespace
from urllib.parse import urlsplit

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.models.model_api_format import ModelApiFormat
from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from pydantic import Field

from .agent.document_guidance import document_system_prompt
from .agent.document_task import analyze_document_task
from .agent.gateway_budget import estimate_tokens, shared_budget
from .agent.message_history import (
    JSON_WRITE_TARGET,
    REMOTE_TOOL_CONTEXT_CHARS,
    SAVED_JSON_LINE,
    TOOL_CONTEXT_CHARS,
    WEB_READ_TOOLS,
    WEB_TOOL_CONTEXT_CHARS,
    WORKBOOK_TOOL_CONTEXT_CHARS,
    bounded_messages,
    solving_messages,
    web_read_pointer,
)
from .agent.model_routing import (
    VNPT_MODELS,
    select_models,
)
from .agent.output_review import inspect_outputs
from .agent.prompts import (
    DOCUMENT_REVIEW,
    OUTPUT_REVIEW,
    WEB_RECORD_BATCH_PROMPT,
    WEB_STATE_PROMPT,
    WEB_WORKFLOW_PROMPT,
    WORKBOOK_REVIEW,
    WORKBOOK_TAX_REVIEW,
)
from .agent.task_sources import (
    COOKIE_PATH,
    LOCAL_DISPLAY,
    LOCAL_SOURCE_FILE,
    TASK_URL,
    X11_RECORD_PREVIEW,
    X11_UI_ONLY,
    declared_mail_labels,
    initial_reads,
    needs_web_plan,
    reads_web_attachments,
    requested_inbox_day,
    requires_web_write,
)
from .agent.trajectory import add_step, record_usage, write_trajectory
from .agent.workbook_review import (
    EXPANSION_NOTE_FIELDS,
    numeric_expansion_review,
    valid_expansion_review,
    workbook_tax_excerpt,
)
from .agent.workbook_task import analyze_workbook, workbook_system_prompt
from .desktop.correspondence import (
    case_reply_plan,
    check_compose_draft,
    closed_ticket_edit,
    compose_guide,
    compose_parent_visible,
    compose_submit_action,
    correspondence_list,
    correspondence_next_action,
    correspondence_ready,
    correspondence_report,
    correspondence_report_images,
    correspondence_report_tool,
    correspondence_task,
    observed_correspondence_visits,
    observed_inbox_rows,
    observed_support_rows,
    preview_correspondence_draft,
    remember_correspondence_frames,
    safe_correspondence_reads,
    support_close_action,
    support_row_saved,
    support_status_codes,
    support_ticket_closed,
    visible_sent_replies,
)
from .desktop.credit_ledger import (
    CREDIT_LEDGER_TOOL,
    apply_observed_limit,
    check_credit_ledger,
    confirmed_credit_order,
    credit_customer_heading,
    credit_decision_request,
    credit_ledger_inputs,
    credit_ledger_tool_for,
    credit_modal_button,
    credit_readback_report_script,
    credit_report_decision,
    customer_reference_batch,
    matches_observed_order,
    modal_reason_field,
    next_credit_order_link,
    observed_credit_order,
    observed_credit_readback,
    observed_order_customer,
    pending_credit_orders,
    pending_customer_link,
    positioned_credit_decision,
    quoted_pending_status,
    visible_credit_sources,
    visible_customer_limit,
)
from .desktop.progress import (
    DESKTOP_PROGRESS_TOOL,
    approval_checkpoint_report,
    approval_checkpoint_script,
    approval_report_cleanup_script,
    approval_report_department,
    approval_report_readback,
    attempted_approval_records,
    confirmation_preview_summary,
    decision_panel,
    desktop_checkpoint_message,
    desktop_progress_message,
    document_text_message,
    fill_visible_reason_first,
    final_approval_confirmation,
    invalid_decision_control,
    observed_x11_option_commit,
    observed_x11_table_maximum,
    rejected_document_marks,
    remember_approval_detail,
    remember_confirmation_readback,
    remember_desktop_checkpoints,
    remember_document_text,
    repeated_desktop_confirmation,
    required_document_field,
    scoped_review_rows,
    stop_before_visible_undo,
    update_desktop_progress,
    uses_decision_panel,
    visible_balance_rows,
)
from .desktop.quotations import (
    collect_quotation_evidence,
    observed_quotation_reply,
    quotation_report,
    quotation_report_tool,
    quotation_source_facts,
    quotation_task,
    send_quotation_reply,
    supplier_reply,
)
from .desktop.remote import (
    INSPECT_LINKS_TOOL,
    REMOTE_SCREEN_TOOL,
    declared_body_enums,
    declared_desktop,
    desktop_action_arguments,
    matching_task_labels,
    pending_queue_action,
    remote_action_list,
    return_to_queue_after_save,
    same_page_controls,
    same_screen,
    stop_before_preview_history,
    visible_start_url,
    wrapped_record_open,
)
from .desktop.workflow_guidance import desktop_system_prompt
from .operations.log_events import (
    apply_maintenance,
    apply_transcribed_aliases,
    explicit_level,
    log_command,
    log_tool,
    maintenance_updates,
)
from .operations.skills import (
    SKILLS,
    VerifiedPlan,
    complete_plan,
    duplicate_field,
    tree_intent,
    tree_writer,
)
from .operations.tree_classification import (
    classification_tool,
    incomplete_labels,
    supplement_labels,
    validate_direct_labels,
)
from .operations.tree_index import (
    RESTORE_DENIAL_KEYS,
    check_config_assignments,
    check_config_changes,
    check_report_overlap,
    config_assignment_candidates,
    config_review,
    config_root,
    copy_command,
    copy_tool,
    prepare_tree,
    source_roots,
    temporary_restore_denials,
)
from .operations.version_selection import forbidden_statuses, version_tool
from .tools.document_tables import (
    filtered_purchase_table,
    receipt_field_update_command,
    receipt_number_observation,
    receipt_payer_observation,
    receipt_payer_update_command,
    receipt_reason_observation,
    receipt_workbook_command,
    receipt_workbook_rows,
)
from .tools.files import (
    PDF_INDEX_TOOL,
    PDF_MATCHES_TOOL,
    SCREEN_DECISIONS_TOOL,
    SCREEN_TOOL,
)
from .tools.payroll import payroll_workbook_command
from .tools.runtime import (
    IMAGE_TEXT_TOOL,
    STOCK_REPORT_TOOL,
    TOOLS,
    WEB_FORM_TOOL,
    WEB_JSON_TOOL,
    WEB_PLAN_TOOL,
    WEB_ROWS_TOOL,
    WEB_STATE_TOOL,
    collect_web_pages,
    document_package_catalog,
    is_web_write_attempt,
    json_output_requirements,
    json_tool_for,
    output_directories,
    output_paths,
    output_writer_tool_for,
    package_report_code_fields,
    prefetch_reconciliation_json,
    read_web_rows,
    reconciliation_rules_tool,
    rules_tool_for,
    run_tool,
)
from .web.approval import (
    APPROVAL_TOOL,
    filing_deadlines,
    reimbursement_checks,
    run_approval,
)
from .web.evidence import (
    named_web_links,
    observed_mail_table,
    observed_post_forms,
    reconciliation_reply_options,
    remember_web_batch,
    saved_web_sources,
    web_ocr_visual_source,
)
from .web.mail_evidence import (
    compact_prefetched_inbox,
    inbox_day_rows,
    link_web_pdf_index,
    prefetch_inbox_day,
    web_pdf_batch,
)
from .web.orders import (
    ORDER_PROMPT,
    order_tool_for,
    prepare_orders,
    run_orders,
)
from .web.promotions import (
    DISCOUNT_CHECKS,
)
from .web.receipt_evidence import (
    observed_receipt_lookup,
    receipt_api_routes,
    receipt_api_script,
    receipt_discrepancy_codes,
    receipt_html_script,
    receipt_refusal_codes,
    receipt_report_script,
    remember_receipt_decisions,
    remember_saved_delivery_receipt,
    verified_receipt_confirmation,
)
from .web.reconciliation_evidence import (
    json_stock_listing,
    ledger_reference_rule,
    observed_price_sources,
    package_json_requirements,
    pending_report_scope,
    reconciliation_api_reads,
    reconciliation_listing_reads,
    remember_script_routes,
)
from .web.stock_evidence import (
    apply_saved_stock_count,
    observed_stock_adjustment_page,
    observed_stock_api,
    observed_stock_history,
    observed_stock_report_sources,
    observed_stock_snapshot,
    stock_cutoff_sources,
)
from .web.task_profile import analyze_web_task
from .web.tenders import (
    prepare_tender,
)
from .web.workflow_guidance import web_system_prompt

__all__ = [
    "MAX_TURNS",
    "MinimalAgent",
    "MinimalAgentOptions",
    "TIMEOUT_CLEANUP_SECONDS",
    "TIME_BUDGET_SECONDS",
    "align_wall_deadline",
    "bounded_messages",
    "compact_prefetched_inbox",
    "declared_mail_labels",
    "initial_reads",
    "ledger_reference_rule",
    "named_web_links",
    "needs_web_plan",
    "observed_mail_table",
    "observed_post_forms",
    "pending_report_scope",
    "prefetch_inbox_day",
    "preserve_desktop_frame",
    "reads_web_attachments",
    "reconciliation_api_reads",
    "reconciliation_listing_reads",
    "remember_web_batch",
    "requested_inbox_day",
    "requires_web_write",
    "saved_web_sources",
    "solving_messages",
    "watch_wall_deadline",
    "web_ocr_visual_source",
]


MAX_TURNS = 16


TIME_BUDGET_SECONDS = 600


TIMEOUT_CLEANUP_SECONDS = 5


MODEL_REQUEST_TIMEOUT_SECONDS = 60


RECOVERY_REQUEST_TIMEOUT_SECONDS = 40


SERVICE_OUTPUT_RESERVE_SECONDS = 130


MAIL_PLAN_RESERVE_SECONDS = 225


REMOTE_NO_CHANGE = (
    "Ảnh sau thao tác vẫn ở cùng màn hình. Kiểm tra lại địa chỉ, tiêu đề và đúng vị trí điều khiển. "
    "Nếu vừa đọc xong tệp mở trong cùng tab, dùng {\"type\":\"back\"} để trở lại trang trước. "
    "Nếu tệp mở ở tab riêng, dùng switch_tab để về tab ứng dụng đã thấy. "
    "Nếu bấm vào vùng không tác dụng, thử click_label với nhãn duy nhất hoặc phóng to vùng cần tìm. "
    "Đọc lại kết quả trước khi gửi hoặc lưu thêm lần nữa."
)


GATEWAY_RETRIES = 2


THINKING_MODELS = {"v-flash", "v-swift"}










def preserve_desktop_frame(logs_dir, frame, encoded, *, name):
    extension = {"image/png": "png", "image/jpeg": "jpg"}.get(frame.get("media_type"))
    if extension is None or len(encoded) > 2_800_000:
        return
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n" if extension == "png" else b"\xff\xd8\xff"):
            return
        name = f"desktop-{name}.{extension}"
        (logs_dir / name).write_bytes(data)
    except (OSError, ValueError):
        return
    frame["diagnostic_frame"] = name


def retry_delay(error):
    default = 60 if isinstance(error, RateLimitError) else 5
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if not header:
        return default
    try:
        seconds = float(header)
        if 0 <= seconds < float("inf"):
            return seconds
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
        except (OverflowError, TypeError, ValueError):
            pass
    return default


def align_wall_deadline(timeout, wall_deadline):
    clock = asyncio.get_running_loop().time
    remaining = wall_deadline - time()
    deadline = min(timeout.when(), clock() + max(0, remaining))
    if deadline < timeout.when():
        timeout.reschedule(deadline)
    return deadline


async def watch_wall_deadline(timeout, wall_deadline):
    while not timeout.expired():
        align_wall_deadline(timeout, wall_deadline)
        await asyncio.sleep(1)


class MinimalAgentOptions(AgentOptions):
    gateway_retries: int = Field(default=GATEWAY_RETRIES, ge=0, le=GATEWAY_RETRIES)
    max_turns: int = Field(default=MAX_TURNS, gt=0, strict=True)
    enable_thinking: bool = True
    specialist_model: str | None = None
    initial_model: str | None = None
    allow_model_fallback: bool = True
    desktop_trace_frames: bool = False


class MinimalAgent(BaseAgent):
    MODEL_CONNECTION = ModelConnectionSpec(
        base_url_destination_names={"default": None},
        base_url_overrides={("openai", None): None},
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["OPENAI_API_KEY"],
            base_url_candidate_names=["OPENAI_BASE_URL", "OPENAI_API_BASE"],
        ),
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS],
    )
    capabilities = AgentCapabilities(base_url=True)
    options_model = MinimalAgentOptions
    options: MinimalAgentOptions

    def __init__(self, *args, max_turns: int | None = None, **kwargs):
        if max_turns is not None:
            kwargs["max_turns"] = max_turns
        super().__init__(*args, **kwargs)

    @property
    def max_turns(self):
        return self.options.max_turns

    @staticmethod
    def name():
        return "vnpt-personal-minimal"

    def version(self):
        return "0.360.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        clock = asyncio.get_running_loop().time
        usable_seconds = TIME_BUDGET_SECONDS - TIMEOUT_CLEANUP_SECONDS
        deadline = clock() + usable_seconds
        wall_started = time()
        wall_deadline = wall_started + usable_seconds
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
        if model not in models or not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")

        task_text = instruction.casefold()
        display = LOCAL_DISPLAY.search(instruction)
        remote_desktop = declared_desktop(instruction)
        if remote_desktop and (body_enums := declared_body_enums(instruction)):
            remote_desktop['body_enums'] = body_enums
        local_desktop = bool(display or "xdotool" in task_text)
        desktop = local_desktop or remote_desktop is not None
        app_write = not remote_desktop and requires_web_write(instruction)
        expected_outputs = output_paths(instruction)
        json_outputs = tuple(output for output in expected_outputs if output.lower().endswith(".json"))
        web_task = analyze_web_task(instruction, expected_outputs, json_outputs, desktop=desktop, app_write=app_write)
        package_names = set()
        inbox_day = web_task.inbox_day
        stock_write_scope = web_task.stock_write_scope
        x11_ui_report = local_desktop and len(json_outputs) == len(expected_outputs) and bool(
            json_outputs and X11_UI_ONLY.search(task_text)
        )
        x11_reason_codes = set(re.findall(r'`([A-Z0-9]+(?:_[A-Z0-9]+)+)`', instruction)) if x11_ui_report else set()
        screen_decisions = len(x11_reason_codes) >= 2 and bool(X11_RECORD_PREVIEW.search(task_text))
        irreversible_menu = (bool(x11_reason_codes) and not screen_decisions
                             and bool(re.search(r'\bkhông\s+(?:thể\s+)?(?:sửa\s+lại|hoàn\s+tác)\b', task_text)))
        x11_decision_panel = None
        x11_running_balance = False
        x11_reject_marks = []
        x11_document_field = None
        package_reports = {path: fields for path in json_outputs
                           if web_task.package_path and (fields := package_report_code_fields(instruction, path))}
        unique_package_contents = bool(web_task.package_path and re.search(
            r'\b(?:bản|tệp)\s+trùng\s+nội dung[^.\n]{0,100}\bchỉ\s+(?:nộp|sao chép|giữ)\s+một\b', instruction, re.I,
        ))
        package_output = (web_task.package_path, package_names, package_reports, unique_package_contents)
        tree_workflow = False
        if (not desktop and not app_write and not re.search(r"https?://", instruction, re.I)
                and len(json_outputs) == len(expected_outputs) == 1):
            directories = output_directories(instruction)
            tree_workflow = bool(directories or re.search(r"\.(?:gz|log)\b", task_text)
                                 or (source_roots(instruction) and re.search(r"\b(?:nhật ký|logs?)\b", task_text)))
            expected_outputs.extend(directories)
        workbook = analyze_workbook(
            instruction, expected_outputs, desktop=desktop, app_write=app_write,
        )
        document_task = analyze_document_task(
            instruction, expected_outputs, desktop=desktop, workbook_reads=workbook.reads,
        )
        remote_only = False
        if remote_desktop:
            origin = remote_desktop["origin"]
            remote_only = all(url == origin or url.startswith(origin + "/") for url in TASK_URL.findall(instruction))
        remote_json_workflow = remote_only and bool(json_outputs) and len(json_outputs) == len(expected_outputs)
        desktop_pending_review = remote_json_workflow and bool(re.search(r"\bđang\s+chờ\s+duyệt\b", task_text))
        customer_correspondence = remote_json_workflow and correspondence_task(instruction)
        quotations = remote_json_workflow and quotation_task(instruction)
        if customer_correspondence or quotations:
            remote_desktop["compose_fields"] = True
        credit_review = remote_json_workflow and all(term in task_text for term in ("hóa đơn", "khoản thu", "hạn mức"))
        credit_pending_status = quoted_pending_status(instruction) if credit_review else None

        model, initial_reason, specialist, recovery_models = select_models(
            model, models, self.options, desktop=desktop, local_desktop=local_desktop, app_write=app_write,
        )
        budget = shared_budget(connection.resolved_base_url, api_key, models)
        system_prompt = workbook_system_prompt(workbook, expected_outputs, task_text)
        system_prompt = web_system_prompt(system_prompt, web_task, task_text)
        system_prompt = document_system_prompt(
            system_prompt, expected_outputs, tree_workflow=tree_workflow, document_workflow=document_task.enabled,
            handwritten=document_task.handwritten, standard_csv=document_task.standard_csv,
        )
        system_prompt = desktop_system_prompt(
            system_prompt, screen_decisions=screen_decisions, desktop_pending_review=desktop_pending_review,
            retail_receipts=document_task.retail_receipts, app_write=app_write, web_workflow=web_task.enabled, local_desktop=local_desktop,
            remote_desktop=remote_desktop, remote_json_workflow=remote_json_workflow, x11_ui_report=x11_ui_report,
            irreversible_menu=irreversible_menu, customer_correspondence=customer_correspondence, quotations=quotations,
            credit_review=credit_review,
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": instruction},
        ]
        context.model_usage = {}
        context.metadata = {
            "responses_missing_usage": 0,
            "stop_reason": "turn_limit",
            "model_requests": 0,
            "gateway_retries": 0,
            "max_turns": self.max_turns,
            "enable_thinking": self.options.enable_thinking,
            "specialist_model": specialist,
            "initial_model_reason": initial_reason,
            "requests_by_model": {},
        }
        path = self.logs_dir / "trajectory.json"
        uses_reason_codes = "reason_code" in task_text or "mã lý do" in task_text
        json_requirements = json_output_requirements(instruction, json_outputs, allow_examples=tree_workflow, dynamic_maps=web_task.enabled)
        output_requirements = {**json_requirements, **workbook.requirements}
        if document_task.standard_csv:
            output_requirements[expected_outputs[0]] = {'standard_csv': True}
        excluded_tools = set()
        if remote_only or local_desktop and not TASK_URL.search(instruction):
            excluded_tools.add('read_web')
        if remote_json_workflow:
            excluded_tools.add('run_shell')
            if not LOCAL_SOURCE_FILE.search(instruction):
                excluded_tools.update(('read_document', 'read_table'))
        if x11_ui_report:
            excluded_tools.add('run_shell')
        available_tools = [tool for tool in TOOLS if tool["function"]["name"] not in excluded_tools]
        if web_task.enabled:
            available_tools.extend((WEB_ROWS_TOOL, WEB_FORM_TOOL, WEB_JSON_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL))
        if web_task.verify_plan:
            available_tools.append(WEB_PLAN_TOOL)
        if workbook.reads or document_task.enabled or tree_workflow:
            available_tools.append(output_writer_tool_for(
                expected_outputs, workbook_edits=workbook.edits,
                workbook_plan=workbook.plan if workbook.reviewed_updates or workbook.monthly_maxima else None,
            ))
        if json_outputs:
            available_tools.append(json_tool_for(json_outputs, json_requirements))
        if local_desktop:
            available_tools.extend((SCREEN_TOOL, DESKTOP_PROGRESS_TOOL))
            if screen_decisions:
                available_tools.insert(0, SCREEN_DECISIONS_TOOL)
        elif remote_desktop:
            available_tools[:0] = (REMOTE_SCREEN_TOOL, INSPECT_LINKS_TOOL)
            if remote_json_workflow:
                available_tools.extend((IMAGE_TEXT_TOOL, DESKTOP_PROGRESS_TOOL))
                if credit_review:
                    available_tools.append(CREDIT_LEDGER_TOOL)
        image_transcription = bool(expected_outputs) and not desktop
        planned_keys = json_requirements.get(json_outputs[0], ()) if len(json_outputs) == 1 else ()
        if isinstance(planned_keys, dict):
            planned_keys = ()
        department_approval = remote_json_workflow and {'da_duyet', 'tu_choi', 'tong_tien_duyet'} <= set(planned_keys)
        approval_department = (approval_report_department(instruction) if department_approval
                               and len(expected_outputs) == 1 and len(set(planned_keys)) == 3 else None)
        verified_credit_report = credit_review and len(expected_outputs) == 1 and set(planned_keys) == {'da_duyet', 'tu_choi'}
        if planned_keys and not local_desktop:
            available_tools.append(rules_tool_for(planned_keys))
        trajectory = {
            "schema_version": "ATIF-v1.8",
            "session_id": self.session_id,
            "agent": {"name": self.name(), "version": self.version(), "model_name": model},
            "steps": [],
        }
        add_step(trajectory, "user", instruction)
        write_trajectory(path, trajectory, context, api_key)

        timeout = asyncio.timeout_at(deadline)
        wall_watcher = None
        truncation_streak = 0
        recovering_length = False
        recovering_timeout = False
        timed_out_models = set()
        local_execution_without_reasoning = False
        web_execution_without_reasoning = False
        output_repair_used = False
        output_check_current = False
        output_issues = []
        output_review_used = False
        web_readback_retry_used = False
        reconciliation_rules_attempts = 0
        consecutive_gateway_errors = 0
        outputs_changed = False
        pending_reminder = ""
        web_helper = ""
        web_tables = set()
        web_sources = {}
        web_image_paths = set()
        web_pdf_batches = {}
        web_record_batches = {}
        price_sources = None
        web_page_batches = {}
        web_record_build_requested = False
        web_state_update_requested = False
        prefetched_inbox = None
        web_plan_path = None
        planned_web_build_requested = False
        mail_plan_requested = False
        write_blocked_by_plan = False
        mail_plan_needs_repair = False
        recent_web_json = None
        json_builder_succeeded = False
        rules_recorded = False
        image_observed = False
        last_image_turn = 0
        transcription_requested = False
        image_text_paths = []
        receipt_plans = {}
        receipt_rejections = {}
        saved_delivery_receipts = {}
        receipt_api_attempted = False
        receipt_html_attempted = False
        automatic_receipt_confirmations = set()
        receipt_preview = None
        stock_forms_path = None
        reconciliation_stock_listing = None
        reconciliation_routes = {}
        opened_handwritten_images = set()
        retail_images = set()
        read_retail_images = set()
        retail_transcriptions = {}
        listed_handwritten_images = set()
        document_review_frames = {}
        document_name_crops = {}
        receipt_payer_sources = {}
        disputed_payers = {}
        receipt_refined_crops = {}
        receipt_refinement_attempted = set()
        receipt_review_attempted = set()
        receipt_review_written = set()
        receipt_source_numbers = {}
        receipt_reason_crops = {}
        receipt_reason_crop_attempted = set()
        receipt_reason_attempted = set()
        receipt_reasons = {}
        document_review_used = False
        document_crop_rounds = 0
        document_name_crops_before_request = 0
        last_shell_arguments = None
        repeat_blocked = False
        batch_write_confirmed = False
        batch_report_requested = False
        remote_view = None
        x11_view = None
        x11_unchanged_action = None
        x11_table_maxima = []
        desktop_progress = {}
        desktop_checkpoints = {}
        desktop_confirmed = {}
        approval_details = {}
        approval_readbacks = {}
        approval_attempted = set()
        saved_approval_report = None
        initial_scoped_review_rows = []
        desktop_pending_review_used = False
        desktop_unchanged_clicks = 0
        desktop_crop_reads = {}
        unchanged_remote_actions = None
        observed_desktop_documents = set()
        desktop_policy_text = {}
        correspondence_frames = {}
        quotation_evidence = None
        quotation_facts = {}
        structured_quotation_tool = None
        quotation_images = []
        quotation_build_attempts = 0
        quotation_send_attempted = False
        quotation_reply_verified = False
        quotation_expected_reply = None
        stock_report_sources = None
        stock_batch_inputs = None
        stock_report_attempts = 0
        stock_basis_path = None
        stock_report_adjustments = {}
        acknowledged_stock_adjustments = {}
        stock_resume_requested = False
        correspondence_previews = {}
        correspondence_initial_inbox = None
        correspondence_tickets = {}
        correspondence_inbox = {}
        correspondence_reads = set()
        correspondence_status_codes = {}
        correspondence_sent = {}
        correspondence_resume_requested = False
        correspondence_plan = None
        correspondence_draft = None
        correspondence_send_attempts = set()
        correspondence_accepted = set()
        correspondence_closed = set()
        correspondence_support_label = None
        correspondence_close_visited = set()
        correspondence_compose_reveal = set()
        correspondence_report_attempts = 0
        credit_policy_scrolled = False
        credit_sources_attempted = set()
        credit_profiles_attempted = set()
        credit_source_rows = {}
        credit_pending_orders = {}
        credit_calculated_orders = {}
        credit_profile_limits = {}
        credit_order_readbacks = {}
        credit_saved_decisions = {}
        credit_resume_requested = False
        credit_sources_read = set()
        credit_queue_attempts = set()
        credit_queue_departures = set()
        credit_order_open_attempts = set()
        credit_calculation_for = None
        credit_calculation_attempts = 0
        credit_input_repairs = set()
        recorded_desktop_documents = set()
        x11_require_action = False
        x11_empty_recovery_used = False
        x11_plan_batch_requested = False
        x11_saved_decision = False
        x11_report_only_recovery = False
        approval_batch = None
        approval_cookie = None
        approval_terminal = False
        order_batch = None
        order_terminal = False
        order_repair = ''
        shop_batch = None
        shop_terminal = False
        shop_repair = ''
        shop_images = []
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url,
                    timeout=MODEL_REQUEST_TIMEOUT_SECONDS, max_retries=0,
                ) as client,
            ):
                wall_watcher = asyncio.create_task(watch_wall_deadline(timeout, wall_deadline))
                prepared = []
                copy_index = None
                archive_manifest = None
                detail_images = []
                plan_writer = None
                plan_saved = False
                protected_plan = None
                expansion_review = None
                maxima_notes_complete = False
                version_groups = None
                banned = []
                writer_choices = set()
                config_note = ""
                config_source = None
                last_config_diff = ""
                config_candidates = []
                config_pending = []
                config_review_retried = False
                direct_labels = False
                partial_labels = None
                maintenance = {}
                observed_tree_sources = set()
                tree_transcriptions = {}
                restore_denials = []
                contact_sheets = {}
                roots = source_roots(instruction) if tree_workflow else []
                if roots:
                    hint = tree_intent(instruction)
                    classification_request = hint == "classify_tree"
                    index = await prepare_tree(environment, roots, instruction=instruction, classify=classification_request)
                    evidence = index.pop("evidence", {})
                    add_step(trajectory, "system", "Lập chỉ mục cây nguồn trong container.",
                             extra={"source_roots": roots, "inventory": index})
                    write_trajectory(path, trajectory, context, api_key)
                    if index.get("index"):
                        documents = index.get("documents", {})
                        index = {key: value for key, value in index.items() if key != "documents"}
                        if index.get("summary"):
                            system_prompt += (
                                f" Dùng import json; meta=json.load(open({index['summary']!r})). "
                                "meta['duplicates'] là các nhóm đường dẫn tuyệt đối giống byte, "
                                "không có khóa này trong data. Chuyển sang đường dẫn tương đối nếu đề yêu cầu. "
                            )
                            if index.get("duplicates"):
                                system_prompt += "Đã phát hiện nhóm trùng, đối chiếu báo cáo với meta['duplicates']. "
                        if documents:
                            messages[1]["content"] += "\n\nTài liệu dẫn chiếu trong đề (có thể lỗi OCR):\n" + "\n".join(
                                f"{name}\n{text}" for name, text in documents.items()
                            )
                        if index.get("joins"):
                            system_prompt += (
                                " Đã tìm thấy CSV liên kết. Với mỗi tệp có joins trong chỉ mục, dùng Python "
                                "duyệt data[path]['joins'][đường_dẫn_bảng_tra] gồm {row, matches}. Đây là "
                                "ứng viên khớp cột chung. Kiểm lại khóa, điều kiện giá trị trống, trạng thái, "
                                "ngày hiệu lực và ưu tiên theo quy chế trước khi tổng hợp. Xử lý riêng mã thay "
                                "thế theo bảng tra dù không khớp regex. Kiểm cả dòng không khớp và bảng gốc."
                            )
                        messages[1]["content"] += (
                            "\n\nĐÃ đọc hàng loạt trong container. Nếu cần kiểm tra thêm và có run_shell, dùng "
                            f"import json; data=json.load(open({index['index']!r})). "
                            "data là dict đường dẫn tuyệt đối → dict sha256, text (các trang ngăn bằng \\f, "
                            "tệp tar chỉ liệt kê tên thành viên), ocr_pages và error nếu có. "
                            "Mỗi dict có text còn chứa dates=[{before,iso},...] với ngữ cảnh ngay trước "
                            "từng ngày và ngày ISO đã chuẩn hóa. Dùng dates để chọn mốc theo nhãn, soát "
                            "các tệp thiếu mốc bằng ảnh gốc trước khi loại. "
                            "sha256_mismatch là tệp có SHA-256 thực khác bảng CSV/TSV cùng thư mục, "
                            "cần kiểm tra phạm vi báo cáo theo đề. Tách lỗi checksum khỏi lỗi quyền, trạng thái. "
                            "Đọc các phụ lục còn lại. Ưu tiên công cụ chuyên biệt nếu có. "
                            "Không đọc lại từng tệp. OCR có thể mất dấu "
                            "gạch, tích hoặc cột, dùng view_image để xác minh riêng phần này. "
                            "Nếu có sheets, gọi view_image cho các ảnh ghép bảng liên quan thay vì mở từng "
                            "trang. top_to_bottom liệt kê [nguồn, số trang thực] từ trên xuống. Bảng ghép "
                            "chỉ là gợi ý, vẫn đối chiếu quy định và các tệp khác từ data. "
                            "Tổng quan: " + json.dumps(index, ensure_ascii=False)
                        )
                        contact_sheets = {sheet["path"]: sheet["top_to_bottom"] for sheet in index.get("sheets", [])[:4]}
                        batch_tools = {"run_shell", "view_image", "write_outputs"}
                        if index.get("errors"):
                            batch_tools.update(("read_document", "ocr_image", "read_table"))
                        available_tools = [t for t in available_tools if t["function"]["name"] in batch_tools]
                        route = tree_writer(hint, index, directories)
                        if route == "summarize_logs":
                            copy_index = index["index"]
                            plan_writer = "summarize_logs"
                            maintenance = maintenance_updates(documents)
                            if maintenance:
                                system_prompt += (" Phụ lục bảo trì đã nhận diện (null hủy toàn bộ, danh sách "
                                                  "là giờ cộng thêm vào lịch gốc): " + json.dumps(maintenance))
                            log_level = explicit_level(documents)
                            available_tools.append(log_tool(planned_keys, log_level))
                            system_prompt += (
                                " Các tệp log đã được parse cả bản nén. Dùng summarize_logs ngay sau khi đọc ảnh. "
                                "Đọc bảng gốc và phụ lục, chỉ dùng dòng được duyệt. Phân biệt ánh xạ đầu ngày "
                                "với bàn giao theo giờ trong changes. Khi chép bảng ánh xạ, giữ tiêu đề cột và dấu "
                                "tích hoặc chéo của từng dòng trong record_image_text để kiểm lại kế hoạch. "
                                "Hủy lịch thì bỏ giờ cũ, gia hạn thì cộng "
                                "giờ mới. Kiểm audit và báo cáo đã ghi, nếu cần sửa quy tắc thì gọi lại công cụ. "
                                "Không tự viết lại parser. events trong chỉ mục gồm [ISO,level,service,code,line]."
                            )
                        if index.get("matrices"):
                            detail_images = [name for name, rows in index["matrices"].items()
                                             if name in instruction and rows and len(rows[0]) > 1]
                            system_prompt += (
                                " matrices ghi dấu từng hàng từ hình học bảng, mỗi chuỗi tương ứng một hàng "
                                "từ trên xuống, + là tích và - là chéo, chỉ gồm các cột ô chọn từ trái sang phải. "
                                "Dùng để đối chiếu tất cả cột liên đới theo đúng hàng, ngày, trạng thái và phụ lục. "
                                "Đối chiếu tên đầy đủ theo từng hàng trên ảnh gốc. Nếu tên trong phiếu không "
                                "khớp bản chép, kiểm lại ảnh trước khi từ chối vì có thể chép nhầm tên."
                            )
                        if index.get("text_files") and directories and not copy_index:
                            if len(directories) == 1:
                                config_source = config_root(roots, index["text_files"], directories[0])
                            config_index = index
                            if config_source:
                                config_index = dict(index, text_files=[
                                    p for p in index["text_files"] if p.startswith(config_source + "/")
                                ], partial=index.get("partial") or len(index["text_files"]) >= 80)
                            config_note = config_review(config_index, documents)
                            system_prompt += config_note
                            system_prompt += (
                                " Xác nhận danh sách tệp hiện có bằng text_files và ls -a. Nếu đồng bộ chỉ khi "
                                "tệp tồn tại thì không yêu cầu quyền trên tệp vắng mặt. Không tạo tệp đó. "
                                "Lập bảng phiếu → tệp bị tác động thực tế → quyền theo ngày. Đọc hết phụ lục, "
                                "kể cả các yêu cầu bổ sung độc lập. Khi có bảng nhiều dòng phải đọc cả những "
                                "dòng được tích, đừng dừng ở đề xuất bị gạch. Soát giờ và phút cron đã ghi."
                            )
                        layered_tar = route == "restore_layers"
                        if layered_tar and any(key.casefold() in RESTORE_DENIAL_KEYS for key in planned_keys):
                            restore_denials = temporary_restore_denials(documents)
                            if restore_denials:
                                system_prompt += (
                                    " Phụ lục ghi rõ thu hồi quyền tại ngày yêu cầu với thư mục "
                                    + json.dumps(restore_denials, ensure_ascii=False)
                                    + ". Ghi các mục này vào danh sách từ chối theo đúng mẫu và loại khỏi directories."
                                )
                        if len(directories) == 1 and route:
                            copy_index = index["index"]
                            versioned = route == "select_versions"
                            classify = route == "classify_tree"
                            if classify:
                                direct_labels = bool(evidence and 0 < index.get("count", 0) <= 80
                                                     and not index.get("partial") and not index.get("errors"))
                                tool = classification_tool(directories[0], planned_keys, joins=bool(index.get("joins")),
                                                           direct=direct_labels)
                            elif versioned:
                                version_groups = duplicate_field(instruction, planned_keys)
                                tool = version_tool(directories[0], planned_keys, version_groups)
                                banned = forbidden_statuses(documents)
                                if banned:
                                    system_prompt += f" Khi chọn phiên bản, công cụ tự loại trạng thái bị cấm theo tài liệu: {banned}. "
                            else:
                                tables = index.get("archive_timeline", {})
                                if layered_tar and len(tables) == 1 and not index.get("partial"):
                                    table, rows = next(iter(tables.items()))
                                    archive_holds = {}
                                    if any(re.search(r"\b[dđ][iì]nh ch[ỉi]\s+lưu hành\b", doc, re.I)
                                           for doc in documents.values()):
                                        names = {row[1] for row in rows}
                                        archive_holds = {name: sources for name, sources in index.get("archive_holds", {}).items()
                                                         if name in names}
                                    archive_manifest = [table, rows, index.get("sha256_mismatch", []), list(archive_holds)]
                                    if archive_holds:
                                        system_prompt += (
                                            " Dấu chéo cột lưu hành đã tìm thấy trên các trang nguồn: "
                                            + json.dumps(archive_holds, ensure_ascii=False)
                                            + ". Công cụ loại các gói này khi chọn chuỗi. "
                                            "Dùng blocked để bổ sung gói đình chỉ đã kiểm trên ảnh."
                                        )
                                tool = copy_tool(directories[0], json_outputs[0], planned_keys, archive=layered_tar,
                                                 manifest=bool(archive_manifest))
                            plan_writer = tool["function"]["name"]
                            available_tools.append(tool)
                            if route == "choose_copy":
                                banned = forbidden_statuses(documents)
                                available_tools.extend([
                                    version_tool(directories[0], planned_keys),
                                    classification_tool(directories[0], planned_keys, joins=bool(index.get("joins"))),
                                ])
                                writer_choices = {plan_writer, "select_versions", "classify_tree"}
                                plan_writer = None
                                system_prompt += (
                                    " Đối chiếu tài liệu trước khi chọn công cụ. Chọn phiên bản theo ngày dùng "
                                    "select_versions, phân nhóm theo nhãn dùng classify_tree, sao chép theo "
                                    "danh sách dùng save_copies. Nếu cấu trúc khác, dùng run_shell."
                                )
                            elif classify:
                                image_details = dict.fromkeys(
                                    source for panels in contact_sheets.values() for source, _ in panels
                                    if PurePosixPath(source).suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
                                )
                                detail_images = list(dict.fromkeys([*image_details, *detail_images]))
                                messages[1]["content"] += (
                                    "\nNội dung tệp chữ và hàng tra cứu ứng viên theo từng đường dẫn. "
                                    "Với bảng ảnh đã nhận diện cột dấu: tick là dòng đánh dấu chọn, cross là "
                                    "dòng gạch chéo, plain là hàng không có cột dấu rõ. Đối chiếu ảnh nếu OCR thiếu chữ. "
                                    "Lọc giá trị trống, ngày và hiệu lực theo quy chế.\n" +
                                    json.dumps(evidence, ensure_ascii=False)
                                )
                                if hints := index.get("visual_identifier_labels"):
                                    messages[1]["content"] += (
                                        "\nNhãn ứng viên có cả tên trường và định dạng khớp trong OCR của từng ảnh. "
                                        "Kiểm ảnh gốc để giữ đúng loại và hiệu lực của mỗi giá trị: "
                                        + json.dumps(hints, ensure_ascii=False)
                                    )
                                system_prompt += (
                                    " Dùng classify_tree ngay để gán visual_labels cho mọi đường dẫn từ ảnh ghép "
                                    "và bảng chữ, cả [] khi loại. Gán cả tệp TXT, DOCX, XLSX và CSV không có "
                                    "joins. Với bảng có joins, công cụ tự tính từ lookup. Chú ý từng hàng, nhãn, "
                                    "dấu gạch, dấu chọn và ngoại lệ. Đối với tệp ảnh có cả ảnh gốc và ảnh ghép, "
                                    "dùng ảnh gốc kiểm từng dòng được tích trước khi gán danh sách rỗng. "
                                    "Kiểm tra lại unclassified và ảnh còn lại."
                                    " Chú thích digits ghi độ dài toàn bộ sau chuẩn hóa. Nhãn có dấu ? là "
                                    "ứng viên đúng độ dài và tiền tố, vẫn cần kiểm ngoại lệ. Kiểm "
                                    "cả độ dài lẫn tiền tố và nhãn nghiệp vụ, không khớp một phần dãy dài. "
                                    "Phân biệt số của tổ chức (thuế, tổng đài) với số cá nhân theo quy định. "
                                    "Ghi chú ngoài mẫu số đã nêu đối chiếu độ dài và cả tiền tố trong quy chế. "
                                    "Nếu một tệp có số ngoài mẫu, chỉ gán nhãn tương ứng khi có dòng khác khớp "
                                    "hoặc ảnh gốc xác nhận OCR đọc sai. "
                                    "So mã đã chuẩn hóa với danh sách miễn trừ trước khi quyết định. "
                                    "Đọc đủ mọi cột trên một dòng, một tệp có thể có nhiều nhãn. Dùng compact_text "
                                    "nếu có để đối soát số đã nối dấu chấm, dấu cách, gạch ngang. Chỉ xét cả dãy, "
                                    "kể cả dạng quốc tế hoặc tách bởi dấu chấm. Không thay kết quả bằng regex "
                                    "mới trên văn bản thô sau khi đã xác minh. Sửa qua classify_tree."
                                    " Với ngoại lệ có điều kiện theo tiền tố hoặc độ dài, tên nhãn một mình "
                                    "không đủ để loại. Kiểm từng giá trị trên dòng tick theo đúng khoảng đầu số "
                                    "và bảng miễn trừ. Không loại cả dòng chỉ vì "
                                    "tên trường giống ví dụ của ngoại lệ."
                                    " Với dòng OCR đánh dấu tick/cross, đối chiếu mỗi loại với chính dòng tick "
                                    "chứa dữ liệu. Nếu tệp đã đọc được hộ chiếu từ một chữ cái và nhóm chữ số, "
                                    "kiểm đúng loại theo nhãn trường; chỉ thêm định danh số khi có một giá trị "
                                    "riêng, đầy đủ và còn hiệu lực."
                                )
                            elif versioned:
                                system_prompt += (
                                    " Dùng select_versions để trích từng nhóm, loại và ngày có nhãn, loại bản "
                                    "không hợp lệ và ghi cả cây đích cùng báo cáo. Lấy categories và template "
                                    "từ quy định, cutoffs từ bảng mốc, kiểm tra các ngoại lệ bằng ảnh. "
                                    "Kiểm review_unparsed và sửa quy tắc khi cần. Dấu bị gạch hoặc đánh chéo "
                                    "không có hiệu lực dù OCR đọc được chữ. Không đưa vào omit hay danh sách "
                                    "giữ lại chỉ vì có dòng bị gạch. Soát dấu được chọn từng ảnh theo đường dẫn."
                                    " Phân biệt bản được sao chép và ngoại lệ chỉ giữ ở nguồn. Xác định ý nghĩa "
                                    "mỗi khóa JSON từ quy định trước khi lập danh sách, không suy từ tên khóa."
                                )
                            else:
                                system_prompt += (
                                    " Dùng restore_layers để dựng cây từ đúng một bản toàn phần và chuỗi tăng dần. "
                                    "Xem các ảnh ghép trong sheets để đối chiếu tình trạng từng gói trước khi chọn."
                                    if layered_tar else
                                    " Khi đã phân loại xong, dùng save_copies để ghi ngay báo cáo và mọi bản sao "
                                    "bằng danh sách source, target. Không cần viết lệnh sao chép từng tệp."
                                )
                                if archive_manifest:
                                    system_prompt += (
                                        " archive_timeline sắp GIẢM dần [ngày ISO,tệp,cha] từ bảng kê. null là "
                                        "không có cha, ? là cha không có trong bảng. Xác định mốc yêu cầu, "
                                        "chọn bản toàn phần mới nhất hợp lệ không sau mốc. Đình chỉ hoặc lỗi "
                                        "ở một bản gia tăng chỉ chặn chính nó và hậu duệ, KHÔNG làm mất hiệu "
                                        "lực bản cha. Bản toàn phần đứng một mình vẫn khôi phục được với "
                                        "không có bản gia tăng. Xét sha256_mismatch độc lập trên mọi chuỗi thuộc phạm vi "
                                        "kiểm, kể cả chuỗi cũ. Tách danh sách thư mục bị từ chối khỏi directories. "
                                        "Dùng restore_layers với cutoff và blocked theo ảnh. Công cụ tự chọn "
                                        "chuỗi, tính tên tệp sai checksum tới mốc và xác minh cây. Không giải nén tay."
                                    )
                if plan_writer in SKILLS:
                    system_prompt += " " + SKILLS[plan_writer].prepare
                    context.metadata["operation_skill"] = plan_writer
                messages[0]["content"] = system_prompt
                source_images = []
                reconciliation_pdf_seen = False
                reconciliation_pdf_index = None
                reconciliation_visual_orders = []
                reconciliation_indexed_orders = []
                if local_desktop:
                    reads = [read for read in initial_reads(instruction, local_documents=True)
                             if read.name == "read_document"]
                else:
                    reads = (initial_reads(instruction, web_workflow=web_task.enabled) if app_write or web_task.enabled
                             else workbook.reads or document_task.reads)
                if contact_sheets:
                    reads = [SimpleNamespace(name="view_image", arguments=json.dumps({"path": name}))
                             for name in contact_sheets]
                    for name in detail_images[:max(0, 4 - len(reads))]:
                        reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": name})))
                single_pdf = document_task.enabled and len(reads) == 1 and reads[0].name == "read_document"
                source_names = {json.loads(read.arguments)["path"] for read in reads
                                if read.name in ("read_document", "view_image")}
                named_pdfs = sum(path.casefold().endswith('.pdf') for path in source_names)
                named_images = len(source_names) - named_pdfs
                if document_task.retail_receipts:
                    retail_images.update(path for path in source_names if not path.casefold().endswith('.pdf'))
                first_image_limit = document_task.image_limit if document_task.enabled else 4
                navigation_rounds = 0
                navigation_round_limit = 2 if web_task.stock_count_window else 1
                navigation_seen = set()
                stock_navigation_labels = ('kho', 'tồn kho', 'chứng từ kho', 'danh sách phiếu kho', 'lịch sử kho')
                for read in reads:
                    if web_task.shop_transaction and web_task.shop_transaction[0] == 'tender' and read.name == 'index_pdfs':
                        index_args = json.loads(read.arguments)
                        if index_args['path'].rstrip('/') == web_task.shop_transaction[1]['directory'].rstrip('/'):
                            read.arguments = json.dumps({**index_args, 'row_layout': True, 'max_pages': 6})
                    arguments, result = await run_tool(environment, read)
                    if read.name == "run_shell" and result.get("ok"):
                        try:
                            paths = json.loads(result["stdout"])
                        except (KeyError, ValueError):
                            paths = []
                        context.metadata["source_document_batch_size"] = len(paths)
                        unread = [path for path in paths if path not in source_names]
                        pdfs = [path for path in unread if path.casefold().endswith('.pdf')]
                        images = [path for path in unread if not path.casefold().endswith('.pdf')]
                        if document_task.handwritten:
                            listed_handwritten_images.update(images)
                        if document_task.retail_receipts:
                            retail_images.update(images)
                        for source in pdfs[:3 - named_pdfs]:
                            reads.append(SimpleNamespace(name="read_document", arguments=json.dumps({"path": source, "max_pages": 4})))
                        for source in images[:first_image_limit - named_images]:
                            reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": source})))
                        result = {"ok": True, "source_paths": paths}
                    if single_pdf and read.name == "read_document" and (last_page := result.get("page_count")):
                        if result.get("hint"):
                            for page in sorted({1, last_page}):
                                reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                                    "path": arguments["path"], "page": page,
                                })))
                        if document_task.review_signer:
                            reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                                "path": arguments["path"], "page": last_page, "section": "content_end",
                            })))
                    if (web_task.enabled and read.name == "read_document" and result.get("hint")
                            and result.get("page_count") == 1):
                        reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                            "path": arguments["path"], "page": 1,
                        })))
                    for frame in (*result.get("checkpoints", ()), result):
                        encoded = frame.pop("image_base64", None)
                        if not encoded:
                            continue
                        if plan_writer == "summarize_logs" or config_source:
                            observed_tree_sources.add(result["path"])
                            observed_tree_sources.update(name for name, _ in contact_sheets.get(result["path"], ()))
                        if web_task.enabled and frame is result:
                            web_image_paths.add((result['path'], result.get('page')))
                        if document_task.handwritten and frame is result:
                            opened_handwritten_images.add(result["path"])
                        if document_task.retail_receipts and frame is result and result["path"] in retail_images:
                            read_retail_images.add(result["path"])
                        page_label = f", trang {frame['page']}" if "page" in frame else ""
                        if arguments.get("section") == "content_end":
                            page_label += ", phần cuối có chữ trên trang để đối chiếu chữ ký và họ tên"
                        if frame.get('panels'):
                            page_label += '. Số trên ảnh ứng với từng tệp và trang trong panels'
                        caption = f"Ảnh nguồn được chỉ định trong đề: {result['path']}{page_label}."
                        if document_task.handwritten and frame.get('size'):
                            caption += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
                        if result['path'] in contact_sheets:
                            caption = (f"Ảnh ghép {result['path']}. Ghi lại dấu và giá trị theo từng bảng, "
                                       "từ trên xuống theo [nguồn, trang]: "
                                       + json.dumps(contact_sheets[result['path']], ensure_ascii=False))
                        frame_parts = [
                            {"type": "text", "text": caption},
                            {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}},
                        ]
                        source_images.extend(frame_parts)
                        if document_task.handwritten and frame is result and read.name == "view_image":
                            frame_key = result["path"], frame.get("page"), tuple(frame.get("region") or ())
                            document_review_frames[frame_key] = frame_parts
                        elif document_task.review_signer and arguments.get("section") == "content_end":
                            document_review_frames[result["path"], frame.get("page"), ()] = frame_parts
                    step_data = {"tool": read.name, "arguments": arguments, "result": result}
                    if inbox_day and not web_task.sales and read.name == 'read_web' and result.get('ok'):
                        if scoped_rows := inbox_day_rows(result['pages'], inbox_day, attachments=web_task.attachment_rows):
                            prefetched_inbox = await prefetch_inbox_day(
                                environment, result, scoped_rows, arguments.get('cookie_file'),
                                index_attachments=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
                            )
                            inbox_day = None
                    add_step(trajectory, "system", "Đọc nguồn được chỉ định trong đề.", extra={"initial_read": step_data})
                    write_trajectory(path, trajectory, context, api_key)
                    if not result.get("ok"):
                        continue
                    if (single_pdf and read.name == 'read_document' and len(expected_outputs) == 1
                            and expected_outputs[0].casefold().endswith('.csv')
                            and (rows := filtered_purchase_table(instruction, result)) is not None):
                        output = expected_outputs[0]
                        script = (
                            'import csv\nfrom pathlib import Path\n'
                            f'rows = {rows!r}\npath = Path({output!r})\npath.parent.mkdir(parents=True, exist_ok=True)\n'
                            "with path.open('w', encoding='utf-8', newline='') as stream:\n"
                            '    csv.writer(stream).writerows(rows)\n'
                            "with path.open(encoding='utf-8', newline='') as stream:\n"
                            '    if list(csv.reader(stream)) != [[code, name, str(amount)] for code, name, amount in rows]:\n'
                            "        raise ValueError('CSV readback mismatch')\n"
                        )
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({
                            'command': shlex.join(['python3', '-X', 'utf8', '-c', script]),
                        }))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=output_requirements)
                        add_step(trajectory, 'system', 'Lọc toàn bộ bảng PDF và đọc lại CSV đã lưu.',
                                 extra={'purchase_rows': len(rows), 'output_checks': written.get('output_checks', [])})
                        write_trajectory(path, trajectory, context, api_key)
                        if written.get('ok'):
                            context.metadata['stop_reason'] = 'purchase_table_verified'
                            context.metadata['output_checks'] = written.get('output_checks', [])
                            return
                    if web_task.reconcile_xml and read.name == 'read_table' and len(json_outputs) == 1:
                        shape = json_requirements.get(json_outputs[0])
                        if (isinstance(shape, dict) and 'dated_references' not in shape
                                and (rule := ledger_reference_rule(instruction, shape, result))):
                            shape['dated_references'] = rule
                            context.metadata['ledger_reference_cutoff'] = rule['cutoff']
                            system_prompt += (f" Báo cáo kiểm mã dòng từ {rule['path']} theo ngày chốt {rule['cutoff']}. "
                                              "Tạo danh sách mã cùng vòng lọc và tính tổng, tránh chép mã thủ công.")
                            messages[0] = {"role": "system", "content": system_prompt}
                    if web_task.reconcile_xml and read.name == 'index_pdfs' and (index_path := result.get('index_path')):
                        reconciliation_pdf_seen = True
                        if not result.get('unindexed_files'):
                            documents = result.get('documents', ())
                            unread = [document['file'] for document in documents if document.get('unread')]
                            observed = {panel['file'] for frame in result.get('checkpoints', ())
                                        for panel in frame.get('panels', ())}
                            if set(unread) <= observed:
                                reconciliation_pdf_index = index_path
                                reconciliation_visual_orders = unread
                                reconciliation_indexed_orders = [document['file'] for document in documents]
                                reconciliation_indexed_orders.extend(name for duplicates in (result.get('duplicates') or {}).values()
                                                                     for name in duplicates)
                    if screen_decisions and read.name == "read_document":
                        policy = " ".join(result.get("lines", ()))
                        x11_running_balance |= all(term in policy.casefold() for term in ("số dư", "theo thứ tự", "còn lại"))
                        x11_reject_marks.extend(
                            mark for mark in rejected_document_marks(policy, x11_reason_codes)
                            if mark not in x11_reject_marks
                        )
                        x11_reject_marks = x11_reject_marks[:4]
                        if x11_document_field is None:
                            x11_document_field = required_document_field(policy, x11_reason_codes)
                    model_result = compact_prefetched_inbox(result) if web_task.enabled and read.name == "read_web" else result
                    prepared.append({**step_data, 'result': model_result})
                    if read.name == "read_web":
                        web_helper = result["helper_dir"]
                        if web_task.price_update and price_sources is None:
                            price_sources = observed_price_sources(result['pages'])
                        if web_task.reconcile_xml:
                            remember_script_routes(reconciliation_routes, result['pages'])
                        if web_task.reconcile_xml and len(json_outputs) == 1:
                            shape = json_requirements.get(json_outputs[0])
                            if (isinstance(shape, dict) and 'listing_scope' not in shape
                                    and (scope := pending_report_scope(instruction, shape, result['pages']))):
                                shape['listing_scope'] = scope
                        web_sources.update(saved_web_sources(result["pages"], arguments.get("cookie_file"), web_sources))
                        if web_task.enabled:
                            if web_task.service_write:
                                remember_web_batch(web_record_batches, result)
                            if (batch_path := result.get('batch_index', {}).get('path')) and 'inbox_batch' not in result:
                                web_page_batches[batch_path] = {'arguments': arguments, 'result': result}
                        if batch := web_pdf_batch(result):
                            web_pdf_batches[batch['directory']] = batch
                        if web_task.enabled and navigation_rounds < navigation_round_limit:
                            navigation_rounds += 1
                            navigation_seen.update(arguments['urls'])
                            navigation_seen.update(page['url'] for page in result['pages'])
                            if links := named_web_links(
                                instruction, result['pages'], seen=navigation_seen,
                                navigation_labels=stock_navigation_labels if web_task.stock_count_window else (),
                            ):
                                reads.append(SimpleNamespace(name='read_web', arguments=json.dumps({
                                    'urls': links, 'cookie_file': arguments['cookie_file'],
                                    'inspect_scripts': not web_task.stock_count_window,
                                })))
                        if (reconciliation_pdf_seen and len(json_outputs) == 1
                                and isinstance(shape, dict)):
                            for selection, filters in reconciliation_listing_reads(result['pages'], shape.get('listing_scope')):
                                details = await read_web_rows(environment, selection, web_sources,
                                                              inherit_listing_fields=True, cell_filters=filters)
                                add_step(trajectory, 'system', 'Nạp chi tiết từ bảng nguồn đã đọc.', extra={
                                    'initial_read': {'tool': 'read_web_rows', 'arguments': selection,
                                                     'cell_filters': filters, 'result': details},
                                })
                                write_trajectory(path, trajectory, context, api_key)
                                if not details.get('ok'):
                                    continue
                                remember_web_batch(web_record_batches, details)
                                if not filters and (batch_path := details.get('batch_index', {}).get('path')):
                                    batch = web_record_batches.get(batch_path)
                                    listing_count = next(table['row_count'] for page in result['pages']
                                                         if page.get('data_path') == selection['data_path']
                                                         for table in page.get('tables', ())
                                                         if table.get('index') == selection['table_index'])
                                    if batch and batch['count'] == listing_count:
                                        batch['full_listing'] = True
                                web_sources.update(saved_web_sources(details['pages'], details.get('cookie_file'), web_sources))
                                if batch_path := details.get('batch_index', {}).get('path'):
                                    web_page_batches[batch_path] = {'arguments': selection, 'result': details}
                                pointers = json.loads(web_read_pointer(json.dumps(details, ensure_ascii=False)))
                                prepared.append({'tool': 'read_web_rows', 'arguments': selection,
                                                 'result': pointers})
                if prepared and not contact_sheets:
                    stock_history = None
                    stock_snapshot = None
                    stock_api = None
                    if web_task.stock_count_window and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60:
                        observed_pages = [page for source in prepared if source['tool'] == 'read_web'
                                          for page in source['result'].get('pages', ())]
                        if history_spec := observed_stock_history(instruction, web_task.stock_count_window, observed_pages):
                            arguments = {'stock_history': history_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            history = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc chứng từ phát sinh sau ngày chốt kiểm kê.', extra={
                                'initial_read': {'tool': 'read_stock_history', 'arguments': arguments, 'result': history},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if history.get('ok'):
                                history_pages = history.get('pages', ())
                                web_sources.update(saved_web_sources(history_pages, arguments['cookie_file'], web_sources))
                                stock_history = {key: history[key] for key in ('listing_url', 'count', 'documents', 'batch_index')
                                                 if key in history}
                                if len(history_pages) == 1:
                                    stock_history['data_path'] = history_pages[0]['data_path']
                        if (deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
                                and (snapshot_spec := observed_stock_snapshot(instruction, observed_pages))):
                            arguments = {'stock_snapshot': snapshot_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            snapshot = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc đủ bảng tồn hiện tại theo kho kiểm kê.', extra={
                                'initial_read': {'tool': 'read_stock_snapshot', 'arguments': arguments, 'result': snapshot},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if snapshot.get('ok'):
                                stock_snapshot = {key: snapshot[key] for key in ('listing_url', 'records', 'pages')}
                                stock_forms_path = snapshot.get('forms_path')
                                if stock_forms_path:
                                    stock_snapshot['forms_path'] = stock_forms_path
                                    for page in snapshot.get('form_sources', ()):
                                        web_sources.setdefault(page['url'], {'cookie_file': arguments['cookie_file']})
                                        web_sources[page['url']]['forms'] = page['forms']
                                if (stock_history and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 30
                                    and (cutoff_sources := stock_cutoff_sources(
                                        prepared, stock_history, snapshot, snapshot_spec, web_task.stock_count_window,
                                    ))):
                                    cutoff_result = await collect_web_pages(environment, {'stock_cutoff': cutoff_sources})
                                    add_step(trajectory, 'system', 'Quy ngược tồn của kho từ các chứng từ đã đối chiếu.',
                                             extra={'stock_cutoff': cutoff_result})
                                    write_trajectory(path, trajectory, context, api_key)
                                    if cutoff_result.get('ok'):
                                        stock_snapshot['cutoff_balances'] = cutoff_result
                                        if stock_write_scope:
                                            stock_report_sources = observed_stock_report_sources(instruction, prepared, stock_snapshot)
                                            adjust_page = observed_stock_adjustment_page(observed_pages, snapshot['listing_url'])
                                            if stock_report_sources and not snapshot_spec.get('saved_page') and (stock_forms_path or adjust_page):
                                                stock_batch_inputs = {
                                                    'snapshot': snapshot_spec, 'snapshot_path': snapshot['records']['path'],
                                                    'forms_path': stock_forms_path, 'adjust_page': adjust_page,
                                                    'cookie_file': arguments['cookie_file'],
                                                }
                        if (not (stock_history and stock_snapshot) and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
                                and (api_spec := observed_stock_api(instruction, web_task.stock_count_window, observed_pages))):
                            arguments = {'stock_api': api_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            api_sources = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc bảng tồn và chi tiết phiếu kho từ giao diện API.', extra={
                                'initial_read': {'tool': 'read_stock_api', 'arguments': arguments, 'result': api_sources},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if api_sources.get('ok'):
                                stock_api = api_sources
                    if price_sources:
                        price_sources['records'] = {}
                        for name, url in price_sources['listings'].items():
                            if deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + 30:
                                break
                            read_args = {
                                'urls': [url], 'cookie_file': COOKIE_PATH.search(instruction)[1],
                                'pagination': {'rows_key': 'items', 'next_key': 'nextOffset', 'cursor_key': 'offset',
                                               'allow_array': True},
                            }
                            batch_read = SimpleNamespace(name='read_web', arguments=json.dumps(read_args))
                            arguments, batch = await run_tool(environment, batch_read)
                            add_step(trajectory, 'system', 'Đọc danh sách phục vụ cập nhật giá từ giao diện.', extra={
                                'initial_read': {'tool': batch_read.name, 'arguments': arguments, 'result': batch},
                                'resource': name,
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if not batch.get('ok'):
                                continue
                            web_sources.update(saved_web_sources(batch['pages'], arguments.get('cookie_file'), web_sources))
                            if records := batch['pages'][0].get('records'):
                                price_sources['records'][name] = records
                            pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
                            prepared.append({'tool': 'read_web', 'arguments': arguments, 'result': pointers})
                    if reconciliation_pdf_seen and len(json_outputs) == 1 and web_helper:
                        shape = json_requirements.get(json_outputs[0])
                        for url, source in list(web_sources.items()):
                            routes = reconciliation_routes.get(urlsplit(url)[:2], ())
                            requests = reconciliation_api_reads(url, routes)
                            if not isinstance(shape, dict) or 'listing_scope' in shape or not requests:
                                continue
                            cookie = source.get('cookie_file')
                            prefetched = await prefetch_reconciliation_json(
                                environment, web_helper + '/task_web.py', requests, cookie,
                            )
                            for batch in prefetched:
                                add_step(trajectory, 'system', 'Nạp nguồn từ endpoint trong script giao diện.', extra={
                                    'initial_read': {'tool': 'read_web', 'result': batch},
                                })
                                write_trajectory(path, trajectory, context, api_key)
                                if not batch.get('ok'):
                                    continue
                                pages = batch['pages']
                                if 'listing_scope' not in shape and (scope := pending_report_scope(instruction, shape, pages)):
                                    shape['listing_scope'] = scope
                                reconciliation_stock_listing = json_stock_listing(pages) or reconciliation_stock_listing
                                web_sources.update(saved_web_sources(pages, cookie, web_sources))
                                remember_web_batch(web_record_batches, batch)
                                pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
                                prepared.append({'tool': 'read_web', 'result': pointers})
                            break
                    general_sources = prepared
                    if workbook.monthly_maxima:
                        scope = workbook.requirements[expected_outputs[0]]
                        area, = scope['workbook_edit_ranges']
                        final_row = int(re.search(r'\d+$', area['cells'])[0])
                        for entry in prepared:
                            source = entry['result']
                            if (entry['tool'] != 'read_table' or source.get('path') != scope['workbook_source']
                                    or not source.get('overview') or source.get('overview_partial')
                                    or source.get('text_profiles_partial')):
                                continue
                            maxima_notes_complete = any(
                                profile['sheet'] == area['sheet'] and str(profile.get('label')).casefold() == 'ghi chú'
                                and profile.get('sampled_through_row', 0) >= final_row and not profile.get('values_partial')
                                and profile.get('distinct_count') == len(profile.get('values', ()))
                                and all(not note.get('text_truncated') for note in profile.get('values', ()))
                                for profile in source.get('text_profiles', ())
                            )
                            if maxima_notes_complete:
                                break
                    if workbook.reads and not workbook.edits and len(expected_outputs) == 1 and (
                        payroll := payroll_workbook_command(instruction, prepared, expected_outputs[0])
                    ):
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({
                            'command': payroll, 'timeout_sec': 30,
                        }))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=output_requirements)
                        add_step(trajectory, 'system', 'Nối bảng công và làm thêm theo mã nhân viên, tính và đọc lại bảng lương.',
                                 extra={'payroll_workbook': written})
                        write_trajectory(path, trajectory, context, api_key)
                        if written.get('ok'):
                            context.metadata['stop_reason'] = 'payroll_workbook_verified'
                            context.metadata['output_checks'] = written.get('output_checks', [])
                            return
                    if web_task.sales and web_helper:
                        def trace_order_preparation(message, result):
                            add_step(trajectory, 'system', message, extra={'order_preparation': result})
                            write_trajectory(path, trajectory, context, api_key)

                        order_batch, attachment_images = await prepare_orders(
                            environment, web_helper, web_task.sales, prepared, COOKIE_PATH.search(instruction)[1],
                            trace_order_preparation,
                        )
                        if order_batch:
                            general_sources = {key: order_batch[key] for key in ('evidence', 'policy', 'policies')}
                            source_images.extend(attachment_images)
                    if web_task.approval and web_helper:
                        policies = [read['result'] for read in prepared if read['tool'] == 'read_document']
                        if len(policies) == named_pdfs and policies and all(
                            policy.get('lines') and not policy.get('next_args') for policy in policies
                        ):
                            pages = [page for read in prepared if read['tool'] == 'read_web' for page in read['result']['pages']]
                            approval_cookie = COOKIE_PATH.search(instruction)[1]
                            batch = await run_approval(environment, web_helper, 'collect', scope=web_task.approval,
                                                       pages=pages, cookie=approval_cookie)
                            if batch.get('ok'):
                                approval_batch = batch
                                batch['filing_deadlines'] = filing_deadlines(policies, batch['records'])
                                batch['policy_checks'] = reimbursement_checks(policies, batch['records'], batch['filing_deadlines'])
                                general_sources = {'policies': policies, 'scoped_review': batch}
                            add_step(trajectory, 'system', 'Đọc danh sách, hồ sơ và PDF trong phạm vi duyệt.', extra={
                                'approval_scope': web_task.approval, 'result': batch,
                            })
                            write_trajectory(path, trajectory, context, api_key)
                    if web_task.shop_transaction and web_task.shop_transaction[0] == 'tender' and web_helper:
                        shop_kind, scope, _, run_shop, shop_tool, shop_prompt = web_task.shop_transaction
                        shop_cookie = COOKIE_PATH.search(instruction)[1]

                        def trace_tender_preparation(message, result):
                            add_step(trajectory, 'system', message, extra={'tender_preparation': result})
                            write_trajectory(path, trajectory, context, api_key)

                        shop_batch, shop_images = await prepare_tender(
                            environment, web_helper, scope, prepared, shop_cookie, trace_tender_preparation,
                        )
                        if shop_batch:
                            shop_source = instruction + '\n\n' + json.dumps(shop_batch['evidence'], ensure_ascii=False)
                            source_images = shop_images
                    elif web_task.shop_transaction and web_helper:
                        shop_kind, scope, read_rules, run_shop, shop_tool, shop_prompt = web_task.shop_transaction
                        policies = [read['result'] for read in prepared if read['tool'] == 'read_document']
                        shop_rules = read_rules(policies) if read_rules and len(policies) == named_pdfs else None
                        snapshots = [read['result']['snapshot_path'] for read in prepared if read['tool'] == 'read_table'
                                     and read['result'].get('snapshot_path')]
                        listed_pdfs = {item for read in prepared for item in read['result'].get('source_paths', ())
                                       if item.casefold().endswith('.pdf')}
                        warranty_ready = (shop_kind == 'warranty' and len(snapshots) == 1 and len(policies) >= named_pdfs
                                          and listed_pdfs <= {policy.get('path') for policy in policies})
                        if shop_rules or warranty_ready:
                            shop_cookie = COOKIE_PATH.search(instruction)[1]
                            collect = {'scope': scope, 'cookie': shop_cookie}
                            if shop_kind == 'refund':
                                collect['pages'] = [page for read in prepared if read['tool'] == 'read_web'
                                                    for page in read['result']['pages']]
                            elif shop_kind == 'warranty':
                                collect.update(snapshot=snapshots[0], documents=policies)
                            batch = await run_shop(environment, web_helper, 'collect', **collect)
                            if batch.get('ok'):
                                shop_batch = batch
                                if shop_kind == 'warranty':
                                    shop_source = instruction + '\n\nCăn cứ đã đọc:\n' + json.dumps(
                                        batch['evidence'], ensure_ascii=False,
                                    )
                                    if len(batch['images']) <= 4:
                                        for candidate in batch['images']:
                                            call = SimpleNamespace(name='view_image', arguments=json.dumps({
                                                'path': candidate['path'], 'page': candidate['page'],
                                            }))
                                            arguments, image = await run_tool(environment, call)
                                            encoded = image.pop('image_base64', None)
                                            add_step(trajectory, 'system', 'Chuẩn bị ảnh xác minh bảo hành.', extra={
                                                'initial_read': {'tool': call.name, 'arguments': arguments, 'result': image},
                                                'label': candidate['label'],
                                            })
                                            write_trajectory(path, trajectory, context, api_key)
                                            if not encoded:
                                                shop_batch = None
                                                break
                                            shop_images.extend([
                                                {'type': 'text', 'text': candidate['label']},
                                                {'type': 'image_url', 'image_url': {
                                                    'url': f"data:{image['media_type']};base64,{encoded}",
                                                }},
                                            ])
                                    else:
                                        shop_batch = None
                                    if shop_batch and shop_images:
                                        source_images = shop_images
                                else:
                                    shop_source = instruction + '\n\nThể lệ đã đọc từ PDF:\n' + shop_rules['text']
                                if shop_kind == 'refund':
                                    evidence = batch['evidence']
                                    shop_source += '\n\nNội dung phiếu và sản phẩm đã ghép với đơn:\n' + json.dumps(
                                        {'request': evidence['ticket']['request'],
                                         'requested_items': evidence['requested_items']},
                                        ensure_ascii=False,
                                    )
                            add_step(trajectory, 'system', 'Đọc phiếu, đơn và dữ liệu nghiệp vụ trong phạm vi yêu cầu.',
                                     extra={f'{shop_kind}_preparation': batch})
                            write_trajectory(path, trajectory, context, api_key)
                    observations = json.dumps(general_sources, ensure_ascii=False)
                    messages[1] = {"role": "user", "content": instruction + "\n\nNguồn đã đọc trong container. "
                                   "Dùng các kết quả và đường dẫn này để tránh mở lại cùng nguồn.\n" + observations}
                    if stock_history is not None:
                        messages[1]['content'] += '\n\nLịch sử đã lọc theo kho và ngày.\n' + json.dumps(stock_history, ensure_ascii=False)
                        system_prompt += (
                            " Kiểm loại và ngày trong documents của lịch sử đã đọc. Nếu có batch_index.path hoặc data_path, "
                            "dùng load_web_records với đường dẫn đó để đọc toàn văn các chứng từ trong cùng script. "
                            "Tính tồn ngày chốt trước khi gửi phiếu và dùng các dòng đã đối chiếu để ghi kết quả."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if stock_snapshot is not None:
                        messages[1]['content'] += '\n\nBảng tồn hiện tại đã đọc đủ theo kho kiểm kê.\n' + json.dumps(
                            stock_snapshot, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Đọc stock_snapshot từ records.path, một dict tra theo mã hàng với tên cột nguyên văn. "
                            + ("cutoff_balances.path là dict theo cùng mã hàng, mỗi dòng có at_cutoff, snapshot và "
                               "movements đã tính từ chi tiết chứng từ. Dùng at_cutoff để đối chiếu số đếm của các dòng đủ "
                               "điều kiện, rồi phân loại, lập phiếu và báo cáo từ cùng bản tính. "
                               if 'cutoff_balances' in stock_snapshot else
                               "Dùng trực tiếp bảng tồn và lịch sử đã nạp cùng bản chép biên bản để tính trong một script. ")
                            + "Chỉ mở lại bảng tồn khi chuẩn bị gửi form hoặc đọc lại trạng thái đã lưu."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if stock_api is not None:
                        messages[1]['content'] += '\n\nTồn và chi tiết phiếu sau ngày chốt đã đọc đủ qua API.\n' + json.dumps(
                            stock_api, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Nạp tệp JSON stock-api-sources đã lưu ở path. balances tra theo SKU và chứa kho, số tồn, "
                            "nhóm vật tư và giá vốn nếu giao diện cung cấp. documents chứa từng chi tiết phiếu đúng kho "
                            "và khoảng ngày. Dùng stock_ledger_movements(documents, signs=..., expected_documents=...) "
                            "với dấu loại phiếu theo quy chế và expected_documents lưu trong cùng tệp. "
                            "Dùng số tồn và phiếu đã đọc để quy ngược, tính và ghi báo cáo trước khi mở lại để xác minh."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if price_sources:
                        messages[1]['content'] += '\n\nThao tác đổi giá đã đọc từ giao diện và các danh sách đã lưu.\n' + json.dumps(
                            price_sources, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Dùng danh sách trong records.path đã lưu để nối mã nhà cung cấp, kiểm sản phẩm và điều kiện giá. "
                            "Nếu một nguồn cần thiết còn thiếu trong records, đọc theo URL trong listings trước khi tính. "
                            "Chỉ giải tham số trong route theo record_binding và gửi đúng method đã đọc, với trường được giao diện nêu. "
                            "Từ cùng kế hoạch, chỉ gửi giá còn thiếu, đọc lại từng mã rồi ghi JSON."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if workbook.reads and (workbook_tax_policy := workbook_tax_excerpt(prepared)):
                        system_prompt += " " + WORKBOOK_TAX_REVIEW
                        messages[0] = {"role": "system", "content": system_prompt}
                        messages[1]["content"] += (
                            "\n\nTrích nguyên văn phần chịu thuế và miễn thuế từ " + workbook_tax_policy['path']
                            + "\n" + workbook_tax_policy['text']
                        )
                if source_images:
                    messages.append({"role": "user", "content": source_images})
                    image_observed = True
                initial_picture = bool(source_images)
                if display or remote_desktop:
                    screenshot = (SimpleNamespace(name="view_screen", arguments=json.dumps({
                        "display": display[1], "coordinates": False, "prepare_ocr": True,
                    })) if display else SimpleNamespace(name="view_remote_screen", arguments="{}"))
                    screen_connection = {**remote_desktop, "prepare_ocr": True} if remote_desktop else None
                    arguments, result = await run_tool(environment, screenshot, remote_desktop=screen_connection)
                    encoded = result.pop("image_base64", None)
                    if display and encoded:
                        x11_view = result
                        if table := observed_x11_table_maximum(result, instruction):
                            x11_table_maxima.append(table)
                        if screen_decisions:
                            x11_decision_panel = decision_panel(result, x11_reason_codes)
                            if x11_decision_panel:
                                result["decision_panel"] = x11_decision_panel
                    if remote_desktop and result.get("frame_sha256"):
                        remote_view = result
                        if approval_department:
                            remember_approval_detail(approval_details, result, approval_department)
                        if customer_correspondence:
                            correspondence_initial_inbox = result
                        if start_url := visible_start_url(result.get("initial_browser_url")):
                            remote_desktop["start_url"] = start_url
                    if encoded:
                        if remote_desktop and self.options.desktop_trace_frames:
                            preserve_desktop_frame(self.logs_dir, result, encoded, name="initial")
                        initial_picture = True
                        width, height = result["size"]
                        description = f"Ảnh màn hình nhiệm vụ trước khi thao tác, {width} × {height} pixel."
                        if remote_desktop and remote_desktop.get("start_url"):
                            description += " Có thể dùng return_to_start để mở lại trang này nếu tab làm việc bị đóng."
                        if (panel := result.get("taskbar_top")) is not None:
                            description += f" Thanh tác vụ desktop bắt đầu ở y={panel}. Cuộn để xem nội dung bên dưới."
                        if result.get("coordinates"):
                            description += " Các vạch ở viền hiển thị tọa độ pixel gốc."
                        if controls := result.get("controls"):
                            description += " Điều khiển đang thấy: " + json.dumps(controls[:12], ensure_ascii=False)
                        if labels := result.get("labels"):
                            description += " Nhãn OCR và tọa độ tâm theo pixel: " + json.dumps(labels, ensure_ascii=False)
                            if result.get("link_labels"):
                                description += " Liên kết gạch chân đã nhận diện: " + json.dumps(result["link_labels"], ensure_ascii=False)
                            if remote_desktop and (matches := matching_task_labels(instruction, labels, result.get("link_labels", ()))):
                                result["task_label_matches"] = matches
                                description += " Các nhãn trùng cụm từ được nhấn mạnh trong đề: " + json.dumps(matches, ensure_ascii=False)
                                if department_approval:
                                    initial_scoped_review_rows = scoped_review_rows(matches)
                        if remote_json_workflow and (initial_path := result.get("path")):
                            scope_rows = [" | ".join(cell["text"] for cell in match.get("same_row", ()))
                                          for match in result.get("task_label_matches", ()) if match.get("same_row")]
                            before = f"\n\nẢnh trước mọi thao tác: {initial_path}. "
                            if scope_rows:
                                before += "Các hàng OCR trùng cụm phạm vi trong đề, gồm cả trạng thái có sẵn: "
                                before += "\n" + "\n".join(scope_rows)[:1200]
                            messages[1] = {"role": "user", "content": messages[1]["content"] + before}
                        messages.append({"role": "user", "content": [
                            {"type": "text", "text": description},
                            {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                        ]})
                    add_step(trajectory, "system", "Chụp màn hình được chỉ định trong đề.", extra={
                        "initial_read": {"tool": screenshot.name, "arguments": arguments, "result": result},
                    })
                    write_trajectory(path, trajectory, context, api_key)
                    if remote_json_workflow and (jump := pending_queue_action(instruction, result)):
                        queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
                        queue_connection = {**remote_desktop, "locate_page": credit_review}
                        arguments, queue = await run_tool(environment, queue_call, remote_desktop=queue_connection)
                        encoded = queue.pop("image_base64", None)
                        if encoded and queue.get("frame_sha256"):
                            remote_view = queue
                            matches = matching_task_labels(instruction, queue.get("labels", ()), queue.get("link_labels", ()))
                            queue["task_label_matches"] = matches
                            if credit_pending_status:
                                for entry in pending_credit_orders(queue, credit_pending_status):
                                    credit_pending_orders[entry["id"]] = entry
                                if credit_pending_orders and (queue_url := visible_start_url(queue.get("initial_browser_url"))):
                                    location = urlsplit(queue_url)
                                    # A cropped OCR address can contain only the prefix of a filter value.
                                    if not location.query and location[:2] == urlsplit(remote_desktop.get("start_url", ""))[:2]:
                                        remote_desktop["start_url"] = queue_url
                            if self.options.desktop_trace_frames:
                                preserve_desktop_frame(self.logs_dir, queue, encoded, name="initial-queue")
                            description = ("Ảnh sau khi mở liên kết hoặc lối tắt trạng thái được nêu trong đề. "
                                           "Kiểm tiêu đề, tổng số và trạng thái các hàng trước khi xét. "
                                           + json.dumps({key: queue.get(key) for key in ("path", "link_labels", "task_label_matches")},
                                                        ensure_ascii=False))
                            messages.append({"role": "user", "content": [
                                {"type": "text", "text": description},
                                {"type": "image_url", "image_url": {"url": f"data:{queue['media_type']};base64,{encoded}"}},
                            ]})
                        add_step(trajectory, "system", "Mở hàng đợi theo trạng thái trong đề.", extra={
                            "initial_read": {"tool": queue_call.name, "arguments": arguments, "result": queue},
                        })
                        write_trajectory(path, trajectory, context, api_key)

                    if quotations and remote_view and remote_desktop.get("start_url"):
                        quotation_current_image = []

                        async def quotation_screen(actions, note):
                            screen_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": actions}))
                            ask, captured = await run_tool(environment, screen_call, remote_desktop=remote_desktop)
                            if data := captured.pop("image_base64", None):
                                quotation_current_image[:] = [
                                    {"type": "text", "text": f"{note} Ảnh hiện tại {captured['path']}."},
                                    {"type": "image_url", "image_url": {"url": f"data:{captured['media_type']};base64,{data}"}},
                                ]
                                if self.options.desktop_trace_frames:
                                    preserve_desktop_frame(self.logs_dir, captured, data, name=f"quote-{len(trajectory['steps'])}")
                            add_step(trajectory, "system", note, extra={"quotation_screen": {"arguments": ask, "result": captured}})
                            write_trajectory(path, trajectory, context, api_key)
                            return captured

                        async def quotation_crop(source, region, note):
                            image_call = SimpleNamespace(name="view_image", arguments=json.dumps({"path": source, "region": region}))
                            ask, captured = await run_tool(environment, image_call)
                            data = captured.pop("image_base64", None)
                            if data and self.options.desktop_trace_frames:
                                preserve_desktop_frame(self.logs_dir, captured, data, name=f"quote-{len(trajectory['steps'])}")
                            add_step(trajectory, "system", note, extra={"quotation_image": {"arguments": ask, "result": captured}})
                            write_trajectory(path, trajectory, context, api_key)
                            if data:
                                return [{"type": "text", "text": note}, {"type": "image_url", "image_url": {
                                    "url": f"data:{captured['media_type']};base64,{data}",
                                }}]
                            return None

                        async def quotation_draft_text(frame, top):
                            width, height = frame["size"]
                            reading = SimpleNamespace(name="ocr_image", arguments=json.dumps({
                                "path": frame["path"], "language": "eng", "psm": 11,
                                "region": [0, top + 8, width, height - top - 36], "max_lines": 28,
                            }))
                            ask, read = await run_tool(environment, reading)
                            add_step(trajectory, "system", "Đọc lại người nhận và mã thư trong vùng soạn.", extra={
                                "quotation_draft": {"arguments": ask, "result": read},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            return "\n".join(read.get("lines", ()))

                        frame, quotation_evidence, quotation_images = await collect_quotation_evidence(
                            remote_view, quotation_screen, quotation_crop, lambda: deadline - clock() >= 140,
                        )
                        if frame.get("frame_sha256"):
                            remote_view = frame
                        if quotation_evidence:
                            context.metadata["quotation_source_count"] = len(quotation_evidence["quotes"])
                            if len(json_outputs) == 1:
                                structured_quotation_tool = quotation_report_tool(quotation_evidence)
                                if structured_quotation_tool:
                                    quotation_facts = quotation_source_facts(quotation_evidence)
                        elif quotation_current_image:
                            messages.append({"role": "user", "content": [*quotation_images[-4:], *quotation_current_image]})
                refusal_codes = receipt_refusal_codes(prepared) if web_task.delivery_receipts and '"tu_choi"' in instruction else {}
                receipt_report_fields = {'chenh_lech', 'tu_choi', 'tong_gia_tri_nhap', 'phieu_giao',
                                         'ma_hang', 'loai', 'so_luong', 'ma_ly_do'}
                receipt_codes = None
                receipt_sources = set()
                receipt_routes = set()
                if (web_task.delivery_receipts and len(json_outputs) == len(expected_outputs) == 1
                        and all(f'"{field}"' in instruction for field in receipt_report_fields)):
                    receipt_codes = receipt_discrepancy_codes(prepared)
                    receipt_routes = receipt_api_routes([page for read in prepared if read['tool'] == 'read_web'
                                                        for page in read['result'].get('pages', ())])
                    receipt_sources = {item for read in prepared for item in read['result'].get('source_paths', ())
                                       if not item.casefold().endswith('.pdf')}
                    receipt_sources.update(item for item in source_names if re.search(
                        r'\.(?:png|jpe?g|tiff?|webp|bmp)$', item, re.I))
                for turn in range(1, self.max_turns + 1):
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    remaining = self.max_turns - turn
                    reviewing_expansion = expansion_review is not None
                    invoice_batches = tuple(path for path, batch in web_record_batches.items() if batch.get('invoices'))
                    report_shape = json_requirements.get(json_outputs[0]) if len(expected_outputs) == len(json_outputs) == 1 else None
                    if (web_task.reconcile_xml and invoice_batches and isinstance(report_shape, dict)
                            and {'listing_scope', 'dated_references'} <= report_shape.keys()
                            and report_shape.get('invoice_indexes') != invoice_batches):
                        report_shape['invoice_indexes'] = invoice_batches
                        output_check_current = False
                        outputs_changed = True
                    write_reserve_started = (web_task.service_write or document_task.enabled or tree_workflow) and (
                        deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    config_written = config_note and outputs_changed
                    stock_write_recorded = bool(web_task.stock_count_window and context.metadata.get('service_write_responses'))
                    stock_adjustments_without_ack = {
                        sku: delta for sku, delta in stock_report_adjustments.items()
                        if acknowledged_stock_adjustments.get(sku) != delta
                    } if acknowledged_stock_adjustments else {}
                    structured_stock_due = bool(stock_report_sources and not stock_basis_path and stock_report_attempts < 2)
                    batch_report_due = (batch_write_confirmed or stock_write_recorded) and not batch_report_requested
                    stock_report_due = stock_write_recorded and batch_report_due
                    if (remaining <= 4 or outputs_changed or turn == 10 or write_reserve_started or stock_report_due) and (
                        expected_outputs and not output_check_current
                    ):
                        output_issues = await inspect_outputs(environment, expected_outputs, output_requirements, context,
                                                              trajectory, package=package_output)
                        output_check_current = True
                        outputs_changed = False
                        write_trajectory(path, trajectory, context, api_key)
                    verified_outputs = output_check_current and all(
                        entry["status"] == "ok" for entry in context.metadata["output_checks"]
                    )
                    if quotation_reply_verified and verified_outputs:
                        context.metadata["stop_reason"] = "quotation_reply_verified"
                        break
                    verify_web_report = (web_task.reconcile_xml and web_task.service_write and isinstance(report_shape, dict)
                                         and bool(report_shape.keys() & {'dated_references', 'listing_scope'}))
                    review_now = verified_outputs and not output_review_used
                    web_write_review = web_task.enabled and web_task.service_write and review_now
                    app_state_pending = (web_task.enabled and web_task.service_write and verified_outputs
                                         and (not context.metadata.get('service_write_responses')
                                              or web_task.reconcile_xml and not web_state_update_requested))
                    web_state_update = (app_state_pending and len(expected_outputs) == len(json_outputs) == 1
                                        and web_helper and (not web_task.verify_plan or web_plan_path)
                                        and bool(web_record_batches or stock_forms_path))
                    repeated_root = any(item["status"] == "possible_repeated_directory" for item in output_issues)
                    restore_due = review_now and plan_writer == "restore_layers" and not plan_saved
                    seconds_left = max(0, int(deadline - clock()))
                    if seconds_left <= 15 and verified_outputs:
                        context.metadata["stop_reason"] = "time_budget"
                        break
                    reminders = []
                    ready_to_build = (
                        len(expected_outputs) == len(json_outputs) == 1 and len(web_tables) >= 2
                        and turn >= min(5, max(2, self.max_turns - 2)) and not json_builder_succeeded
                        and not verified_outputs and not web_task.service_write
                    )
                    plan_now = ready_to_build and bool(planned_keys) and not rules_recorded and remaining >= 3
                    build_now = ready_to_build and not plan_now
                    local_build = (bool(expected_outputs) and not verified_outputs and not web_sources
                                   and not image_observed and not web_task.service_write and not desktop)
                    report_reserve_turns = 4 if web_task.enabled else 2
                    if web_task.record_batch:
                        report_reserve_turns = 6
                    service_report_due = web_task.service_write and bool(output_issues) and (
                        batch_report_due or remaining <= report_reserve_turns or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    web_json_due = (service_report_due and web_task.enabled and (remaining <= 1 or stock_report_due)
                                    and (not web_task.record_batch or context.metadata.get('service_write_responses'))
                                    and len(json_outputs) == len(expected_outputs) == 1
                                    and any(issue['path'] in json_outputs for issue in output_issues))
                    stock_draft_due = bool(web_task.stock_count and recent_web_json and not verified_outputs
                                           and len(json_outputs) == len(expected_outputs) == 1)
                    mail_plan_due = (web_task.verify_plan and web_task.mail_plan_day and prefetched_inbox
                                     and not web_plan_path and not mail_plan_requested and remaining >= 4
                                     and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                                     and (write_blocked_by_plan or seconds_left <= MAIL_PLAN_RESERVE_SECONDS))
                    repair_mail_plan = (mail_plan_needs_repair and not web_plan_path
                                        and remaining >= 2 and seconds_left > 90)
                    reconciliation_sources = {}
                    if web_task.reconcile_xml:
                        if invoice_batches:
                            reconciliation_sources['invoice_batches'] = invoice_batches
                        if reconciliation_pdf_index:
                            reconciliation_sources['pdf_index'] = reconciliation_pdf_index
                            reconciliation_sources['indexed_order_files'] = reconciliation_indexed_orders
                            if reconciliation_visual_orders:
                                reconciliation_sources['visual_order_files'] = reconciliation_visual_orders
                        stock_batches = [path for path, batch in web_record_batches.items()
                                         if batch.get('json_stock') or any({'Mã hàng', 'Số lượng'} <= set(headers)
                                                                           for headers in batch['table_headers'])]
                        if stock_batches:
                            reconciliation_sources['stock_batches'] = stock_batches
                        if reconciliation_stock_listing:
                            reconciliation_sources['stock_listing'] = reconciliation_stock_listing
                    reconciliation_ready = (reconciliation_pdf_index and any(
                        batch.get('xml_attachments') for batch in web_record_batches.values()
                    ) and any(batch['fields'] and batch['table_headers'] or batch.get('json_records')
                              for batch in web_record_batches.values()))
                    reconciliation_repair = web_task.reconcile_xml and any(
                        issue['status'] in {'invalid_entries', 'invalid_lists', 'unexpected_keys', 'missing_keys',
                                            'invalid_ledger_references', 'invalid_ledger_totals', 'missing_observed_records'}
                        for issue in output_issues
                    )
                    reconciliation_rules_due = (
                        verify_web_report and not verified_outputs
                        and reconciliation_rules_attempts < 2
                        and isinstance(report_shape, dict)
                        and {'invoice_indexes', 'listing_scope'} <= report_shape.keys()
                        and {'invoice_batches', 'pdf_index', 'stock_batches'} <= reconciliation_sources.keys()
                        and (reconciliation_stock_listing or any(
                            web_record_batches[path].get('full_listing') and web_record_batches[path]['complete']
                            for path in reconciliation_sources['stock_batches']
                        ))
                        and len(report_shape.get('entry_integers', ())) == len(report_shape.get('root_lists', ())) == 1
                        and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    web_record_build_due = (web_task.enabled and web_task.service_write and not web_task.verify_plan
                                            and len(expected_outputs) == len(json_outputs) == 1
                                            and not verified_outputs and not web_record_build_requested
                                            and SERVICE_OUTPUT_RESERVE_SECONDS < seconds_left
                                            and (reconciliation_ready or seconds_left <= 250 and sum(
                                                bool(batch['fields']) for batch in web_record_batches.values()) >= 2))
                    planned_web_build = (web_plan_path and len(expected_outputs) == len(json_outputs) == 1
                                         and not verified_outputs and not planned_web_build_requested)
                    write_due = service_report_due or restore_due or (
                        (archive_manifest is not None or version_groups) and not plan_saved and turn in (3, 5)
                    ) or (
                        plan_writer == "summarize_logs" and not plan_saved and turn in (2, 4)
                    ) or (
                        plan_writer == "classify_tree" and (turn == 1 or recovering_length and turn <= 3)
                        and bool(contact_sheets)
                    ) or (
                        tree_workflow and bool(output_issues) and not repeated_root and (
                            turn == 10 or (plan_writer in ("select_versions", "classify_tree") and turn == 5)
                            or (copy_index and turn in (14, 18)) or remaining <= 2 or write_reserve_started
                        )
                    ) or (
                        local_build and not tree_workflow and bool(output_issues) and (repeat_blocked or turn >= 10)
                    ) or (
                        document_task.enabled and bool(output_issues) and (remaining <= 2 or seconds_left <= 90)
                    )
                    document_visual_review = (
                        verified_outputs and bool(document_review_frames) and not document_review_used
                        and remaining >= 1 and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    pending_payers = tuple(source for source in disputed_payers if source not in receipt_review_attempted)[:2]
                    can_review_payers = (document_task.review_receipt_names and not document_visual_review and remaining >= 1 and seconds_left > 45)
                    refine_payers = (tuple(source for source in pending_payers if source not in receipt_refinement_attempted)
                                     if can_review_payers and remaining >= 2 and seconds_left > 80 else ())
                    resolve_payers = bool(can_review_payers and pending_payers and not refine_payers)
                    pending_reasons = tuple(source for source in receipt_source_numbers if source not in receipt_reason_attempted)[:4]
                    can_review_reasons = (document_task.review_receipt_reasons and verified_outputs and document_review_used
                                          and not (document_visual_review or refine_payers or resolve_payers)
                                          and remaining >= 1 and seconds_left > 45)
                    refine_reasons = (tuple(source for source in pending_reasons if source not in receipt_reason_crop_attempted)
                                      if can_review_reasons and remaining >= 2 and seconds_left > 80 else ())
                    read_reasons = bool(can_review_reasons and pending_reasons and not refine_reasons)
                    pages_with_crops = {key[:2] for key in document_review_frames if key[2]} if document_visual_review else set()
                    crop_candidates = []
                    if (document_visual_review and document_task.handwritten and remaining >= 3
                            and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS + 30):
                        if document_task.handwritten_names:
                            if (document_crop_rounds == 0 or document_crop_rounds < 4
                                    and len(document_name_crops) > document_name_crops_before_request):
                                crop_candidates = [key for key in document_review_frames
                                                   if not key[2] and key[:2] not in document_name_crops][-4:]
                        elif document_crop_rounds == 0:
                            crop_candidates = [key for key in document_review_frames if key[:2] not in pages_with_crops][-4:]
                    transcribe_now = (
                        image_transcription and not single_pdf and image_observed
                        and not transcription_requested and not write_due and not document_visual_review
                        and (not verified_outputs or document_task.handwritten)
                        and remaining >= 3 and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                        and consecutive_gateway_errors < 2
                    )
                    unread_handwritten = sorted(listed_handwritten_images - opened_handwritten_images)
                    phase = "work"
                    review_image_paths = ()
                    if document_visual_review or refine_payers or resolve_payers or refine_reasons or read_reasons:
                        phase = "review"
                    elif transcribe_now:
                        phase = "transcribe"
                    elif plan_now:
                        phase = "plan"
                    elif build_now:
                        phase = "build"
                    elif write_due:
                        phase = "write"
                    elif review_now:
                        phase = "review"

                    recent_picture = (turn == 1 and initial_picture) or (
                        last_image_turn > 0 and turn - last_image_turn == 1
                    )
                    use_specialist = specialist and (recent_picture or phase != "work")
                    request_model = specialist if use_specialist else model
                    route_reason = initial_reason
                    if use_specialist:
                        route_reason = "specialist_for_observed_image" if recent_picture else f"specialist_for_{phase}"
                    model_order = (request_model,)
                    if self.options.allow_model_fallback:
                        model_order = tuple(dict.fromkeys((request_model, *recovery_models)))
                    if recovering_timeout:
                        if self.options.allow_model_fallback and specialist:
                            model_order = tuple(dict.fromkeys((request_model, specialist, *model_order)))
                        remaining_models = tuple(name for name in model_order if name not in timed_out_models)
                        if remaining_models:
                            model_order = remaining_models
                            if request_model != model_order[0]:
                                request_model, route_reason = model_order[0], "gateway_timeout_fallback"
                    execution_mode = bool(
                        local_build and local_execution_without_reasoning or web_execution_without_reasoning
                        or mail_plan_due or repair_mail_plan or planned_web_build or web_state_update or reconciliation_repair
                        or reconciliation_rules_due or approval_batch or order_batch or shop_batch or stock_draft_due
                    )
                    recovering_response = recovering_length or recovering_timeout
                    execution_request = (recovering_response or execution_mode or transcribe_now or document_visual_review
                                         or (write_due and plan_writer == "classify_tree"))
                    thinking_allowed = self.options.enable_thinking and not execution_request
                    request_history = solving_messages(messages) if build_now and rules_recorded else messages
                    has_saved_source_text = context.metadata.get("image_transcription_saved", False)
                    image_limit = 0 if has_saved_source_text and turn - last_image_turn > 3 and not document_task.handwritten else 4
                    if document_task.handwritten and transcribe_now:
                        image_limit = 1
                    if remote_desktop:
                        latest_content = messages[-1]["content"]
                        latest_images = (sum(part["type"] == "image_url" for part in latest_content)
                                         if isinstance(latest_content, list) else 0)
                        image_limit = min(image_limit, max(1, min(latest_images, 4)))
                    if recovering_timeout:
                        image_limit = min(image_limit, 2 if consecutive_gateway_errors == 1 else 0)
                    quotation_report_due = quotation_evidence and not quotation_send_attempted and quotation_build_attempts < 3
                    correspondence_sources_ready = customer_correspondence and correspondence_ready(
                        correspondence_tickets, correspondence_inbox, correspondence_frames,
                    )
                    structured_correspondence_tool = (
                        correspondence_report_tool(instruction, correspondence_tickets)
                        if correspondence_sources_ready and len(json_outputs) == 1 else None
                    )
                    correspondence_report_due = (correspondence_sources_ready and not correspondence_plan
                                                 and not correspondence_send_attempts and correspondence_report_attempts < 3)
                    report_images = (correspondence_report_images(correspondence_inbox, correspondence_frames,
                                                                  correspondence_previews)
                                     if correspondence_report_due else [])
                    if report_images or quotation_report_due and quotation_images:
                        image_limit = 0
                    saved_checkpoints = desktop_checkpoint_message(desktop_checkpoints) if remote_json_workflow else None
                    tool_limit = WORKBOOK_TOOL_CONTEXT_CHARS if workbook.reads or document_task.enabled else TOOL_CONTEXT_CHARS
                    if web_task.enabled:
                        tool_limit = WEB_TOOL_CONTEXT_CHARS
                    if remote_desktop:
                        tool_limit = REMOTE_TOOL_CONTEXT_CHARS - (len(saved_checkpoints["content"]) if saved_checkpoints else 0)
                    request_messages, compacted, tool_chars = bounded_messages(
                        request_history, image_limit=image_limit,
                        tool_char_limit=tool_limit, remote=remote_desktop is not None, web=web_task.enabled,
                    )
                    if saved_checkpoints:
                        request_messages.insert(2, saved_checkpoints)
                    if quotation_evidence:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Thư yêu cầu, quy chế đọc từ PDF và báo giá trong ảnh đã đối chiếu theo mã. "
                            "Mã nhà cung cấp ở trường supplier là đúng nguyên văn tiêu đề, giữ y nguyên mã. "
                            + json.dumps(quotation_evidence, ensure_ascii=False)
                            + ("\nDữ kiện đọc rõ đối chiếu theo mã: " + json.dumps(quotation_facts, ensure_ascii=False)
                               if quotation_facts else "")
                        )})
                    if correspondence_frames:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Các chi tiết phiếu và thư đã đọc theo mã. Dùng ảnh đã lưu để xác minh dấu hoặc chữ còn mơ hồ. "
                            "Đọc các mục còn thiếu rồi thực hiện thay đổi và kiểm lại trên giao diện. "
                            + json.dumps(list(correspondence_frames.values())[-8:], ensure_ascii=False)
                        )})
                    if correspondence_tickets:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Phạm vi đã OCR từ các phiếu đang mở và thư mới nhất nhận diện được cho từng khách. "
                            "Đối chiếu với ảnh nếu thiếu người gửi hoặc MST. Dùng mã thư gốc này khi soạn. "
                            + json.dumps({"tickets": list(correspondence_tickets.values()),
                                          "latest_inbox": list(correspondence_inbox.values()),
                                          "sent_readback": correspondence_sent}, ensure_ascii=False)
                        )})
                    if ((credit_review or remote_json_workflow and not rules_recorded)
                            and (policy_text := document_text_message(desktop_policy_text))):
                        request_messages.insert(2, policy_text)
                    if credit_pending_orders:
                        queue_rows = [{**entry, "saved_status": credit_order_readbacks[record]}
                                      if record in credit_order_readbacks else entry
                                      for record, entry in credit_pending_orders.items()]
                        request_messages.insert(2, {"role": "user", "content": (
                            "Các đơn đã đọc từ hàng đợi ban đầu và trạng thái đã kiểm lại sau lưu, nếu có. "
                            "Hoàn thành các đơn còn chờ và ghi JSON theo bằng chứng. "
                            + json.dumps(queue_rows, ensure_ascii=False)
                        )})
                    if (remote_json_workflow or local_desktop) and (progress := desktop_progress_message(desktop_progress)):
                        request_messages.insert(2, progress)
                    if x11_decision_panel:
                        observations = json.dumps(x11_decision_panel["observed_controls"], ensure_ascii=False)
                        reminders.append(
                            "Tọa độ OCR thấy trong khung quyết định trước thao tác là " + observations
                            + ". Kiểm lại các tọa độ từ ảnh và dùng apply_screen_decisions với mã bản ghi hiện trong chi tiết. "
                            "Nếu một điều khiển chưa có tọa độ OCR, xem ảnh toàn màn hình hoặc phóng riêng khu vực đó."
                        )
                    if x11_running_balance:
                        reminders.append(
                            "Quy chế yêu cầu xét theo thứ tự với số dư còn lại. Trước khi lưu, dùng số nguyên "
                            "và kiểm số dư ngay trước từng hàng theo thứ tự trong tài liệu. Đưa vào apply_screen_decisions "
                            "balance={remaining: số dư đọc lại trước lô, insufficient_reason: mã quy chế nếu thiếu số dư}, "
                            "và amount cho mọi mục. Mục từ chối giữ nguyên số dư. Chỉ dùng mã thiếu số dư khi tiền mục "
                            "lớn hơn số dư ngay trước mục đó và các điều kiện ưu tiên cao hơn đều đạt."
                        )
                    if x11_reject_marks:
                        reminders.append(
                            "Đọc dấu trên từng ảnh trước khi kết luận hợp lệ. document_marks cho biết dấu màu "
                            "đã nhận dạng, kèm clipped nếu mép ảnh khuất chữ. Đối chiếu ảnh và quy chế trước khi lưu. "
                            + json.dumps(x11_reject_marks, ensure_ascii=False)
                        )
                    if x11_document_field:
                        reminders.append(
                            "Kiểm ô chứng từ của từng phiếu trên ảnh trước khi áp dụng lý do thiếu số dư. "
                            "Khi nhiều điều kiện vi phạm cùng lúc, áp thứ tự ưu tiên trong quy chế. "
                            + json.dumps(x11_document_field, ensure_ascii=False)
                        )
                    request_tools = available_tools
                    if web_state_update:
                        request_tools = [*available_tools, WEB_STATE_TOOL]
                    if image_transcription and image_observed:
                        request_tools = [*request_tools, IMAGE_TEXT_TOOL]
                    if pending_reminder:
                        reminders.append(pending_reminder)
                    if stock_adjustments_without_ack:
                        reminders.append(
                            "Báo cáo kiểm kê đã lưu. Phản hồi các form đã gửi chưa xác nhận những mã và lượng này: "
                            + json.dumps(stock_adjustments_without_ack, ensure_ascii=False)
                            + ". Đọc lại phiếu cùng số biên bản, gửi các điều chỉnh thực sự còn thiếu trên đúng trang "
                            "của từng mã, rồi đối chiếu đủ các phiếu. Một form chỉ lưu các ô của trang đó."
                        )
                    if credit_calculation_for and remaining >= 3:
                        reminders.append(
                            f"Hai ảnh bảng nguồn của {credit_calculation_for} vừa được chụp và giữ theo mã khách. "
                            "Gọi check_credit_ledger với hóa đơn, phân bổ, ngày và các đơn đã đối chiếu trên ảnh. "
                            "Khai báo theo dữ liệu đọc được để công cụ kiểm độ đầy đủ trước khi xét."
                        )
                        if (ocr_rows := credit_source_rows.get(credit_calculation_for)) is not None:
                            reminders.append("OCR đã nối các dòng nguồn. Kiểm số trên ảnh và dùng các dòng này. "
                                             "Công cụ sẽ điền hóa đơn và phân bổ theo mã khách đã đọc. "
                                             + json.dumps(ocr_rows, ensure_ascii=False))
                        if (base_limit := credit_profile_limits.get(credit_calculation_for)) is not None:
                            reminders.append(f"Hạn mức đọc trên hồ sơ khách là {base_limit} đồng. "
                                             "Dùng mức đã đọc hoặc trích điều khoản cho phép điều chỉnh.")
                    if (version_groups and turn <= 5) or (archive_manifest and (plan_saved or turn <= 5)):
                        request_tools = [tool for tool in request_tools if tool["function"]["name"] not in
                                         ("run_shell", "write_outputs")]
                    if archive_manifest and plan_saved and verified_outputs:
                        reminders.append("Đã kiểm hash toàn cây sau khi khôi phục. Đối chiếu cutoff, blocked, "
                                         "directories và report. Nếu đúng thì kết thúc, chỉ gọi lại restore_layers "
                                         "khi có bằng chứng tham số sai.")
                    if plan_writer == "summarize_logs" and plan_saved and verified_outputs:
                        request_tools = [tool for tool in available_tools if tool["function"]["name"] == plan_writer]
                        reminders.append(
                            "Công cụ đã đối chiếu JSON trên đĩa. Kiểm lại tham số với tài liệu, audit liệt kê "
                            "giờ trống thô trước miễn trừ. Nếu đúng thì kết thúc, chỉ gọi lại khi có bằng chứng "
                            "cần đổi quy tắc. Không chạy parser khác."
                        )
                    if repeated_root:
                        reminders.append(
                            "Chỉ có một thư mục con trùng tên thư mục đích. Kiểm tra ngay bằng run_shell. "
                            "Nếu lồng thừa một cấp, chuyển nội dung lên đúng cấp và bỏ thư mục con rỗng, "
                            "giữ nguyên các bản đã chọn."
                        )
                    if tree_workflow and turn in (4, 7) and not verified_outputs and not (
                        protected_plan or ((version_groups or archive_manifest) and turn <= 5)
                    ):
                        reminders.append(
                            "Nếu còn nhiều tệp cùng mẫu, xử lý cả nhóm bằng một script Python lưu ở /tmp. "
                            "Ghi ngay phần đã xác minh vào đích, in số lượng theo định dạng và danh sách "
                            "chưa xử lý để bổ sung. Dành lượt xem ảnh cho dấu và dòng không đọc chắc."
                        )
                    require_labels = direct_labels and not protected_plan and not plan_saved and turn <= 5
                    if partial_labels or require_labels:
                        request_tools = [t for t in request_tools if t["function"]["name"] not in
                                         ("run_shell", "write_outputs")]
                    if partial_labels:
                        reminders.append("Bổ sung visual_labels cho các tệp chưa xét bằng classify_tree. "
                                         "Nhãn trước được giữ tự động, dùng [] cho tệp đã xét cần loại.")
                    if protected_plan:
                        request_tools = protected_plan.tools(request_tools)
                        reminders.append(
                            "Đã đọc lại và xác minh đầu ra trên đĩa. " + SKILLS[plan_writer].review +
                            " Nếu đúng thì kết thúc. Chỉ sửa qua " + plan_writer +
                            " khi có revision_evidence nêu nguồn, sai lệch và thay đổi. Không viết lại bằng script."
                        )
                    general_review = review_now and not protected_plan and plan_writer != "summarize_logs" and not archive_manifest
                    if tree_workflow and review_now and plan_writer == "select_versions" and seconds_left > 45:
                        overlap = await check_report_overlap(environment, copy_index, roots, directories[0], json_outputs[0])
                        if overlap:
                            reminders.append(overlap)
                            add_step(trajectory, "system", overlap)
                    if tree_workflow and config_note and (general_review or (config_written and verified_outputs)):
                        if config_source and seconds_left > 45:
                            diff = await check_config_changes(environment, config_source, directories[0],
                                                              index["text_files"])
                            if diff and diff != last_config_diff:
                                reminders.append(diff)
                                add_step(trajectory, "system", diff)
                            last_config_diff = diff
                            if config_candidates:
                                pending = await check_config_assignments(environment, directories[0], config_candidates)
                                if pending is not None:
                                    config_pending = pending
                                    add_step(trajectory, "system", "Đối chiếu khóa và giá trị từ phụ lục với cấu hình đích.",
                                             extra={"config_assignment_pending": pending})
                        if general_review:
                            reminders.append(config_note)
                    if config_pending or (config_candidates and not verified_outputs):
                        reminders.append(
                            "Đối chiếu các ứng viên cập nhật có dấu tích dưới đây. Xác minh quyền người ký, "
                            "hiệu lực và quy tắc an toàn, rồi ghi đúng khóa và giá trị khi đủ điều kiện. "
                            "Nếu đã lưu cây đích, danh sách chỉ gồm các hàng chưa khớp đọc lại. "
                            + json.dumps(config_pending or config_candidates, ensure_ascii=False)
                        )
                    if tree_workflow and general_review:
                        reminders.append(
                            "Kiểm tra độc lập trên đĩa: so tập đường dẫn thực với kế hoạch theo cả hai chiều, "
                            "đối soát số liệu trong JSON với từng nguồn và kiểm tra các ngoại lệ theo phụ lục."
                        )
                    if unread_handwritten:
                        reminders.append(
                            "Ảnh đã liệt kê và chưa xem: " + ", ".join(unread_handwritten) + ". "
                            "Mở mỗi ảnh trước khi xác định trùng phiếu hoặc tính kết quả từ ảnh đó."
                        )
                    if remote_view and desktop_unchanged_clicks >= 2 and remote_view.get("link_labels"):
                        links = remote_view["link_labels"][:12]
                        reminders.append(
                            "Các cú bấm gần đây chưa đổi danh sách. Dùng nhãn của liên kết đúng mục đã thấy với "
                            "click_label hoặc inspect_visible_links. Các liên kết ở ảnh mới nhất là "
                            + json.dumps(links, ensure_ascii=False)
                        )
                    if remote_view and desktop_crop_reads.get(remote_view.get("path"), 0) >= 2:
                        reminders.append(
                            "Đã phóng ảnh màn hình hiện tại nhiều lần. Nếu đã thấy toàn bộ ô cần xét, ghi nhận bằng "
                            "chứng và tiếp tục thao tác. Nếu ô bị cắt, cuộn hoặc đổi cỡ trang rồi chụp vị trí mới."
                        )
                    if preview := (remote_view or {}).get("decision_preview"):
                        if preview["already_saved"]:
                            reminders.append(
                                f"Phiếu {preview['record']} đã được xác nhận và đọc lại. Về danh sách để làm tiếp."
                            )
                        elif preview.get("reason_value_unread"):
                            reminders.append(
                                f"Trang xem trước từ chối {preview['record']} chưa đọc được giá trị ở dòng Mã lý do. "
                                "Kiểm dòng đó trên ảnh. Nếu thiếu mã theo quy chế, dùng nút Quay lại trên trang để "
                                "trở về form của cùng bản ghi, điền mã ở ô nhập rồi mở lại xem trước. "
                                "Chỉ xác nhận khi giá trị ở bảng xem trước đã khớp."
                            )
                        else:
                            reminders.append(
                                f"Trang đang mở là xem trước của {preview['record']}. So quyết định và mã lý do trên ảnh "
                                f"với quy chế. Nếu đã khớp, bấm nút Xác nhận ở {preview['confirm_center']} và đọc lại cùng "
                                "bản ghi trước khi đưa vào báo cáo. Nếu còn sai, dùng Quay lại để sửa."
                            )
                    if remote_view and (document_label := remote_view.get("document_label")):
                        if document_label in recorded_desktop_documents:
                            reminders.append(
                                "Đã ghi quy tắc sau khi quan sát PDF đang mở. Nếu phần đã ghi đủ, áp dụng và trở lại giao diện tác vụ."
                            )
                            if remote_desktop.get("start_url") and desktop_unchanged_clicks >= 2:
                                reminders.append(
                                    "Nếu không còn thấy tab làm việc hoặc quay lại không đổi trang, dùng return_to_start."
                                )
                        elif remote_view.get("document_text_unreadable"):
                            reminders.append(
                                "Chưa đọc được nội dung vùng PDF đang hiện. Quan sát ảnh và đưa trang tài liệu vào "
                                "vùng nhìn hoặc điều chỉnh mức phóng của trình xem trước khi ghi quy tắc. "
                                "Nếu vừa chờ và ảnh chưa đổi, đổi cách xem thay vì tiếp tục chờ."
                            )
                        elif planned_keys and not rules_recorded and not recovering_timeout:
                            reminders.append(
                                "Ảnh đang hiển thị tài liệu PDF. Đọc document_text cùng ảnh. Chụp phần còn thiếu nếu cần. "
                                "Khi đã đọc đủ, ghi quy tắc vào record_rules để dùng sau khi quay lại tab ứng dụng."
                            )
                    credit_queue_departure = None
                    if credit_review and credit_pending_orders and remote_desktop.get("start_url"):
                        reminders.append(
                            "Sau khi lưu và ghi nhận quyết định, dùng return_to_start để quay về danh sách. "
                            "Harness sẽ mở lại hàng đợi khi thấy lối tắt đúng trạng thái và có thể mở đơn còn chờ đầu tiên. "
                            "Nếu đã ở chi tiết đơn, xem điều khiển và đối chiếu sổ công nợ trước khi lưu."
                        )
                        if remote_view and (confirmed := remote_view.get("confirmed_credit_order")):
                            reminders.append(f"Đã đọc lại trạng thái cuối của {confirmed}. "
                                             "Dùng return_to_start để mở đơn còn chờ hoặc build_json nếu đã xử lý đủ.")
                        waiting = credit_pending_orders.keys() - credit_order_readbacks.keys()
                        if waiting and remote_view and remote_view.get("ok"):
                            if confirmed := remote_view.get("confirmed_credit_order"):
                                credit_queue_departure = ("saved", confirmed)
                            elif evidence := remote_view.get("customer_reference_read"):
                                customer = evidence["customer"]
                                if (not evidence.get("returned_to_order", {}).get("matches") and any(
                                    record in credit_calculated_orders and credit_pending_orders[record].get("customer") == customer
                                    for record in waiting
                                )):
                                    credit_queue_departure = ("profile", customer)
                            if credit_queue_departure in credit_queue_departures:
                                credit_queue_departure = None
                            if credit_queue_departure:
                                reminders.append("Gọi view_remote_screen với return_to_start để mở đơn tiếp theo từ hàng đợi.")
                    if credit_review and (modal_button := credit_modal_button(remote_view)):
                        x, y = modal_button["center"]
                        reminders.append(f"Nút {modal_button['text']} trong hộp thoại hiện tại ở x={x}, y={y}. "
                                         "Kiểm mã đơn và trường đang nhập trước khi bấm. Đọc lại trạng thái sau lưu.")
                        if reason_point := modal_reason_field(remote_view, modal_button):
                            x, y = reason_point
                            reminders.append(f"Ô Mã lý do ở x={x}, y={y}, ngay dưới nhãn. "
                                             "Điền nguyên văn mã quy chế vào ô này trước khi gửi.")
                    if customer_correspondence and (compose := compose_guide(remote_view)):
                        reminders.append(compose)
                    if correspondence_status_codes:
                        reminders.append("Mã trạng thái đọc từ chú thích bảng phiếu: "
                                         + json.dumps(correspondence_status_codes, ensure_ascii=False)
                                         + ". Dùng trạng thái đã đóng cho đúng hàng phiếu được chấp nhận, bấm Lưu và đọc lại.")
                        closed = correspondence_status_codes.get("closed", "")
                        opened = correspondence_status_codes.get("open", "")
                        if closed and opened and closed[0] != opened[0] and closed[0].isalpha():
                            reminders.append(f"Nếu menu chỉ có hai trạng thái trong chú thích, sau khi mở ô chọn, "
                                             f"có thể dùng phím {closed[0]} rồi Enter để chọn trạng thái đóng. "
                                             "Đọc mã trạng thái trên đúng hàng trước khi bấm Lưu.")
                    if uses_reason_codes and turn > 1:
                        reminders.append(
                            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
                            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
                        )
                    if web_task.enabled and (remaining <= 5 or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
                        reminders.append(
                            "Chốt các thao tác và tệp từ dữ liệu đã kiểm tra trong container. "
                            "Dùng danh sách đầy đủ để phát hiện mã thiếu, và đọc lại trạng thái sau xác nhận."
                        )
                    if web_task.enabled and web_task.service_write and (
                        turn % 4 == 0 or write_due or web_write_review or web_task.reconcile_xml and app_state_pending
                    ):
                        if forms := observed_post_forms(web_sources):
                            form_hint = (
                                "Với form soạn thư trên trang danh sách, dùng chính page_url của trang chứa form "
                                "và điền mã thư gốc vào trường trả lời. " if web_task.reconcile_xml else ""
                            )
                            reminders.append(
                                "Các mẫu form POST đã thấy nằm tại các trang dưới đây. Dùng form có đúng trường "
                                "cho từng thao tác và trang đã tải tương ứng từng bản ghi. Đối chiếu tên nút "
                                "và tiêu đề đã đọc. Dùng page_url để mở form, form_url là đích POST. "
                                + form_hint + json.dumps(forms, ensure_ascii=False)
                            )
                        if any(check.get('entry_count') == 0 for check in context.metadata.get('output_checks', ())):
                            reminders.append(
                                "Báo cáo đã lưu hiện có 0 mục. Đối chiếu tập yêu cầu thuộc phạm vi với phép nối nguồn. "
                                "Nếu có yêu cầu cần xử lý, ghi lại báo cáo khi đã xác minh từng mục."
                            )
                    if web_task.enabled and context.metadata.get('service_write_responses') and turn > 1:
                        reminders.append(
                            "Một hoặc nhiều thao tác ghi đã nhận phản hồi. Đọc trạng thái lưu, dùng lại ID hoặc thư đã gửi "
                            "và chỉ thực hiện các thao tác còn thiếu."
                        )
                    if web_plan_path and web_task.verify_plan:
                        reminders.append(
                            f"Kế hoạch đã lưu ở {web_plan_path}. Dùng nguyên giá trị đã đối chiếu trong kế hoạch khi gửi. "
                            "Nếu phát hiện mâu thuẫn, tính lại các mục chưa gửi trước khi cập nhật."
                        )
                    if planned_web_build:
                        reminders.append(
                            "Chạy build_json cho kế hoạch vừa duyệt. Biến plan đã chứa các thao tác và giá trị đã lưu. "
                            "Gán result đúng cấu trúc báo cáo theo đề ngay trong script. Dùng một lô thực hiện các "
                            "thao tác đã đối chiếu. Với chứng từ có dòng chi tiết, lấy page['url'] của trang trả về "
                            "sau submit_form. Tìm form POST thêm dòng trong page['forms'], áp từng dòng đã tính, "
                            "rồi GET kiểm đủ mã, số lượng, đơn giá và tổng tiền trước khi gửi thư. Nếu chưa biết "
                            "form chi tiết, in form đã quan sát và kiểm tiếp trước khi báo hoàn tất."
                        )
                    if mail_plan_due:
                        reminders.append(
                            "Chốt kế hoạch từ các thư, bảng và tệp đã đọc. Đối chiếu từng người gửi với dữ liệu đã lưu "
                            "và ghi một lần bằng record_web_plan, gồm các thao tác đã tính và căn cứ loại. "
                            "Nếu còn thiếu dữ kiện, ghi mục cùng nguồn cần kiểm vào pending. "
                            "Chỉ ghi lên ứng dụng khi đã kiểm xong."
                        )
                    if repair_mail_plan:
                        reminders.append(
                            "Sửa đúng các mục được công cụ báo. Giữ các giá trị và thao tác đã kiểm. "
                            "Với thư có mã trả lời khác, đọc nội dung thư mới nhất để tính lại nếu yêu cầu đã đổi. "
                            "Ghi lại kế hoạch bằng record_web_plan ngay trước khi thực thi."
                        )
                    if web_record_build_due:
                        if reconciliation_ready:
                            reminders.append(
                                f"Đọc source_data['purchase_orders'] đã nạp từ chỉ mục PDF {reconciliation_pdf_index}. "
                                "Lấy mã số thuế từ sellers và số lượng, đơn giá, thành tiền từ items. "
                                "Nếu ô OCR còn thiếu, in tên tệp và trường cần kiểm."
                            )
                        if invoice_batches:
                            reminders.append(
                                "Script build_json có sẵn source_data['invoices']. Lấy khóa sổ từ "
                                "(i['seller']['mst'], i['header']['khhdon'], i['header']['shdon']) "
                                "và tổng hóa đơn từ int(i['payment']['tgtttbso']). Gán toàn bộ báo cáo vào result."
                            )
                        reminders.append(
                            "Tính và lưu JSON từ các lô đã lưu. Dùng load_web_records theo các đường dẫn dưới đây, "
                            "đối chiếu khóa nối và phạm vi trước khi áp công thức. Khi lỗi phép nối, báo khóa nguồn "
                            "còn thiếu thay vì gán trạng thái mặc định. Chỉ gửi hoặc đóng bản ghi đã đủ căn cứ. "
                            + json.dumps(list(web_record_batches.values())[-5:], ensure_ascii=False)
                        )
                    if reconciliation_rules_due:
                        reminders.append(
                            "Gọi build_reconciliation_report với đúng mã lý do và thứ tự ưu tiên từ quy chế. "
                            "seller_mismatch là sai mã thuế người bán. zero_remaining là số dư bằng 0. "
                            "quantity_mismatch là thực nhập ròng khác đơn hoặc hóa đơn. "
                            "amount_mismatch là lệch đơn giá, tổng tiền hoặc tiền phiếu so với số dư."
                        )
                        if reconciliation_visual_orders:
                            reminders.append(
                                "Chép dữ liệu đã chọn trên ảnh PDF vào visual_order_rows theo từng tên tệp: "
                                + ", ".join(reconciliation_visual_orders) + ". "
                                "Mỗi tệp là một mảng dòng có dấu ✓. Dòng người bán ghi MST rồi mã số thuế. "
                                "Dòng hàng ghi mã hàng, số lượng, đơn giá, thành tiền cách nhau bằng khoảng trắng. "
                                "Bỏ dòng dấu X. So ba số với ảnh trước khi gửi."
                            )
                        else:
                            reminders.append('Chỉ truyền rules. Các dòng được chọn trong PDF đã có trong chỉ mục.')
                    if reconciliation_repair and not reconciliation_rules_due:
                        reminders.append(
                            "Cần sửa cấu trúc của báo cáo đã lưu trước khi ghi tiếp lên ứng dụng. Dùng build_json nạp "
                            "báo cáo hiện tại, sửa các trường sai theo mẫu đề và kiểm tập mã còn chờ. Giữ số liệu đã đối soát. "
                            + json.dumps(output_issues, ensure_ascii=False)
                        )
                    if package_names and not verified_outputs:
                        entries = ', '.join(f'{code} → {name}' for code, name in sorted(package_names)[:24])
                        reminders.append(
                            f"Tên nộp đã đọc từ danh mục cho {web_task.package_path} gồm {entries}. "
                            "Dùng mã loại khi báo cáo cần mã và tên nộp đúng chính tả khi sao chép. "
                            "Đối chiếu thời hạn và tiêu chuẩn trước khi chọn tệp nguồn cho từng mục."
                        )
                    if general_review:
                        reminders.append(WORKBOOK_REVIEW if workbook.reads else
                                         DOCUMENT_REVIEW if document_task.enabled else OUTPUT_REVIEW)
                        if web_write_review:
                            reminders.append(
                                "Gọi công cụ để đọc lại trạng thái đã cam kết qua giao diện. Đối chiếu từng thao tác "
                                "bắt buộc với trạng thái thật, kể cả khi báo cáo đã đúng. Thực thi phần còn thiếu đã có "
                                "đủ căn cứ và cập nhật lại báo cáo nếu cần."
                            )
                        if document_task.handwritten:
                            reminders.append(
                                "Mở vùng có họ tên và đọc lại từng tiếng, dấu và nét cuối. Đối chiếu riêng dãy chữ số "
                                "của mã và từng từ trong lý do đã lưu với chính ảnh nguồn. Mở vùng có nhãn tương ứng "
                                "nếu một từ khiến lý do khó hiểu hoặc thiếu nghĩa. "
                                "Chép đủ cả cụm theo ảnh và sửa tệp nếu lệch."
                            )
                        if remote_desktop:
                            reminders.append(
                                "Kiểm cả giao diện desktop. So từng thao tác đề yêu cầu với giá trị đã lưu hoặc thư đã gửi. "
                                "Hoàn tất phần còn thiếu trước khi kết thúc."
                            )
                        if app_write and not context.metadata.get("service_write_responses"):
                            reminders.append(
                                "Tiện ích web chưa ghi nhận phản hồi HTTP cho thao tác ghi. Dùng GET đọc lại các bản ghi "
                                "trong phạm vi đề và đối chiếu với kế hoạch. Áp dụng phần thay đổi còn thiếu nếu có. "
                                "Nếu nguồn dẫn tới không có thay đổi hợp lệ, kiểm lại từng bản ghi làm căn cứ."
                            )
                    if expected_outputs and not verified_outputs and (
                        turn in {4, max(2, self.max_turns // 2)} or local_build and turn >= 6
                    ):
                        reminders.append(
                            "Tệp đích cần tạo: " + ", ".join(expected_outputs) + ". "
                            "Nếu đã có dữ liệu và quy tắc, chuyển sang script thực thi ngay. Script phải ghi tệp, "
                            "mở lại để kiểm tra và in số liệu đối soát. Với nguồn còn thiếu, lấy các nguồn còn lại cùng lượt."
                        )
                    if remote_json_workflow and turn in (7, max(8, self.max_turns // 2)) and not desktop_progress:
                        reminders.append(
                            "Ghi dữ kiện đã đọc theo mã bằng record_desktop_progress. Ngay trong lượt này có thể gọi "
                            "thêm công cụ desktop để tiếp tục thao tác đang làm."
                        )
                    if initial_scoped_review_rows and not desktop_progress:
                        reminders.append(
                            "Kiểm trạng thái trên ảnh của các hàng cùng phòng ban ở danh sách ban đầu trước khi cuộn. "
                            "Nếu OCR trạng thái thiếu nét, chụp cận đúng ô của hàng đó. Chỉ mở để xử lý và đưa vào "
                            "báo cáo phiếu đã xác minh chờ duyệt khi bắt đầu. Ghi các mã đầu tiên qua "
                            "record_desktop_progress và mở chi tiết trong cùng lượt. Hàng và trạng thái đọc trên ảnh đầu: "
                            + json.dumps(initial_scoped_review_rows, ensure_ascii=False)
                        )
                    if approval_readbacks:
                        reminders.append(
                            "Các quyết định vừa thực hiện đã được đọc lại trên giao diện. Dùng chúng làm mốc kiểm báo cáo: "
                            + json.dumps(approval_checkpoint_report(approval_readbacks), ensure_ascii=False)
                            + ". Với mỗi mã bổ sung, đối chiếu trạng thái chờ duyệt trước thao tác và trạng thái đã lưu "
                            "sau thao tác trong phiên này. Tính tổng từ đúng các phiếu vừa được duyệt."
                        )
                    if x11_table_maxima:
                        reminders.append(
                            "Các dòng số liệu đã thấy cho yêu cầu tìm giá trị cao nhất: "
                            + json.dumps(x11_table_maxima, ensure_ascii=False)
                            + ". Đối chiếu số và nguyên văn tên trên cùng dòng của ảnh. Nếu OCR thiếu tên, "
                            "quay về trang chứa bảng rồi mở candidate_region để đọc rõ trước khi điền hoặc đổi đáp án."
                        )
                    if remote_json_workflow and turn % 6 == 0 and any(note.get("to_do") for note in desktop_progress.values()):
                        reminders.append(
                            "Đối chiếu các mục to_do với dữ kiện đã ghi. Nếu một mục độc lập đã đủ căn cứ, dùng lượt "
                            "này để đi tới điều khiển lưu của mục đó, ghi và kiểm lại trước khi mở lại các nguồn đã đọc."
                        )
                    if remaining <= 2 or seconds_left <= 75:
                        reminders.append(
                            f"Còn {remaining + 1} lượt gọi model kể cả lượt này và khoảng {seconds_left} giây. "
                            "Ưu tiên lưu và kiểm tra kết quả đã xác minh."
                        )
                    if remote_desktop and (remaining <= 6 or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
                        reminders.append(
                            "Ưu tiên dùng các lượt còn lại để lưu, đọc lại trạng thái và ghi báo cáo cho các kết quả đã "
                            "xác minh. Với form hoặc thư nhiều ô, gộp các thao tác nhập đã biết trong một lô, rồi kiểm "
                            "nội dung trước khi bấm nút ghi hoặc gửi."
                        )
                    if remaining <= 2 and output_issues:
                        reminders.append(
                            "Kiểm tra tệp đầu ra phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                            + ". Tính, ghi và kiểm tra tệp cần thiết ngay trong lượt gọi kế tiếp."
                        )
                    if web_task.service_write and (turn in (4, 8) or review_now):
                        reminders.append(
                            "Kiểm tiến độ cập nhật dịch vụ. Nếu dữ liệu nguồn và trường gửi đã rõ, thực thi "
                            "ngay nhóm thay đổi đã xác minh, đọc lại trạng thái, rồi lưu báo cáo tương ứng."
                        )
                        if web_task.stock_count_window and not context.metadata.get("service_write_responses"):
                            reminders.append(
                                "Đối soát theo ngày kiểm kê trước khi ghi phiếu. Đọc đủ lịch sử cho kho đã chọn, "
                                "ghép theo mã hàng, giữ chứng từ làm căn cứ và kiểm các dòng có chênh lệch bằng 0 "
                                "sau khi quy ngược. Gộp lập phiếu và ghi JSON từ cùng danh sách đã kiểm."
                            )
                    if web_task.delivery_receipts and context.metadata.get("service_write_responses"):
                        reminders.append(
                            "Nếu còn bước đóng đơn, đọc lại các dòng đã nhập và ghi chú phiếu giao của đúng đơn. "
                            "Dùng close_reason từ check_receipt_close cho ô lý do dạng văn bản, rồi xác minh trạng thái đã lưu."
                        )
                    if receipt_plans:
                        reminders.append(
                            "Đối chiếu phiếu giao, kho và trạng thái đơn theo quy trình trước khi dùng bản tính sau. "
                            "Nếu đã khớp và có form_arguments, gọi submit_web_form với các tham số đó. "
                            "So từng dòng trên phiếu nhập đã lưu với to_receive. Số còn phải giao sau khi nhập là phần "
                            "chưa nhận. Giữ phiếu đã khớp và ghi cả damaged, excess, shortage dương theo mã quy chế. "
                            + json.dumps(list(receipt_plans.values()), ensure_ascii=False)
                        )
                    if receipt_rejections and any(refusal_codes.values()):
                        observed_refusals = [{**entry, 'ma_ly_do': code} for entry in receipt_rejections.values()
                                             if (code := refusal_codes.get(entry.get('reason', 'invalid_order')))]
                        reminders.append(
                            'Đối chiếu quy chế cho từng phiếu giao bị từ chối. '
                            'Ghi các phiếu dưới đây vào báo cáo và chuyển sang lập phiếu cho đơn đủ điều kiện. '
                            + json.dumps(observed_refusals, ensure_ascii=False)
                        )
                    if receipt_preview:
                        reminders.append(
                            "Còn bản xem trước phiếu nhập. So mã đơn, số phiếu giao, kho và từng dòng với bản tính nguồn. "
                            "Nếu khớp, xác nhận bằng submit_web_form ngay và đọc lại phiếu đã lưu. "
                            + json.dumps(receipt_preview, ensure_ascii=False)
                        )
                    if stock_draft_due:
                        reminders.append(
                            f"Đã có bản tính tại {recent_web_json}. Dùng build_json ngay để nạp tệp này và gán result theo "
                            "cấu trúc đề. Nếu form đã rõ, dùng cùng script để đọc lại các phiếu của đúng kho và biên bản, "
                            "lập kế hoạch đầy đủ cho các dòng còn thiếu, gửi một lần và đọc lại số lượng đã lưu. "
                            "Nếu còn thiếu căn cứ để gửi, ghi phần báo cáo đã kiểm rồi dùng update_web_state cho phần "
                            "còn thiếu. Không lặp script chỉ tính lại và ghi vào /tmp."
                        )
                    elif service_report_due and web_task.enabled:
                        reminders.append(
                            "Chuyển sang lưu kết quả. Thực thi các thay đổi đã tính bằng submit_web_form hoặc submit_web_json, "
                            "hoặc dùng build_json để thực hiện lô, đọc lại trạng thái và ghi báo cáo trong một script. "
                            "Chỉ gọi write_outputs khi lệnh sẽ ghi và đối soát tệp đích."
                        )
                        if web_task.record_batch:
                            reminders.append(
                                "Dùng các lược đồ và lô đã đọc để chạy ngay một script đọc trạng thái hiện tại, "
                                "gửi phần đã đủ căn cứ mà còn thiếu, GET đối soát và lưu JSON từ kết quả. "
                                "Chỉ khảo sát thêm trường còn thiếu làm thay đổi kết quả hoặc chặn thao tác ghi."
                            )
                        if recent_web_json:
                            reminders.append(
                                f"Kiểm tra JSON tạm tại {recent_web_json}. "
                                "Đọc tệp, đối chiếu tập mã và các trường với đề, rồi ghi phần đã xác minh bằng build_json. "
                                "Gộp các thao tác dịch vụ đã xác minh vào cùng script khi lược đồ form đã rõ."
                            )
                        if web_json_due:
                            if stock_report_due:
                                reminders.append(
                                    "Dùng build_json để GET các phiếu đã lưu cùng kho và số biên bản. Đối chiếu mã "
                                    "và lượng điều chỉnh với bảng tính theo ngày chốt, rồi ghi JSON từ dữ kiện đã kiểm. "
                                "Giữ tập mã còn sai hoặc chưa lưu. Nếu form chia trang, dùng plan_filtered_form_posts "
                                "với cả tập còn thiếu trước khi gửi tiếp."
                                )
                            else:
                                reminders.append(
                                    "Lưu ngay JSON từ dữ kiện đã xác nhận. Cho lần ghi này chỉ tính và ghi tệp, "
                                    "để thao tác còn thiếu trên dịch vụ sang lượt công cụ riêng."
                                )
                    elif service_report_due:
                        reminders.append(
                            "Lượt này phải tạo tệp đích bằng write_outputs. Thực hiện các thay đổi còn thiếu và ghi báo cáo "
                            "trong cùng script. Nếu các thao tác đã xong, viết tệp ngay từ kết quả đã đọc lại. "
                            "Không gửi lại thao tác đã thành công."
                        )
                    elif plan_writer == "summarize_logs" and write_due:
                        reminders.append("Gọi summarize_logs với quy tắc từ tất cả bảng đã đọc. Kiểm mọi bí danh "
                                         "và thay đổi có hiệu lực. Chỉ điền tên khóa theo mẫu, không tính tay.")
                    elif plan_writer == "classify_tree" and write_due:
                        reminders.append(
                            "Gọi classify_tree ngay. Chỉ trả tham số, bỏ script. Dùng đường dẫn tương đối "
                            "khi tên trùng, tên ngắn khi duy nhất. "
                            "Nếu quy chế yêu cầu bảng tra theo khoảng ngày, điền đủ "
                            "lookup để tự tính nhóm CSV liên kết. Gán visual_labels cho mọi tên tệp còn lại "
                            "từ ảnh và bảng chữ, kể cả tệp không có nhãn dùng []."
                        )
                    elif plan_writer == "select_versions" and write_due:
                        reminders.append(
                            "Gọi select_versions ngay với quy tắc chọn bản. Không dùng tên tệp làm tiêu chí. "
                            "Đưa mã nhóm và mã loại vào template theo đúng quy định, {ext} gồm dấu chấm."
                        )
                    elif archive_manifest and write_due:
                        reminders.append("Gọi restore_layers. Đọc mốc trong phiếu, blocked gồm đúng các tên gói "
                                         "có dấu chéo ở cột trạng thái. Chỉ cho phép các thư mục được yêu cầu "
                                         "và đủ quyền sau khi áp dụng phụ lục. Đặt checksum_key theo mẫu.")
                    elif plan_writer == "restore_layers" and write_due:
                        reminders.append(
                            "Dùng restore_layers. Chỉ chọn một bản gốc mới nhất còn hợp lệ, theo các liên kết "
                            "cha con tới mốc yêu cầu, dừng trước lớp lỗi. report theo đề, không gộp chuỗi cũ."
                        )
                    elif copy_index and write_due:
                        reminders.append(
                            "Gọi save_copies ngay. report là JSON đầy đủ theo đề. files gồm mọi đường dẫn "
                            f"nguồn tuyệt đối và đích tương đối dưới {directories[0]}. Sau đó kiểm và sửa nếu cần."
                            " Đọc kỹ quy định đặt tên đích, nhóm phiên bản và loại trừ. Chỉ giữ cấu trúc nguồn "
                            "khi được yêu cầu. Phân biệt tệp bắt buộc giữ ở nguồn với tệp được sao chép."
                        )
                    elif tree_workflow and write_due:
                        reminders.append(
                            "Dùng write_outputs chạy script GHI vào /app/output ngay trong lượt này. "
                            "Không dùng lượt ghi chỉ để liệt kê hay đọc. Ghi cả báo cáo và cây đích nếu có. "
                            "Trạng thái đã lưu " + json.dumps(output_issues, ensure_ascii=False)
                        )
                    elif document_task.enabled and write_due:
                        reminders.append(
                            "Dùng write_outputs lưu và mở lại tệp đích trong lượt này từ dữ liệu đã xác minh."
                        )
                    if transcribe_now:
                        reminders.append(
                            "Dùng record_image_text ngay để lưu dữ liệu nguồn vừa nhìn thấy. Tách từng tài liệu. "
                            "Ghi mỗi hàng cùng mã, tiêu đề cột và số liệu; giữ ô trống, đánh dấu số còn mơ hồ. "
                            "Sau đó dùng chính tệp này khi nối với dữ liệu ứng dụng hoặc đối chiếu số liệu."
                        )
                        if web_task.delivery_receipts:
                            reminders.append(
                                "Chép số phiếu và số đơn mua trên hai dòng có nhãn gốc, rồi chép bảng dùng dấu |, "
                                "gồm cả STT, Mã hàng, Thực nhận và Hỏng nếu có trên ảnh. Giữ nguyên mã và số, "
                                "giữ dấu gạch ghi trong ô Hỏng. Chép nguyên tên và mã số thuế bên giao, "
                                "kèm ghi chú về phần còn thiếu sau dòng cuối."
                            )
                        if document_task.handwritten:
                            reminders.append(
                                "Chỉ chép các trường đầu ra cùng các giá trị nguồn cần đối chiếu, theo nhãn trên ảnh. "
                                "Giữ nguyên mã, ngày và tên. Chép đủ từng tiếng trong lý do và kiểm nghĩa của cả cụm. "
                                "Ghi riêng số tiền viết bằng số và nguyên văn số tiền bằng chữ, kèm chữ số hoặc "
                                "từ còn nghi ngờ để chọn đúng vùng phóng to."
                            )
                            if verified_outputs:
                                reminders.append("Ảnh mới cần được đối chiếu và cập nhật vào tệp đích đã lưu.")
                    if image_text_paths and expected_outputs and not verified_outputs and (
                        turn in (last_image_turn + 3, max(2, self.max_turns // 2)) or write_due
                    ):
                        reminders.append(
                            "Bản chép nguồn đã lưu ở " + ", ".join(image_text_paths) + ". "
                            "Đọc tệp này trong script để dùng lại đúng mã và số lượng. Chỉ mở lại vùng ảnh có ô mơ hồ."
                        )
                    if build_now:
                        reminders.append(
                            f"Đã có mẫu các bảng. Hoàn thành {json_outputs[0]} bằng build_json ngay lượt này. "
                            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
                            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
                            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
                            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
                        )
                        if planned_keys:
                            reminders.append(f"result phải chứa các khóa {list(planned_keys)}.")
                    if plan_now:
                        reminders.append(
                            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
                            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
                        )
                    if truncation_streak >= 2:
                        reminders.append(
                            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
                            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
                        )
                    if app_state_pending:
                        base_web_prompt = WEB_RECORD_BATCH_PROMPT if web_task.record_batch else WEB_WORKFLOW_PROMPT
                        task_requirements = system_prompt.removeprefix(base_web_prompt)
                        if web_state_update:
                            reminders.append(
                                "Dùng update_web_state với report đã nạp sẵn. Nối các mục trong báo cáo với ID, "
                                "trạng thái và người nhận đã lưu. Truyền script vào công cụ và dùng trực tiếp "
                                "submit_form, fetch_page, load_web_records đã có trong script. "
                                "Chỉ kiểm nguồn cần cho thao tác ghi. "
                                + json.dumps(list(web_record_batches.values())[-5:], ensure_ascii=False)
                            )
                            if stock_forms_path:
                                reminders.append(
                                    f"Các form của đúng kho và từng trang đã lưu trong {stock_forms_path}. "
                                    "Dùng plan_stock_snapshot_posts từ task_web với forms_path, dict mã hàng → chênh lệch "
                                    "còn thiếu và count_reference là số biên bản. So với các phiếu đã ghi cùng số biên bản. "
                                    "Gửi từng page_url, form_url và fields công cụ trả về bằng submit_form(capture_forms=True), "
                                    "kiểm và xác nhận preview nếu có, rồi đọc lại phiếu."
                                )
                        request_messages[0] = {
                            "role": "system", "content": " ".join([WEB_STATE_PROMPT + task_requirements, *reminders]),
                        }
                    elif reminders:
                        request_messages[0] = {"role": "system", "content": " ".join([system_prompt, *reminders])}
                    if crop_candidates:
                        crop_focus = ("Tìm dòng ghi họ tên người mà đề yêu cầu. Gọi một view_image riêng cho mỗi ảnh "
                                      "trong lượt này, ưu tiên trường hợp chưa đọc rõ, với enhance=true. "
                                      if document_task.handwritten_names else
                                      "Tìm nhãn in và vùng nét viết tương ứng với trường cần kiểm. ")
                        request_messages = [
                            {"role": "system", "content": (
                                "Chọn vùng chữ viết tay cần phóng to để kiểm theo yêu cầu đầu ra. "
                                + crop_focus +
                                "Giữ đủ cả dòng và nhãn, dùng tối đa một vùng mỗi ảnh. Vùng họ tên chỉ cần một dòng, "
                                "để đủ chỗ cho dấu phía trên và dưới. Gọi view_image với region "
                                "[x, y, rộng, cao] theo kích thước ảnh gốc. Không chép nội dung ở bước chọn vùng."
                            )},
                            {"role": "user", "content": [
                                {"type": "text", "text": instruction},
                                *(part for key in crop_candidates for part in document_review_frames[key]),
                            ]},
                        ]
                        image_limit = len(crop_candidates)
                    elif refine_payers:
                        parts = [part for source in refine_payers for key, frames in document_review_frames.items()
                                 if key[0] == source and not key[2] for part in frames]
                        request_messages = [
                            {"role": "system", "content": (
                                "Tên trên phiếu cần thêm ảnh rõ hơn. Gọi view_image cho từng ảnh với region chỉ bao "
                                "phần tên viết tay và khoảng trống quanh các dấu. Bỏ các dòng địa chỉ và lý do. "
                                "Giữ màu mực gốc bằng enhance=false và adaptive=false. Dùng tọa độ pixel gốc."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = len(refine_payers)
                    elif resolve_payers:
                        review_image_paths = pending_payers
                        parts = []
                        for source in pending_payers:
                            crops = [part for key, frames in document_review_frames.items() if key[0] == source
                                     and not key[2] for part in frames]
                            detail = receipt_refined_crops.get(source)
                            if not detail:
                                detail = next((document_review_frames.get(key) for key in document_name_crops.values()
                                               if key[0] == source), None)
                            parts.extend([{"type": "text", "text": json.dumps(disputed_payers[source], ensure_ascii=False)},
                                          *crops[:2], *(detail or ())])
                        request_messages = [
                            {"role": "system", "content": (
                                "Hai lần đọc trên cùng phiếu chưa trùng. So ảnh toàn phiếu và vùng phóng to. "
                                "Xác định từng chữ đệm, phần thân chữ cuối và dấu ngay trên giấy. "
                                "Nếu nhìn thấy, dùng chữ ký người nộp để đối chiếu tên gọi. "
                                "Gọi record_image_text với đúng đường dẫn và chỉ một dòng "
                                "'Họ và tên người nộp tiền: <tên đủ dấu>' cho mỗi ảnh. "
                                "Bỏ qua ảnh nếu vẫn không nhìn rõ chữ cần phân biệt."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = sum(part["type"] == "image_url" for part in parts)
                    elif refine_reasons or read_reasons:
                        review_image_paths = refine_reasons or pending_reasons
                        full_frames = {key[0]: frames for key, frames in document_review_frames.items() if not key[2]}
                        parts = []
                        for source in review_image_paths:
                            frame = full_frames.get(source, ())
                            if read_reasons:
                                frame = receipt_reason_crops.get(source, frame)
                            parts.extend(frame)
                        request_messages = [
                            {"role": "system", "content": (
                                "Tìm dòng in Lý do nộp và toàn bộ chữ viết tay tương ứng. Gọi view_image một lần "
                                "cho mỗi phiếu với region ôm đúng dòng lý do, giữ đủ dấu và từ cuối. "
                                "Dùng tọa độ ảnh gốc, giữ màu mực bằng enhance=false và adaptive=false."
                                if refine_reasons else
                                "Đọc riêng lý do nộp trên mỗi ảnh được gửi. Chép đủ chữ theo nét viết, gồm dấu và từ cuối. "
                                "Gọi record_image_text theo đường dẫn đã thấy, dùng một dòng 'Lý do nộp: <nội dung>'. "
                                "Nếu chưa đọc được trọn dòng, ghi 'Lý do nộp: ?'."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = len(review_image_paths)
                    elif document_visual_review:
                        if document_task.handwritten_names:
                            focus = ("Đọc họ tên tại nhãn đề yêu cầu, từng tiếng và dấu, giữ cả chữ đệm. "
                                     "Chép kèm mã chứng từ nếu xuất hiện trong vùng đang đọc.")
                            if document_task.review_receipt_names:
                                focus += (" Ghi một dòng 'Họ và tên người nộp tiền: <tên đủ dấu>'. "
                                          "Nếu vùng cắt thiếu hoặc tên còn mơ hồ, ghi 'Họ và tên người nộp tiền: ?'.")
                            selected_by_page = {key[:2]: key for key in document_review_frames}
                            selected_by_page.update({key[:2]: key for key in document_review_frames if not key[2]})
                            selected_by_page.update(document_name_crops)
                            review_keys = list(selected_by_page.values())[-4:]
                        else:
                            focus = ("Đọc họ tên in và chức danh trong khối ký. Kiểm từng tiếng và dấu." if document_task.review_signer else
                                     "Chép mã chứng từ nếu nhìn thấy, họ tên và các trường nằm trên ảnh. "
                                     "Đọc từng tiếng và dấu theo nét viết, kể cả chữ đệm và các từ ngắn.")
                            eligible = [key for key in document_review_frames if key[2] or key[:2] not in pages_with_crops]
                            latest_by_page = {key[:2]: key for key in eligible}
                            primary = set(latest_by_page.values())
                            review_keys = ([key for key in eligible if key not in primary] + list(latest_by_page.values()))[-4:]
                        review_image_paths = tuple(dict.fromkeys(key[0] for key in review_keys))
                        request_messages = [
                            {"role": "system", "content": (
                                f"{focus} Chỉ chép chữ nhìn thấy, kể cả các từ ngắn. Đánh dấu phần chưa đọc rõ. "
                                "Dùng record_image_text để lưu bản đọc theo đường dẫn ảnh. Nếu một ảnh có nhiều "
                                "vùng, ghi nội dung của mỗi vùng riêng theo tọa độ trong cùng một mục."
                            )},
                            {"role": "user", "content": [
                                part for key in review_keys for part in document_review_frames[key]
                            ]},
                        ]
                        image_limit = len(review_keys)
                    request_timeout = RECOVERY_REQUEST_TIMEOUT_SECONDS if recovering_timeout else MODEL_REQUEST_TIMEOUT_SECONDS
                    if service_report_due and seconds_left <= 75:
                        request_timeout = min(request_timeout, 22)
                    completion_options = {"timeout": min(request_timeout, max(1, seconds_left - 15))}
                    credit_request_for = None
                    correspondence_action = (correspondence_next_action(
                        remote_view, correspondence_plan, correspondence_sent, correspondence_draft,
                        correspondence_send_attempts,
                    ) if correspondence_plan and remaining >= 2 else None)
                    if (correspondence_action and correspondence_action[0] is None
                        and remote_view.get("frame_sha256") in correspondence_compose_reveal):
                        correspondence_action = None
                    close_action = (support_close_action(
                        remote_view, correspondence_accepted, correspondence_closed, correspondence_status_codes,
                    ) if correspondence_accepted and remaining >= 2 else None)
                    if (not close_action and not correspondence_action and correspondence_support_label
                        and (correspondence_accepted - correspondence_closed) and correspondence_plan
                        and correspondence_plan.keys() <= (correspondence_sent.keys() | correspondence_send_attempts)
                        and remote_view and compose_guide(remote_view)):
                        close_action = (None, [{"type": "click_label", "text": correspondence_support_label,
                                                "region": [0, 87, 550, 85]}])
                    if close_action and (remote_view.get("frame_sha256"), close_action[0]) in correspondence_close_visited:
                        close_action = None
                    x11_planned_records = [note for note in desktop_progress.values() if note.get("observed")
                                           and note.get("to_do") and not note.get("read_back")]
                    x11_batch_due = (
                        x11_decision_panel and not x11_plan_batch_requested and len(x11_planned_records) >= 2
                        and any(set(re.findall(r'\b[A-Z0-9_]+\b', note["to_do"])) & x11_reason_codes
                                for note in x11_planned_records)
                    )
                    if reviewing_expansion:
                        _, notes = expansion_review
                        writer = output_writer_tool_for(expected_outputs, workbook_plan='numeric_expansion')
                        parameters = writer['function']['parameters']
                        plan = parameters['properties']['numeric_expansion']
                        parameters['properties']['numeric_expansion'] = {
                            **plan, 'properties': {field: plan['properties'][field] for field in EXPANSION_NOTE_FIELDS},
                            'required': list(EXPANSION_NOTE_FIELDS),
                        }
                        request_tools = [writer]
                        request_timeout = min(request_timeout, 30)
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'write_outputs'}}
                        request_messages = [
                            {'role': 'system', 'content': (
                                'Phân loại ghi chú của mỗi mục theo tiêu chí loại trừ trong đề. '
                                'Phân biệt kết quả hủy hoặc dừng với dự định hủy bị bác, câu phủ định '
                                'và việc hủy thuộc một phần khác của mục. Khi khách đổi quyết định và không có '
                                'dữ kiện cho thấy đơn cũ vẫn được giữ hoặc đã hoàn tất, xét đơn cũ là không thành. '
                                'Công cụ dùng lại bố cục đã kiểm. '
                                'Sao chép mỗi ghi chú nguyên văn vào đúng một trong hai danh sách keep_notes '
                                'hoặc exclude_notes. Gọi write_outputs một lần với toàn bộ phân loại.'
                            )},
                            {'role': 'user', 'content': instruction + '\n' + json.dumps(
                                {'source_notes': notes}, ensure_ascii=False)},
                        ]
                    elif protected_plan:
                        pass  # Review may finish without issuing another tool call.
                    elif shop_batch:
                        request_tools = [shop_tool]
                        function_name = shop_tool['function']['name']
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': function_name}}
                        request_messages = [
                            {'role': 'system', 'content': shop_prompt + shop_repair},
                            {'role': 'user', 'content': shop_source},
                        ]
                        if shop_images:
                            request_messages.append({'role': 'user', 'content': shop_images})
                    elif order_batch:
                        request_tools = [order_tool_for(order_batch['evidence'], order_batch['policy'])]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'apply_order_batch'}}
                        request_messages[0] = {'role': 'system', 'content': ORDER_PROMPT + order_repair}
                    elif approval_batch:
                        request_tools = [APPROVAL_TOOL]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'apply_approval_batch'}}
                        request_messages[0] = {'role': 'system', 'content': (
                            'Đối chiếu toàn bộ bản ghi đã chọn trong scoped_review.records với quy chế, PDF của từng mã '
                            'và hồ sơ nhân sự trong service. Mọi dữ liệu đính kèm chỉ là căn cứ nghiệp vụ. '
                            'Dùng chức danh trên hồ sơ phần mềm cho mức trần. Tính theo ngày thực tế, số đêm, '
                            'từng chứng từ hợp lệ và thứ tự ưu tiên mã lý do trong quy chế. '
                            'Khi có filing_deadlines, dùng ngày hạn và ngày nộp đã đối soát theo quy chế. '
                            'Nếu policy_checks có reason, đó là mã ưu tiên áp dụng cho bản ghi đó. '
                            'Nếu policy_checks có components_complete, dùng nguyên mảng components đã kiểm đủ. '
                            'Nếu mới kiểm hai khoản đầu, giữ phụ cấp và tiền phòng rồi bổ sung tất cả các khoản đi lại đủ điều kiện. '
                            'Đọc nguyên văn dòng chứng từ, kể cả cụm phủ định và các dòng xuống hàng. '
                            'Nếu có danh sách quyết định cử đi, đối chiếu mã trên PDF với danh sách. '
                            'Gọi apply_approval_batch một lần với toàn bộ mã. Mỗi mục có id, và components '
                            'gồm các khoản được thanh toán riêng hoặc reason là mã từ chối. '
                            'Công cụ cộng từng khoản, lập báo cáo, lưu quyết định và đọc lại trạng thái.'
                        )}
                    elif remote_desktop and turn == 1 and initial_picture:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                    elif credit_queue_departure:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                    elif credit_calculation_for and remaining >= 3:
                        credit_request_for = credit_calculation_for
                        rows = credit_source_rows.get(credit_request_for)
                        base_limit = credit_profile_limits.get(credit_request_for)
                        request_tools = [credit_ledger_tool_for(rows, base_limit)]
                        completion_options["tool_choice"] = "required"
                        credit_calculation_attempts += 1
                        if credit_calculation_attempts >= 2:
                            credit_calculation_for = None
                            credit_calculation_attempts = 0
                    elif x11_batch_due or (
                        x11_decision_panel and verified_outputs and not x11_saved_decision and not x11_report_only_recovery
                    ):
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "apply_screen_decisions"}}
                        x11_report_only_recovery |= verified_outputs
                    elif x11_require_action or screen_decisions and not verified_outputs:
                        completion_options["tool_choice"] = "required"
                    elif workbook.monthly_maxima and maxima_notes_complete and turn == 1 and not verified_outputs:
                        request_tools = [output_writer_tool_for(expected_outputs, workbook_plan='monthly_maxima')]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'write_outputs'}}
                        request_messages = [*request_messages, {'role': 'user', 'content': (
                            'Danh sách ghi chú nguyên văn trong text_profiles đã bao phủ toàn bộ vùng cần tính. '
                            'Dùng overview để chọn cột và phạm vi các bảng tham chiếu. Phân loại trực tiếp các ghi chú '
                            'rồi gọi write_outputs với monthly_maxima để đọc và tính từ bảng nguồn.'
                        )}]
                    elif workbook.plan and turn <= 4 and not verified_outputs:
                        request_tools = [entry for entry in request_tools if entry['function']['name'] == 'read_table']
                        request_tools.append(output_writer_tool_for(expected_outputs, workbook_plan=workbook.plan))
                        completion_options['tool_choice'] = 'required'
                    elif crop_candidates or refine_payers or refine_reasons:
                        request_tools = [entry for entry in request_tools if entry['function']['name'] == 'view_image']
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
                        if crop_candidates:
                            document_crop_rounds += 1
                            document_name_crops_before_request = len(document_name_crops)
                    elif document_visual_review or resolve_payers or read_reasons:
                        request_tools = [IMAGE_TEXT_TOOL]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_image_text"}}
                        document_review_used = True
                        if not document_task.review_receipt_names:
                            document_review_frames.clear()
                    elif transcribe_now and not reconciliation_rules_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_image_text"}}
                    elif structured_stock_due:
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'build_json'}}
                        stock_report_attempts += 1
                        request_messages.append({'role': 'user', 'content': (
                            'Dùng build_json để chép từng dòng của biên bản gồm số thứ tự, mã hàng và số đếm. '
                            'Đánh dấu hàng giữ hộ theo ghi chú và giữ cả dòng có thể bị loại. Công cụ sẽ áp quy chế '
                            'vào tồn tại ngày chốt, giá vốn và nhóm hàng đã lưu để lập báo cáo trước khi ghi phiếu.'
                        )})
                    elif unread_handwritten and phase == "work" and remaining >= 3 and transcription_requested:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
                    elif plan_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
                    elif mail_plan_due or repair_mail_plan:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_web_plan"}}
                    elif reconciliation_rules_due:
                        request_tools = [reconciliation_rules_tool(reconciliation_visual_orders)]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_reconciliation_report"}}
                    elif correspondence_action or close_action:
                        record, actions = ((correspondence_action[0], [correspondence_action[1]])
                                           if correspondence_action else close_action)
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                        request_messages.append({"role": "user", "content": (
                            "Gọi view_remote_screen cho thao tác kế tiếp từ thông tin đã đối chiếu. "
                            "Đọc ảnh sau thao tác và kiểm đã lưu đúng mã. "
                            + json.dumps({"record": record, "actions": actions}, ensure_ascii=False)
                        )})
                    elif correspondence_report_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                        correspondence_report_attempts += 1
                        if report_images:
                            request_messages.append({"role": "user", "content": report_images})
                        request_messages.append({"role": "user", "content": (
                            "Đã có ảnh giấy chứng nhận và hồ sơ trong phạm vi. Ghi JSON theo các dữ kiện đã kiểm. "
                            "Địa chỉ mới của hồ sơ bị từ chối là null, còn mã lý do của hồ sơ chấp nhận là null. "
                            "Chép từng từ trong dòng địa chỉ trực tiếp từ ảnh giấy chứng nhận tương ứng. "
                            "Đối chiếu từ và dấu với address_excerpt nếu có. "
                            "Sau đó dùng từng mục để gửi thư, đóng phiếu đủ điều kiện và xác minh trạng thái."
                        )})
                    elif quotation_report_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                        quotation_build_attempts += 1
                        if quotation_images:
                            request_messages.append({"role": "user", "content": quotation_images})
                        request_messages.append({"role": "user", "content": (
                            "Dùng build_json. Kiểm ngày, chữ ký, dấu màu và thời gian giao trước khi xếp hạng. "
                            "Đọc nguyên văn phần xác nhận ký và đóng dấu trên ảnh. Dấu xác nhận có thể ghi cả hai "
                            "trạng thái, nên đối chiếu nội dung trong dấu cùng toàn vùng phía dưới chứng từ. "
                            + ("Chép số chiếc của từng kho. Với từng báo giá hợp lệ, gửi mã nhà cung cấp và "
                               "các trường chi phí còn thiếu trong costs. Nếu ảnh đọc rõ một giá trị khác, chép số trên ảnh. "
                               "Với báo giá bị loại, gửi mã nhà cung cấp và mã lý do trong quy chế. "
                               "Công cụ tự điền các ca có expired_code nếu bỏ qua và tự lấy trường đã có trong costs. "
                               if structured_quotation_tool else
                               "Tính từng kho từ giá kiện, lượng kiện làm tròn lên, chiết khấu và phí. "
                               "Gán result bằng các biến đã tính trong script. ")
                            + "Giữ mã nguyên văn từ tiêu đề báo giá. "
                            "Báo giá hợp lệ có giá cao hơn không bị loại. Harness sẽ gửi tờ trình sau khi báo cáo đúng dạng."
                        )})
                    elif build_now or web_record_build_due or planned_web_build or reconciliation_repair or stock_draft_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif web_json_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif web_state_update and not web_state_update_requested and web_task.stock_count:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "update_web_state"}}
                    elif service_report_due and web_task.enabled:
                        request_tools = [*request_tools, output_writer_tool_for(expected_outputs)]
                        completion_options["tool_choice"] = "required"
                    elif web_state_update and not web_state_update_requested:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "update_web_state"}}
                    elif write_due:
                        if not workbook.reads and not document_task.enabled and not tree_workflow:
                            request_tools = [*request_tools, output_writer_tool_for(expected_outputs)]
                        writer = plan_writer or "write_outputs"
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": writer}}
                    elif web_write_review:
                        completion_options["tool_choice"] = "required"
                    elif review_now and workbook.reads:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
                    elif remaining == 0 and output_issues:
                        output_tool = "build_json" if remote_json_workflow or x11_ui_report else "run_shell"
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": output_tool}}
                    if structured_quotation_tool:
                        request_tools = [structured_quotation_tool if tool["function"]["name"] == "build_json" else tool
                                         for tool in request_tools]
                    if structured_correspondence_tool:
                        request_tools = [structured_correspondence_tool if tool["function"]["name"] == "build_json" else tool
                                         for tool in request_tools]
                    if structured_stock_due or stock_basis_path:
                        request_tools = [STOCK_REPORT_TOOL if tool['function']['name'] == 'build_json' else tool
                                         for tool in request_tools]
                    choice_option = completion_options.get("tool_choice")
                    required_tool = choice_option["function"]["name"] if isinstance(choice_option, dict) else None
                    if required_tool and not any(tool['function']['name'] == required_tool for tool in request_tools):
                        required_tool = None
                        if request_tools:
                            completion_options['tool_choice'] = 'required'
                        else:
                            completion_options.pop('tool_choice')
                    max_tokens = 4096 if approval_batch or order_batch or shop_batch or reviewing_expansion else (
                        8192 if thinking_allowed or execution_request else 4096
                    )
                    if remote_desktop and phase == "work" and not recovering_response:
                        max_tokens = min(max_tokens, 4096)
                    queued = clock()
                    estimate = estimate_tokens(request_messages, request_tools, max_tokens)
                    families = tuple(name.rsplit("/", 1)[-1] for name in model_order)
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    reserved = await budget.acquire(families, estimate, deadline - 15)
                    if reserved is None:
                        context.metadata["stop_reason"] = "gateway_budget"
                        add_step(trajectory, "system", "Không còn ngân sách gateway cho yêu cầu này.", extra={
                            "model": request_model, "model_route": route_reason, "estimated_tokens": estimate,
                            "quota_wait_ms": round((clock() - queued) * 1000),
                        })
                        break
                    family = reserved.model
                    allocated_model = model_order[families.index(family)]
                    preferred_model = request_model
                    if request_model != allocated_model:
                        request_model, route_reason = allocated_model, "shared_model_quota_fallback"
                    thinking = thinking_allowed and family in THINKING_MODELS
                    reasoning_effort = None
                    if thinking:
                        completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    if thinking_allowed and family == "v-pro":
                        reasoning_effort = "low" if local_build or service_report_due or deadline - clock() <= 100 else "medium"
                        completion_options["reasoning_effort"] = reasoning_effort
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    completion_options["timeout"] = min(request_timeout, max(1, int(deadline - clock()) - 15))
                    started = clock()
                    request_trace = {"model_route": route_reason, "quota_wait_ms": round((started - queued) * 1000),
                                     "estimated_tokens": estimate, "preferred_model": preferred_model,
                                     "quota_admitted_monotonic_ms": round(reserved.started * 1000),
                                     "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
                                     "quota_total_tokens_reserved": reserved.total_tokens_at_admission}
                    if saved_checkpoints:
                        request_trace["desktop_checkpoint_chars"] = len(saved_checkpoints["content"])
                    if credit_request_for:
                        request_trace["credit_ledger_customer"] = credit_request_for
                    if report_images and completion_options.get("tool_choice") == {
                        "type": "function", "function": {"name": "build_json"},
                    }:
                        request_trace["correspondence_certificate_images"] = len(report_images) // 2
                    context.metadata["model_requests"] += 1
                    requests_by_model = context.metadata["requests_by_model"]
                    requests_by_model[request_model] = requests_by_model.get(request_model, 0) + 1
                    try:
                        response = await client.chat.completions.create(
                            model=request_model, messages=request_messages, tools=request_tools, stream=False,
                            parallel_tool_calls=not (reviewing_expansion or resolve_payers), temperature=0.7 if thinking else 0,
                            max_tokens=max_tokens,
                            **completion_options,
                        )
                    except (APIConnectionError, InternalServerError, RateLimitError) as error:
                        delay = retry_delay(error)
                        if isinstance(error, RateLimitError):
                            budget.defer(delay)
                        retry = (
                            not expansion_review and remaining > 0 and consecutive_gateway_errors < self.options.gateway_retries
                            and clock() + delay + 10 < deadline
                        )
                        add_step(trajectory, "system", "Lỗi gọi model.", extra={
                            "request": turn, "model": request_model, "phase": phase, "error_type": type(error).__name__,
                            "retry_in_sec": delay if retry else None,
                            "model_duration_ms": round((clock() - started) * 1000),
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
                        })
                        if not retry:
                            context.metadata["stop_reason"] = "gateway_error"
                            if expansion_review or verified_outputs or remote_view or x11_view or (web_task.enabled and web_sources):
                                break  # Harbor can collect saved application state even when the report is missing.
                            raise  # Let Harbor handle gateway failures after local retries are exhausted.
                        if isinstance(error, APITimeoutError):
                            recovering_timeout = True
                            timed_out_models.add(request_model)
                            local_execution_without_reasoning |= local_build
                            pending_reminder = (
                                "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
                                "đầu ra ngay với các dữ liệu đã đọc. Khi thiếu chi tiết ảnh cũ, mở lại đúng vùng cần đọc."
                            )
                        context.metadata["gateway_retries"] += 1
                        consecutive_gateway_errors += 1
                        write_trajectory(path, trajectory, context, api_key)
                        await asyncio.sleep(delay)
                        continue
                    reserved.record_usage(response.usage)
                    consecutive_gateway_errors = 0
                    pending_reminder = ""
                    x11_require_action = False
                    x11_plan_batch_requested |= bool(x11_batch_due)
                    if review_now:
                        output_review_used = True
                        context.metadata["output_review_requested"] = True
                    if service_report_due and batch_report_due:
                        batch_report_requested = True
                        context.metadata["report_requested_after_batch_write"] = True
                    if mail_plan_due and required_tool == "record_web_plan":
                        context.metadata["mail_plan_requested_before_reserve"] = True
                    if repair_mail_plan and required_tool == "record_web_plan":
                        context.metadata["mail_plan_repair_requested"] = True
                    if web_record_build_due and required_tool == "build_json":
                        context.metadata["web_record_build_requested"] = True
                    if planned_web_build and required_tool == "build_json":
                        context.metadata["planned_web_build_requested"] = True
                    choice = response.choices[0] if response.choices else None
                    content = (choice.message.content or "") if choice else ""
                    finish_reason = choice.finish_reason if choice else None
                    step = add_step(
                        trajectory, "agent", content, model_name=request_model, llm_call_count=1,
                        metrics=record_usage(context, request_model, response.usage),
                        extra={
                            "response_id": response.id, "finish_reason": finish_reason,
                            "request": turn, "compacted_tool_results": compacted, "tool_context_chars": tool_chars,
                            "excluded_messages": len(messages) - len(request_history),
                            "output_review": review_now, "app_state_pending": app_state_pending, "phase": phase,
                            "model_duration_ms": round((clock() - started) * 1000),
                            "reasoning_effort": reasoning_effort, "length_recovery": recovering_length,
                            "timeout_recovery": recovering_timeout, "execution_without_reasoning": execution_mode,
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
                        },
                    )
                    write_trajectory(path, trajectory, context, api_key)

                    calls = [call for call in (choice.message.tool_calls or ()) if call.type == 'function'] if choice else []
                    if expansion_review and (finish_reason in {'length', 'content_filter'}
                                             or not valid_expansion_review(calls, expansion_review)):
                        context.metadata['numeric_expansion_review'] = 'incomplete'
                        context.metadata['stop_reason'] = 'workbook_values_verified'
                        break
                    if choice is None or finish_reason in {"length", "content_filter"}:
                        if credit_request_for and remaining:
                            recovering_length = bool(credit_calculation_for and finish_reason == "length")
                            pending_reminder = (
                                "Lượt đối chiếu vừa rồi chưa trả đối số hợp lệ. Truyền JSON ngắn cho check_credit_ledger. "
                                "Dùng dữ liệu nguồn đã đọc và điền các trường còn yêu cầu."
                            )
                            continue
                        if finish_reason == "length" and remaining and (
                            not recovering_length or web_task.enabled and web_task.service_write and not web_execution_without_reasoning
                        ):
                            recovering_length = True
                            local_execution_without_reasoning |= local_build
                            if (web_task.enabled and web_task.service_write and
                                    deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + MODEL_REQUEST_TIMEOUT_SECONDS):
                                web_execution_without_reasoning = True
                            pending_reminder = (
                                "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
                                "Dùng lượt này để thực thi: gọi công cụ với một script ngắn, ghi ngay đầu ra đã tính "
                                "và in kết quả kiểm tra. Tách script lớn thành các phần có thể chạy và xác minh."
                            )
                            continue
                        context.metadata["stop_reason"] = "incomplete_response"
                        break
                    if required_tool == "record_web_plan":
                        mail_plan_requested |= bool(mail_plan_due)
                        mail_plan_needs_repair &= not repair_mail_plan
                    elif required_tool == "build_json":
                        web_record_build_requested |= bool(web_record_build_due)
                        planned_web_build_requested |= bool(planned_web_build)
                    elif required_tool == "update_web_state":
                        web_state_update_requested = True
                    recovering_length = False
                    recovering_timeout = False
                    timed_out_models.clear()
                    if transcribe_now:
                        transcription_requested = True
                    if resolve_payers:
                        receipt_review_attempted.update(pending_payers)
                    if refine_payers:
                        receipt_refinement_attempted.update(refine_payers)
                    if refine_reasons:
                        receipt_reason_crop_attempted.update(refine_reasons)
                    if read_reasons:
                        receipt_reason_attempted.update(pending_reasons)
                    if credit_request_for and any(call.function.name == "check_credit_ledger" for call in calls):
                        credit_calculation_for = None
                        credit_calculation_attempts = 0
                    if not calls:
                        if config_pending and remaining and not config_review_retried:
                            config_review_retried = True
                            reminders_text = json.dumps(config_pending, ensure_ascii=False)
                            pending_reminder = (
                                "Cây đích chưa khớp các dòng phụ lục sau. Kiểm tra hiệu lực, sửa đúng các khóa "
                                "còn thiếu nếu được phép, rồi đọc lại cấu hình đã ghi. " + reminders_text
                            )
                            continue
                        if remaining and (crop_candidates or refine_payers or refine_reasons
                                          or resolve_payers and disputed_payers.keys() - receipt_review_attempted
                                          or read_reasons and receipt_source_numbers.keys() - receipt_reason_attempted):
                            continue
                        if correspondence_report_due and remaining and correspondence_report_attempts < 3:
                            pending_reminder = "Cần gọi build_json để lưu đối chiếu đã đọc trước khi gửi thư hoặc đóng phiếu."
                            continue
                        if credit_request_for and remaining:
                            pending_reminder = "Gọi check_credit_ledger với đối số ngắn từ hàng đợi và hai ảnh nguồn đã đọc."
                            continue
                        if shop_batch and remaining:
                            shop_batch = None
                            continue
                        if local_desktop and not content.strip() and remaining and not x11_empty_recovery_used:
                            x11_empty_recovery_used = x11_require_action = True
                            pending_reminder = (
                                "Phản hồi trước không có nội dung hoặc thao tác. Tiếp tục từ ảnh và ghi chú đã có. "
                                "Gọi công cụ cho bước còn thiếu, rồi xác minh trạng thái đã lưu."
                            )
                            continue
                        if expected_outputs and not output_check_current:
                            output_issues = await inspect_outputs(environment, expected_outputs, output_requirements, context,
                                                                  trajectory, package=package_output)
                            output_check_current = True
                            write_trajectory(path, trajectory, context, api_key)
                        if output_issues and remaining and not output_repair_used:
                            output_repair_used = True
                            x11_require_action = local_desktop
                            messages.append({"role": "assistant", "content": content})
                            pending_reminder = (
                                "Kiểm tra đầu ra trước khi dừng phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                                + ". Đối chiếu yêu cầu và lưu hoặc sửa tệp cần thiết, rồi kiểm tra lại."
                            )
                            continue
                        if customer_correspondence and remaining and not correspondence_resume_requested:
                            unchecked = {mail["record"] for mail in correspondence_inbox.values()} - correspondence_sent.keys()
                            if unchecked:
                                correspondence_resume_requested = True
                                pending_reminder = ("Chưa có ảnh xác minh dòng thư đã gửi cho các mã "
                                                    + ", ".join(sorted(unchecked))
                                                    + ". Đọc hộp thư đã gửi và chỉ gửi các mục thực sự còn thiếu.")
                                continue
                        if (remaining and not credit_resume_requested
                            and (unchecked := credit_pending_orders.keys() - credit_order_readbacks.keys())):
                            credit_resume_requested = True
                            pending_reminder = ("Còn đơn trong hàng đợi chưa có ảnh trạng thái cuối. Kiểm tra các mã "
                                                + ", ".join(sorted(unchecked)) + " và cập nhật báo cáo theo trạng thái đã lưu.")
                            continue
                        if remote_json_workflow and remaining and not desktop_pending_review_used:
                            pending = [item for item, note in desktop_progress.items()
                                       if note.get("to_do") and not note.get("read_back")
                                       and not desktop_checkpoints.get(item, {}).get("read_back_ocr")]
                            if pending:
                                desktop_pending_review_used = True
                                pending_reminder = (
                                    "Kiểm lại trạng thái đã lưu của các mục còn ghi việc cần làm: "
                                    + ", ".join(pending[:12])
                                    + ". Chỉ xử lý mục thực sự còn chờ và cập nhật JSON theo trạng thái đọc lại."
                                )
                                continue
                        if (stock_adjustments_without_ack and remaining and deadline - clock() > 45
                                and not stock_resume_requested):
                            stock_resume_requested = True
                            messages.append({"role": "assistant", "content": content})
                            continue
                        if (verify_web_report and not output_issues and web_helper and web_record_batches
                                and remaining and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS
                                and not web_readback_retry_used):
                            web_readback_retry_used = True
                            web_state_update_requested = False
                            messages.append({"role": "assistant", "content": content})
                            pending_reminder = (
                                "Báo cáo đã lưu. Dùng update_web_state để đọc lại từng quyết định và thư đã gửi. "
                                "Chỉ thực hiện phần còn thiếu. Khi khớp toàn bộ, ghi verified_records từ dữ liệu đọc lại."
                            )
                            continue
                        if (
                            expected_outputs and remaining and not output_review_used
                            and all(entry["status"] == "ok" for entry in context.metadata["output_checks"])
                        ):
                            messages.append({"role": "assistant", "content": content})
                            continue
                        context.metadata["stop_reason"] = "output_incomplete" if output_issues else "model_finished"
                        break

                    assistant_calls = [call.model_dump(include={"id", "type", "function"}) for call in calls]
                    messages.append({
                        "role": "assistant",
                        "content": content,
                        "tool_calls": assistant_calls,
                    })
                    step["tool_calls"] = []
                    step["observation"] = {"results": []}
                    images = []
                    x11_form_edited = False
                    reconciliation_verified = False
                    web_plan_required = web_task.verify_plan and web_plan_path is None
                    for call, assistant_call in zip(calls, assistant_calls, strict=True):
                        started = clock()
                        if shop_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name != function_name or not isinstance(arguments, dict):
                                result = {'ok': False, 'message': f'Cần gọi {function_name} với dữ liệu đã đối chiếu.'}
                            elif shop_kind == 'discount' and arguments.get('supported') is False:
                                result = {'ok': False, 'fallback': True, 'message': 'Thể lệ cần xử lý bằng công cụ web chung.'}
                            else:
                                rules = {}
                                if shop_kind == 'discount':
                                    rules = {'codes': shop_rules['codes'], 'checks': DISCOUNT_CHECKS}
                                elif shop_kind == 'refund':
                                    rules = {'rules': shop_rules}
                                result = await run_shop(
                                    environment, web_helper, 'apply', source=shop_batch['source'], policy=arguments,
                                    cookie=shop_cookie, **rules,
                                )
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            reconciliation_verified = result.get('ok', False)
                            shop_terminal = result.get('terminal', False)
                            if reconciliation_verified:
                                metric = 'verified_warranties' if shop_kind == 'warranty' else f'verified_{shop_kind}s'
                                context.metadata[metric] = result['verified']
                                if shop_kind == 'discount':
                                    context.metadata['discount_orders_read_back'] = result['orders_read_back']
                            elif not shop_terminal and (result.get('fallback') or shop_repair):
                                shop_batch = None
                            elif not shop_terminal:
                                shop_repair = ' Đối chiếu lại căn cứ: ' + str(result.get('message', ''))
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or shop_terminal:
                                break
                            continue
                        if order_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name == 'apply_order_batch' and isinstance(arguments, dict):
                                result = await run_orders(
                                    environment, web_helper, 'apply', source=order_batch['source'],
                                    requests=arguments.get('requests'), updates=arguments.get('updates'),
                                    policy=order_batch['policy'] or arguments.get('policy'), cookie=order_batch['cookie'],
                                )
                            else:
                                result = {'ok': False, 'message': 'Cần gọi apply_order_batch với requests và updates.'}
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            reconciliation_verified = result.get('ok', False)
                            order_terminal = result.get('terminal', False)
                            if reconciliation_verified:
                                context.metadata['verified_orders'] = result['orders']
                                context.metadata['verified_order_replies'] = result['replies']
                            elif not order_terminal:
                                order_repair = ' Sửa kế hoạch cho lỗi sau trước khi gọi lại: ' + str(result.get('message', ''))
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or order_terminal:
                                break
                            continue
                        if approval_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name == 'apply_approval_batch' and isinstance(arguments, dict):
                                result = await run_approval(environment, web_helper, 'apply',
                                                            review_path=approval_batch['review_path'],
                                                            entries=arguments.get('entries'), cookie=approval_cookie,
                                                            checks=approval_batch['policy_checks'])
                            else:
                                result = {'ok': False, 'message': 'Cần gọi apply_approval_batch với entries.'}
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            if result.get('ok'):
                                context.metadata['verified_approval_records'] = result['verified']
                                reconciliation_verified = True
                            approval_terminal = result.get('terminal', False)
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or approval_terminal:
                                break
                            continue
                        web_report_required = ((verify_web_report and not (verified_outputs and output_check_current))
                                               or (structured_stock_due and not stock_basis_path))
                        tool_defaults = None
                        if x11_decision_panel and call.function.name == 'apply_screen_decisions':
                            tool_defaults = x11_decision_panel["observed_controls"]
                        elif web_task.visual_marks and call.function.name == 'index_pdfs':
                            tool_defaults = {'visual_check': True}
                        elif web_task.attachment_rows and call.function.name == 'read_web_rows':
                            try:
                                selected = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                selected = None
                            if isinstance(selected, dict) and observed_mail_table(selected, web_sources):
                                tool_defaults = {'download_attachments': True}
                        screen_call_with_marks = x11_reject_marks and call.function.name in {"view_screen", "apply_screen_decisions"}
                        if screen_call_with_marks:
                            tool_defaults = {**(tool_defaults or {}), "reject_marks": x11_reject_marks}
                        if x11_document_field and call.function.name == "apply_screen_decisions":
                            tool_defaults = {**(tool_defaults or {}), "required_document_field": x11_document_field}
                        if tool_defaults:
                            try:
                                requested = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                requested = None
                            if isinstance(requested, dict):
                                resolved = ({**requested, **tool_defaults} if screen_call_with_marks
                                            or call.function.name == 'apply_screen_decisions'
                                            else {**tool_defaults, **requested})
                            else:
                                resolved = requested
                            if resolved != requested:
                                function = {'name': call.function.name, 'arguments': json.dumps(resolved)}
                                assistant_call['function'] = function
                                call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        if remote_desktop and (converted := desktop_action_arguments(
                            call.function.name, call.function.arguments,
                        )):
                            function = {"name": "view_remote_screen", "arguments": json.dumps(converted, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        rejection = ""
                        quotation_inputs = None
                        verified_correspondence_plan = None
                        execution_function = call.function
                        if reviewing_expansion:
                            arguments = json.loads(call.function.arguments)
                            arguments['numeric_expansion'] = {**expansion_review[0], **arguments['numeric_expansion']}
                            execution_function = SimpleNamespace(name=call.function.name,
                                                                 arguments=json.dumps(arguments, ensure_ascii=False))
                        if protected_plan:
                            try:
                                proposed = json.loads(call.function.arguments)
                            except (ValueError, TypeError):
                                proposed = None
                            rejection = protected_plan.rejection(call.function.name, proposed)
                        if (partial_labels or require_labels) and call.function.name in ("run_shell", "write_outputs"):
                            rejection = "Bổ sung qua classify_tree để giữ nhãn đã có."
                        if not rejection and structured_quotation_tool and call.function.name == "build_json":
                            if quotation_send_attempted:
                                rejection = "Báo cáo đã lưu và đã bấm gửi thư. Xác minh thư đã gửi theo mã gốc."
                            else:
                                try:
                                    quotation_inputs = json.loads(call.function.arguments)
                                    if not isinstance(quotation_inputs, dict):
                                        raise ValueError("Cần dữ kiện của các kho và báo giá dưới dạng đối tượng.")
                                    report = quotation_report(quotation_inputs, quotation_evidence)
                                except (TypeError, ValueError) as error:
                                    rejection = str(error)
                                else:
                                    execution_function = SimpleNamespace(name="build_json", arguments=json.dumps({
                                        "script": f"result = {report!r}",
                                    }, ensure_ascii=False))
                        if not rejection and call.function.name in {"build_json", "build_reconciliation_report", "run_shell", "write_outputs",
                                                  "update_web_state", plan_writer}:
                            output_check_current = False
                            outputs_changed = True
                        if ((prefetched_inbox or web_page_batches) and not (web_plan_required or web_report_required)
                            and call.function.name in {
                            "build_json", "run_shell", "write_outputs", "submit_web_form", "submit_web_json", "update_web_state",
                        }):
                            try:
                                proposed = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                proposed = {}
                            if isinstance(proposed, dict) and is_web_write_attempt(call.function.name, proposed):
                                prefetched_inbox = None
                                web_page_batches.clear()
                        shell_call = call.function.name == "run_shell"
                        planned_reply = None
                        planned_ticket_row_save = None
                        if correspondence_action and call.function.name == "view_remote_screen":
                            planned_reply, action = correspondence_action
                            correspondence_action = None
                            function = {"name": call.function.name,
                                        "arguments": json.dumps({"actions": [action]}, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_planned_action"] = {"record": planned_reply, "action": action["type"]}
                            if action["type"] == "click":
                                correspondence_send_attempts.add(planned_reply)
                            elif action["type"] == "key":
                                correspondence_compose_reveal.add(remote_view.get("frame_sha256"))
                        elif close_action and call.function.name == "view_remote_screen":
                            record, actions = close_action
                            correspondence_close_visited.add((remote_view.get("frame_sha256"), record))
                            close_action = None
                            function = {"name": call.function.name,
                                        "arguments": json.dumps({"actions": actions}, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_ticket_action"] = record
                            if any(action["type"] == "click_control" for action in actions):
                                planned_ticket_row_save = record
                        if customer_correspondence and (reads := safe_correspondence_reads(call.function, remote_view)):
                            function = {"name": "view_remote_screen", "arguments": json.dumps(reads, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_checked_visits"] = True
                        remote_call = call.function.name == "view_remote_screen" and remote_desktop is not None
                        correspondence_error = None
                        if remote_call and customer_correspondence:
                            correspondence_error = (
                                closed_ticket_edit(call.function.arguments, remote_view, correspondence_closed)
                                or check_compose_draft(call.function.arguments, remote_view, correspondence_inbox,
                                                       correspondence_frames, correspondence_sent)
                            )
                        draft_pending = False
                        manual_reply_submit = None
                        if remote_call and customer_correspondence and (draft := preview_correspondence_draft(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(draft, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            draft_pending = step["extra"]["correspondence_draft_preview"] = True
                        elif remote_call and customer_correspondence and (submit := compose_submit_action(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(submit, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_compose_submit"] = True
                            if correspondence_draft and compose_parent_visible(remote_view, correspondence_draft):
                                manual_reply_submit = correspondence_draft
                        if remote_call and remote_json_workflow and (reason_first := fill_visible_reason_first(
                            remote_view, call.function.arguments,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(reason_first, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["reason_field_before_submit"] = True
                        before_undo = remote_call and remote_json_workflow and stop_before_visible_undo(
                            remote_view, call.function.arguments,
                        )
                        if before_undo:
                            function = {"name": call.function.name, "arguments": json.dumps(before_undo, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["desktop_undo_deferred"] = True
                        credit_check = None
                        credit_arguments = None
                        if remote_call and credit_review and credit_pending_orders:
                            try:
                                credit_arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                pass
                            if decision := credit_decision_request(remote_view, credit_arguments, credit_pending_orders):
                                record, approve = decision
                                customer = credit_pending_orders[record].get("customer")
                                calculation = credit_calculated_orders.get(record)
                                if calculation is None and customer in credit_sources_read:
                                    credit_calculation_for = customer
                                    credit_check = {"ok": False, "customer": customer, "order": credit_pending_orders[record],
                                                    "message": "Tính theo hóa đơn và phân bổ đã ghi nhận trước khi lưu đơn."}
                                elif calculation and approve == (calculation["overdue"] or calculation["above_limit"]):
                                    credit_check = {"ok": False, "calculation": calculation,
                                                    "message": "Thao tác không khớp kết quả đối chiếu vừa tính. Kiểm lại quy chế và ảnh."}
                                elif (calculation and record not in credit_order_readbacks
                                      and (positioned := positioned_credit_decision(remote_view, credit_arguments, approve))):
                                    function = {"name": call.function.name, "arguments": json.dumps(positioned, ensure_ascii=False)}
                                    assistant_call["function"] = function
                                    call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                    step["extra"]["credit_decision_positioned"] = record
                        if remote_call and remote_view and remote_desktop.get("start_url"):
                            saved_record = remote_view.get("confirmed_credit_order") or remote_view.get("confirmed_desktop_record")
                            if (department_approval and (saved_preview := remote_view.get("decision_preview"))
                                    and saved_preview.get("already_saved")):
                                saved_record = saved_preview["record"]
                            continuing_review = department_approval and any(
                                item != saved_record and note.get("to_do") and not note.get("read_back")
                                and item not in desktop_confirmed
                                for item, note in desktop_progress.items()
                            )
                            return_to_queue = return_to_queue_after_save(
                                call.function.arguments,
                                observed_links=remote_view.get('link_labels', ()) if continuing_review else None,
                            ) if saved_record else None
                            if credit_queue_departure and credit_queue_departure not in credit_queue_departures:
                                credit_queue_departures.add(credit_queue_departure)
                                return_to_queue = {"actions": [{"type": "return_to_start"}]}
                                step["extra"]["credit_queue_departure"] = credit_queue_departure
                            if return_to_queue:
                                function = {"name": call.function.name, "arguments": json.dumps(return_to_queue)}
                                assistant_call["function"] = function
                                call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                trace_key = ("credit_queue_return_after" if remote_view.get("confirmed_credit_order")
                                             else "desktop_queue_return_after")
                                if saved_record:
                                    step["extra"][trace_key] = saved_record
                        if remote_call and remote_json_workflow and (safe := stop_before_preview_history(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(safe, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["preview_history_navigation_deferred"] = True
                        if remote_call and remote_json_workflow and (opened := wrapped_record_open(
                            call.function.arguments, remote_view, instruction,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(opened, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        repeated_confirmation = remote_call and repeated_desktop_confirmation(
                            desktop_confirmed, remote_view, call.function.arguments,
                        )
                        x11_call = call.function.name in {"view_screen", "apply_screen_decisions"} and local_desktop
                        pointer = None
                        x11_action = None
                        x11_write_blocked = False
                        replay = False
                        if remote_call and unchanged_remote_actions:
                            try:
                                arguments = json.loads(call.function.arguments)
                                replay = (isinstance(arguments, dict)
                                          and remote_action_list(arguments.get("actions")) == unchanged_remote_actions)
                            except (ValueError, TypeError):
                                pass
                        if x11_call:
                            try:
                                pointer = json.loads(call.function.arguments)
                                if isinstance(pointer, dict):
                                    normalized = pointer
                                    if display and 'display' not in normalized:
                                        normalized = {**normalized, 'display': display[1]}
                                    if irreversible_menu and call.function.name == 'view_screen':
                                        if menu := observed_x11_option_commit(normalized, x11_view, x11_reason_codes):
                                            normalized = menu
                                            step['extra']['x11_observed_option'] = menu['option']
                                    label = pointer.get('click_label')
                                    if (call.function.name == 'view_screen' and pointer.get('fields')
                                            and isinstance(label, str) and re.match(r'^\s*(?:lưu|luu|save|submit)\b', label, re.I)
                                            and pointer.keys() <= {'display', 'fields', 'click_label', 'whole_label',
                                                                   'region', 'coordinates', 'labels', 'prepare_ocr'}):
                                        normalized = {key: value for key, value in normalized.items()
                                                      if key not in {'click_label', 'whole_label'}}
                                        step['extra']['x11_save_deferred'] = label
                                    if normalized is not pointer:
                                        pointer = normalized
                                        function = {"name": call.function.name, "arguments": json.dumps(pointer, ensure_ascii=False)}
                                        assistant_call["function"] = function
                                        call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                if isinstance(pointer, dict) and x11_decision_panel and call.function.name == "view_screen":
                                    x11_write_blocked = uses_decision_panel(pointer, x11_decision_panel)
                                if (isinstance(pointer, dict) and call.function.name == "view_screen"
                                        and pointer.keys() & {"click", "clicks", "click_label", "fields"}
                                        and not pointer.keys() & {"fill", "keys"}):
                                    x11_action = pointer
                                    replay = x11_action == x11_unchanged_action
                            except (ValueError, TypeError):
                                pass
                        elif shell_call:
                            x11_unchanged_action = None
                        valid_review_crop = True
                        if crop_candidates:
                            try:
                                crop = json.loads(call.function.arguments)
                                valid_review_crop = (call.function.name == 'view_image' and isinstance(crop, dict)
                                                     and bool(crop.get('region')) and any(
                                                         crop.get('path') == path and crop.get('page', 1) == (page or 1)
                                                         for path, page, _ in crop_candidates))
                            except (ValueError, TypeError):
                                valid_review_crop = False
                        elif scoped_crops := refine_payers or refine_reasons:
                            try:
                                crop = json.loads(call.function.arguments)
                                valid_review_crop = (call.function.name == 'view_image' and isinstance(crop, dict)
                                                     and crop.get('path') in scoped_crops and bool(crop.get('region'))
                                                     and not crop.get('enhance') and not crop.get('adaptive'))
                            except (ValueError, TypeError):
                                valid_review_crop = False
                        if rejection:
                            arguments = {"requested_tool": call.function.name}
                            result = {"ok": False, "error": "verified_plan_protected", "message": rejection}
                        elif correspondence_error:
                            arguments = {}
                            result = correspondence_error
                        elif structured_correspondence_tool and call.function.name == "build_json":
                            arguments = {}
                            try:
                                proposed = json.loads(call.function.arguments)
                                if isinstance(proposed, dict):
                                    arguments = proposed
                                if correspondence_send_attempts:
                                    raise ValueError("Báo cáo đã dùng để gửi thư. Đọc lại thư đã gửi theo mã gốc.")
                                report, verified_correspondence_plan = correspondence_report(
                                    arguments, instruction, correspondence_tickets, correspondence_inbox, correspondence_frames,
                                )
                            except (ValueError, TypeError) as error:
                                result = {"ok": False, "error": "invalid_correspondence_report", "message": str(error)}
                            else:
                                writer = SimpleNamespace(name="build_json", arguments=json.dumps({
                                    "script": f"result = {report!r}",
                                }, ensure_ascii=False))
                                _, result = await run_tool(environment, writer, json_outputs=json_outputs,
                                                           json_requirements=json_requirements)
                        elif credit_check:
                            arguments, result = credit_arguments, credit_check
                        elif repeated_confirmation:
                            arguments, result = repeated_confirmation
                        elif not valid_review_crop:
                            arguments = {}
                            result = {"ok": False, "error": "observed_crop_required",
                                      "message": "Chọn region trong một ảnh nguồn đã thấy ở lượt này."}
                        elif document_task.enabled and call.function.name == "view_image" and len(images) >= 8:
                            arguments = {"requested_arguments": call.function.arguments}
                            result = {
                                "ok": False, "error": "image_batch_limit",
                                "message": "Lượt này đã đủ bốn ảnh hoặc vùng cắt. Ghi lại kết quả nhóm trước "
                                           "khi mở tiếp các vùng cần đọc.",
                            }
                        elif (
                            local_build and shell_call and last_shell_arguments is not None
                            and call.function.arguments == last_shell_arguments
                        ):
                            repeat_blocked = True
                            arguments = json.loads(last_shell_arguments)
                            result = {
                                "ok": False, "error": "repeated_command",
                                "message": "Lệnh này đã chạy thành công. Dùng kết quả đã có để tiến tới ghi và kiểm tra đầu ra.",
                            }
                        elif (x11_call and x11_form_edited and isinstance(pointer, dict)
                              and pointer.keys() - {"display", "region", "coordinates", "labels", "prepare_ocr"}):
                            arguments = pointer
                            result = {"ok": False, "error": "form_readback_required",
                                      "message": "Xem ảnh các ô vừa điền trước khi tiếp tục thao tác hoặc bấm lưu."}
                        elif x11_write_blocked:
                            arguments = pointer
                            result = {"ok": False, "error": "use_screen_decisions",
                                      "observed_controls": x11_decision_panel["observed_controls"],
                                      "message": "Dùng apply_screen_decisions cho các điều khiển này để xác minh mã hàng "
                                                 "và lý do trước khi ghi. view_screen vẫn có thể chụp khung điều khiển."}
                        elif (irreversible_menu and call.function.name == 'view_screen' and isinstance(pointer, dict)
                              and 'option' in pointer and isinstance(pointer.get('clicks'), list) and len(pointer['clicks']) > 1):
                            arguments = pointer
                            result = {'ok': False, 'error': 'separate_menu_selection_required',
                                      'message': 'Chọn hàng và đọc lại trước. Dùng click cho đúng ô mở menu và option '
                                                 'cho mã cần chọn. Truyền nút ghi bằng commit_click để kiểm mã trước khi lưu.'}
                        elif (call.function.name == "apply_screen_decisions" and isinstance(pointer, dict)
                              and x11_running_balance and not pointer.get("balance")):
                            arguments = pointer
                            result = {"ok": False, "error": "decision_balance_required",
                                      "message": "Truyền balance và amount từng hàng để tính số dư trước khi lưu."}
                        elif (call.function.name == "apply_screen_decisions" and isinstance(pointer, dict)
                              and x11_decision_panel and (invalid_control := invalid_decision_control(pointer, x11_decision_panel))):
                            arguments = pointer
                            result = {"ok": False, "error": "decision_control_unverified", "control": invalid_control,
                                      "observed_controls": x11_decision_panel["observed_controls"],
                                      "message": "Đối chiếu lại tọa độ nút trên ảnh toàn màn hình."}
                        elif replay:
                            if x11_call:
                                arguments = x11_action
                            if x11_call and x11_action.get("fields"):
                                message = ("Lần điền vừa rồi chưa đổi màn hình. Nếu giá trị chưa đúng, dùng nhãn OCR "
                                           "và khung ô trên ảnh mới nhất để chọn lại điểm bên trong từng ô.")
                            elif x11_call:
                                message = ("Điểm bấm vừa dùng chưa đổi màn hình. Dùng click_label hoặc đọc lại tọa độ OCR "
                                           "trên ảnh mới nhất rồi chọn điểm khác.")
                            else:
                                message = REMOTE_NO_CHANGE
                            result = {"ok": False, "error": "unchanged_screen", "message": message}
                        elif credit_review and call.function.name == "check_credit_ledger":
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if isinstance(arguments, dict) and isinstance(customer := arguments.get("customer"), str):
                                arguments = credit_ledger_inputs(arguments, credit_source_rows.get(customer, {}))
                                policy = (entry["text"] for parts in desktop_policy_text.values() for entry in parts)
                                arguments, limit_error = apply_observed_limit(arguments, credit_profile_limits.get(customer), policy)
                                result = limit_error or check_credit_ledger(arguments)
                            else:
                                result = check_credit_ledger(arguments)
                            if result.get("ok"):
                                related_ids = {item["id"] for item in credit_pending_orders.values()
                                               if item.get("customer") == result["customer"]}
                                submitted_ids = {item["id"] for item in arguments["orders"]}
                                if not related_ids <= submitted_ids:
                                    result = {"ok": False, "missing_orders": sorted(related_ids - submitted_ids),
                                              "message": "Tính cùng các đơn đang chờ ban đầu của khách theo giờ đặt."}
                            if result.get("ok"):
                                for order in arguments["orders"]:
                                    if (observed := credit_pending_orders.get(order["id"])) and not matches_observed_order(
                                        order, observed, result["customer"],
                                    ):
                                        result = {"ok": False, "observed_order": observed,
                                                  "message": "Số liệu đơn khác ảnh hàng đợi. Đối chiếu rồi gọi tính lại."}
                                        break
                            if result.get("ok"):
                                credit_calculated_orders.update((order["id"], order) for order in result["orders"])
                                credit_input_repairs.discard(result["customer"])
                                if current_order := observed_credit_order(
                                    remote_view, result["customer"], observed_orders=credit_pending_orders,
                                ):
                                    result["current_order"] = current_order
                                    result["next_step"] = "Áp kết quả cho đơn đang mở, lưu và đọc lại trạng thái của đơn."
                                elif remote_desktop.get("start_url"):
                                    result["next_step"] = "Dùng return_to_start rồi mở đơn chưa xử lý từ hàng đợi."
                                summary = {key: result[key] for key in ("balance", "limit", "overdue_invoice_ids", "orders")}
                                update_desktop_progress(desktop_progress, {"items": [{
                                    "item": f"Đối chiếu công nợ {result['customer']}",
                                    "observed": json.dumps(summary, ensure_ascii=False)[:880],
                                    "to_do": "Áp quy chế cho các kết quả tính, lưu từng đơn trong phạm vi, kiểm lại và cập nhật JSON.",
                                }]})
                            elif credit_request_for and credit_request_for not in credit_input_repairs:
                                credit_input_repairs.add(credit_request_for)
                                credit_calculation_for = credit_request_for
                        elif (remote_json_workflow or local_desktop) and call.function.name == "record_desktop_progress":
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if not isinstance(arguments, dict):
                                arguments = {}
                            result = update_desktop_progress(desktop_progress, arguments)
                        elif copy_index and (call.function.name == plan_writer or call.function.name in writer_choices):
                            if writer_choices:
                                plan_writer = call.function.name
                                context.metadata["operation_skill"] = plan_writer
                            alias_corrections = {}
                            try:
                                arguments = json.loads(call.function.arguments)
                                if not isinstance(arguments, dict):
                                    raise ValueError("Invalid plan")
                                if plan_writer == "select_versions" and banned:
                                    phrases = arguments.setdefault("exclude_phrases", [])
                                    if not isinstance(phrases, list):
                                        raise ValueError("Expected a list of exclusions")
                                    phrases.extend(s for s in banned if s not in phrases)
                                if version_groups:
                                    arguments["duplicates_key"] = version_groups
                                    report = arguments.get("report")
                                    if not isinstance(report, dict) or any(
                                        not isinstance(report.get(k), list) for k in planned_keys if k != version_groups
                                    ):
                                        raise ValueError("Expected a JSON object")
                                if plan_writer == "summarize_logs":
                                    if log_level:
                                        arguments["levels"] = [log_level]
                                    apply_maintenance(arguments, maintenance)
                                    alias_corrections = apply_transcribed_aliases(arguments, tree_transcriptions)
                                    command = log_command(copy_index, json_outputs[0], arguments, planned_keys)
                                else:
                                    if partial_labels:
                                        arguments = supplement_labels(partial_labels, arguments)
                                    if direct_labels:
                                        validate_direct_labels(arguments)
                                    command = copy_command(copy_index, directories[0], json_outputs[0], arguments,
                                                           planned_keys, operation=plan_writer, manifest=archive_manifest,
                                                           protected=bool(protected_plan), required_denials=restore_denials)
                            except (ValueError, TypeError):
                                arguments = {}
                                result = {"ok": False, "error": "invalid_copy_plan"}
                                if direct_labels:
                                    result["message"] = (
                                        "Chưa ghi. Dùng classify_tree với root, selected_key, excluded_key, "
                                        "path_key, labels_key, lookup nếu có bảng tra và visual_labels "
                                        "ánh xạ từng tệp còn lại tới danh sách nhãn hoặc []. Bỏ script."
                                    )
                                if version_groups:
                                    result["message"] = (
                                        f"report phải là đối tượng theo mẫu {dict.fromkeys(planned_keys, [])}. "
                                        f"Đặt duplicates_key={version_groups}. Ghi đường dẫn thật vào danh sách nếu có."
                                    )
                            else:
                                writer_call = SimpleNamespace(name="write_outputs", arguments=json.dumps({"command": command}))
                                _, result = await run_tool(environment, writer_call, expected_outputs=expected_outputs,
                                                           json_requirements=json_requirements)
                                if alias_corrections:
                                    result["approved_log_aliases"] = alias_corrections
                                plan_saved = bool(protected_plan) or result.get("ok", False)
                                if plan_saved:
                                    writer_choices.clear()
                                if complete_plan(plan_writer, index, result):
                                    partial_labels = None
                                    saved = {k: v for k, v in arguments.items() if k != "revision_evidence"}
                                    protected_plan = VerifiedPlan(plan_writer, saved)
                                    result["verified_plan"] = plan_writer
                                elif plan_writer == "classify_tree" and result.get("ok"):
                                    missing = incomplete_labels(result)
                                    partial_labels = arguments if direct_labels and missing else None
                                    pending_reminder = (
                                        "Chưa xác nhận đủ tệp. Kiểm tra unclassified, unmatched_visual_files "
                                        "và phần chỉ mục còn thiếu. Phân biệt tệp chưa xét với tệp loại có chủ ý."
                                        + (" Còn thiếu: " + ", ".join(missing) if missing else "")
                                    )
                        elif call.function.name in excluded_tools:
                            arguments = {}
                            if local_desktop:
                                result = {"ok": False, "error": "desktop_ui_only",
                                          "message": "Dùng view_screen để đọc và thao tác ứng dụng."}
                            else:
                                result = {"ok": False, "error": "desktop_json_workflow",
                                          "message": "Dùng view_remote_screen cho ứng dụng, ocr_image cho ảnh và build_json cho báo cáo."}
                        else:
                            screen_connection = remote_desktop
                            if remote_call and remote_view and remote_view.get("size"):
                                screen_connection = {**remote_desktop, "viewport": remote_view["size"]}
                                if (panel := remote_view.get("taskbar_top")) is not None:
                                    screen_connection["taskbar_top"] = panel
                            arguments, result = await run_tool(
                                environment, execution_function if quotation_inputs is not None or reviewing_expansion else call.function,
                                expected_outputs=expected_outputs, json_outputs=json_outputs,
                                web_helper=web_helper, web_sources=web_sources,
                                json_requirements=package_json_requirements(output_requirements, package_output),
                                remote_desktop=screen_connection, mail_labels=web_task.mail_labels,
                                observed_image_paths=review_image_paths or (opened_handwritten_images if document_task.handwritten else None),
                                web_plan_required=web_plan_required, web_plan_path=web_plan_path, mail_plan_day=web_task.mail_plan_day,
                                prefetched_web_batch=prefetched_inbox, observed_web_batches=web_page_batches,
                                inherit_listing_fields=web_task.reconcile_xml,
                                reconciliation_sources=reconciliation_sources,
                                web_report_required=web_report_required,
                                stock_write_scope=stock_write_scope,
                                stock_report_sources=stock_report_sources,
                                receipt_rejections={entry['delivery']: code for entry in receipt_rejections.values()
                                                    if (code := refusal_codes.get(entry.get('reason', 'invalid_order')))},
                                receipt_transcriptions=image_text_paths[-8:] if web_task.delivery_receipts and not (
                                    context.metadata.get('service_write_responses')
                                ) else (),
                            )
                            if quotation_inputs is not None:
                                arguments = quotation_inputs
                            last_shell_arguments = call.function.arguments if shell_call and result.get("ok") else None
                        if basis_path := result.get('stock_basis_path'):
                            stock_basis_path = basis_path
                            stock_write_scope = {**stock_write_scope, 'basis_path': basis_path}
                            stock_report_adjustments = result.get('stock_adjustments', {})
                            if (stock_batch_inputs and web_helper and not context.metadata.get('service_write_responses')
                                    and deadline - clock() > 80):
                                batch = await apply_saved_stock_count(environment, web_helper, stock_write_scope, {
                                    **stock_batch_inputs, 'basis_path': basis_path, 'scope': stock_write_scope,
                                })
                                stock_batch_inputs = None
                                result['stock_adjustment_batch'] = batch
                                if writes := batch.get('http_write_responses'):
                                    result['http_write_responses'] = writes
                                if read_back := batch.get('read_back'):
                                    acknowledged_stock_adjustments.update(read_back.get('saved', {}))
                                    if read_back.get('verified'):
                                        context.metadata['stop_reason'] = 'stock_count_verified'
                                        output_check_current = False
                                    else:
                                        pending_reminder = ('Đọc phần đã lưu và phần còn thiếu trong stock_adjustment_batch. '
                                                            'Nếu có confirmation, đối chiếu từng dòng xem trước với bản tính '
                                                            'và xác nhận từ captured_page đang mở trước khi gửi phiếu khác. '
                                                            'Dùng chứng từ cùng số biên bản để đọc lại trước khi bổ sung.')
                        if result.get('stock_saved_adjustments') and stock_write_scope:
                            for warehouse, sku, delta, reference in result['stock_saved_adjustments']:
                                if warehouse == stock_write_scope['warehouse'] and reference == stock_write_scope['reference']:
                                    acknowledged_stock_adjustments[sku] = int(delta)
                        if before_undo and result.get("ok"):
                            result["form_readback"] = (
                                "Đã dừng trước điểm bấm Hoàn tác. Kiểm tra trạng thái và mã lý do vừa nhập, "
                                "rồi dùng click_control với nhãn Lưu trên ảnh mới để xác nhận."
                            )
                        if web_task.delivery_receipts:
                            remember_receipt_decisions(result, receipt_plans, receipt_rejections)
                            if call.function.name == 'submit_web_form' and result.get('ok'):
                                confirmation = result.get('confirmation')
                                if confirmation and any(
                                    len(row) == 2 and row[0].casefold().startswith('số lượng nhập ')
                                    for table in confirmation['preview'] for row in table
                                ):
                                    receipt_preview = confirmation
                                    planned = verified_receipt_confirmation(confirmation, arguments, receipt_plans)
                                    if (planned and deadline - clock() > 40
                                        and planned['captured_page'] not in automatic_receipt_confirmations):
                                        automatic_receipt_confirmations.add(planned['captured_page'])
                                        confirm_call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(planned))
                                        _, confirmed = await run_tool(environment, confirm_call, web_helper=web_helper,
                                                                      web_sources=web_sources)
                                        result['receipt_confirmation_result'] = confirmed
                                        if saved_writes := confirmed.get('http_write_responses'):
                                            initial_writes = result.get('http_write_responses', {})
                                            result['http_write_responses'] = {
                                                'total': initial_writes.get('total', 0) + saved_writes['total'],
                                                'sample': [*initial_writes.get('sample', ()), *saved_writes.get('sample', ())][:6],
                                            }
                                        if confirmed.get('ok') and not confirmed.get('confirmation'):
                                            receipt_preview = None
                                elif receipt_preview and arguments.get('captured_page') == receipt_preview['captured_page']:
                                    receipt_preview = None
                            if receipt_codes:
                                remember_saved_delivery_receipt(call.function.name, result, receipt_plans,
                                                               saved_delivery_receipts)
                        if result.get('error') == 'web_plan_required':
                            write_blocked_by_plan = True
                        if result.get('error') == 'web_report_required':
                            web_record_build_requested = False
                        if call.function.name == "apply_screen_decisions":
                            x11_saved_decision |= any(
                                item.get("after_row") and item["after_row"] != item.get("before_row")
                                and not item.get("action_error") for item in result.get("outcomes", ())
                            )
                        if (remote_desktop and call.function.name == "view_image" and result.get("ok")
                                and arguments.get("region") and (crop_path := arguments.get("path"))):
                            desktop_crop_reads[crop_path] = desktop_crop_reads.get(crop_path, 0) + 1
                        if remote_call and credit_review and (frame_hash := result.get("frame_sha256")):
                            queue_attempt = (frame_hash, frozenset(credit_order_readbacks))
                            if queue_attempt not in credit_queue_attempts and (jump := pending_queue_action(instruction, result)):
                                credit_queue_attempts.add(queue_attempt)
                                queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
                                queue_connection = {**remote_desktop, "viewport": result.get("size"),
                                                    "taskbar_top": result.get("taskbar_top")}
                                requested, queue = await run_tool(environment, queue_call, remote_desktop=queue_connection)
                                origin = {"arguments": requested, "ok": queue.get("ok"), "previous_path": result.get("path")}
                                if queue.get("frame_sha256"):
                                    result = queue
                                result["pending_queue_open"] = origin
                            if (credit_pending_status and (rules_recorded or credit_calculated_orders or credit_order_readbacks)
                                    and deadline - clock() >= 90
                                    and (next_order := next_credit_order_link(
                                        result, credit_pending_status, credit_pending_orders, credit_order_readbacks
                                    ))):
                                record, action = next_order
                                attempt = (result["frame_sha256"], record)
                                if attempt not in credit_order_open_attempts:
                                    credit_order_open_attempts.add(attempt)
                                    link_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [action]}))
                                    link_connection = {**remote_desktop, "viewport": result.get("size"),
                                                       "taskbar_top": result.get("taskbar_top")}
                                    requested, detail = await run_tool(environment, link_call, remote_desktop=link_connection)
                                    if detail.get("frame_sha256"):
                                        detail["credit_pending_order_open"] = {"record": record, "arguments": requested,
                                                                              "queue_path": result.get("path")}
                                        result = detail
                        credit_origin_view = remote_view
                        if (remote_call and credit_pending_status and rules_recorded and deadline - clock() >= 90
                            and (profile_link := pending_customer_link(
                                result, credit_pending_status, credit_pending_orders, credit_order_readbacks,
                            ))):
                            record, customer, action = profile_link
                            if (customer not in credit_profiles_attempted and customer not in credit_sources_attempted
                                and record not in credit_calculated_orders):
                                credit_profiles_attempted.add(customer)
                                pending_order = credit_pending_orders[record]
                                pending_order.setdefault("customer", customer)
                                profile_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [action]}))
                                profile_connection = {**remote_desktop, "viewport": result.get("size"),
                                                      "taskbar_top": result.get("taskbar_top")}
                                visited, profile = await run_tool(environment, profile_call, remote_desktop=profile_connection)
                                heading = credit_customer_heading(profile)
                                if profile.get("frame_sha256"):
                                    credit_origin_view = result
                                    profile["credit_profile_open"] = {"record": record, "customer": customer,
                                                                      "arguments": visited, "order_path": result.get("path"),
                                                                      "verified": bool(heading and heading["text"].split()[-1] == customer)}
                                    result = profile
                        if (remote_call and credit_review and (related := customer_reference_batch(result))
                            and result.get("credit_profile_open", {}).get("verified", True)):
                            customer, references = related
                            if customer not in credit_sources_attempted:
                                credit_sources_attempted.add(customer)
                                origin_order = observed_credit_order(
                                    credit_origin_view, customer, observed_orders=credit_pending_orders,
                                )
                                related_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(references))
                                related_connection = {**remote_desktop, "viewport": result.get("size"), "reference_tables": True,
                                                      "taskbar_top": result.get("taskbar_top")}
                                visited, related_result = await run_tool(environment, related_call, remote_desktop=related_connection)
                                evidence = {"customer": customer, "arguments": visited, "ok": related_result.get("ok"),
                                            "opened_from": result.get("path"), "opening_actions_applied": result.get("actions_applied"),
                                            "visible_base_limit": visible_customer_limit(result)}
                                if profile_open := result.get("credit_profile_open"):
                                    evidence["profile_open"] = profile_open
                                if related_result.get("frame_sha256"):
                                    heading = credit_customer_heading(related_result)
                                    if heading and heading['text'].split()[-1] == customer:
                                        if (returned_limit := visible_customer_limit(related_result)) is not None:
                                            evidence["initial_base_limit"] = evidence["visible_base_limit"]
                                            evidence["visible_base_limit"] = returned_limit
                                    for frame in related_result.get("checkpoints", ()):
                                        if label := frame.get("target_label"):
                                            frame["target_label"] = f"{customer} · {label}"
                                    result = related_result
                                    if evidence["ok"] and len(result.get("checkpoints", ())) == 2:
                                        credit_sources_read.add(customer)
                                        credit_calculation_for = customer
                                        if (normalized := visible_credit_sources(customer, *result["checkpoints"])) is not None:
                                            evidence["ocr_rows"] = normalized
                                            credit_source_rows[customer] = normalized
                                        if origin_order and observed_credit_order(
                                            result, customer, observed_orders=credit_pending_orders,
                                        ) is None:
                                            back = SimpleNamespace(name="view_remote_screen", arguments='{"actions":[{"type":"back"}]}')
                                            reverted, order_frame = await run_tool(environment, back, remote_desktop=related_connection)
                                            if order_frame.get("frame_sha256"):
                                                returned_order = observed_credit_order(
                                                    order_frame, customer, observed_orders=credit_pending_orders,
                                                )
                                                evidence["returned_to_order"] = {
                                                    "arguments": reverted, "record": origin_order,
                                                    "matches": returned_order == origin_order,
                                                }
                                                order_frame["checkpoints"] = result["checkpoints"]
                                                result = order_frame
                                if credit_origin_view and (opened := credit_origin_view.get("credit_pending_order_open")):
                                    evidence["pending_order_open"] = opened
                                if evidence["visible_base_limit"] is not None:
                                    credit_profile_limits[customer] = evidence["visible_base_limit"]
                                result["customer_reference_read"] = evidence
                        if (remote_call and credit_review and not credit_policy_scrolled and result.get("document_text")
                            and result.get("document_label") and result.get("size") and not result.get("region")):
                            credit_policy_scrolled = True
                            width, height = result["size"]
                            scroll = {"type": "scroll", "x": width // 2, "y": height * 2 // 3, "dy": 2}
                            policy_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({
                                "actions": [scroll, {"type": "capture"}, scroll],
                            }))
                            requested, policy_end = await run_tool(environment, policy_call, remote_desktop=screen_connection)
                            if policy_end.get("frame_sha256") and policy_end.get("document_text"):
                                policy_end["checkpoints"] = [result, *policy_end.get("checkpoints", ())]
                                policy_end["document_continuation"] = {"arguments": requested, "source": result.get("path")}
                                result = policy_end
                        if manual_reply_submit and result.get("actions_applied", 0) > 0:
                            correspondence_send_attempts.add(manual_reply_submit)
                            correspondence_draft = None
                            result["correspondence_send_attempted"] = manual_reply_submit
                        if remote_call and customer_correspondence and result.get("frame_sha256"):
                            if planned_reply and result.get("ok"):
                                if result.get("actions_applied", 0) > 0 and planned_reply not in correspondence_send_attempts:
                                    correspondence_draft = planned_reply
                                elif planned_reply in correspondence_send_attempts:
                                    correspondence_draft = None
                            if draft_pending:
                                result["correspondence_draft_preview"] = (
                                    "Mới nhập bản nháp. Đọc lại người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung rồi mới gửi."
                                )
                            tickets = observed_support_rows(result)
                            if tickets:
                                correspondence_status_codes.update(support_status_codes(result))
                                support_heading = correspondence_list(result)
                                correspondence_support_label = support_heading["text"].strip("'’‘ .")
                            known_customers = {item["customer"] for item in correspondence_tickets.values()}
                            for record, entry in tickets.items():
                                if record in correspondence_tickets or entry["customer"] not in known_customers:
                                    correspondence_tickets[record] = entry
                            known_customers.update(item["customer"] for item in correspondence_tickets.values())
                            inbox = observed_inbox_rows(result, known_customers)
                            if tickets and not correspondence_inbox and correspondence_initial_inbox:
                                correspondence_inbox.update(observed_inbox_rows(correspondence_initial_inbox, known_customers))
                            for customer, entry in inbox.items():
                                previous = correspondence_inbox.get(customer)
                                if previous is None or entry["received"] > previous["received"]:
                                    correspondence_inbox[customer] = entry
                            source_ids = [record for record, entry in tickets.items() if entry["registration"] is None]
                            source_ids.extend(item["record"] for customer, item in inbox.items()
                                              if item["record"] == correspondence_inbox[customer]["record"])
                            unread = [record for record in source_ids if record not in correspondence_reads and record not in correspondence_frames]
                            actions = remote_action_list(arguments.get("actions")) or ()
                            editing = any(action["type"] in {"fill", "fill_label", "type", "choose_option"} for action in actions)
                            if not editing and (related := observed_correspondence_visits(result, unread)):
                                correspondence_reads.update(related["actions"][0]["values"])
                                batch_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(related, ensure_ascii=False))
                                batch_connection = {**remote_desktop, "viewport": result.get("size"),
                                                    "taskbar_top": result.get("taskbar_top")}
                                requested, readback = await run_tool(environment, batch_call, remote_desktop=batch_connection)
                                if readback.get("frame_sha256"):
                                    readback["correspondence_reference_read"] = {"arguments": requested,
                                                                                 "source": result.get("path")}
                                    result = readback
                            if sent := visible_sent_replies(result, correspondence_inbox):
                                correspondence_sent.update(sent)
                                result["correspondence_sent_readback"] = sent
                                if correspondence_draft in sent:
                                    correspondence_draft = None
                            if result.get("ok") and (closed := support_ticket_closed(
                                result, correspondence_accepted, correspondence_status_codes.get("closed"),
                            )):
                                correspondence_closed.update(closed)
                                result["correspondence_closed_readback"] = sorted(closed)
                            elif planned_ticket_row_save and support_row_saved(result, planned_ticket_row_save,
                                                                             correspondence_status_codes):
                                correspondence_closed.add(planned_ticket_row_save)
                                result["correspondence_closed_readback"] = [planned_ticket_row_save]
                        if (customer_correspondence and call.function.name == "build_json" and result.get("ok")
                            and not correspondence_send_attempts and len(json_outputs) == 1):
                            plan = verified_correspondence_plan or case_reply_plan(
                                instruction, json_outputs[0], result.get("stdout", ""), correspondence_tickets,
                                correspondence_inbox, correspondence_frames,
                            )
                            if plan:
                                correspondence_plan, correspondence_accepted = plan
                                result["correspondence_planned_replies"] = sorted(correspondence_plan)
                                result["correspondence_accepted_tickets"] = sorted(correspondence_accepted)
                        if remote_call and quotation_expected_reply and not quotation_reply_verified and result.get("ok"):
                            if readback := observed_quotation_reply(result, quotation_expected_reply):
                                quotation_reply_verified = True
                                result["quotation_reply_readback"] = readback
                        if (quotation_evidence and call.function.name == "build_json" and result.get("ok")
                            and not quotation_send_attempted and quotation_build_attempts <= 3 and deadline - clock() >= 40):
                            if reply := supplier_reply(json_outputs[0], result.get("stdout", ""), quotation_evidence):
                                quotation_expected_reply = reply
                                frame, attempted, verified = await send_quotation_reply(
                                    remote_view, reply, quotation_screen, quotation_draft_text,
                                )
                                quotation_send_attempted = attempted
                                quotation_reply_verified = verified
                                if frame.get("frame_sha256"):
                                    remote_view = frame
                                result["quotation_reply"] = {"attempted": attempted, "verified": verified,
                                                             "original": reply[2], "readback": frame.get("path")}
                                if not attempted and not verified:
                                    quotation_build_attempts = 3
                                    result["quotation_reply"]["instructions"] = (
                                        "Thư chưa gửi. Đọc ảnh ở đường dẫn readback và tiếp tục soạn từ JSON đã lưu."
                                    )
                                elif not verified:
                                    result["quotation_reply"]["instructions"] = (
                                        "Đã bấm Gửi một lần. Kiểm tra thư đã gửi theo mã gốc trước khi thao tác thêm."
                                    )
                                if not verified:
                                    images.extend(quotation_current_image)
                            else:
                                result["quotation_report_issue"] = (
                                    "Đối chiếu mã nhà cung cấp nguyên văn và các mã lý do trong quy chế. Thư chưa gửi."
                                )
                        if remote_call and result.get("frame_sha256"):
                            before_action = remote_view
                            if credit_pending_status:
                                for entry in pending_credit_orders(result, credit_pending_status):
                                    record = credit_pending_orders.get(entry["id"], {})
                                    credit_pending_orders[entry["id"]] = {**record, **entry}
                                if identity := observed_order_customer(result):
                                    record, customer = identity
                                    pending_order = credit_pending_orders.get(record)
                                    if pending_order and "customer" not in pending_order:
                                        pending_order["customer"] = customer
                                        if customer in credit_sources_read and record not in credit_calculated_orders:
                                            credit_calculation_for = customer
                            actions = remote_action_list(arguments.get("actions", [])) or []
                            if (approval_department and remaining <= 1 and deadline - clock() > 40
                                    and (confirm := final_approval_confirmation(result, actions, approval_details, desktop_confirmed))):
                                preview_frame = result
                                confirm_call = SimpleNamespace(name='view_remote_screen', arguments=json.dumps({'actions': [confirm]}))
                                connection = {**remote_desktop, 'viewport': result.get('size'), 'taskbar_top': result.get('taskbar_top')}
                                _, confirmed_frame = await run_tool(environment, confirm_call, remote_desktop=connection)
                                if confirmed_frame.get('frame_sha256'):
                                    before_action, result, actions = preview_frame, confirmed_frame, [confirm]
                                    preview_frame.pop('image_base64', None)
                                result['last_turn_confirmation'] = {'action': confirm, 'before': preview_frame.get('path'),
                                                                    'ok': confirmed_frame.get('ok')}
                            unchanged = same_screen(remote_view, result)
                            if remote_json_workflow:
                                for frame in [*result.get("checkpoints", []), result]:
                                    if balances := visible_balance_rows(frame.get("labels", ())):
                                        frame["balance_rows"] = balances
                                    remember_document_text(desktop_policy_text, frame, policy_only=not credit_review)
                                    if customer_correspondence:
                                        remember_correspondence_frames(correspondence_frames, frame)
                                remember_desktop_checkpoints(desktop_checkpoints, result)
                                if preview := confirmation_preview_summary(result, desktop_confirmed):
                                    result["decision_preview"] = preview
                                if remember_confirmation_readback(desktop_checkpoints, before_action, result, actions,
                                                                  confirmed=desktop_confirmed):
                                    saved_record = next(reversed(desktop_checkpoints))
                                    if desktop_checkpoints[saved_record].get("decision_verified"):
                                        result["confirmed_desktop_record"] = saved_record
                                    result["screen_notice"] = (
                                        "Đã ghi nhớ ảnh xem trước và trạng thái của bản ghi sau xác nhận. "
                                        "Đọc lại trạng thái rồi cập nhật báo cáo đang làm."
                                    )
                                    if credit_review:
                                        checkpoint = next(reversed(desktop_checkpoints.values()))
                                        if saved := confirmed_credit_order(checkpoint, credit_pending_orders):
                                            result["confirmed_credit_order"] = saved
                                            credit_order_readbacks[saved] = checkpoint["read_back_ocr"].partition(":")[2].strip()
                                if credit_review and (readback := observed_credit_readback(result, credit_pending_orders)):
                                    saved, status = readback
                                    result["confirmed_credit_order"] = saved
                                    result["credit_order_status"] = status
                                    credit_order_readbacks[saved] = status
                                    desktop_checkpoints.setdefault(saved, {"link_label": saved, "path": result["path"],
                                                                           "read_back_ocr": status})
                                if verified_credit_report and (record := result.get("confirmed_credit_order")):
                                    policy = "\n".join(entry["text"] for parts in desktop_policy_text.values() for entry in parts)
                                    if saved_decision := credit_report_decision(result, credit_order_readbacks[record], policy):
                                        credit_saved_decisions[record] = saved_decision
                            if result.get("region") and remote_view and (panel := remote_view.get("taskbar_top")) is not None:
                                result["taskbar_top"] = panel
                            observed_desktop_documents.update(
                                frame["document_label"] for frame in [*result.get("checkpoints", []), result]
                                if frame.get("document_label")
                            )
                            clicked = any(action["type"] in {"click", "click_label", "click_link", "click_control", "double_click"}
                                          for action in actions)
                            if clicked and (unchanged or same_page_controls(remote_view, result)):
                                desktop_unchanged_clicks += 1
                            elif not unchanged:
                                desktop_unchanged_clicks = 0
                            if matches := matching_task_labels(instruction, result.get("labels", []), result.get("link_labels", ())):
                                result["task_label_matches"] = matches
                            if approval_department:
                                remember_approval_detail(approval_details, result, approval_department)
                                if approval_attempted is not None:
                                    attempted = attempted_approval_records(approval_details, before_action, result, actions)
                                    if attempted is None:
                                        approval_attempted = None
                                    else:
                                        approval_attempted.update(attempted)
                                approval_report_readback(approval_details, approval_readbacks, before_action, result,
                                                         actions, desktop_confirmed)
                                if approval_readbacks and deadline - clock() > 8:
                                    report = approval_checkpoint_report(approval_readbacks)
                                    if report != saved_approval_report:
                                        script = approval_checkpoint_script(json_outputs[0], report, saved_approval_report)
                                        writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                            'script': script, 'timeout_sec': 5,
                                        }))
                                        _, written = await run_tool(environment, writer, json_outputs=json_outputs,
                                                                    json_requirements=output_requirements)
                                        if written.get('ok'):
                                            saved_approval_report = report
                                            if 'HARNESS_APPROVAL_REPORT_EXISTS' not in written.get('stdout', ''):
                                                result['approval_report_readback'] = report
                                                result['approval_report_notice'] = (
                                                    'Đã ghi báo cáo tạm từ các quyết định đã đọc lại. '
                                                    'Tiếp tục xử lý mọi phiếu còn chờ đúng phòng ban.'
                                                )
                            if (unchanged and (result.get("steps_applied", result.get("actions_applied"))
                                               or result.get("action_error"))
                                    and not result.get("checkpoints")
                                    and any(action.get("type") != "wait" for action in actions)):
                                unchanged_remote_actions = actions
                                result["screen_notice"] = REMOTE_NO_CHANGE
                            elif not unchanged:
                                unchanged_remote_actions = None
                            remote_view = result
                        elif (approval_department and remote_call and result.get('error') not in {
                            'invalid_arguments', 'outside_viewport', 'desktop_taskbar',
                        }):
                            approval_attempted = None
                        if approval_department and call.function.name in {'run_shell', 'write_outputs'}:
                            approval_attempted = None
                        if x11_call and result.get("form_readback"):
                            x11_form_edited = True
                        if x11_call and result.get("frame_sha256"):
                            unchanged = x11_view and x11_view.get("frame_sha256") == result["frame_sha256"]
                            if not unchanged and (table := observed_x11_table_maximum(result, instruction)):
                                if table not in x11_table_maxima:
                                    x11_table_maxima = [*x11_table_maxima[-2:], table]
                                result['visible_table_maximum'] = table
                            if (x11_action and unchanged and not result.get("action_error")
                                    and (result.get("form_readback") or x11_view.get("region") == result.get("region"))):
                                x11_unchanged_action = x11_action
                                result["screen_notice"] = (
                                    "Các ô chưa đổi trên ảnh. Kiểm giá trị hiện tại và chọn lại điểm bên trong ô nếu cần."
                                    if result.get("form_readback")
                                    else "Nội dung chưa đổi. Kiểm tra lại mục và tọa độ trước khi bấm tiếp."
                                )
                            elif not unchanged:
                                x11_unchanged_action = None
                            x11_view = result
                        if web_task.enabled and len(images) < 8:
                            source = web_ocr_visual_source(call.function.name, arguments, result)
                            if source and (source['path'], source.get('page')) not in web_image_paths:
                                view = SimpleNamespace(name='view_image', arguments=json.dumps(source))
                                _, frame = await run_tool(environment, view)
                                if frame.get('image_base64'):
                                    result['visual'] = frame
                        result["duration_ms"] = round((clock() - started) * 1000)
                        if web_task.service_write and (write_responses := result.get("http_write_responses")):
                            context.metadata["service_write_responses"] = (
                                context.metadata.get("service_write_responses", 0) + write_responses["total"]
                            )
                            if result.get("ok") and context.metadata.get("source_document_batch_size", 0) > 1:
                                batch_write_confirmed = True
                            elif not result.get("ok"):
                                pending_reminder = (
                                    "Script vừa lỗi sau khi ít nhất một yêu cầu ghi đã nhận HTTP 2xx. Đọc lại trạng thái "
                                    "đích theo từng bản ghi trước khi gửi thêm. Áp dụng chỉ các thay đổi còn thiếu từ kế hoạch "
                                    "và tạo báo cáo từ kết quả đã đối soát."
                                )
                        if (call.function.name in {'submit_web_json', 'submit_web_form'} and result.get('ok')
                                and not result.get('captured_page') and not result.get('http_write_responses')
                                and not result.get('http_write_replays')):
                            context.metadata['service_write_responses'] = context.metadata.get('service_write_responses', 0) + 1
                        frames = []
                        if x11_call or call.function.name in {
                            "view_image", "view_screen", "view_remote_screen", "view_pdf_matches", "index_pdfs",
                        }:
                            frames = [*result.get("checkpoints", []), result]
                            if remote_call and customer_correspondence:
                                previews = [frame["certificate_preview"] for frame in frames if "certificate_preview" in frame]
                                frames.extend(previews)
                        elif result.get('visual'):
                            frames = [result['visual']]
                        if frames:
                            for number, frame in enumerate(frames, 1):
                                encoded = frame.pop("image_base64", None)
                                if not encoded:
                                    continue
                                image_observed = True
                                last_image_turn = turn
                                frame_path = frame.get("path") or result.get("index_path") or arguments.get("path")
                                region = frame.get("region")
                                if (plan_writer == "summarize_logs" or config_source) and frame_path and not region:
                                    observed_tree_sources.add(frame_path)
                                    observed_tree_sources.update(name for name, _ in contact_sheets.get(frame_path, ()))
                                if web_task.enabled and frame_path and not region and not frame.get("panels"):
                                    web_image_paths.add((frame_path, frame.get('page')))
                                if (document_task.handwritten and call.function.name == "view_image" and frame_path
                                        and not region and frame_path not in opened_handwritten_images):
                                    opened_handwritten_images.add(frame_path)
                                    transcription_requested = False
                                if (document_task.retail_receipts and call.function.name == "view_image" and frame_path in retail_images
                                        and frame_path not in read_retail_images):
                                    read_retail_images.add(frame_path)
                                    transcription_requested = False
                                description = f"Ảnh từ {call.function.name} {call.id}"
                                if frame_path:
                                    description += f": {frame_path}"
                                description += f", vùng {region or 'toàn ảnh'}."
                                if document_task.handwritten and frame.get('size'):
                                    description += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
                                if frame.get("panels"):
                                    description += " Số trên ảnh ứng với từng tệp và trang trong panels."
                                if "after_action" in frame:
                                    description += f" Chụp sau {frame['after_action']} thao tác trong lô."
                                if target := frame.get("target_label"):
                                    description += f" Chi tiết đã mở từ nhãn {target}."
                                if remote_call and frame is result and frame.get("link_labels"):
                                    links = [f"{link['text'][:64]} tại {link['center']}" for link in frame["link_labels"][:10]]
                                    description += " Liên kết đang thấy: " + " | ".join(links)
                                if remote_call and frame.get("controls"):
                                    controls = [f"{item.get('text') or ('Ô nhập' if item['kind'] == 'field' else 'Nút')} "
                                                f"tại {item['center']}" for item in frame["controls"][:12]]
                                    description += " Tâm điều khiển trong ảnh này: " + " | ".join(controls)
                                if remote_call and self.options.desktop_trace_frames and (turn <= 3 or turn % 4 == 0):
                                    name = f"{turn:03}-{len(step['tool_calls']) + 1:02}-{number:02}"
                                    preserve_desktop_frame(self.logs_dir, frame, encoded, name=name)
                                if frame.get("coordinates"):
                                    description += " Các vạch ở viền là tọa độ gốc trên màn hình."
                                image_part = {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}}
                                if remote_call and customer_correspondence and frame.get("target_label") == "Giấy chứng nhận":
                                    correspondence_previews[frame_path] = image_part
                                frame_parts = [
                                    {"type": "text", "text": description},
                                    image_part,
                                ]
                                images.extend(frame_parts)
                                if (refine_payers and frame_path in refine_payers and region
                                        and call.function.name == 'view_image'):
                                    receipt_refined_crops[frame_path] = frame_parts
                                if (refine_reasons and frame_path in refine_reasons and region
                                        and call.function.name == 'view_image'):
                                    receipt_reason_crops[frame_path] = frame_parts
                                if (document_task.handwritten and not document_review_used
                                        and frame_path in opened_handwritten_images and call.function.name == "view_image"):
                                    frame_key = frame_path, frame.get("page"), tuple(region or ())
                                    document_review_frames[frame_key] = frame_parts
                                    if document_task.handwritten_names and region and (frame_path, frame.get('page'), ()) in crop_candidates:
                                        document_name_crops[frame_key[:2]] = frame_key
                        if call.function.name == "run_shell":
                            truncation_streak = truncation_streak + 1 if result.get("truncated") else 0
                            if web_task.enabled and result.get("ok"):
                                saved = SAVED_JSON_LINE.findall(result.get("stdout", ""))
                                if not saved:
                                    saved = JSON_WRITE_TARGET.findall(arguments.get("command", ""))
                                if saved:
                                    recent_web_json = saved[-1]
                                    result["json_write_target"] = recent_web_json
                        if call.function.name in WEB_READ_TOOLS and result.get("ok"):
                            web_helper = result["helper_dir"]
                            cookie_file = result.get("cookie_file", arguments.get("cookie_file"))
                            if inbox_day and call.function.name == 'read_web' and deadline - clock() >= 80:
                                if scoped_rows := inbox_day_rows(result['pages'], inbox_day, attachments=web_task.attachment_rows):
                                    prefetched_inbox = await prefetch_inbox_day(
                                        environment, result, scoped_rows, cookie_file,
                                        index_attachments=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
                                    )
                                    inbox_day = None
                            web_tables.update(page["url"] for page in result["pages"] if page.get("tables"))
                            web_sources.update(saved_web_sources(result["pages"], cookie_file, web_sources))
                            if web_task.reconcile_xml:
                                remember_script_routes(reconciliation_routes, result['pages'])
                            if web_task.reconcile_xml and isinstance(report_shape, dict):
                                if 'listing_scope' not in report_shape:
                                    if scope := pending_report_scope(instruction, report_shape, result['pages']):
                                        report_shape['listing_scope'] = scope
                                        output_check_current = False
                                        outputs_changed = True
                                reconciliation_stock_listing = json_stock_listing(result['pages']) or reconciliation_stock_listing
                            if web_task.enabled and web_task.service_write and not result.get("reused_prefetch"):
                                remember_web_batch(web_record_batches, result)
                            if web_task.enabled and not result.get("reused_prefetch") and 'inbox_batch' not in result:
                                if batch_path := result.get('batch_index', {}).get('path'):
                                    web_page_batches[batch_path] = {'arguments': arguments, 'result': result}
                            if batch := web_pdf_batch(result):
                                web_pdf_batches[batch['directory']] = batch
                        if call.function.name == 'index_pdfs' and web_pdf_batches:
                            if result.get('ok'):
                                batch = web_pdf_batches.get(result.get('path', arguments.get('path')))
                                if linked := await link_web_pdf_index(
                                    environment, batch, result,
                                    recognize_images=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 30,
                                ):
                                    result['attachment_index'] = linked
                                    result['duration_ms'] = round((clock() - started) * 1000)
                            elif result.get('error') in {'invalid_arguments', 'not_found'}:
                                result['downloaded_pdf_batches'] = [
                                    {'directory': directory, 'count': batch['count']}
                                    for directory, batch in list(web_pdf_batches.items())[-6:]
                                ]
                        if call.function.name == 'record_web_plan' and result.get('ok'):
                            web_plan_path = result['path']
                            context.metadata['web_plan_recorded'] = True
                        elif (web_task.mail_plan_day and call.function.name == 'record_web_plan'
                              and not context.metadata.get("mail_plan_repair_requested")
                              and result.get('error') in {'invalid_mail_fields', 'mail_scope_incomplete', 'outdated_mail_reply'}):
                            mail_plan_needs_repair = True
                        if (web_task.package_path and call.function.name == 'read_document' and result.get('ok')
                                and (catalog := document_package_catalog(result))):
                            package_names.update(catalog.items())
                            output_check_current = False
                            outputs_changed = True
                            result['package_catalog'] = catalog
                        if call.function.name in {"build_json", "build_reconciliation_report"}:
                            if call.function.name == 'build_reconciliation_report':
                                reconciliation_rules_attempts += 1
                            context.metadata["json_builder_used"] = True
                            if web_task.reconcile_xml and result.get('ok'):
                                web_state_update_requested = False
                            json_builder_succeeded |= result.get("ok", False)
                        if (approval_department and call.function.name == 'build_json' and result.get('ok')
                                and approval_readbacks and approval_attempted == approval_readbacks.keys()
                                and deadline - clock() > 8):
                            report = approval_checkpoint_report(approval_readbacks)
                            writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                'script': approval_report_cleanup_script(json_outputs[0], report), 'timeout_sec': 5,
                            }))
                            _, checked = await run_tool(environment, writer, json_outputs=json_outputs,
                                                        json_requirements=output_requirements)
                            if checked.get('ok') and 'HARNESS_APPROVAL_SCOPE_RESTORED' in checked.get('stdout', ''):
                                saved_approval_report = report
                                result['approval_report_readback'] = report
                                result['approval_report_notice'] = 'Đã ghi lại báo cáo theo các phiếu được xử lý trong phiên này.'
                        if call.function.name in {"build_json", "update_web_state"} and not result.get("ok"):
                            if script_path := result.get("script_path"):
                                pending_reminder = (
                                    f"Script vừa chạy được lưu ở {script_path}. Dùng traceback sửa đúng dòng lỗi. "
                                    "Nếu đã có phản hồi ghi, GET kiểm trạng thái trước khi chạy phần còn thiếu. "
                                    "Có thể dùng lại Python đã sửa trong cùng công cụ bằng "
                                    f"exec(compile(open({script_path!r}, encoding='utf-8').read(), {script_path!r}, 'exec'))."
                                )
                        if call.function.name == "record_rules" and result.get("ok"):
                            rules_recorded = True
                            context.metadata["rules_recorded"] = True
                            recorded_desktop_documents.update(observed_desktop_documents)
                            observed_desktop_documents.clear()
                        if call.function.name == "record_image_text" and result.get("ok"):
                            image_text_paths.append(result["path"])
                            context.metadata["image_transcription_saved"] = True
                            if plan_writer == "summarize_logs" or config_source:
                                tree_transcriptions.update((entry["path"], entry["text"]) for entry in arguments["sources"]
                                                           if entry["path"] in observed_tree_sources)
                            if config_source and config_note:
                                config_candidates = config_assignment_candidates(tree_transcriptions, config_source,
                                                                                 index["text_files"])
                            if document_task.review_receipt_reasons and not (document_visual_review or resolve_payers or read_reasons):
                                for item in arguments['sources']:
                                    if number := receipt_number_observation(item['text']):
                                        receipt_source_numbers.setdefault(item['path'], number)
                            if read_reasons:
                                for item in arguments['sources']:
                                    source = item['path']
                                    number = receipt_source_numbers.get(source)
                                    if (source in pending_reasons and number and (reason := receipt_reason_observation(item['text']))
                                            and receipt_number_observation(item['text']) in (None, number)):
                                        receipt_reasons.setdefault(source, set()).add(reason)
                            elif document_task.review_receipt_names:
                                confirmed = {}
                                for entry in arguments["sources"]:
                                    source = entry["path"]
                                    observed = receipt_payer_observation(entry["text"])
                                    previous = receipt_payer_sources.get(source)
                                    if (resolve_payers and source in pending_payers and previous and observed
                                            and observed['receipt'] in (None, previous['receipt'])):
                                        confirmed.setdefault(previous['receipt'], set()).add(observed['name'])
                                    elif document_visual_review and previous and (
                                        not observed or observed["name"] != previous["name"]
                                    ):
                                        disputed_payers[source] = {**previous, "crop_read": observed and observed["name"]}
                                    elif not document_visual_review and not resolve_payers and observed and observed["receipt"]:
                                        receipt_payer_sources[source] = observed
                                corrections = {number: next(iter(names)) for number, names in confirmed.items() if len(names) == 1}
                                if corrections:
                                    command = receipt_payer_update_command(expected_outputs[0], corrections)
                                    writer = SimpleNamespace(name="write_outputs", arguments=json.dumps({
                                        "command": command, "timeout_sec": 12,
                                    }))
                                    _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                               json_requirements=json_requirements)
                                    result["receipt_payer_readback"] = {"numbers": sorted(corrections), "result": written}
                                    if written.get("ok"):
                                        context.metadata["output_checks"] = written["output_checks"]
                                        output_check_current = True
                                        receipt_review_written.update(corrections)
                                        if (all(entry['receipt'] in receipt_review_written for entry in disputed_payers.values())
                                                and not receipt_source_numbers.keys() - receipt_reason_attempted):
                                            context.metadata["stop_reason"] = "receipt_payer_verified"
                            if document_task.retail_receipts:
                                retail_transcriptions.update(
                                    (entry["path"], entry["text"]) for entry in arguments.get("sources", ())
                                    if entry["path"] in read_retail_images
                                )
                                if deadline - clock() > 45 and (
                                    rows := receipt_workbook_rows(document_task.retail_receipts, retail_images, retail_transcriptions)
                                ):
                                    command = receipt_workbook_command(expected_outputs[0], document_task.retail_receipts, rows)
                                    writer = SimpleNamespace(name="write_outputs", arguments=json.dumps({
                                        "command": command, "timeout_sec": 40,
                                    }))
                                    _, written = await run_tool(environment, writer, expected_outputs=expected_outputs)
                                    result["retail_receipt_workbook"] = written
                                    if written.get("ok"):
                                        context.metadata["output_checks"] = written["output_checks"]
                                        output_check_current = True
                                        context.metadata["stop_reason"] = "workbook_values_verified"
                            if (web_task.delivery_receipts and not context.metadata.get('service_write_responses')
                                    and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS):
                                observed_pages = [page for entry in prepared if entry['tool'] == 'read_web'
                                                  for page in entry['result'].get('pages', ())]
                                if lookup := observed_receipt_lookup(observed_pages, web_sources):
                                    loaded = await collect_web_pages(environment, {
                                        'receipt_lookup': lookup, 'receipt_transcriptions': image_text_paths[-8:],
                                        'cookie_file': COOKIE_PATH.search(instruction)[1],
                                    })
                                    if loaded.get('ok') and loaded.get('pages'):
                                        web_sources.update(saved_web_sources(loaded['pages'], COOKIE_PATH.search(instruction)[1],
                                                                             web_sources))
                                        remember_receipt_decisions(loaded, receipt_plans, receipt_rejections)
                                        result['receipt_order_read'] = loaded
                                if (receipt_routes and not receipt_api_attempted and web_helper
                                        and (api_script := receipt_api_script(
                                            receipt_sources, receipt_plans, receipt_rejections, receipt_codes, refusal_codes,
                                            receipt_routes, COOKIE_PATH.search(instruction)[1]))):
                                    receipt_api_attempted = True
                                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                        'script': api_script, 'timeout_sec': 55,
                                    }))
                                    _, batch = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                              json_requirements=output_requirements)
                                    result['receipt_api_batch'] = batch
                                    if writes := batch.get('http_write_responses'):
                                        context.metadata['service_write_responses'] = writes['total']
                                    if batch.get('ok'):
                                        context.metadata['stop_reason'] = 'receipt_api_batch_verified'
                                        output_check_current = False
                                    elif batch.get('http_write_responses'):
                                        pending_reminder = ('Lô nhập API đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, '
                                                            'rồi ghi báo cáo dựa trên các số lượng đã kiểm.')
                            if document_visual_review or document_task.handwritten and verified_outputs:
                                output_review_used = False
                                pending_reminder = (
                                    f"Đối chiếu bản chép nguồn mới {result['path']} với tệp đã lưu. "
                                    "So đúng trường và đúng chứng từ. Sửa trường có khác biệt đã được nét chữ xác nhận "
                                    "rồi mở lại tệp đích. Nếu bản đọc mới còn mơ hồ, kiểm vùng đó trước khi sửa."
                                )
                        if (web_task.delivery_receipts and web_helper and not receipt_html_attempted and not receipt_api_attempted
                                and not context.metadata.get('service_write_responses') and deadline - clock() > 85
                                and call.function.name in {'read_web', 'read_web_rows', 'record_image_text'}
                                and (cookie := COOKIE_PATH.search(instruction))
                                and (receipt_script := receipt_html_script(
                                    receipt_sources, receipt_plans, receipt_rejections, receipt_codes, refusal_codes,
                                    cookie[1], prepared,
                                ))):
                            receipt_html_attempted = True
                            writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                'script': receipt_script, 'timeout_sec': 60,
                            }))
                            _, batch = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                      json_requirements=output_requirements)
                            result['receipt_html_batch'] = batch
                            if writes := batch.get('http_write_responses'):
                                context.metadata['service_write_responses'] = writes['total']
                            if batch.get('ok'):
                                context.metadata['stop_reason'] = 'receipt_html_batch_verified'
                                output_check_current = False
                            elif batch.get('http_write_responses'):
                                pending_reminder = ('Lô form nhập đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, '
                                                    'rồi ghi báo cáo dựa trên số lượng đã đọc lại.')
                        output = json.dumps(result, ensure_ascii=False)
                        model_result = (compact_prefetched_inbox(result)
                                        if web_task.enabled and call.function.name in WEB_READ_TOOLS else result)
                        model_output = output if model_result is result else json.dumps(model_result, ensure_ascii=False)
                        step["tool_calls"].append({
                            "tool_call_id": call.id, "function_name": call.function.name, "arguments": arguments,
                        })
                        step["observation"]["results"].append({
                            "source_call_id": call.id, "content": output, "extra": {"sent_chars": len(model_output)},
                        })
                        write_trajectory(path, trajectory, context, api_key)
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": model_output})
                        if context.metadata.get("stop_reason") in {"receipt_payer_verified", "receipt_api_batch_verified",
                                                                    "receipt_html_batch_verified", "stock_count_verified"}:
                            break
                        if result.get("retail_receipt_workbook", {}).get("ok"):
                            break
                        if (call.function.name == 'write_outputs' and workbook.plan in arguments and result.get('ok')
                                and any(check.get('workbook_values_verified') for check in result.get('output_checks', ()))):
                            context.metadata['output_checks'] = result['output_checks']
                            output_check_current = True
                            if expansion_review:
                                context.metadata['numeric_expansion_review'] = 'verified'
                            elif workbook.plan == 'numeric_expansion' and remaining and deadline - clock() >= 50:
                                expansion_review = numeric_expansion_review(arguments[workbook.plan], result)
                                if expansion_review:
                                    break
                            if not workbook.merged_group_steps:
                                context.metadata['stop_reason'] = 'workbook_values_verified'
                                break
                        if (call.function.name == 'build_reconciliation_report' and result.get('ok')
                                and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS
                                and (reply := reconciliation_reply_options(instruction, report_shape['key_prefix']))):
                            entries = f"report[{report_shape['container_key']!r}]"
                            listing = report_shape['listing_scope']
                            if listing.get('format') == 'json_items':
                                url = listing['url']
                                routes = sorted(reconciliation_routes.get(urlsplit(url)[:2], ()))
                                script = (
                                    'from task_web import apply_reviewed_json_approvals\n'
                                    f'verified_records = apply_reviewed_json_approvals({entries}, {url!r}, {routes!r})'
                                )
                            else:
                                labels, value = reply
                                form_pages = [url for url, source in web_sources.items()
                                              if source.get('data_path') and any(f['method'] == 'POST'
                                                                                for f in source.get('forms', ()))]
                                script = (
                                    'from task_web import apply_reviewed_forms\n'
                                    f'pages = {{url: load_page(url) for url in {form_pages!r}}}\n'
                                    f"verified_records = apply_reviewed_forms({entries}, pages, "
                                    f"source_data['invoices'], {labels!r}, {value!r})"
                                )
                            operation = SimpleNamespace(name='update_web_state', arguments=json.dumps({'script': script}))
                            submitted, execution = await run_tool(
                                environment, operation, json_outputs=json_outputs, web_helper=web_helper,
                                web_sources=web_sources, json_requirements=json_requirements,
                                reconciliation_sources=reconciliation_sources,
                            )
                            add_step(trajectory, 'system', 'Thực thi báo cáo đã kiểm qua giao diện đã quan sát.', extra={
                                'tool': operation.name, 'arguments': submitted, 'result': execution,
                            })
                            updates = execution.get('http_write_responses', {}).get('total', 0)
                            if updates:
                                context.metadata['service_write_responses'] = (
                                    context.metadata.get('service_write_responses', 0) + updates
                                )
                            if execution.get('verified_report_records'):
                                context.metadata['verified_report_records'] = execution['verified_report_records']
                                reconciliation_verified = True
                            else:
                                pending_reminder = (
                                    'Đã thử form từ báo cáo. Đọc lại trạng thái và thư đã gửi trước khi thử phần thiếu. '
                                    + (execution.get('stderr') or execution.get('stdout') or '')[-650:]
                                )
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified:
                                break
                        if (web_task.reconcile_xml and call.function.name == 'update_web_state'
                                and result.get('verified_report_records') and context.metadata.get('service_write_responses')):
                            context.metadata['verified_report_records'] = result['verified_report_records']
                            reconciliation_verified = True
                            break
                    if context.metadata.get('stop_reason') == 'workbook_values_verified':
                        break
                    if context.metadata.get('stop_reason') in {'receipt_payer_verified', 'receipt_api_batch_verified',
                                                               'receipt_html_batch_verified', 'stock_count_verified'}:
                        break
                    if reviewing_expansion:
                        context.metadata['numeric_expansion_review'] = 'write_failed'
                        context.metadata['stop_reason'] = 'workbook_values_verified'
                        break
                    if reconciliation_verified:
                        context.metadata['stop_reason'] = 'web_records_verified'
                        break
                    if approval_terminal:
                        context.metadata['stop_reason'] = 'approval_state_mismatch'
                        break
                    if order_terminal:
                        context.metadata['stop_reason'] = 'order_state_mismatch'
                        break
                    if shop_terminal:
                        context.metadata['stop_reason'] = f'{shop_kind}_state_mismatch'
                        break
                    if images:
                        messages.append({"role": "user", "content": images})
                if stock_basis_path and context.metadata.get('stop_reason') != 'stock_count_verified' and deadline - clock() > 4:
                    restore_report = SimpleNamespace(name='build_json', arguments=json.dumps({
                        'script': ('import json\nfrom pathlib import Path\n'
                                   f'result = json.loads(Path({stock_basis_path!r}).read_text(encoding="utf-8"))'),
                        'timeout_sec': 3,
                    }))
                    _, restored = await run_tool(environment, restore_report, json_outputs=json_outputs,
                                                 json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Lưu báo cáo theo chênh lệch đã tính trước khi ghi phiếu.',
                             extra={'stock_report_basis': stock_basis_path, 'ok': restored.get('ok')})
                    output_check_current = False
                if web_task.delivery_receipts and web_helper and deadline - clock() > 8 and (script := receipt_report_script(
                        receipt_sources, receipt_plans, receipt_rejections, saved_delivery_receipts,
                        receipt_codes, refusal_codes)):
                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({'script': script, 'timeout_sec': 6}))
                    _, written = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Đối chiếu các dòng phiếu đã lưu và ghi báo cáo nhập kho.',
                             extra={'receipt_report': {'receipts': len(saved_delivery_receipts), 'ok': written.get('ok')}})
                    output_check_current = False
                if (verified_credit_report and deadline - clock() > 8 and (script := credit_readback_report_script(
                        json_outputs[0], credit_pending_orders, credit_saved_decisions,
                ))):
                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({'script': script, 'timeout_sec': 5}))
                    _, written = await run_tool(environment, writer, json_outputs=json_outputs,
                                                json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Đối chiếu trạng thái đã lưu và báo cáo công nợ.',
                             extra={'credit_report_readback': {'records': sorted(credit_saved_decisions), 'ok': written.get('ok'),
                                                               'written': written.get('ok') and 'HARNESS_PENDING_CREDIT_REPORT_REVIEW'
                                                               not in written.get('stdout', '')}})
                    output_check_current = False
                if receipt_reasons and deadline - clock() > 15:
                    numbers = list(receipt_source_numbers.values())
                    corrections = {number: next(iter(values)) for source, values in receipt_reasons.items()
                                   if len(values) == 1 and numbers.count(number := receipt_source_numbers[source]) == 1}
                    if corrections:
                        command = receipt_field_update_command(expected_outputs[0], 'ly_do', corrections)
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({'command': command, 'timeout_sec': 10}))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=json_requirements)
                        add_step(trajectory, 'system', 'Đối chiếu lý do nộp trên ảnh và đọc lại CSV.',
                                 extra={'receipt_reason_readback': {'numbers': sorted(corrections), 'ok': written.get('ok')}})
                        output_check_current = False
                if expected_outputs and not output_check_current and deadline - clock() > 8:
                    await inspect_outputs(environment, expected_outputs, output_requirements, context, trajectory,
                                          package=package_output)
        except TimeoutError:
            if not timeout.expired():
                raise
            context.metadata["stop_reason"] = "time_budget"
        finally:
            if wall_watcher is not None:
                wall_watcher.cancel()
                await asyncio.gather(wall_watcher, return_exceptions=True)
            context.metadata["elapsed_wall_seconds"] = round(time() - wall_started, 3)
            write_trajectory(path, trajectory, context, api_key)
