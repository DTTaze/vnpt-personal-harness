"""Expand document reads and save a verified purchase table when possible."""

from __future__ import annotations

import json
import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import record_source_step

from .receipt_tables import filtered_purchase_table

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState
    from personal_harness.agent.source_reads import InitialObservation


def follow_listed_documents(run: RunState, result: dict) -> tuple[dict, list[SimpleNamespace]]:
    sources = run.sources
    task = run.task.document_task
    try:
        paths = json.loads(result["stdout"])
    except (KeyError, ValueError):
        paths = []

    run.context.metadata["source_document_batch_size"] = len(paths)
    unread = [path for path in paths if path not in sources.source_names]
    pdfs = [path for path in unread if path.casefold().endswith(".pdf")]
    images = [path for path in unread if not path.casefold().endswith(".pdf")]
    if task.handwritten:
        run.documents.listed_handwritten_images.update(images)
    if task.retail_receipts:
        run.documents.retail_images.update(images)

    named_images = len(sources.source_names) - sources.named_pdfs
    image_limit = task.image_limit if task.enabled else 4
    calls = [
        SimpleNamespace(name="read_document", arguments=json.dumps({"path": path, "max_pages": 4}))
        for path in pdfs[: 3 - sources.named_pdfs]
    ]
    calls.extend(
        SimpleNamespace(name="view_image", arguments=json.dumps({"path": path}))
        for path in images[: image_limit - named_images]
    )
    return {"ok": True, "source_paths": paths}, calls


def follow_document_pages(run: RunState, observation: InitialObservation) -> list[SimpleNamespace]:
    result = observation.result
    last_page = result.get("page_count")
    if not last_page:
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
