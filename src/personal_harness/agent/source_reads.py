"""Schedule the initial reads and record observations before model turns."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.decisions import (
    rejected_document_marks,
    required_document_field,
)
from personal_harness.documents.initial_reads import (
    follow_document_pages,
    follow_listed_documents,
    record_initial_frames,
    save_initial_purchase_table,
)
from personal_harness.documents.source_listing import (
    SOURCE_IMAGE_LIMIT,
    read_source_listing,
)
from personal_harness.web.evidence.mail import compact_prefetched_inbox
from personal_harness.web.initial_reads import (
    STOCK_NAVIGATION_LABELS,
    InitialWebNavigation,
    observe_initial_reconciliation,
    prefetch_initial_inbox,
    read_initial_reconciliation_details,
    remember_initial_web_page,
)

from .run_state import LoopAction
from .task_sources import initial_reads
from .trajectory import record_system_step

if TYPE_CHECKING:
    from .run_state import RunState


@dataclass(frozen=True, slots=True)
class InitialObservation:
    tool: str
    arguments: dict
    result: dict

    def record(self) -> dict:
        return {"tool": self.tool, "arguments": self.arguments, "result": self.result}


async def read_initial_sources(run: RunState) -> LoopAction | None:
    calls = _schedule_initial_reads(run)
    navigation = (
        InitialWebNavigation(2, STOCK_NAVIGATION_LABELS)
        if run.task.web_task.stock_count_window
        else InitialWebNavigation(1)
    )
    for call in calls:
        observation = await _read_source(run, call)
        result = observation.result
        if observation.tool == "run_shell" and result.get("ok"):
            calls.extend(follow_listed_documents(run, result["source_paths"]))
        if observation.tool == "read_document":
            calls.extend(follow_document_pages(run, observation))
        record_initial_frames(run, observation)
        if observation.tool == "read_web":
            await prefetch_initial_inbox(run, observation)
        record_system_step(run, "Đọc nguồn được chỉ định trong đề.", {"initial_read": observation.record()})
        if not result.get("ok"):
            continue
        if observation.tool == "read_document" and await save_initial_purchase_table(run, observation):
            return LoopAction.BREAK

        observe_initial_reconciliation(run, observation)
        if run.task.screen_decisions and observation.tool == "read_document":
            _record_desktop_policy(run, observation.result)
        _remember_source_for_model(run, observation)

        if observation.tool == "read_web":
            remember_initial_web_page(run, observation)
            if run.task.web_task.enabled and (next_page := navigation.follow(run.instruction, observation)):
                calls.append(next_page)
            await read_initial_reconciliation_details(run, result["pages"])
    return None


async def _read_source(run: RunState, call: SimpleNamespace) -> InitialObservation:
    if call.name == "run_shell":
        arguments = json.loads(call.arguments)
        result = await read_source_listing(run.environment, arguments["command"])
    else:
        _scope_tender_index(run, call)
        arguments, result = await run.run_tool(run.environment, call)
    return InitialObservation(call.name, arguments, result)


def _schedule_initial_reads(run: RunState) -> list[SimpleNamespace]:
    task = run.task
    if task.local_desktop:
        calls = [
            call
            for call in initial_reads(run.instruction, local_documents=True)
            if call.name == "read_document"
        ]
    elif task.app_write or task.web_task.enabled:
        calls = initial_reads(run.instruction, web_workflow=task.web_task.enabled)
    else:
        calls = list(task.workbook.reads or task.document_task.reads)

    sources = run.sources
    if run.tree.contact_sheets:
        capacity = max(0, SOURCE_IMAGE_LIMIT - len(run.tree.contact_sheets))
        paths = [*run.tree.contact_sheets, *sources.detail_images[:capacity]]
        calls = [SimpleNamespace(name="view_image", arguments=json.dumps({"path": path})) for path in paths]
    sources.single_pdf = task.document_task.enabled and len(calls) == 1 and calls[0].name == "read_document"
    sources.source_names = {
        json.loads(call.arguments)["path"] for call in calls if call.name in ("read_document", "view_image")
    }
    sources.named_pdfs = sum(path.casefold().endswith(".pdf") for path in sources.source_names)
    sources.source_images = []
    if task.document_task.retail_receipts:
        run.documents.retail_images.update(
            path for path in sources.source_names if not path.casefold().endswith(".pdf")
        )

    web = run.web
    web.reconciliation_pdf_seen = False
    web.reconciliation_pdf_index = None
    web.reconciliation_visual_orders = []
    web.reconciliation_indexed_orders = []
    return calls


def _scope_tender_index(run: RunState, call: SimpleNamespace) -> None:
    transaction = run.task.web_task.shop_transaction
    if call.name != "index_pdfs" or not transaction or transaction.kind != "tender":
        return
    arguments = json.loads(call.arguments)
    if arguments["path"].rstrip("/") == transaction.scope["directory"].rstrip("/"):
        call.arguments = json.dumps({**arguments, "row_layout": True, "max_pages": 6})


def _record_desktop_policy(run: RunState, result: dict) -> None:
    desktop = run.desktop
    reason_codes = run.task.x11_reason_codes
    policy = " ".join(result.get("lines", ()))
    desktop.x11_running_balance |= all(
        term in policy.casefold() for term in ("số dư", "theo thứ tự", "còn lại")
    )
    desktop.x11_reject_marks.extend(
        mark for mark in rejected_document_marks(policy, reason_codes) if mark not in desktop.x11_reject_marks
    )
    desktop.x11_reject_marks = desktop.x11_reject_marks[:4]
    if desktop.x11_document_field is None:
        desktop.x11_document_field = required_document_field(policy, reason_codes)


def _remember_source_for_model(run: RunState, observation: InitialObservation) -> None:
    record = observation.record()
    if run.task.web_task.enabled and observation.tool == "read_web":
        record["result"] = compact_prefetched_inbox(observation.result)
    run.sources.prepared.append(record)
