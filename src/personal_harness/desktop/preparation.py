"""Capture the first desktop evidence for model turns."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.trajectory import add_step, write_trajectory
from personal_harness.desktop.interaction.navigation import (
    matching_task_labels,
    pending_queue_action,
    visible_start_url,
)
from personal_harness.desktop.workflows.approval_reports import remember_approval_detail
from personal_harness.desktop.workflows.confirmations import scoped_review_rows
from personal_harness.desktop.workflows.credit.evidence import pending_credit_orders
from personal_harness.desktop.workflows.decisions import (
    decision_panel,
    observed_x11_table_maximum,
)

from .frames import preserve_desktop_frame
from .workflows.quotations import (
    collect_quotation_evidence,
    quotation_report_tool,
    quotation_source_facts,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def prepare_desktop_sources(run: RunState) -> None:
    desktop = run.desktop
    gateway = run.gateway
    history = run.history
    quotations = run.quotations
    sources = run.sources
    task = run.task
    if sources.source_images:
        history.messages.append({"role": "user", "content": sources.source_images})
        run.documents.image_observed = True
    sources.initial_picture = bool(sources.source_images)
    if task.display or task.remote_desktop:
        screenshot = (
            SimpleNamespace(
                name="view_screen",
                arguments=json.dumps(
                    {
                        "display": task.display[1],
                        "coordinates": False,
                        "prepare_ocr": True,
                    }
                ),
            )
            if task.display
            else SimpleNamespace(name="view_remote_screen", arguments="{}")
        )
        screen_connection = {**task.remote_desktop, "prepare_ocr": True} if task.remote_desktop else None
        arguments, result = await run.run_tool(run.environment, screenshot, remote_desktop=screen_connection)
        encoded = result.pop("image_base64", None)
        if task.display and encoded:
            desktop.x11_view = result
            if table := observed_x11_table_maximum(result, run.instruction):
                desktop.x11_table_maxima.append(table)
            if task.screen_decisions:
                desktop.x11_decision_panel = decision_panel(result, task.x11_reason_codes)
                if desktop.x11_decision_panel:
                    result["decision_panel"] = desktop.x11_decision_panel
        if task.remote_desktop and result.get("frame_sha256"):
            desktop.remote_view = result
            if task.approval_department:
                remember_approval_detail(desktop.approval_details, result, task.approval_department)
            if task.customer_correspondence:
                run.correspondence.initial_inbox = result
            if start_url := visible_start_url(result.get("initial_browser_url")):
                task.remote_desktop["start_url"] = start_url
        if encoded:
            if task.remote_desktop and run.agent.options.desktop_trace_frames:
                preserve_desktop_frame(run.agent.logs_dir, result, encoded, name="initial")
            sources.initial_picture = True
            width, height = result["size"]
            description = f"Ảnh màn hình nhiệm vụ trước khi thao tác, {width} × {height} pixel."
            if task.remote_desktop and task.remote_desktop.get("start_url"):
                description += " Có thể dùng return_to_start để mở lại trang này nếu tab làm việc bị đóng."
            if (panel := result.get("taskbar_top")) is not None:
                description += f" Thanh tác vụ desktop bắt đầu ở y={panel}. Cuộn để xem nội dung bên dưới."
            if result.get("coordinates"):
                description += " Các vạch ở viền hiển thị tọa độ pixel gốc."
            if controls := result.get("controls"):
                description += " Điều khiển đang thấy: " + json.dumps(controls[:12], ensure_ascii=False)
            if labels := result.get("labels"):
                description += " Nhãn OCR và tọa độ tâm theo pixel: " + json.dumps(labels, ensure_ascii=False)
                if result.get("link_labels"):
                    description += " Liên kết gạch chân đã nhận diện: " + json.dumps(
                        result["link_labels"], ensure_ascii=False
                    )
                if task.remote_desktop and (
                    matches := matching_task_labels(run.instruction, labels, result.get("link_labels", ()))
                ):
                    result["task_label_matches"] = matches
                    description += " Các nhãn trùng cụm từ được nhấn mạnh trong đề: " + json.dumps(
                        matches, ensure_ascii=False
                    )
                    if task.department_approval:
                        desktop.initial_scoped_review_rows = scoped_review_rows(matches)
            if task.remote_json_workflow and (initial_path := result.get("path")):
                scope_rows = [
                    " | ".join(cell["text"] for cell in match.get("same_row", ()))
                    for match in result.get("task_label_matches", ())
                    if match.get("same_row")
                ]
                before = f"\n\nẢnh trước mọi thao tác: {initial_path}. "
                if scope_rows:
                    before += "Các hàng OCR trùng cụm phạm vi trong đề, gồm cả trạng thái có sẵn: "
                    before += "\n" + "\n".join(scope_rows)[:1200]
                history.messages[1] = {"role": "user", "content": history.messages[1]["content"] + before}
            history.messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": description},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"},
                        },
                    ],
                }
            )
        add_step(
            history.trajectory,
            "system",
            "Chụp màn hình được chỉ định trong đề.",
            extra={
                "initial_read": {"tool": screenshot.name, "arguments": arguments, "result": result},
            },
        )
        write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
        if task.remote_json_workflow and (jump := pending_queue_action(run.instruction, result)):
            queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
            queue_connection = {**task.remote_desktop, "locate_page": task.credit_review}
            arguments, queue = await run.run_tool(
                run.environment, queue_call, remote_desktop=queue_connection
            )
            encoded = queue.pop("image_base64", None)
            if encoded and queue.get("frame_sha256"):
                desktop.remote_view = queue
                matches = matching_task_labels(
                    run.instruction, queue.get("labels", ()), queue.get("link_labels", ())
                )
                queue["task_label_matches"] = matches
                if task.credit_pending_status:
                    for entry in pending_credit_orders(queue, task.credit_pending_status):
                        run.credit.pending_orders[entry["id"]] = entry
                    if run.credit.pending_orders and (
                        queue_url := visible_start_url(queue.get("initial_browser_url"))
                    ):
                        location = urlsplit(queue_url)
                        # A cropped OCR address can contain only the prefix of a filter value.
                        if (
                            not location.query
                            and location[:2] == urlsplit(task.remote_desktop.get("start_url", ""))[:2]
                        ):
                            task.remote_desktop["start_url"] = queue_url
                if run.agent.options.desktop_trace_frames:
                    preserve_desktop_frame(run.agent.logs_dir, queue, encoded, name="initial-queue")
                description = (
                    "Ảnh sau khi mở liên kết hoặc lối tắt trạng thái được nêu trong đề. "
                    "Kiểm tiêu đề, tổng số và trạng thái các hàng trước khi xét. "
                    + json.dumps(
                        {key: queue.get(key) for key in ("path", "link_labels", "task_label_matches")},
                        ensure_ascii=False,
                    )
                )
                history.messages.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": description},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{queue['media_type']};base64,{encoded}"},
                            },
                        ],
                    }
                )
            add_step(
                history.trajectory,
                "system",
                "Mở hàng đợi theo trạng thái trong đề.",
                extra={
                    "initial_read": {"tool": queue_call.name, "arguments": arguments, "result": queue},
                },
            )
            write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)

        if task.quotations and desktop.remote_view and task.remote_desktop.get("start_url"):
            quotations.current_image = []

            async def quotation_screen(actions, note):
                screen_call = SimpleNamespace(
                    name="view_remote_screen", arguments=json.dumps({"actions": actions})
                )
                ask, captured = await run.run_tool(
                    run.environment, screen_call, remote_desktop=task.remote_desktop
                )
                if data := captured.pop("image_base64", None):
                    quotations.current_image[:] = [
                        {"type": "text", "text": f"{note} Ảnh hiện tại {captured['path']}."},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{captured['media_type']};base64,{data}"},
                        },
                    ]
                    if run.agent.options.desktop_trace_frames:
                        preserve_desktop_frame(
                            run.agent.logs_dir,
                            captured,
                            data,
                            name=f"quote-{len(history.trajectory['steps'])}",
                        )
                add_step(
                    history.trajectory,
                    "system",
                    note,
                    extra={"quotation_screen": {"arguments": ask, "result": captured}},
                )
                write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
                return captured

            async def quotation_crop(source, region, note):
                image_call = SimpleNamespace(
                    name="view_image", arguments=json.dumps({"path": source, "region": region})
                )
                ask, captured = await run.run_tool(run.environment, image_call)
                data = captured.pop("image_base64", None)
                if data and run.agent.options.desktop_trace_frames:
                    preserve_desktop_frame(
                        run.agent.logs_dir, captured, data, name=f"quote-{len(history.trajectory['steps'])}"
                    )
                add_step(
                    history.trajectory,
                    "system",
                    note,
                    extra={"quotation_image": {"arguments": ask, "result": captured}},
                )
                write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
                if data:
                    return [
                        {"type": "text", "text": note},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{captured['media_type']};base64,{data}",
                            },
                        },
                    ]
                return None

            async def quotation_draft_text(frame, top):
                width, height = frame["size"]
                reading = SimpleNamespace(
                    name="ocr_image",
                    arguments=json.dumps(
                        {
                            "path": frame["path"],
                            "language": "eng",
                            "psm": 11,
                            "region": [0, top + 8, width, height - top - 36],
                            "max_lines": 28,
                        }
                    ),
                )
                ask, read = await run.run_tool(run.environment, reading)
                add_step(
                    history.trajectory,
                    "system",
                    "Đọc lại người nhận và mã thư trong vùng soạn.",
                    extra={
                        "quotation_draft": {"arguments": ask, "result": read},
                    },
                )
                write_trajectory(history.path, history.trajectory, run.context, gateway.api_key)
                return "\n".join(read.get("lines", ()))

            quotations.capture = quotation_screen
            quotations.draft_text = quotation_draft_text
            frame, quotations.evidence, quotations.images = await collect_quotation_evidence(
                desktop.remote_view,
                quotation_screen,
                quotation_crop,
                lambda: run.time.deadline - run.time.clock() >= 140,
            )
            if frame.get("frame_sha256"):
                desktop.remote_view = frame
            if quotations.evidence:
                run.context.metadata["quotation_source_count"] = len(quotations.evidence["quotes"])
                if len(run.outputs.json_outputs) == 1:
                    quotations.structured_quotation_tool = quotation_report_tool(quotations.evidence)
                    if quotations.structured_quotation_tool:
                        quotations.facts = quotation_source_facts(quotations.evidence)
            elif quotations.current_image:
                history.messages.append(
                    {"role": "user", "content": [*quotations.images[-4:], *quotations.current_image]}
                )
