"""Application evidence and desktop workflow progress for one task."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .workflows.correspondence.reports import CorrespondenceReplyPlan

MAX_CORRESPONDENCE_REPORT_ATTEMPTS = 3


@dataclass(slots=True, repr=False)
class DesktopEvidence:
    approval_attempted: set | None = field(default_factory=set)
    approval_details: dict = field(default_factory=dict)
    approval_readbacks: dict = field(default_factory=dict)
    checkpoints: dict = field(default_factory=dict)
    confirmed: dict = field(default_factory=dict)
    crop_reads: dict = field(default_factory=dict)
    initial_scoped_review_rows: list = field(default_factory=list)
    observed_desktop_documents: set = field(default_factory=set)
    pending_review_used: bool = False
    policy_text: dict = field(default_factory=dict)
    progress: dict = field(default_factory=dict)
    recorded_desktop_documents: set = field(default_factory=set)
    remote_view: Any = None
    saved_approval_report: Any = None
    unchanged_clicks: int = 0
    unchanged_remote_actions: Any = None
    x11_decision_panel: Any = None
    x11_document_field: Any = None
    x11_empty_recovery_used: bool = False
    x11_plan_batch_requested: bool = False
    x11_reject_marks: list = field(default_factory=list)
    x11_report_only_recovery: bool = False
    x11_require_action: bool = False
    x11_running_balance: bool = False
    x11_saved_decision: bool = False
    x11_table_maxima: list = field(default_factory=list)
    x11_unchanged_action: Any = None
    x11_view: Any = None


@dataclass(slots=True, repr=False)
class CreditEvidence:
    calculated_orders: dict = field(default_factory=dict)
    calculation_attempts: int = 0
    calculation_for: Any = None
    input_repairs: set = field(default_factory=set)
    order_open_attempts: set = field(default_factory=set)
    order_readbacks: dict = field(default_factory=dict)
    pending_orders: dict = field(default_factory=dict)
    policy_scrolled: bool = False
    profile_limits: dict = field(default_factory=dict)
    profiles_attempted: set = field(default_factory=set)
    queue_attempts: set = field(default_factory=set)
    queue_departures: set = field(default_factory=set)
    resume_requested: bool = False
    saved_decisions: dict = field(default_factory=dict)
    source_rows: dict = field(default_factory=dict)
    sources_attempted: set = field(default_factory=set)
    sources_read: set = field(default_factory=set)


@dataclass(slots=True, repr=False)
class CorrespondenceEvidence:
    accepted: set = field(default_factory=set)
    close_visited: set = field(default_factory=set)
    closed: set = field(default_factory=set)
    compose_reveal: set = field(default_factory=set)
    draft: Any = None
    frames: dict = field(default_factory=dict)
    inbox: dict = field(default_factory=dict)
    initial_inbox: Any = None
    plan: Any = None
    previews: dict = field(default_factory=dict)
    reference_visit_attempts: set[str] = field(default_factory=set)
    report_attempts: int = 0
    resume_requested: bool = False
    send_attempts: set = field(default_factory=set)
    sent: dict = field(default_factory=dict)
    status_codes: dict = field(default_factory=dict)
    support_label: Any = None
    tickets: dict = field(default_factory=dict)

    def remember_published_plan(self, plan: CorrespondenceReplyPlan) -> None:
        if self.draft:
            reply = plan.replies.get(self.draft)
            if reply is None or (self.plan or {}).get(self.draft) != reply:
                self.draft = None
        self.plan = {record: list(values) for record, values in plan.replies.items()}
        self.accepted = set(plan.accepted_tickets)


@dataclass(slots=True, repr=False)
class QuotationEvidence:
    build_attempts: int = 0
    capture: Callable[..., Awaitable[dict]] = field(init=False)
    current_image: list = field(init=False)
    draft_text: Callable[..., Awaitable[str]] = field(init=False)
    evidence: Any = None
    expected_reply: Any = None
    facts: dict = field(default_factory=dict)
    images: list = field(default_factory=list)
    reply_verified: bool = False
    send_attempted: bool = False
    structured_quotation_tool: Any = None
