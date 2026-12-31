"""Collect inbox evidence and connect attachments to source messages."""

import asyncio
import json
import re
import shlex
from types import SimpleNamespace

from ...tools.runtime import run_tool
from .sources import saved_web_sources


def inbox_day_rows(pages, day, *, attachments):
    candidates = []
    for page in pages:
        if not page.get("data_path"):
            continue
        for table in page.get("tables", []):
            headers = [
                " ".join(value.casefold().split()) for value in table.get("headers", ())
            ]
            if not {"người gửi", "tiêu đề"} <= set(headers):
                continue
            for column, header in enumerate(headers):
                if header not in {"nhận lúc", "ngày nhận", "thời điểm nhận"}:
                    continue
                examples = [
                    row[column].split()[0]
                    for row in table.get("sample_rows", ())
                    if len(row) > column and row[column].strip()
                ]
                for pattern, date_format in (
                    (r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"),
                    (r"\d{2}/\d{2}/\d{4}", "%d/%m/%Y"),
                ):
                    if examples and all(
                        re.fullmatch(pattern, value) for value in examples
                    ):
                        candidates.append(
                            {
                                "data_path": page["data_path"],
                                "table_index": table["index"],
                                "cell_prefix": {
                                    "column": column,
                                    "value": day.strftime(date_format),
                                },
                                "download_attachments": attachments,
                            }
                        )
    return candidates[0] if len(candidates) == 1 else None


def web_pdf_batch(result):
    if batch := result.get("pdf_batch"):
        images = list(
            dict.fromkeys(
                path
                for page in result["pages"]
                for attachment in page.get("attachments", ())
                if (path := attachment.get("file_path"))
                and path.casefold().endswith(
                    (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp")
                )
            )
        )[:4]
        single_page = (
            result["pages"][0].get("data_path") if len(result["pages"]) == 1 else None
        )
        return {
            **batch,
            "helper_dir": result["helper_dir"],
            "batch_index": result.get("batch_index"),
            "images": images,
            "possible_mail_listing": single_page,
        }
    return None


async def link_web_pdf_index(
    environment, batch, indexed, *, recognize_images=False, mail_list_path=None
):
    if not (
        batch
        and batch["count"]
        and batch.get("batch_index")
        and indexed.get("index_path")
    ):
        return {}
    image_records = {}
    if recognize_images and batch["images"] and not indexed.get("ocr_error"):
        reads = [
            SimpleNamespace(
                name="ocr_image",
                arguments=json.dumps({"path": path, "visual_check": True}),
            )
            for path in batch["images"]
        ]
        try:
            async with asyncio.timeout(12):
                results = await asyncio.gather(
                    *(run_tool(environment, read) for read in reads)
                )
        except TimeoutError:
            pass
        else:
            for args, result in results:
                if not (result.get("ok") and result.get("lines")):
                    continue
                record = {"source": "ocr", "text": "\n".join(result["lines"])[:1800]}
                if marked := result.get("marked_rows"):
                    record["marked_rows"] = [
                        {**row, "text": row["text"][:200]} for row in marked[:10]
                    ]
                image_records[args["path"]] = record
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            "import json,sys; sys.path.insert(0,sys.argv[1]); "
            "from task_web import save_web_attachment_index; "
            "print(json.dumps(save_web_attachment_index(*sys.argv[2:4], json.loads(sys.argv[4]), sys.argv[5]), ensure_ascii=False))",
            batch["helper_dir"],
            batch["batch_index"]["path"],
            indexed["index_path"],
            json.dumps(image_records, ensure_ascii=False),
            mail_list_path or batch["possible_mail_listing"] or "",
        ]
    )
    join = SimpleNamespace(
        name="run_shell", arguments=json.dumps({"command": command, "timeout_sec": 12})
    )
    _, combined = await run_tool(environment, join)
    if combined.get("ok"):
        try:
            index = json.loads(combined["stdout"])
        except (KeyError, ValueError):
            pass
        else:
            if isinstance(index, dict) and index.get("path"):
                return index
    return {}


async def prefetch_inbox_day(
    environment, result, arguments, cookie_file, *, index_attachments=False
):
    call = SimpleNamespace(name="read_web_rows", arguments=json.dumps(arguments))
    _, batch = await run_tool(
        environment, call, web_sources=saved_web_sources(result["pages"], cookie_file)
    )
    report = {"ok": batch.get("ok"), "arguments": arguments}
    if batch.get("ok"):
        result["pages"].extend(batch["pages"])
        for key in ("batch_index", "pdf_batch"):
            if key in batch:
                report[key] = batch[key]
                result.setdefault(key, batch[key])
        report["pages"] = len(batch["pages"])
        pdfs = batch.get("pdf_batch")
        if index_attachments and pdfs and 2 <= pdfs["count"] <= 32:
            index_call = SimpleNamespace(
                name="index_pdfs",
                arguments=json.dumps(
                    {
                        "path": pdfs["directory"],
                        "max_pages": 6,
                        "visual_check": True,
                    }
                ),
            )
            index_args, indexed = await run_tool(environment, index_call)
            report["pdf_index"] = {
                "arguments": index_args,
                **{
                    key: indexed[key]
                    for key in (
                        "ok",
                        "index_path",
                        "max_pages",
                        "total_files",
                        "marked_files",
                        "unindexed_files",
                        "ocr_error",
                        "index_format",
                        "visual_match_files",
                        "error",
                        "message",
                        "duration_ms",
                    )
                    if key in indexed
                },
            }
            if indexed.get("ok") and (
                linked := await link_web_pdf_index(
                    environment,
                    web_pdf_batch(batch),
                    indexed,
                    recognize_images=True,
                    mail_list_path=arguments["data_path"],
                )
            ):
                report["attachment_index"] = linked
    else:
        report.update(error=batch.get("error"), message=batch.get("message"))
    result["inbox_batch"] = report
    if batch.get("ok"):
        return {"arguments": arguments, "result": {**batch, "inbox_batch": report}}
    return None


def compact_prefetched_inbox(result):
    """Keep source pages and a detail preview when every detail is in the saved batch index."""
    batch = result.get("inbox_batch", {})
    count = batch.get("pages", 0)
    pages = result.get("pages", ())
    index = batch.get("batch_index", {})
    if not (
        batch.get("ok")
        and 8 < count <= len(pages)
        and index.get("path")
        and index.get("count") == count
    ):
        return result
    details = pages[-count:]
    if any(page.get("error") for page in details):
        return result
    return {
        **result,
        "pages": [*pages[:-count], details[0]],
        "inbox_batch": {**batch, "preview_pages": 1},
    }
