"""Write and verify outstanding reports before the execution deadline."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.credit.decisions import (
    credit_readback_report_script,
)
from personal_harness.documents.receipt_tables import receipt_field_update_command
from personal_harness.web.evidence.receipts import receipt_report_script

from .output_review import inspect_outputs
from .trajectory import add_step

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def finalize_outputs(run: RunState) -> None:
    delivery = run.delivery
    history = run.history
    outputs = run.outputs
    timing = run.time
    if (
        run.stock.basis_path
        and run.context.metadata.get("stop_reason") != "stock_count_verified"
        and timing.deadline - timing.clock() > 4
    ):
        restore_report = SimpleNamespace(
            name="build_json",
            arguments=json.dumps(
                {
                    "script": (
                        "import json\nfrom pathlib import Path\n"
                        f'result = json.loads(Path({run.stock.basis_path!r}).read_text(encoding="utf-8"))'
                    ),
                    "timeout_sec": 3,
                }
            ),
        )
        _, restored = await run.run_tool(
            run.environment,
            restore_report,
            json_outputs=outputs.json_outputs,
            json_requirements=outputs.output_requirements,
        )
        add_step(
            history.trajectory,
            "system",
            "Lưu báo cáo theo chênh lệch đã tính trước khi ghi phiếu.",
            extra={"stock_report_basis": run.stock.basis_path, "ok": restored.get("ok")},
        )
        outputs.output_check_current = False
    if (
        run.task.web_task.delivery_receipts
        and run.web.helper
        and timing.deadline - timing.clock() > 8
        and (
            script := receipt_report_script(
                delivery.sources,
                delivery.plans,
                delivery.rejections,
                delivery.saved_delivery_receipts,
                delivery.codes,
                delivery.refusal_codes,
            )
        )
    ):
        writer = SimpleNamespace(
            name="build_json", arguments=json.dumps({"script": script, "timeout_sec": 6})
        )
        _, written = await run.run_tool(
            run.environment,
            writer,
            json_outputs=outputs.json_outputs,
            web_helper=run.web.helper,
            json_requirements=outputs.output_requirements,
        )
        add_step(
            history.trajectory,
            "system",
            "Đối chiếu các dòng phiếu đã lưu và ghi báo cáo nhập kho.",
            extra={
                "receipt_report": {"receipts": len(delivery.saved_delivery_receipts), "ok": written.get("ok")}
            },
        )
        outputs.output_check_current = False
    if (
        run.task.verified_credit_report
        and timing.deadline - timing.clock() > 8
        and (
            script := credit_readback_report_script(
                outputs.json_outputs[0],
                run.credit.pending_orders,
                run.credit.saved_decisions,
            )
        )
    ):
        writer = SimpleNamespace(
            name="build_json", arguments=json.dumps({"script": script, "timeout_sec": 5})
        )
        _, written = await run.run_tool(
            run.environment,
            writer,
            json_outputs=outputs.json_outputs,
            json_requirements=outputs.output_requirements,
        )
        add_step(
            history.trajectory,
            "system",
            "Đối chiếu trạng thái đã lưu và báo cáo công nợ.",
            extra={
                "credit_report_readback": {
                    "records": sorted(run.credit.saved_decisions),
                    "ok": written.get("ok"),
                    "written": written.get("ok")
                    and "HARNESS_PENDING_CREDIT_REPORT_REVIEW" not in written.get("stdout", ""),
                }
            },
        )
        outputs.output_check_current = False
    if run.documents.receipt_reasons and timing.deadline - timing.clock() > 15:
        numbers = list(run.documents.receipt_source_numbers.values())
        corrections = {
            number: next(iter(values))
            for source, values in run.documents.receipt_reasons.items()
            if len(values) == 1 and numbers.count(number := run.documents.receipt_source_numbers[source]) == 1
        }
        if corrections:
            command = receipt_field_update_command(outputs.expected_outputs[0], "ly_do", corrections)
            writer = SimpleNamespace(
                name="write_outputs", arguments=json.dumps({"command": command, "timeout_sec": 10})
            )
            _, written = await run.run_tool(
                run.environment,
                writer,
                expected_outputs=outputs.expected_outputs,
                json_requirements=outputs.json_requirements,
            )
            add_step(
                history.trajectory,
                "system",
                "Đối chiếu lý do nộp trên ảnh và đọc lại CSV.",
                extra={"receipt_reason_readback": {"numbers": sorted(corrections), "ok": written.get("ok")}},
            )
            outputs.output_check_current = False
    if outputs.expected_outputs and not outputs.output_check_current and timing.deadline - timing.clock() > 8:
        await inspect_outputs(
            run.environment,
            outputs.expected_outputs,
            outputs.output_requirements,
            run.context,
            history.trajectory,
            package=outputs.package_output,
        )
