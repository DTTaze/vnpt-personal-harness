"""Run and validate agent operations inside the Harbor task container."""

import json

from personal_harness.desktop.remote import run_remote_screen
from personal_harness.web.transport.reads import (
    read_prefetched_web_rows,
    read_task_web,
    read_web_rows,
    selected_mail_evidence,
)
from personal_harness.web.transport.writes import (
    is_web_write_attempt,
    save_web_plan,
    submit_web,
)

from .files import FILE_TOOL_PARAMETERS, run_file_tool
from .output.writes import (
    record_image_text,
    record_output_rules,
    run_json_output,
    write_outputs,
)
from .shell import run_shell


async def run_tool(
    environment,
    function,
    *,
    expected_outputs=(),
    json_outputs=(),
    json_requirements=None,
    web_helper="",
    web_sources=None,
    remote_desktop=None,
    observed_image_paths=None,
    mail_labels=(),
    web_plan_required=False,
    web_plan_path=None,
    mail_plan_day=None,
    prefetched_web_batch=None,
    observed_web_batches=None,
    inherit_listing_fields=False,
    reconciliation_sources=None,
    web_report_required=False,
    receipt_transcriptions=(),
    stock_write_scope=None,
    stock_report_sources=None,
    receipt_rejections=None,
):
    """Validate a model tool call and return its arguments and structured result.

    Tools may read or modify task state through the Harbor environment. Rejected
    requests return an error in the result before any container operation.
    """
    try:
        arguments = json.loads(function.arguments)
    except (TypeError, ValueError):
        arguments = None
    if not isinstance(arguments, dict):
        return {}, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Tham số phải là đối tượng JSON hợp lệ.",
        }
    if web_report_required and is_web_write_attempt(function.name, arguments):
        return arguments, {
            "ok": False,
            "error": "web_report_required",
            "message": "Chưa ghi ứng dụng. Gọi build_json để lưu báo cáo dùng dữ liệu đã đối chiếu. "
            "Báo cáo phải qua kiểm tra cấu trúc và dòng sổ trước thao tác ghi.",
        }
    if web_plan_required and is_web_write_attempt(function.name, arguments):
        return arguments, {
            "ok": False,
            "error": "web_plan_required",
            "message": "Chưa gửi thao tác. Tính và gọi record_web_plan trước, rồi dùng kế hoạch ở lượt sau.",
        }
    if function.name == "record_web_plan":
        batch = (prefetched_web_batch or {}).get("result", {}).get("inbox_batch", {})
        mail_scope = (
            batch.get("attachment_index", {}).get("mail_timeline", {}).get("latest_by_sender")
            if mail_plan_day
            else None
        )
        return arguments, await save_web_plan(
            environment,
            arguments,
            mail_labels=mail_labels,
            mail_day=mail_plan_day,
            mail_scope=mail_scope,
            web_helper=web_helper,
            web_sources=web_sources,
        )
    if function.name == "run_shell":
        return arguments, await run_shell(
            environment,
            arguments,
            web_helper=web_helper,
            stock_write_scope=stock_write_scope,
        )
    if function.name in ("submit_web_form", "submit_web_json"):
        return arguments, await submit_web(
            environment,
            function.name,
            arguments,
            web_helper,
            web_sources,
            mail_labels=mail_labels,
            stock_write_scope=stock_write_scope,
        )
    if function.name == "read_web_rows":
        if (
            prefetched_web_batch
            and (saved := read_prefetched_web_rows(arguments, prefetched_web_batch)) is not None
        ):
            if (
                saved.get("ok")
                and arguments.get("row_indices")
                and (evidence := (await selected_mail_evidence(environment, saved)))
            ):
                saved["mail_evidence"] = evidence
            return arguments, saved
        path = arguments.get("data_path")
        if isinstance(path, str) and (batch := (observed_web_batches or {}).get(path)):
            saved = read_prefetched_web_rows(arguments, batch)
            if saved is not None:
                return arguments, saved
        return arguments, await read_web_rows(
            environment,
            arguments,
            web_sources,
            inherit_listing_fields=inherit_listing_fields,
            receipt_transcriptions=receipt_transcriptions,
        )
    if function.name == "view_remote_screen" and remote_desktop:
        return arguments, await run_remote_screen(environment, remote_desktop, arguments)
    if function.name == "inspect_visible_links" and remote_desktop:
        return arguments, {
            "ok": False,
            "error": "invalid_arguments",
            "message": "Truyền 1–3 mã trong labels và nhãn danh sách trong list_label. "
            "Với scroll_detail=true, chỉ truyền một mã để chụp đầu và cuối trang.",
        }
    if function.name == "record_image_text":
        return await record_image_text(environment, arguments, observed_image_paths)
    if function.name == "write_outputs" and expected_outputs:
        return await write_outputs(
            environment,
            arguments,
            expected_outputs,
            json_requirements,
            web_helper=web_helper,
            stock_write_scope=stock_write_scope,
        )
    if function.name == "record_rules" and len(json_outputs) == 1:
        return record_output_rules(arguments, json_outputs, json_requirements)
    if function.name in {
        "build_json",
        "update_web_state",
        "build_reconciliation_report",
    }:
        return await run_json_output(
            environment,
            function.name,
            arguments,
            json_outputs,
            json_requirements,
            web_helper=web_helper,
            web_sources=web_sources,
            web_plan_path=web_plan_path,
            reconciliation_sources=reconciliation_sources,
            stock_write_scope=stock_write_scope,
            stock_report_sources=stock_report_sources,
            receipt_rejections=receipt_rejections,
        )
    if function.name == "read_web":
        return await read_task_web(
            environment,
            arguments,
            web_sources,
            inherit_listing_fields,
            receipt_transcriptions,
        )
    if function.name in FILE_TOOL_PARAMETERS:
        result = await run_file_tool(environment, function.name, arguments)
        try:
            observation = json.loads(result)
        except ValueError:
            return arguments, {
                "ok": False,
                "error": "read_failed",
                "message": "Công cụ đọc trả dữ liệu JSON không hợp lệ.",
            }
        if function.name == "read_table" and observation.get("sheets"):
            observation["python_usage"] = (
                "Khi đọc sheet thành công, có thể dùng openpyxl ngay với python3 trong run_shell hoặc build_json."
            )
        return arguments, observation
    return arguments, {
        "ok": False,
        "error": "unknown_tool",
        "message": "Công cụ không được hỗ trợ.",
    }
