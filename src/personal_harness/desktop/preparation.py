"""Capture and publish the first desktop evidence for model turns."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.trajectory import record_source_step

from .frames import DesktopSample, preserve_desktop_frame
from .interaction.navigation import (
    matching_task_labels,
    pending_queue_action,
    visible_start_url,
)
from .workflows.approval_reports import remember_approval_detail
from .workflows.confirmations import scoped_review_rows
from .workflows.credit.evidence import pending_credit_orders
from .workflows.decisions import decision_panel, observed_x11_table_maximum
from .workflows.quotation_sources import prepare_quotation_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

INITIAL_CONTROL_LIMIT = 12
INITIAL_SCOPE_TEXT_LIMIT = 1200


async def prepare_desktop_sources(run: RunState) -> None:
    _publish_source_images(run)
    task = run.task
    if not (task.display or task.remote_desktop):
        return
    first = await _capture_initial_screen(run)
    if task.remote_json_workflow:
        await _open_initial_queue(run, first)
    if task.quotations and run.desktop.remote_view and task.remote_desktop.get("start_url"):
        await prepare_quotation_sources(run)


def _publish_source_images(run: RunState) -> None:
    sources = run.sources
    sources.initial_picture = bool(sources.source_images)
    if sources.source_images:
        run.history.messages.append({"role": "user", "content": sources.source_images})
        run.documents.image_observed = True


async def _capture_initial_screen(run: RunState) -> dict:
    task = run.task
    if task.display:
        options = {"display": task.display[1], "coordinates": False, "prepare_ocr": True}
        call = SimpleNamespace(name="view_screen", arguments=json.dumps(options))
    else:
        call = SimpleNamespace(name="view_remote_screen", arguments="{}")
    connection = {**task.remote_desktop, "prepare_ocr": True} if task.remote_desktop else None
    sample = await _read_desktop(run, call, connection)
    _observe_initial_screen(run, sample)
    if sample.image_data:
        _publish_initial_screen(run, sample)
    record_source_step(
        run,
        "Chụp màn hình được chỉ định trong đề.",
        {"initial_read": {"tool": call.name, **sample.evidence()}},
    )
    return sample.result


async def _read_desktop(run: RunState, call: SimpleNamespace, connection: dict | None) -> DesktopSample:
    arguments, result = await run.run_tool(run.environment, call, remote_desktop=connection)
    return DesktopSample.detach_image(arguments, result)


def _observe_initial_screen(run: RunState, sample: DesktopSample) -> None:
    desktop = run.desktop
    task = run.task
    result = sample.result
    if task.display and sample.image_data:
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


def _publish_initial_screen(run: RunState, sample: DesktopSample) -> None:
    task = run.task
    result = sample.result
    if task.remote_desktop and run.agent.options.desktop_trace_frames:
        preserve_desktop_frame(run.agent.logs_dir, result, sample.image_data, name="initial")
    run.sources.initial_picture = True
    width, height = result["size"]
    description = f"Ảnh màn hình nhiệm vụ trước khi thao tác, {width} × {height} pixel."
    if task.remote_desktop and task.remote_desktop.get("start_url"):
        description += " Có thể dùng return_to_start để mở lại trang này nếu tab làm việc bị đóng."
    if (panel := result.get("taskbar_top")) is not None:
        description += f" Thanh tác vụ desktop bắt đầu ở y={panel}. Cuộn để xem nội dung bên dưới."
    if result.get("coordinates"):
        description += " Các vạch ở viền hiển thị tọa độ pixel gốc."
    if controls := result.get("controls"):
        description += " Điều khiển đang thấy: " + json.dumps(
            controls[:INITIAL_CONTROL_LIMIT], ensure_ascii=False
        )
    description += _initial_label_description(run, result)
    if task.remote_json_workflow and (initial_path := result.get("path")):
        _publish_initial_scope(run, initial_path, result.get("task_label_matches", ()))
    run.history.messages.append({"role": "user", "content": sample.image_parts(description)})


def _initial_label_description(run: RunState, result: dict) -> str:
    labels = result.get("labels")
    if not labels:
        return ""
    description = " Nhãn OCR và tọa độ tâm theo pixel: " + json.dumps(labels, ensure_ascii=False)
    links = result.get("link_labels", ())
    if links:
        description += " Liên kết gạch chân đã nhận diện: " + json.dumps(links, ensure_ascii=False)
    if run.task.remote_desktop and (matches := matching_task_labels(run.instruction, labels, links)):
        result["task_label_matches"] = matches
        description += " Các nhãn trùng cụm từ được nhấn mạnh trong đề: " + json.dumps(
            matches, ensure_ascii=False
        )
        if run.task.department_approval:
            run.desktop.initial_scoped_review_rows = scoped_review_rows(matches)
    return description


def _publish_initial_scope(run: RunState, initial_path: str, matches: list) -> None:
    scope_rows = [
        " | ".join(cell["text"] for cell in match.get("same_row", ()))
        for match in matches
        if match.get("same_row")
    ]
    before = f"\n\nẢnh trước mọi thao tác: {initial_path}. "
    if scope_rows:
        before += "Các hàng OCR trùng cụm phạm vi trong đề, gồm cả trạng thái có sẵn: "
        before += "\n" + "\n".join(scope_rows)[:INITIAL_SCOPE_TEXT_LIMIT]
    messages = run.history.messages
    messages[1] = {"role": "user", "content": messages[1]["content"] + before}


async def _open_initial_queue(run: RunState, first: dict) -> None:
    jump = pending_queue_action(run.instruction, first)
    if not jump:
        return
    task = run.task
    call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
    sample = await _read_desktop(run, call, {**task.remote_desktop, "locate_page": task.credit_review})
    if sample.image_data and sample.result.get("frame_sha256"):
        _publish_queue_screen(run, sample)
    record_source_step(
        run,
        "Mở hàng đợi theo trạng thái trong đề.",
        {"initial_read": {"tool": call.name, **sample.evidence()}},
    )


def _publish_queue_screen(run: RunState, sample: DesktopSample) -> None:
    queue = sample.result
    run.desktop.remote_view = queue
    queue["task_label_matches"] = matching_task_labels(
        run.instruction, queue.get("labels", ()), queue.get("link_labels", ())
    )
    if run.task.credit_pending_status:
        _observe_credit_queue(run, queue)
    if run.agent.options.desktop_trace_frames:
        preserve_desktop_frame(run.agent.logs_dir, queue, sample.image_data, name="initial-queue")
    description = (
        "Ảnh sau khi mở liên kết hoặc lối tắt trạng thái được nêu trong đề. "
        "Kiểm tiêu đề, tổng số và trạng thái các hàng trước khi xét. "
        + json.dumps(
            {key: queue.get(key) for key in ("path", "link_labels", "task_label_matches")}, ensure_ascii=False
        )
    )
    run.history.messages.append({"role": "user", "content": sample.image_parts(description)})


def _observe_credit_queue(run: RunState, queue: dict) -> None:
    for order in pending_credit_orders(queue, run.task.credit_pending_status):
        run.credit.pending_orders[order["id"]] = order
    if run.credit.pending_orders and (url := visible_start_url(queue.get("initial_browser_url"))):
        connection = run.task.remote_desktop
        location = urlsplit(url)
        # A cropped OCR address can show only the prefix of a filter value.
        if not location.query and location[:2] == urlsplit(connection.get("start_url", ""))[:2]:
            connection["start_url"] = url
