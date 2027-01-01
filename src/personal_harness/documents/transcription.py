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
    sources = tool.arguments["sources"]
    _remember_transcribed_sources(run, turn, sources)
    run.tree.remember_transcriptions(sources)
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


def _remember_transcribed_sources(run: RunState, turn: TurnState, sources: list[dict]) -> None:
    documents = run.documents
    if turn.transcribe_now:
        documents.transcription_saved_for_batch = True
    if turn.document_visual_review:
        documents.document_review_used = True
        if not run.task.document_task.review_receipt_names:
            documents.document_review_frames.clear()
    paths = {source["path"] for source in sources}
    if turn.resolve_payers:
        documents.receipt_review_attempted.update(paths.intersection(turn.pending_payers))
    if turn.read_reasons:
        documents.receipt_reason_attempted.update(paths.intersection(turn.pending_reasons))
