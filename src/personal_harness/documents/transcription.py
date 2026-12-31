"""Use a saved transcription as evidence for the active workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.web.workflows.delivery import observe_delivery_transcription

from .receipt_review import review_receipt_transcription, write_retail_receipt_workbook

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState


async def observe_transcription(run: RunState, turn: TurnState, tool: ToolState) -> None:
    if tool.call.function.name != "record_image_text" or not tool.result.get("ok"):
        return
    path = tool.result["path"]
    run.documents.image_text_paths.append(path)
    run.context.metadata["image_transcription_saved"] = True
    run.tree.remember_transcriptions(tool.arguments["sources"])
    await review_receipt_transcription(run, turn, tool)
    await write_retail_receipt_workbook(run, tool)
    await observe_delivery_transcription(run, tool)
    if turn.document_visual_review or run.task.document_task.handwritten and turn.verified_outputs:
        run.outputs.output_review_used = False
        run.gateway.pending_reminder = (
            f"Đối chiếu bản chép nguồn mới {path} với tệp đã lưu. "
            "So đúng trường và đúng chứng từ. Sửa trường có khác biệt đã được nét chữ xác nhận "
            "rồi mở lại tệp đích. Nếu bản đọc mới còn mơ hồ, kiểm vùng đó trước khi sửa."
        )
