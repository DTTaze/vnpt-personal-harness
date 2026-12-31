"""Group the evidence and restrictions for one tool invocation."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment


@dataclass(frozen=True, slots=True)
class OutputToolContext:
    expected_paths: Sequence[str] = ()
    json_paths: Sequence[str] = ()
    requirements: dict | None = None


@dataclass(frozen=True, slots=True)
class VisualToolContext:
    desktop: dict | None = None
    observed_images: Collection[str] | None = None


class WebWriteGate(Enum):
    OPEN = "open"
    REPORT_REQUIRED = "web_report_required"
    PLAN_REQUIRED = "web_plan_required"

    @classmethod
    def from_requirements(cls, *, report_required: bool, plan_required: bool) -> WebWriteGate:
        if report_required:
            return cls.REPORT_REQUIRED
        if plan_required:
            return cls.PLAN_REQUIRED
        return cls.OPEN


@dataclass(frozen=True, slots=True)
class WebWriteContext:
    gate: WebWriteGate = WebWriteGate.OPEN
    plan_path: str | None = None
    mail_labels: Sequence[str] = ()
    mail_day: str | None = None
    reconciliation_sources: dict | None = None
    stock_scope: dict | None = None
    stock_report_sources: dict | None = None
    receipt_rejections: dict | None = None


@dataclass(frozen=True, slots=True)
class WebToolContext:
    helper: str = ""
    sources: dict | None = None
    prefetched_batch: dict | None = None
    observed_batches: dict | None = None
    inherit_listing_fields: bool = False
    receipt_transcriptions: Sequence[dict] = ()
    writes: WebWriteContext = field(default_factory=WebWriteContext)

    def remember_form_response(self, url: str, cookie_file: str | None, forms: list[dict]) -> None:
        if self.sources is not None:
            self.sources[url] = {**self.sources.get(url, {}), "cookie_file": cookie_file, "forms": forms}


@dataclass(frozen=True, slots=True)
class ToolContext:
    outputs: OutputToolContext = field(default_factory=OutputToolContext)
    visual: VisualToolContext = field(default_factory=VisualToolContext)
    web: WebToolContext = field(default_factory=WebToolContext)


@dataclass(frozen=True, slots=True)
class ToolRequest:
    environment: BaseEnvironment
    name: str
    arguments: dict
    context: ToolContext


def context_from_tool_keywords(options: dict) -> ToolContext:
    """Adapt the original keyword-based call sites to the tool contexts."""
    values = options.copy()
    outputs = OutputToolContext(
        expected_paths=values.pop("expected_outputs", ()),
        json_paths=values.pop("json_outputs", ()),
        requirements=values.pop("json_requirements", None),
    )
    visual = VisualToolContext(
        desktop=values.pop("remote_desktop", None),
        observed_images=values.pop("observed_image_paths", None),
    )
    gate = WebWriteGate.from_requirements(
        report_required=values.pop("web_report_required", False),
        plan_required=values.pop("web_plan_required", False),
    )
    writes = WebWriteContext(
        gate=gate,
        plan_path=values.pop("web_plan_path", None),
        mail_labels=values.pop("mail_labels", ()),
        mail_day=values.pop("mail_plan_day", None),
        reconciliation_sources=values.pop("reconciliation_sources", None),
        stock_scope=values.pop("stock_write_scope", None),
        stock_report_sources=values.pop("stock_report_sources", None),
        receipt_rejections=values.pop("receipt_rejections", None),
    )
    web = WebToolContext(
        helper=values.pop("web_helper", ""),
        sources=values.pop("web_sources", None),
        prefetched_batch=values.pop("prefetched_web_batch", None),
        observed_batches=values.pop("observed_web_batches", None),
        inherit_listing_fields=values.pop("inherit_listing_fields", False),
        receipt_transcriptions=values.pop("receipt_transcriptions", ()),
        writes=writes,
    )
    if values:
        unexpected = next(iter(values))
        raise TypeError(f"run_tool() got an unexpected keyword argument {unexpected!r}")
    return ToolContext(outputs=outputs, visual=visual, web=web)
