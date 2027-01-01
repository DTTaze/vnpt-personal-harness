"""Expand document reads and save a verified purchase table when possible."""

from __future__ import annotations

import json
import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_source_step

from .receipt_tables import filtered_purchase_table
from .source_listing import SOURCE_IMAGE_LIMIT, SOURCE_PDF_LIMIT, SOURCE_PDF_PAGES
from .visual_frames import ObservedImage, checkpoints_and_result

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState
    from personal_harness.agent.source_reads import InitialObservation


def follow_listed_documents(run: RunState, paths: list[str]) -> list[SimpleNamespace]:
    sources = run.sources
    task = run.task.document_task
    run.context.metadata["source_document_batch_size"] = len(paths)
    unread = [path for path in paths if path not in sources.source_names]
    pdfs = [path for path in unread if path.casefold().endswith(".pdf")]
    images = [path for path in unread if not path.casefold().endswith(".pdf")]
    if task.handwritten:
        run.documents.listed_handwritten_images.update(images)
    if task.retail_receipts:
        run.documents.retail_images.update(images)

    named_images = len(sources.source_names) - sources.named_pdfs
    image_limit = task.image_limit if task.enabled else SOURCE_IMAGE_LIMIT
    pdf_capacity = max(0, SOURCE_PDF_LIMIT - sources.named_pdfs)
    image_capacity = max(0, image_limit - named_images)
    calls = [
        SimpleNamespace(name="read_document", arguments=json.dumps({"path": path, "max_pages": SOURCE_PDF_PAGES}))
        for path in pdfs[:pdf_capacity]
    ]
    calls.extend(
        SimpleNamespace(name="view_image", arguments=json.dumps({"path": path}))
        for path in images[:image_capacity]
    )
    return calls


def follow_document_pages(run: RunState, observation: InitialObservation) -> list[SimpleNamespace]:
    result = observation.result
    last_page = result.get("page_count")
    if result.get("ok") is not True or type(last_page) is not int or last_page < 1:
        return []

    requests = []
    if run.sources.single_pdf:
        if result.get("hint"):
            requests.extend({"page": page} for page in sorted({1, last_page}))
        if run.task.document_task.review_signer:
            requests.append({"page": last_page, "section": "content_end"})
    if run.task.web_task.enabled and result.get("hint") and last_page == 1:
        requests.append({"page": 1})
    return [
        SimpleNamespace(
            name="view_image", arguments=json.dumps({"path": observation.arguments["path"], **request})
        )
        for request in requests
    ]


def record_initial_frames(run: RunState, observation: InitialObservation) -> None:
    result = observation.result
    source = result.get("path") or result.get("index_path") or observation.arguments.get("path")
    section = observation.arguments.get("section")
    task = run.task.document_task
    for frame in checkpoints_and_result(result):
        image = ObservedImage.take(frame, source)
        if image is None or not (path := image.path):
            continue

        run.tree.remember_image_source(path)
        if frame is result:
            _remember_primary_image(run, image)
        if panels := run.tree.contact_sheets.get(path):
            caption = (
                f"Ảnh ghép {path}. Ghi lại dấu và giá trị theo từng bảng, "
                "từ trên xuống theo [nguồn, trang]: " + json.dumps(panels, ensure_ascii=False)
            )
        else:
            caption = _initial_image_caption(image, section, show_size=task.handwritten)
        parts = [{"type": "text", "text": caption}, image.image_part()]
        run.sources.source_images.extend(parts)
        if task.handwritten and frame is result and observation.tool == "view_image":
            run.documents.document_review_frames[path, image.page, tuple(image.region or ())] = parts
        elif task.review_signer and section == "content_end":
            run.documents.document_review_frames[path, image.page, ()] = parts


def _remember_primary_image(run: RunState, image: ObservedImage) -> None:
    path = image.path
    task = run.task.document_task
    documents = run.documents
    if run.task.web_task.enabled:
        run.web.image_paths.add((path, image.page))
    if task.handwritten:
        documents.opened_handwritten_images.add(path)
    if task.retail_receipts and path in documents.retail_images:
        documents.read_retail_images.add(path)


def _initial_image_caption(image: ObservedImage, section: str | None, *, show_size: bool) -> str:
    page_label = f", trang {image.page}" if image.page is not None else ""
    if section == "content_end":
        page_label += ", phần cuối có chữ trên trang để đối chiếu chữ ký và họ tên"
    if image.frame.get("panels"):
        page_label += ". Số trên ảnh ứng với từng tệp và trang trong panels"
    caption = f"Ảnh nguồn được chỉ định trong đề: {image.path}{page_label}."
    if show_size and (size := image.size):
        caption += f" Kích thước gốc {size[0]} × {size[1]} pixel."
    return caption


async def save_initial_purchase_table(run: RunState, observation: InitialObservation) -> bool:
    outputs = run.outputs
    if not run.sources.single_pdf or len(outputs.expected_outputs) != 1:
        return False
    output = outputs.expected_outputs[0]
    if not output.casefold().endswith(".csv"):
        return False
    rows = filtered_purchase_table(run.instruction, observation.result)
    if rows is None:
        return False

    writer = SimpleNamespace(
        name="write_outputs", arguments=json.dumps({"command": _purchase_table_command(output, rows)})
    )
    _, written = await run.run_tool(
        run.environment,
        writer,
        expected_outputs=outputs.expected_outputs,
        json_requirements=outputs.output_requirements,
    )
    checks = written.get("output_checks", [])
    record_source_step(
        run,
        "Lọc toàn bộ bảng PDF và đọc lại CSV đã lưu.",
        {"purchase_rows": len(rows), "output_checks": checks},
    )
    if not written.get("ok"):
        return False
    run.context.metadata["stop_reason"] = "purchase_table_verified"
    run.context.metadata["output_checks"] = checks
    return True


def _purchase_table_command(output: str, rows: list) -> str:
    script = (
        "import csv\nfrom pathlib import Path\n"
        f"rows = {rows!r}\npath = Path({output!r})\npath.parent.mkdir(parents=True, exist_ok=True)\n"
        "with path.open('w', encoding='utf-8', newline='') as stream:\n"
        "    csv.writer(stream).writerows(rows)\n"
        "with path.open(encoding='utf-8', newline='') as stream:\n"
        "    if list(csv.reader(stream)) != [[code, name, str(amount)] for code, name, amount in rows]:\n"
        "        raise ValueError('CSV readback mismatch')\n"
    )
    return shlex.join(["python3", "-X", "utf8", "-c", script])
