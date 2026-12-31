"""Harbor entry point for the VNPT personal harness."""

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.models.model_api_format import ModelApiFormat
from openai import AsyncOpenAI
from pydantic import Field

from .agent.deadline import RunDeadline, align_wall_deadline, watch_wall_deadline
from .agent.run_loop import run_agent
from .agent.run_state import RunState
from .agent.task_sources import (
    declared_mail_labels,
    initial_reads,
    needs_web_plan,
    reads_web_attachments,
    requested_inbox_day,
    requires_web_write,
)
from .agent.turns.history import bounded_messages, solving_messages
from .desktop.frames import preserve_desktop_frame
from .tools.runtime import run_tool
from .web.evidence.mail import compact_prefetched_inbox, prefetch_inbox_day
from .web.evidence.reconciliation import (
    ledger_reference_rule,
    pending_report_scope,
    reconciliation_api_reads,
    reconciliation_listing_reads,
)
from .web.evidence.sources import (
    named_web_links,
    observed_mail_table,
    observed_post_forms,
    remember_web_batch,
    saved_web_sources,
    web_ocr_visual_source,
)

__all__ = [
    "MAX_TURNS",
    "TIMEOUT_CLEANUP_SECONDS",
    "TIME_BUDGET_SECONDS",
    "MinimalAgent",
    "MinimalAgentOptions",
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
GATEWAY_RETRIES = 2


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
        timing = RunDeadline.start(TIME_BUDGET_SECONDS - TIMEOUT_CLEANUP_SECONDS)
        run = RunState(
            agent=self,
            instruction=instruction,
            environment=environment,
            context=context,
            run_tool=run_tool,
            time=timing,
        )
        await run_agent(run, AsyncOpenAI)
