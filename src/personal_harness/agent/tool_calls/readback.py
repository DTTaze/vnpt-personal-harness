"""Record tool results and read back saved task outputs."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from personal_harness.agent.run_state import LoopAction
from personal_harness.spreadsheets.review import numeric_expansion_review
from personal_harness.web.evidence.mail import compact_prefetched_inbox
from personal_harness.web.evidence.receipts import receipt_html_script
from personal_harness.web.evidence.sources import reconciliation_reply_options

from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from ..task_sources import COOKIE_PATH
from ..trajectory import add_step, write_trajectory
from ..turns.history import WEB_READ_TOOLS

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def record_and_verify_tool_result(run: RunState, turn: TurnState, tool: ToolState) -> LoopAction | None:
    delivery = run.delivery
    history = run.history
    outputs = run.outputs
    task = run.task
    timing = run.time
    web = run.web
    if (
        task.web_task.delivery_receipts
        and web.helper
        and not delivery.html_attempted
        and not delivery.api_attempted
        and not run.context.metadata.get("service_write_responses")
        and timing.deadline - timing.clock() > 85
        and tool.call.function.name in {"read_web", "read_web_rows", "record_image_text"}
        and (cookie := COOKIE_PATH.search(run.instruction))
        and (
            receipt_script := receipt_html_script(
                delivery.sources,
                delivery.plans,
                delivery.rejections,
                delivery.codes,
                delivery.refusal_codes,
                cookie[1],
                run.sources.prepared,
            )
        )
    ):
        delivery.html_attempted = True
        writer = SimpleNamespace(
            name="build_json",
            arguments=json.dumps(
                {
                    "script": receipt_script,
                    "timeout_sec": 60,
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
        tool.result["receipt_html_batch"] = batch
        if writes := batch.get("http_write_responses"):
            run.context.metadata["service_write_responses"] = writes["total"]
        if batch.get("ok"):
            run.context.metadata["stop_reason"] = "receipt_html_batch_verified"
            outputs.output_check_current = False
        elif batch.get("http_write_responses"):
            run.gateway.pending_reminder = (
                "Lô form nhập đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, "
                "rồi ghi báo cáo dựa trên số lượng đã đọc lại."
            )
    output = json.dumps(tool.result, ensure_ascii=False)
    model_result = (
        compact_prefetched_inbox(tool.result)
        if task.web_task.enabled and tool.call.function.name in WEB_READ_TOOLS
        else tool.result
    )
    model_output = output if model_result is tool.result else json.dumps(model_result, ensure_ascii=False)
    turn.step["tool_calls"].append(
        {
            "tool_call_id": tool.call.id,
            "function_name": tool.call.function.name,
            "arguments": tool.arguments,
        }
    )
    turn.step["observation"]["results"].append(
        {
            "source_call_id": tool.call.id,
            "content": output,
            "extra": {"sent_chars": len(model_output)},
        }
    )
    write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
    history.messages.append({"role": "tool", "tool_call_id": tool.call.id, "content": model_output})
    if run.context.metadata.get("stop_reason") in {
        "receipt_payer_verified",
        "receipt_api_batch_verified",
        "receipt_html_batch_verified",
        "stock_count_verified",
    }:
        return LoopAction.BREAK
    if tool.result.get("retail_receipt_workbook", {}).get("ok"):
        return LoopAction.BREAK
    if (
        tool.call.function.name == "write_outputs"
        and task.workbook.plan in tool.arguments
        and tool.result.get("ok")
        and any(check.get("workbook_values_verified") for check in tool.result.get("output_checks", ()))
    ):
        run.context.metadata["output_checks"] = tool.result["output_checks"]
        outputs.output_check_current = True
        if outputs.expansion_review:
            run.context.metadata["numeric_expansion_review"] = "verified"
        elif (
            task.workbook.plan == "numeric_expansion"
            and turn.remaining
            and timing.deadline - timing.clock() >= 50
        ):
            outputs.expansion_review = numeric_expansion_review(
                tool.arguments[task.workbook.plan], tool.result
            )
            if outputs.expansion_review:
                return LoopAction.BREAK
        if not task.workbook.merged_group_steps:
            run.context.metadata["stop_reason"] = "workbook_values_verified"
            return LoopAction.BREAK
    if (
        tool.call.function.name == "build_reconciliation_report"
        and tool.result.get("ok")
        and timing.deadline - timing.clock() > SERVICE_OUTPUT_RESERVE_SECONDS
        and (reply := reconciliation_reply_options(run.instruction, turn.report_shape["key_prefix"]))
    ):
        entries = f"report[{turn.report_shape['container_key']!r}]"
        listing = turn.report_shape["listing_scope"]
        if listing.get("format") == "json_items":
            url = listing["url"]
            routes = sorted(web.reconciliation_routes.get(urlsplit(url)[:2], ()))
            script = (
                "from task_web import apply_reviewed_json_approvals\n"
                f"verified_records = apply_reviewed_json_approvals({entries}, {url!r}, {routes!r})"
            )
        else:
            labels, value = reply
            form_pages = [
                url
                for url, source in web.sources.items()
                if source.get("data_path") and any(f["method"] == "POST" for f in source.get("forms", ()))
            ]
            script = (
                "from task_web import apply_reviewed_forms\n"
                f"pages = {{url: load_page(url) for url in {form_pages!r}}}\n"
                f"verified_records = apply_reviewed_forms({entries}, pages, "
                f"source_data['invoices'], {labels!r}, {value!r})"
            )
        operation = SimpleNamespace(name="update_web_state", arguments=json.dumps({"script": script}))
        submitted, execution = await run.run_tool(
            run.environment,
            operation,
            json_outputs=outputs.json_outputs,
            web_helper=web.helper,
            web_sources=web.sources,
            json_requirements=outputs.json_requirements,
            reconciliation_sources=turn.reconciliation_sources,
        )
        add_step(
            history.trajectory,
            "system",
            "Thực thi báo cáo đã kiểm qua giao diện đã quan sát.",
            extra={
                "tool": operation.name,
                "arguments": submitted,
                "result": execution,
            },
        )
        updates = execution.get("http_write_responses", {}).get("total", 0)
        if updates:
            run.context.metadata["service_write_responses"] = (
                run.context.metadata.get("service_write_responses", 0) + updates
            )
        if execution.get("verified_report_records"):
            run.context.metadata["verified_report_records"] = execution["verified_report_records"]
            turn.reconciliation_verified = True
        else:
            run.gateway.pending_reminder = (
                "Đã thử form từ báo cáo. Đọc lại trạng thái và thư đã gửi trước khi thử phần thiếu. "
                + (execution.get("stderr") or execution.get("stdout") or "")[-650:]
            )
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if turn.reconciliation_verified:
            return LoopAction.BREAK
    if (
        task.web_task.reconcile_xml
        and tool.call.function.name == "update_web_state"
        and tool.result.get("verified_report_records")
        and run.context.metadata.get("service_write_responses")
    ):
        run.context.metadata["verified_report_records"] = tool.result["verified_report_records"]
        turn.reconciliation_verified = True
        return LoopAction.BREAK
