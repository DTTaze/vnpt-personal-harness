"""Collect filesystem and initial tool evidence before model turns."""

from __future__ import annotations

import json
import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.desktop.workflows.decisions import (
    rejected_document_marks,
    required_document_field,
)
from personal_harness.documents.receipt_tables import filtered_purchase_table
from personal_harness.web.evidence.mail import (
    compact_prefetched_inbox,
    inbox_day_rows,
    prefetch_inbox_day,
    web_pdf_batch,
)
from personal_harness.web.evidence.reconciliation import (
    ledger_reference_rule,
    observed_price_sources,
    pending_report_scope,
    reconciliation_listing_reads,
    remember_script_routes,
)
from personal_harness.web.evidence.sources import (
    named_web_links,
    remember_web_batch,
    saved_web_sources,
)
from personal_harness.web.transport.reads import read_web_rows

from .settings import SERVICE_OUTPUT_RESERVE_SECONDS
from .task_sources import initial_reads
from .trajectory import add_step, write_trajectory
from .turns.history import web_read_pointer

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def read_initial_sources(run: RunState) -> LoopAction | None:
    desktop = run.desktop
    documents_state = run.documents
    history = run.history
    outputs = run.outputs
    sources = run.sources
    task = run.task
    tree = run.tree
    web = run.web
    sources.source_images = []
    web.reconciliation_pdf_seen = False
    web.reconciliation_pdf_index = None
    web.reconciliation_visual_orders = []
    web.reconciliation_indexed_orders = []
    if task.local_desktop:
        sources.reads = [
            read
            for read in initial_reads(run.instruction, local_documents=True)
            if read.name == "read_document"
        ]
    else:
        sources.reads = (
            initial_reads(run.instruction, web_workflow=task.web_task.enabled)
            if task.app_write or task.web_task.enabled
            else task.workbook.reads or task.document_task.reads
        )
    if tree.contact_sheets:
        sources.reads = [
            SimpleNamespace(name="view_image", arguments=json.dumps({"path": name}))
            for name in tree.contact_sheets
        ]
        for name in sources.detail_images[: max(0, 4 - len(sources.reads))]:
            sources.reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": name})))
    sources.single_pdf = (
        task.document_task.enabled and len(sources.reads) == 1 and sources.reads[0].name == "read_document"
    )
    sources.source_names = {
        json.loads(read.arguments)["path"]
        for read in sources.reads
        if read.name in ("read_document", "view_image")
    }
    sources.named_pdfs = sum(path.casefold().endswith(".pdf") for path in sources.source_names)
    named_images = len(sources.source_names) - sources.named_pdfs
    if task.document_task.retail_receipts:
        documents_state.retail_images.update(
            path for path in sources.source_names if not path.casefold().endswith(".pdf")
        )
    first_image_limit = task.document_task.image_limit if task.document_task.enabled else 4
    navigation_rounds = 0
    navigation_round_limit = 2 if task.web_task.stock_count_window else 1
    navigation_seen = set()
    stock_navigation_labels = ("kho", "tồn kho", "chứng từ kho", "danh sách phiếu kho", "lịch sử kho")
    for read in sources.reads:
        if (
            task.web_task.shop_transaction
            and task.web_task.shop_transaction[0] == "tender"
            and read.name == "index_pdfs"
        ):
            index_args = json.loads(read.arguments)
            if index_args["path"].rstrip("/") == task.web_task.shop_transaction[1]["directory"].rstrip("/"):
                read.arguments = json.dumps({**index_args, "row_layout": True, "max_pages": 6})
        arguments, result = await run.run_tool(run.environment, read)
        if read.name == "run_shell" and result.get("ok"):
            try:
                paths = json.loads(result["stdout"])
            except (KeyError, ValueError):
                paths = []
            run.context.metadata["source_document_batch_size"] = len(paths)
            unread = [path for path in paths if path not in sources.source_names]
            pdfs = [path for path in unread if path.casefold().endswith(".pdf")]
            images = [path for path in unread if not path.casefold().endswith(".pdf")]
            if task.document_task.handwritten:
                documents_state.listed_handwritten_images.update(images)
            if task.document_task.retail_receipts:
                documents_state.retail_images.update(images)
            for source in pdfs[: 3 - sources.named_pdfs]:
                sources.reads.append(
                    SimpleNamespace(
                        name="read_document", arguments=json.dumps({"path": source, "max_pages": 4})
                    )
                )
            for source in images[: first_image_limit - named_images]:
                sources.reads.append(
                    SimpleNamespace(name="view_image", arguments=json.dumps({"path": source}))
                )
            result = {"ok": True, "source_paths": paths}
        if sources.single_pdf and read.name == "read_document" and (last_page := result.get("page_count")):
            if result.get("hint"):
                for page in sorted({1, last_page}):
                    sources.reads.append(
                        SimpleNamespace(
                            name="view_image",
                            arguments=json.dumps(
                                {
                                    "path": arguments["path"],
                                    "page": page,
                                }
                            ),
                        )
                    )
            if task.document_task.review_signer:
                sources.reads.append(
                    SimpleNamespace(
                        name="view_image",
                        arguments=json.dumps(
                            {
                                "path": arguments["path"],
                                "page": last_page,
                                "section": "content_end",
                            }
                        ),
                    )
                )
        if (
            task.web_task.enabled
            and read.name == "read_document"
            and result.get("hint")
            and result.get("page_count") == 1
        ):
            sources.reads.append(
                SimpleNamespace(
                    name="view_image",
                    arguments=json.dumps(
                        {
                            "path": arguments["path"],
                            "page": 1,
                        }
                    ),
                )
            )
        for frame in (*result.get("checkpoints", ()), result):
            encoded = frame.pop("image_base64", None)
            if not encoded:
                continue
            if tree.plan_writer == "summarize_logs" or tree.config_source:
                tree.observed_tree_sources.add(result["path"])
                tree.observed_tree_sources.update(
                    name for name, _ in tree.contact_sheets.get(result["path"], ())
                )
            if task.web_task.enabled and frame is result:
                web.image_paths.add((result["path"], result.get("page")))
            if task.document_task.handwritten and frame is result:
                documents_state.opened_handwritten_images.add(result["path"])
            if (
                task.document_task.retail_receipts
                and frame is result
                and result["path"] in documents_state.retail_images
            ):
                documents_state.read_retail_images.add(result["path"])
            page_label = f", trang {frame['page']}" if "page" in frame else ""
            if arguments.get("section") == "content_end":
                page_label += ", phần cuối có chữ trên trang để đối chiếu chữ ký và họ tên"
            if frame.get("panels"):
                page_label += ". Số trên ảnh ứng với từng tệp và trang trong panels"
            caption = f"Ảnh nguồn được chỉ định trong đề: {result['path']}{page_label}."
            if task.document_task.handwritten and frame.get("size"):
                caption += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
            if result["path"] in tree.contact_sheets:
                caption = (
                    f"Ảnh ghép {result['path']}. Ghi lại dấu và giá trị theo từng bảng, "
                    "từ trên xuống theo [nguồn, trang]: "
                    + json.dumps(tree.contact_sheets[result["path"]], ensure_ascii=False)
                )
            frame_parts = [
                {"type": "text", "text": caption},
                {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}},
            ]
            sources.source_images.extend(frame_parts)
            if task.document_task.handwritten and frame is result and read.name == "view_image":
                frame_key = result["path"], frame.get("page"), tuple(frame.get("region") or ())
                documents_state.document_review_frames[frame_key] = frame_parts
            elif task.document_task.review_signer and arguments.get("section") == "content_end":
                documents_state.document_review_frames[result["path"], frame.get("page"), ()] = frame_parts
        step_data = {"tool": read.name, "arguments": arguments, "result": result}
        if (
            web.inbox_day
            and (not task.web_task.sales)
            and (read.name == "read_web")
            and result.get("ok")
            and (
                scoped_rows := inbox_day_rows(
                    result["pages"], web.inbox_day, attachments=task.web_task.attachment_rows
                )
            )
        ):
            web.prefetched_inbox = await prefetch_inbox_day(
                run.environment,
                result,
                scoped_rows,
                arguments.get("cookie_file"),
                index_attachments=run.time.deadline - run.time.clock()
                >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
            )
            web.inbox_day = None
        add_step(
            history.trajectory,
            "system",
            "Đọc nguồn được chỉ định trong đề.",
            extra={"initial_read": step_data},
        )
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if not result.get("ok"):
            continue
        if (
            sources.single_pdf
            and read.name == "read_document"
            and len(outputs.expected_outputs) == 1
            and outputs.expected_outputs[0].casefold().endswith(".csv")
            and (rows := filtered_purchase_table(run.instruction, result)) is not None
        ):
            output = outputs.expected_outputs[0]
            script = (
                "import csv\nfrom pathlib import Path\n"
                f"rows = {rows!r}\npath = Path({output!r})\npath.parent.mkdir(parents=True, exist_ok=True)\n"
                "with path.open('w', encoding='utf-8', newline='') as stream:\n"
                "    csv.writer(stream).writerows(rows)\n"
                "with path.open(encoding='utf-8', newline='') as stream:\n"
                "    if list(csv.reader(stream)) != [[code, name, str(amount)] for code, name, amount in rows]:\n"
                "        raise ValueError('CSV readback mismatch')\n"
            )
            writer = SimpleNamespace(
                name="write_outputs",
                arguments=json.dumps(
                    {
                        "command": shlex.join(["python3", "-X", "utf8", "-c", script]),
                    }
                ),
            )
            _, written = await run.run_tool(
                run.environment,
                writer,
                expected_outputs=outputs.expected_outputs,
                json_requirements=outputs.output_requirements,
            )
            add_step(
                history.trajectory,
                "system",
                "Lọc toàn bộ bảng PDF và đọc lại CSV đã lưu.",
                extra={"purchase_rows": len(rows), "output_checks": written.get("output_checks", [])},
            )
            write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
            if written.get("ok"):
                run.context.metadata["stop_reason"] = "purchase_table_verified"
                run.context.metadata["output_checks"] = written.get("output_checks", [])
                return LoopAction.BREAK
        if task.web_task.reconcile_xml and read.name == "read_table" and len(outputs.json_outputs) == 1:
            outputs.shape = outputs.json_requirements.get(outputs.json_outputs[0])
            if (
                isinstance(outputs.shape, dict)
                and "dated_references" not in outputs.shape
                and (rule := ledger_reference_rule(run.instruction, outputs.shape, result))
            ):
                outputs.shape["dated_references"] = rule
                run.context.metadata["ledger_reference_cutoff"] = rule["cutoff"]
                history.system_prompt += (
                    f" Báo cáo kiểm mã dòng từ {rule['path']} theo ngày chốt {rule['cutoff']}. "
                    "Tạo danh sách mã cùng vòng lọc và tính tổng, tránh chép mã thủ công."
                )
                history.messages[0] = {"role": "system", "content": history.system_prompt}
        if (
            task.web_task.reconcile_xml
            and read.name == "index_pdfs"
            and (index_path := result.get("index_path"))
        ):
            web.reconciliation_pdf_seen = True
            if not result.get("unindexed_files"):
                documents = result.get("documents", ())
                unread = [document["file"] for document in documents if document.get("unread")]
                observed = {
                    panel["file"]
                    for frame in result.get("checkpoints", ())
                    for panel in frame.get("panels", ())
                }
                if set(unread) <= observed:
                    web.reconciliation_pdf_index = index_path
                    web.reconciliation_visual_orders = unread
                    web.reconciliation_indexed_orders = [document["file"] for document in documents]
                    web.reconciliation_indexed_orders.extend(
                        name
                        for duplicates in (result.get("duplicates") or {}).values()
                        for name in duplicates
                    )
        if task.screen_decisions and read.name == "read_document":
            policy = " ".join(result.get("lines", ()))
            desktop.x11_running_balance |= all(
                term in policy.casefold() for term in ("số dư", "theo thứ tự", "còn lại")
            )
            desktop.x11_reject_marks.extend(
                mark
                for mark in rejected_document_marks(policy, task.x11_reason_codes)
                if mark not in desktop.x11_reject_marks
            )
            desktop.x11_reject_marks = desktop.x11_reject_marks[:4]
            if desktop.x11_document_field is None:
                desktop.x11_document_field = required_document_field(policy, task.x11_reason_codes)
        model_result = (
            compact_prefetched_inbox(result) if task.web_task.enabled and read.name == "read_web" else result
        )
        sources.prepared.append({**step_data, "result": model_result})
        if read.name == "read_web":
            web.helper = result["helper_dir"]
            if task.web_task.price_update and web.price_sources is None:
                web.price_sources = observed_price_sources(result["pages"])
            if task.web_task.reconcile_xml:
                remember_script_routes(web.reconciliation_routes, result["pages"])
            if task.web_task.reconcile_xml and len(outputs.json_outputs) == 1:
                outputs.shape = outputs.json_requirements.get(outputs.json_outputs[0])
                if (
                    isinstance(outputs.shape, dict)
                    and "listing_scope" not in outputs.shape
                    and (scope := pending_report_scope(run.instruction, outputs.shape, result["pages"]))
                ):
                    outputs.shape["listing_scope"] = scope
            web.sources.update(saved_web_sources(result["pages"], arguments.get("cookie_file"), web.sources))
            if task.web_task.enabled:
                if task.web_task.service_write:
                    remember_web_batch(web.record_batches, result)
                if (batch_path := result.get("batch_index", {}).get("path")) and "inbox_batch" not in result:
                    web.page_batches[batch_path] = {"arguments": arguments, "result": result}
            if batch := web_pdf_batch(result):
                web.pdf_batches[batch["directory"]] = batch
            if task.web_task.enabled and navigation_rounds < navigation_round_limit:
                navigation_rounds += 1
                navigation_seen.update(arguments["urls"])
                navigation_seen.update(page["url"] for page in result["pages"])
                if links := named_web_links(
                    run.instruction,
                    result["pages"],
                    seen=navigation_seen,
                    navigation_labels=stock_navigation_labels if task.web_task.stock_count_window else (),
                ):
                    sources.reads.append(
                        SimpleNamespace(
                            name="read_web",
                            arguments=json.dumps(
                                {
                                    "urls": links,
                                    "cookie_file": arguments["cookie_file"],
                                    "inspect_scripts": not task.web_task.stock_count_window,
                                }
                            ),
                        )
                    )
            if (
                web.reconciliation_pdf_seen
                and len(outputs.json_outputs) == 1
                and isinstance(outputs.shape, dict)
            ):
                for selection, filters in reconciliation_listing_reads(
                    result["pages"], outputs.shape.get("listing_scope")
                ):
                    details = await read_web_rows(
                        run.environment,
                        selection,
                        web.sources,
                        inherit_listing_fields=True,
                        cell_filters=filters,
                    )
                    add_step(
                        history.trajectory,
                        "system",
                        "Nạp chi tiết từ bảng nguồn đã đọc.",
                        extra={
                            "initial_read": {
                                "tool": "read_web_rows",
                                "arguments": selection,
                                "cell_filters": filters,
                                "result": details,
                            },
                        },
                    )
                    write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
                    if not details.get("ok"):
                        continue
                    remember_web_batch(web.record_batches, details)
                    if not filters and (batch_path := details.get("batch_index", {}).get("path")):
                        batch = web.record_batches.get(batch_path)
                        listing_count = next(
                            table["row_count"]
                            for page in result["pages"]
                            if page.get("data_path") == selection["data_path"]
                            for table in page.get("tables", ())
                            if table.get("index") == selection["table_index"]
                        )
                        if batch and batch["count"] == listing_count:
                            batch["full_listing"] = True
                    web.sources.update(
                        saved_web_sources(details["pages"], details.get("cookie_file"), web.sources)
                    )
                    if batch_path := details.get("batch_index", {}).get("path"):
                        web.page_batches[batch_path] = {"arguments": selection, "result": details}
                    pointers = json.loads(web_read_pointer(json.dumps(details, ensure_ascii=False)))
                    sources.prepared.append(
                        {"tool": "read_web_rows", "arguments": selection, "result": pointers}
                    )
