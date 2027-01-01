"""Schedule the initial reads and record observations before model turns."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.decisions import remember_decision_policy
from personal_harness.documents.initial_reads import (
    follow_document_pages,
    follow_listed_documents,
    record_initial_frames,
    save_initial_purchase_table,
)
from personal_harness.documents.runtime_state import InitialDocumentSources
from personal_harness.documents.source_listing import (
    SOURCE_IMAGE_LIMIT,
    partition_document_paths,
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
from .task_sources import initial_document_reads, initial_web_reads
from .trajectory import record_system_step

if TYPE_CHECKING:
    from personal_harness.web.task_profile import ShopTransaction

    from .run_state import RunState


@dataclass(frozen=True, slots=True)
class InitialObservation:
    tool: str
    arguments: dict
    result: dict

    def record(self) -> dict:
        return {"tool": self.tool, "arguments": self.arguments, "result": self.result}


async def read_initial_sources(run: RunState) -> LoopAction | None:
    initial_calls = _initial_read_calls(run)
    _remember_initial_document_sources(run, initial_calls)
    pending = deque(initial_calls)
    navigation = (
        InitialWebNavigation(2, STOCK_NAVIGATION_LABELS)
        if run.task.web_task.stock_count_window
        else InitialWebNavigation(1)
    )
    while pending:
        observation = await _read_source(run, pending.popleft())
        result = observation.result
        pending.extend(_document_followups(run, observation))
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
            policy = " ".join(result.get("lines", ()))
            remember_decision_policy(run.desktop, policy, run.task.x11_reason_codes)
        _remember_source_for_model(run, observation)

        if observation.tool == "read_web":
            remember_initial_web_page(run, observation)
            if run.task.web_task.enabled and (next_page := navigation.follow(run.instruction, observation)):
                pending.append(next_page)
            await read_initial_reconciliation_details(run, result["pages"])
    return None


async def _read_source(run: RunState, call: SimpleNamespace) -> InitialObservation:
    if call.name == "run_shell":
        arguments = json.loads(call.arguments)
        result = await read_source_listing(run.environment, arguments["command"])
    else:
        call = _tender_index_request(call, run.task.web_task.shop_transaction)
        arguments, result = await run.run_tool(run.environment, call)
    return InitialObservation(call.name, arguments, result)


def _initial_read_calls(run: RunState) -> list[SimpleNamespace]:
    if run.tree.contact_sheets:
        capacity = max(0, SOURCE_IMAGE_LIMIT - len(run.tree.contact_sheets))
        paths = [*run.tree.contact_sheets, *run.sources.detail_images[:capacity]]
        return [SimpleNamespace(name="view_image", arguments=json.dumps({"path": path})) for path in paths]

    task = run.task
    if task.local_desktop:
        return [
            call
            for call in initial_document_reads(run.instruction)
            if call.name == "read_document"
        ]
    if task.web_task.enabled:
        return initial_web_reads(run.instruction)
    if task.app_write:
        return initial_document_reads(run.instruction, require_entry_url=True)
    return task.workbook.reads or task.document_task.reads


def _remember_initial_document_sources(run: RunState, calls: list[SimpleNamespace]) -> None:
    task = run.task.document_task
    documents = run.documents
    pdfs, other = partition_document_paths(
        json.loads(call.arguments)["path"] for call in calls if call.name in ("read_document", "view_image")
    )
    documents.initial_sources = InitialDocumentSources(
        pdf_paths=frozenset(pdfs),
        other_paths=frozenset(other),
        single_document_read=task.enabled and len(calls) == 1 and calls[0].name == "read_document",
    )
    if task.retail_receipts:
        documents.retail_images.update(documents.initial_sources.other_paths)


def _tender_index_request(call: SimpleNamespace, transaction: ShopTransaction | None) -> SimpleNamespace:
    if call.name != "index_pdfs" or not transaction or transaction.kind != "tender":
        return call
    arguments = json.loads(call.arguments)
    if arguments["path"].rstrip("/") != transaction.scope["directory"].rstrip("/"):
        return call
    return SimpleNamespace(name=call.name, arguments=json.dumps({**arguments, "row_layout": True, "max_pages": 6}))


def _document_followups(run: RunState, observation: InitialObservation) -> list[SimpleNamespace]:
    if observation.tool == "run_shell" and observation.result.get("ok"):
        return follow_listed_documents(run, observation.result["source_paths"])
    if observation.tool == "read_document":
        return follow_document_pages(run, observation)
    return []


def _remember_source_for_model(run: RunState, observation: InitialObservation) -> None:
    record = observation.record()
    if run.task.web_task.enabled and observation.tool == "read_web":
        record["result"] = compact_prefetched_inbox(observation.result)
    run.sources.prepared.append(record)
