"""Write and verify outstanding reports before the execution deadline."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.credit.decisions import (
    CREDIT_REPORT_REVIEW_MARKER,
    credit_readback_report_script,
)
from personal_harness.documents.csv_output import receipt_field_update_command
from personal_harness.documents.receipt_tables import unambiguous_receipt_reasons
from personal_harness.tools.output.checks import OUTPUT_CHECK_TIMEOUT_SECONDS

from .automatic_outputs import write_checked_outputs
from .output_review import (
    output_check_was_unavailable,
    refresh_output_checks,
    retry_unavailable_output_checks,
)
from .trajectory import record_system_step

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState

STOCK_RESTORE_MIN_SECONDS = 4
JSON_REPORT_MIN_SECONDS = 8
RECEIPT_CORRECTION_MIN_SECONDS = 15
RECEIPT_CORRECTION_TIMEOUT_SECONDS = 10


async def finalize_outputs(run: RunState) -> None:
    await _restore_stock_report(run)
    await _write_delivery_report(run)
    await _write_credit_report(run)
    await _apply_receipt_reason_corrections(run)
    await _verify_final_artifacts(run)


async def _restore_stock_report(run: RunState) -> None:
    path = run.stock.basis_path
    if not path or run.context.metadata.get("stop_reason") == "stock_count_verified":
        return
    if not _has_time_left(run, STOCK_RESTORE_MIN_SECONDS):
        return

    script = (
        "import json\nfrom pathlib import Path\n"
        f'result = json.loads(Path({path!r}).read_text(encoding="utf-8"))'
    )
    restored = await _build_final_report(run, {"script": script, "timeout_sec": 3})
    _record_final_write(
        run,
        "Lưu báo cáo theo chênh lệch đã tính trước khi ghi phiếu.",
        {"stock_report_basis": path, "ok": restored.get("ok")},
    )


async def _write_delivery_report(run: RunState) -> None:
    helper = run.web.helper
    if not (run.task.web_task.delivery_receipts and helper and _has_time_left(run, JSON_REPORT_MIN_SECONDS)):
        return
    delivery = run.delivery
    if not (script := delivery.report_script()):
        return

    written = await _build_final_report(run, {"script": script, "timeout_sec": 6}, web_helper=helper)
    _record_final_write(
        run,
        "Đối chiếu các dòng phiếu đã lưu và ghi báo cáo nhập kho.",
        {"receipt_report": {"receipts": len(delivery.saved_delivery_receipts), "ok": written.get("ok")}},
    )


async def _write_credit_report(run: RunState) -> None:
    if not (run.task.verified_credit_report and _has_time_left(run, JSON_REPORT_MIN_SECONDS)):
        return
    credit = run.credit
    script = credit_readback_report_script(
        run.outputs.json_outputs[0], credit.pending_orders, credit.saved_decisions
    )
    if not script:
        return

    written = await _build_final_report(run, {"script": script, "timeout_sec": 5})
    _record_final_write(
        run,
        "Đối chiếu trạng thái đã lưu và báo cáo công nợ.",
        {
            "credit_report_readback": {
                "records": sorted(credit.saved_decisions),
                "ok": written.get("ok"),
                "written": written.get("ok") and CREDIT_REPORT_REVIEW_MARKER not in written.get("stdout", ""),
            }
        },
    )


async def _apply_receipt_reason_corrections(run: RunState) -> None:
    documents = run.documents
    if not (documents.receipt_reasons and _has_time_left(run, RECEIPT_CORRECTION_MIN_SECONDS)):
        return
    corrections = unambiguous_receipt_reasons(documents.receipt_source_numbers, documents.receipt_reasons)
    if not corrections:
        return

    outputs = run.outputs
    command = receipt_field_update_command(outputs.expected_outputs[0], "ly_do", corrections)
    written = await write_checked_outputs(run, command, timeout_seconds=RECEIPT_CORRECTION_TIMEOUT_SECONDS)
    record_system_step(
        run,
        "Đối chiếu lý do nộp trên ảnh và đọc lại CSV.",
        {"receipt_reason_readback": {"numbers": sorted(corrections), "ok": written.get("ok")}},
    )


async def _verify_final_artifacts(run: RunState) -> None:
    if run.outputs.needs_output_check:
        read_back = refresh_output_checks
    elif output_check_was_unavailable(run):
        read_back = retry_unavailable_output_checks
    else:
        return
    if _has_time_left(run, OUTPUT_CHECK_TIMEOUT_SECONDS):
        await read_back(run)


def _has_time_left(run: RunState, reserve_seconds: int) -> bool:
    timing = run.time
    return timing.deadline - timing.clock() > reserve_seconds


async def _build_final_report(run: RunState, arguments: dict, *, web_helper: str | None = None) -> dict:
    writer = SimpleNamespace(name="build_json", arguments=json.dumps(arguments))
    outputs = run.outputs
    options = {"web_helper": web_helper} if web_helper is not None else {}
    _, result = await run.run_tool(
        run.environment,
        writer,
        json_outputs=outputs.json_outputs,
        json_requirements=outputs.output_requirements,
        **options,
    )
    return result


def _record_final_write(run: RunState, message: str, evidence: dict) -> None:
    run.outputs.invalidate_output_check()
    record_system_step(run, message, evidence)
