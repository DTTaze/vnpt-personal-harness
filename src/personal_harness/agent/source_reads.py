"""Schedule the initial reads and record observations before model turns."""

from __future__ import annotations

import json
from collections.abc import Sequence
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
    save_initial_purchase_table,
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
from .trajectory import record_source_step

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
        _scope_tender_index(run, call)
        arguments, result = await run.run_tool(run.environment, call)
        if call.name == "run_shell" and result.get("ok"):
            result, followups = follow_listed_documents(run, result)
            calls.extend(followups)

        observation = InitialObservation(call.name, arguments, result)
        if observation.tool == "read_document":
            calls.extend(follow_document_pages(run, observation))
        _record_initial_frames(run, observation)
        if observation.tool == "read_web":
            await prefetch_initial_inbox(run, observation)
        record_source_step(run, "Đọc nguồn được chỉ định trong đề.", {"initial_read": observation.record()})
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
        paths = [*run.tree.contact_sheets, *sources.detail_images[: max(0, 4 - len(run.tree.contact_sheets))]]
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
    if call.name != "index_pdfs" or not transaction or transaction[0] != "tender":
        return
    arguments = json.loads(call.arguments)
    if arguments["path"].rstrip("/") == transaction[1]["directory"].rstrip("/"):
        call.arguments = json.dumps({**arguments, "row_layout": True, "max_pages": 6})


def _record_initial_frames(run: RunState, observation: InitialObservation) -> None:
    result = observation.result
    tree = run.tree
    task = run.task
    documents = run.documents
    for frame in (*result.get("checkpoints", ()), result):
        encoded = frame.pop("image_base64", None)
        if not encoded:
            continue
        path = result["path"]
        panels = tree.contact_sheets.get(path)
        if tree.plan_writer == "summarize_logs" or tree.config_source:
            tree.observed_tree_sources.add(path)
            tree.observed_tree_sources.update(name for name, _ in tree.contact_sheets.get(path, ()))
        if frame is result:
            if task.web_task.enabled:
                run.web.image_paths.add((path, result.get("page")))
            if task.document_task.handwritten:
                documents.opened_handwritten_images.add(path)
            if task.document_task.retail_receipts and path in documents.retail_images:
                documents.read_retail_images.add(path)

        section = observation.arguments.get("section")
        caption = (
            f"Ảnh ghép {path}. Ghi lại dấu và giá trị theo từng bảng, "
            "từ trên xuống theo [nguồn, trang]: " + json.dumps(panels, ensure_ascii=False)
            if path in tree.contact_sheets
            else _image_caption(
                frame, observation, frame.get("size") if task.document_task.handwritten else None
            )
        )
        frame_parts = [
            {"type": "text", "text": caption},
            {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}},
        ]
        run.sources.source_images.extend(frame_parts)
        if task.document_task.handwritten and frame is result and observation.tool == "view_image":
            frame_key = path, frame.get("page"), tuple(frame.get("region") or ())
            documents.document_review_frames[frame_key] = frame_parts
        elif task.document_task.review_signer and section == "content_end":
            documents.document_review_frames[path, frame.get("page"), ()] = frame_parts


def _image_caption(frame: dict, observation: InitialObservation, original_size: Sequence[int] | None) -> str:
    page_label = f", trang {frame['page']}" if "page" in frame else ""
    if observation.arguments.get("section") == "content_end":
        page_label += ", phần cuối có chữ trên trang để đối chiếu chữ ký và họ tên"
    if frame.get("panels"):
        page_label += ". Số trên ảnh ứng với từng tệp và trang trong panels"
    caption = f"Ảnh nguồn được chỉ định trong đề: {observation.result['path']}{page_label}."
    if original_size:
        caption += f" Kích thước gốc {original_size[0]} × {original_size[1]} pixel."
    return caption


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
