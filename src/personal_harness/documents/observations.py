"""Collect images and transcriptions produced by tool calls."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.task_sources import COOKIE_PATH
from personal_harness.desktop.frames import preserve_desktop_frame
from personal_harness.operations.tree.configuration import config_assignment_candidates
from personal_harness.web.evidence.receipts import (
    observed_receipt_lookup,
    receipt_api_script,
    remember_receipt_decisions,
)
from personal_harness.web.evidence.sources import (
    saved_web_sources,
    web_ocr_visual_source,
)
from personal_harness.web.transport.reads import collect_web_pages

from .receipt_tables import (
    receipt_number_observation,
    receipt_payer_observation,
    receipt_payer_update_command,
    receipt_reason_observation,
    receipt_workbook_command,
    receipt_workbook_rows,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def observe_images(run: RunState, turn: TurnState, tool: ToolState) -> None:
    documents = run.documents
    task = run.task
    tree = run.tree
    if task.web_task.enabled and len(turn.images) < 8:
        source = web_ocr_visual_source(tool.call.function.name, tool.arguments, tool.result)
        if source and (source["path"], source.get("page")) not in run.web.image_paths:
            view = SimpleNamespace(name="view_image", arguments=json.dumps(source))
            _, frame = await run.run_tool(run.environment, view)
            if frame.get("image_base64"):
                tool.result["visual"] = frame
    tool.result["duration_ms"] = round((run.time.clock() - turn.started) * 1000)
    if task.web_task.service_write and (write_responses := tool.result.get("http_write_responses")):
        run.context.metadata["service_write_responses"] = (
            run.context.metadata.get("service_write_responses", 0) + write_responses["total"]
        )
        if tool.result.get("ok") and run.context.metadata.get("source_document_batch_size", 0) > 1:
            run.history.batch_write_confirmed = True
        elif not tool.result.get("ok"):
            run.gateway.pending_reminder = (
                "Script vừa lỗi sau khi ít nhất một yêu cầu ghi đã nhận HTTP 2xx. Đọc lại trạng thái "
                "đích theo từng bản ghi trước khi gửi thêm. Áp dụng chỉ các thay đổi còn thiếu từ kế hoạch "
                "và tạo báo cáo từ kết quả đã đối soát."
            )
    if (
        tool.call.function.name in {"submit_web_json", "submit_web_form"}
        and tool.result.get("ok")
        and not tool.result.get("captured_page")
        and not tool.result.get("http_write_responses")
        and not tool.result.get("http_write_replays")
    ):
        run.context.metadata["service_write_responses"] = (
            run.context.metadata.get("service_write_responses", 0) + 1
        )
    frames = []
    if tool.x11_call or tool.call.function.name in {
        "view_image",
        "view_screen",
        "view_remote_screen",
        "view_pdf_matches",
        "index_pdfs",
    }:
        frames = [*tool.result.get("checkpoints", []), tool.result]
        if tool.remote_call and task.customer_correspondence:
            previews = [frame["certificate_preview"] for frame in frames if "certificate_preview" in frame]
            frames.extend(previews)
    elif tool.result.get("visual"):
        frames = [tool.result["visual"]]
    if frames:
        for number, frame in enumerate(frames, 1):
            encoded = frame.pop("image_base64", None)
            if not encoded:
                continue
            documents.image_observed = True
            documents.last_image_turn = turn.index
            frame_path = frame.get("path") or tool.result.get("index_path") or tool.arguments.get("path")
            region = frame.get("region")
            if (tree.plan_writer == "summarize_logs" or tree.config_source) and frame_path and not region:
                tree.observed_tree_sources.add(frame_path)
                tree.observed_tree_sources.update(name for name, _ in tree.contact_sheets.get(frame_path, ()))
            if task.web_task.enabled and frame_path and not region and not frame.get("panels"):
                run.web.image_paths.add((frame_path, frame.get("page")))
            if (
                task.document_task.handwritten
                and tool.call.function.name == "view_image"
                and frame_path
                and not region
                and frame_path not in documents.opened_handwritten_images
            ):
                documents.opened_handwritten_images.add(frame_path)
                documents.transcription_requested = False
            if (
                task.document_task.retail_receipts
                and tool.call.function.name == "view_image"
                and frame_path in documents.retail_images
                and frame_path not in documents.read_retail_images
            ):
                documents.read_retail_images.add(frame_path)
                documents.transcription_requested = False
            description = f"Ảnh từ {tool.call.function.name} {tool.call.id}"
            if frame_path:
                description += f": {frame_path}"
            description += f", vùng {region or 'toàn ảnh'}."
            if task.document_task.handwritten and frame.get("size"):
                description += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
            if frame.get("panels"):
                description += " Số trên ảnh ứng với từng tệp và trang trong panels."
            if "after_action" in frame:
                description += f" Chụp sau {frame['after_action']} thao tác trong lô."
            if target := frame.get("target_label"):
                description += f" Chi tiết đã mở từ nhãn {target}."
            if tool.remote_call and frame is tool.result and frame.get("link_labels"):
                links = [f"{link['text'][:64]} tại {link['center']}" for link in frame["link_labels"][:10]]
                description += " Liên kết đang thấy: " + " | ".join(links)
            if tool.remote_call and frame.get("controls"):
                controls = [
                    f"{item.get('text') or ('Ô nhập' if item['kind'] == 'field' else 'Nút')} "
                    f"tại {item['center']}"
                    for item in frame["controls"][:12]
                ]
                description += " Tâm điều khiển trong ảnh này: " + " | ".join(controls)
            if (
                tool.remote_call
                and run.agent.options.desktop_trace_frames
                and (turn.index <= 3 or turn.index % 4 == 0)
            ):
                name = f"{turn.index:03}-{len(turn.step['tool_calls']) + 1:02}-{number:02}"
                preserve_desktop_frame(run.agent.logs_dir, frame, encoded, name=name)
            if frame.get("coordinates"):
                description += " Các vạch ở viền là tọa độ gốc trên màn hình."
            image_part = {
                "type": "image_url",
                "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"},
            }
            if (
                tool.remote_call
                and task.customer_correspondence
                and frame.get("target_label") == "Giấy chứng nhận"
            ):
                run.correspondence.previews[frame_path] = image_part
            frame_parts = [
                {"type": "text", "text": description},
                image_part,
            ]
            turn.images.extend(frame_parts)
            if (
                turn.refine_payers
                and frame_path in turn.refine_payers
                and region
                and tool.call.function.name == "view_image"
            ):
                documents.receipt_refined_crops[frame_path] = frame_parts
            if (
                turn.refine_reasons
                and frame_path in turn.refine_reasons
                and region
                and tool.call.function.name == "view_image"
            ):
                documents.receipt_reason_crops[frame_path] = frame_parts
            if (
                task.document_task.handwritten
                and not documents.document_review_used
                and frame_path in documents.opened_handwritten_images
                and tool.call.function.name == "view_image"
            ):
                frame_key = frame_path, frame.get("page"), tuple(region or ())
                documents.document_review_frames[frame_key] = frame_parts
                if (
                    task.document_task.handwritten_names
                    and region
                    and (frame_path, frame.get("page"), ()) in turn.crop_candidates
                ):
                    documents.document_name_crops[frame_key[:2]] = frame_key


async def observe_transcription(run: RunState, turn: TurnState, tool: ToolState) -> None:
    delivery = run.delivery
    documents = run.documents
    outputs = run.outputs
    task = run.task
    tree = run.tree
    web = run.web
    if tool.call.function.name == "record_image_text" and tool.result.get("ok"):
        documents.image_text_paths.append(tool.result["path"])
        run.context.metadata["image_transcription_saved"] = True
        if tree.plan_writer == "summarize_logs" or tree.config_source:
            tree.tree_transcriptions.update(
                (entry["path"], entry["text"])
                for entry in tool.arguments["sources"]
                if entry["path"] in tree.observed_tree_sources
            )
        if tree.config_source and tree.config_note:
            tree.config_candidates = config_assignment_candidates(
                tree.tree_transcriptions, tree.config_source, tree.inventory["text_files"]
            )
        if task.document_task.review_receipt_reasons and not (
            turn.document_visual_review or turn.resolve_payers or turn.read_reasons
        ):
            for item in tool.arguments["sources"]:
                if number := receipt_number_observation(item["text"]):
                    documents.receipt_source_numbers.setdefault(item["path"], number)
        if turn.read_reasons:
            for item in tool.arguments["sources"]:
                source = item["path"]
                number = documents.receipt_source_numbers.get(source)
                if (
                    source in turn.pending_reasons
                    and number
                    and (reason := receipt_reason_observation(item["text"]))
                    and receipt_number_observation(item["text"]) in (None, number)
                ):
                    documents.receipt_reasons.setdefault(source, set()).add(reason)
        elif task.document_task.review_receipt_names:
            confirmed = {}
            for entry in tool.arguments["sources"]:
                source = entry["path"]
                observed = receipt_payer_observation(entry["text"])
                previous = documents.receipt_payer_sources.get(source)
                if (
                    turn.resolve_payers
                    and source in turn.pending_payers
                    and previous
                    and observed
                    and observed["receipt"] in (None, previous["receipt"])
                ):
                    confirmed.setdefault(previous["receipt"], set()).add(observed["name"])
                elif (
                    turn.document_visual_review
                    and previous
                    and (not observed or observed["name"] != previous["name"])
                ):
                    documents.disputed_payers[source] = {
                        **previous,
                        "crop_read": observed and observed["name"],
                    }
                elif (
                    not turn.document_visual_review
                    and not turn.resolve_payers
                    and observed
                    and observed["receipt"]
                ):
                    documents.receipt_payer_sources[source] = observed
            corrections = {
                number: next(iter(names)) for number, names in confirmed.items() if len(names) == 1
            }
            if corrections:
                command = receipt_payer_update_command(outputs.expected_outputs[0], corrections)
                writer = SimpleNamespace(
                    name="write_outputs",
                    arguments=json.dumps(
                        {
                            "command": command,
                            "timeout_sec": 12,
                        }
                    ),
                )
                _, written = await run.run_tool(
                    run.environment,
                    writer,
                    expected_outputs=outputs.expected_outputs,
                    json_requirements=outputs.json_requirements,
                )
                tool.result["receipt_payer_readback"] = {"numbers": sorted(corrections), "result": written}
                if written.get("ok"):
                    run.context.metadata["output_checks"] = written["output_checks"]
                    outputs.output_check_current = True
                    documents.receipt_review_written.update(corrections)
                    if (
                        all(
                            entry["receipt"] in documents.receipt_review_written
                            for entry in documents.disputed_payers.values()
                        )
                        and not documents.receipt_source_numbers.keys() - documents.receipt_reason_attempted
                    ):
                        run.context.metadata["stop_reason"] = "receipt_payer_verified"
        if task.document_task.retail_receipts:
            documents.retail_transcriptions.update(
                (entry["path"], entry["text"])
                for entry in tool.arguments.get("sources", ())
                if entry["path"] in documents.read_retail_images
            )
            if run.time.deadline - run.time.clock() > 45 and (
                rows := receipt_workbook_rows(
                    task.document_task.retail_receipts,
                    documents.retail_images,
                    documents.retail_transcriptions,
                )
            ):
                command = receipt_workbook_command(
                    outputs.expected_outputs[0], task.document_task.retail_receipts, rows
                )
                writer = SimpleNamespace(
                    name="write_outputs",
                    arguments=json.dumps(
                        {
                            "command": command,
                            "timeout_sec": 40,
                        }
                    ),
                )
                _, written = await run.run_tool(
                    run.environment, writer, expected_outputs=outputs.expected_outputs
                )
                tool.result["retail_receipt_workbook"] = written
                if written.get("ok"):
                    run.context.metadata["output_checks"] = written["output_checks"]
                    outputs.output_check_current = True
                    run.context.metadata["stop_reason"] = "workbook_values_verified"
        if (
            task.web_task.delivery_receipts
            and not run.context.metadata.get("service_write_responses")
            and run.time.deadline - run.time.clock() > SERVICE_OUTPUT_RESERVE_SECONDS
        ):
            observed_pages = [
                page
                for entry in run.sources.prepared
                if entry["tool"] == "read_web"
                for page in entry["result"].get("pages", ())
            ]
            if lookup := observed_receipt_lookup(observed_pages, web.sources):
                loaded = await collect_web_pages(
                    run.environment,
                    {
                        "receipt_lookup": lookup,
                        "receipt_transcriptions": documents.image_text_paths[-8:],
                        "cookie_file": COOKIE_PATH.search(run.instruction)[1],
                    },
                )
                if loaded.get("ok") and loaded.get("pages"):
                    web.sources.update(
                        saved_web_sources(
                            loaded["pages"], COOKIE_PATH.search(run.instruction)[1], web.sources
                        )
                    )
                    remember_receipt_decisions(loaded, delivery.plans, delivery.rejections)
                    tool.result["receipt_order_read"] = loaded
            if (
                delivery.routes
                and not delivery.api_attempted
                and web.helper
                and (
                    api_script := receipt_api_script(
                        delivery.sources,
                        delivery.plans,
                        delivery.rejections,
                        delivery.codes,
                        delivery.refusal_codes,
                        delivery.routes,
                        COOKIE_PATH.search(run.instruction)[1],
                    )
                )
            ):
                delivery.api_attempted = True
                writer = SimpleNamespace(
                    name="build_json",
                    arguments=json.dumps(
                        {
                            "script": api_script,
                            "timeout_sec": 55,
                        }
                    ),
                )
                _, batch = await run.run_tool(
                    run.environment,
                    writer,
                    json_outputs=outputs.json_outputs,
                    web_helper=web.helper,
                    json_requirements=outputs.output_requirements,
                )
                tool.result["receipt_api_batch"] = batch
                if writes := batch.get("http_write_responses"):
                    run.context.metadata["service_write_responses"] = writes["total"]
                if batch.get("ok"):
                    run.context.metadata["stop_reason"] = "receipt_api_batch_verified"
                    outputs.output_check_current = False
                elif batch.get("http_write_responses"):
                    run.gateway.pending_reminder = (
                        "Lô nhập API đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, "
                        "rồi ghi báo cáo dựa trên các số lượng đã kiểm."
                    )
        if turn.document_visual_review or task.document_task.handwritten and turn.verified_outputs:
            outputs.output_review_used = False
            run.gateway.pending_reminder = (
                f"Đối chiếu bản chép nguồn mới {tool.result['path']} với tệp đã lưu. "
                "So đúng trường và đúng chứng từ. Sửa trường có khác biệt đã được nét chữ xác nhận "
                "rồi mở lại tệp đích. Nếu bản đọc mới còn mơ hồ, kiểm vùng đó trước khi sửa."
            )
