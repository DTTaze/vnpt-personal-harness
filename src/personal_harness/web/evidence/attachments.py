"""Build a saved attachment index with bounded, independent image reads."""

from __future__ import annotations

import asyncio
import json
import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.tools.runtime import run_tool

from ..transport.read_programs import ATTACHMENT_INDEX_PROGRAM

if TYPE_CHECKING:
    from harbor.environments.base import BaseEnvironment

_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")
_MAX_ATTACHMENT_IMAGES = 4
_MAX_OCR_TEXT_CHARS = 1800
_MAX_MARKED_ROWS = 10
_MAX_MARKED_ROW_CHARS = 200
_OCR_BATCH_TIMEOUT_SECONDS = 12
_ATTACHMENT_INDEX_TIMEOUT_SECONDS = 12


def web_pdf_batch(result: dict) -> dict | None:
    batch = result.get("pdf_batch")
    if not batch:
        return None
    pages = result["pages"]
    images = list(
        dict.fromkeys(
            path
            for page in pages
            for attachment in page.get("attachments", ())
            if (path := attachment.get("file_path")) and path.casefold().endswith(_IMAGE_SUFFIXES)
        )
    )[:_MAX_ATTACHMENT_IMAGES]
    return {
        **batch,
        "helper_dir": result["helper_dir"],
        "batch_index": result.get("batch_index"),
        "images": images,
        "possible_mail_listing": pages[0].get("data_path") if len(pages) == 1 else None,
    }


async def link_web_pdf_index(
    environment: BaseEnvironment,
    batch: dict | None,
    indexed: dict,
    *,
    recognize_images: bool = False,
    mail_list_path: str | None = None,
) -> dict:
    if not (batch and batch["count"] and batch.get("batch_index") and indexed.get("index_path")):
        return {}
    records = {}
    if recognize_images and batch["images"] and not indexed.get("ocr_error"):
        records = await _recognize_attachment_images(environment, batch["images"])
    arguments = [
        batch["helper_dir"],
        batch["batch_index"]["path"],
        indexed["index_path"],
        json.dumps(records, ensure_ascii=False),
        mail_list_path or batch["possible_mail_listing"] or "",
    ]
    return await _save_attachment_index(environment, arguments)


async def _recognize_attachment_images(environment: BaseEnvironment, paths: list[str]) -> dict[str, dict]:
    reads: dict[str, asyncio.Task[dict | None]] = {}
    try:
        async with asyncio.timeout(_OCR_BATCH_TIMEOUT_SECONDS), asyncio.TaskGroup() as group:
            for path in paths:
                reads[path] = group.create_task(_read_attachment_image(environment, path))
    except TimeoutError:
        # The group has stopped unfinished reads. Completed evidence is still available for the index.
        pass
    return {
        path: record
        for path, read in reads.items()
        if not read.cancelled() and (record := read.result()) is not None
    }


async def _read_attachment_image(environment: BaseEnvironment, path: str) -> dict | None:
    call = SimpleNamespace(name="ocr_image", arguments=json.dumps({"path": path, "visual_check": True}))
    try:
        _, result = await run_tool(environment, call)
    except OSError:
        return None

    lines = result.get("lines")
    if not (
        result.get("ok")
        and isinstance(lines, list)
        and lines
        and all(isinstance(line, str) for line in lines)
    ):
        return None
    record = {"source": "ocr", "text": "\n".join(lines)[:_MAX_OCR_TEXT_CHARS]}
    if marks := _read_marked_rows(result.get("marked_rows")):
        record["marked_rows"] = marks
    return record


def _read_marked_rows(rows: object) -> list[dict]:
    if not isinstance(rows, list):
        return []
    return [
        {**row, "text": row["text"][:_MAX_MARKED_ROW_CHARS]}
        for row in rows[:_MAX_MARKED_ROWS]
        if isinstance(row, dict) and isinstance(row.get("mark"), str) and isinstance(row.get("text"), str)
    ]


async def _save_attachment_index(environment: BaseEnvironment, arguments: list[str]) -> dict:
    command = shlex.join(["python3", "-X", "utf8", "-c", ATTACHMENT_INDEX_PROGRAM, *arguments])
    call = SimpleNamespace(
        name="run_shell",
        arguments=json.dumps({"command": command, "timeout_sec": _ATTACHMENT_INDEX_TIMEOUT_SECONDS}),
    )
    _, result = await run_tool(environment, call)
    if not result.get("ok"):
        return {}
    try:
        index = json.loads(result.get("stdout", ""))
    except (TypeError, ValueError):
        return {}
    if isinstance(index, dict) and isinstance(index.get("path"), str) and index["path"]:
        return index
    return {}
