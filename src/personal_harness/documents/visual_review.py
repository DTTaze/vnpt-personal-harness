"""Schedule bounded visual review for document and receipt sources."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState

PAYER_REVIEW_BATCH_SIZE = 2
REASON_REVIEW_BATCH_SIZE = 4
DOCUMENT_CROP_BATCH_SIZE = 4
MAX_NAME_CROP_ROUNDS = 4
RECEIPT_REVIEW_RESERVE_SECONDS = 45
RECEIPT_CROP_RESERVE_SECONDS = 80
DOCUMENT_CROP_RESERVE_SECONDS = SERVICE_OUTPUT_RESERVE_SECONDS + 30


def plan_visual_review(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    turn.document_visual_review = (
        turn.verified_outputs
        and bool(documents.document_review_frames)
        and not documents.document_review_used
        and turn.remaining >= 1
        and turn.planned_seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
    )
    _plan_payer_review(run, turn)
    _plan_reason_review(run, turn)
    _plan_document_crops(run, turn)
    turn.transcribe_now = _transcription_due(run, turn)
    turn.unread_handwritten = sorted(
        documents.listed_handwritten_images - documents.opened_handwritten_images
    )
    turn.review_image_paths = ()


def _plan_payer_review(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    turn.pending_payers = tuple(
        source for source in documents.disputed_payers if source not in documents.receipt_review_attempted
    )[:PAYER_REVIEW_BATCH_SIZE]
    can_review = (
        run.task.document_task.review_receipt_names
        and not turn.document_visual_review
        and _receipt_review_fits(turn)
    )
    turn.refine_payers = (
        tuple(
            source for source in turn.pending_payers if source not in documents.receipt_refinement_attempted
        )
        if can_review and _receipt_crop_fits(turn)
        else ()
    )
    turn.resolve_payers = bool(can_review and turn.pending_payers and not turn.refine_payers)


def _plan_reason_review(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    turn.pending_reasons = tuple(
        source
        for source in documents.receipt_source_numbers
        if source not in documents.receipt_reason_attempted
    )[:REASON_REVIEW_BATCH_SIZE]
    can_review = (
        run.task.document_task.review_receipt_reasons
        and turn.verified_outputs
        and documents.document_review_used
        and not (turn.document_visual_review or turn.refine_payers or turn.resolve_payers)
        and _receipt_review_fits(turn)
    )
    turn.refine_reasons = (
        tuple(
            source for source in turn.pending_reasons if source not in documents.receipt_reason_crop_attempted
        )
        if can_review and _receipt_crop_fits(turn)
        else ()
    )
    turn.read_reasons = bool(can_review and turn.pending_reasons and not turn.refine_reasons)


def _receipt_review_fits(turn: TurnState) -> bool:
    return turn.remaining >= 1 and turn.planned_seconds_left > RECEIPT_REVIEW_RESERVE_SECONDS


def _receipt_crop_fits(turn: TurnState) -> bool:
    return turn.remaining >= 2 and turn.planned_seconds_left > RECEIPT_CROP_RESERVE_SECONDS


def _plan_document_crops(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    frames = documents.document_review_frames
    if turn.document_visual_review:
        turn.pages_with_crops = {key[:2] for key in frames if key[2]}
    else:
        turn.pages_with_crops = set()
    turn.crop_candidates = []
    task = run.task.document_task
    if not (
        turn.document_visual_review
        and task.handwritten
        and turn.remaining >= 3
        and turn.planned_seconds_left > DOCUMENT_CROP_RESERVE_SECONDS
    ):
        return
    if task.handwritten_names:
        names_found = len(documents.document_name_crops) > documents.document_name_crops_before_request
        if documents.document_crop_rounds == 0 or (
            documents.document_crop_rounds < MAX_NAME_CROP_ROUNDS and names_found
        ):
            turn.crop_candidates = [
                key for key in frames if not key[2] and key[:2] not in documents.document_name_crops
            ][-DOCUMENT_CROP_BATCH_SIZE:]
    elif documents.document_crop_rounds == 0:
        turn.crop_candidates = [key for key in frames if key[:2] not in turn.pages_with_crops][
            -DOCUMENT_CROP_BATCH_SIZE:
        ]


def _transcription_due(run: RunState, turn: TurnState) -> bool:
    task = run.task
    documents = run.documents
    return (
        task.image_transcription
        and not documents.initial_sources.single_document_read
        and documents.image_observed
        and not documents.transcription_saved_for_batch
        and not turn.write_due
        and not turn.document_visual_review
        and not _web_output_takes_priority(run, turn)
        and (not turn.verified_outputs or task.document_task.handwritten)
        and turn.remaining >= 3
        and turn.planned_seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
        and run.gateway.consecutive_gateway_errors < 2
    )


def _web_output_takes_priority(run: RunState, turn: TurnState) -> bool:
    task = run.task
    return bool(
        (turn.web_record_build_due or turn.planned_web_build or turn.web_state_update)
        and not (task.document_task.enabled or task.web_task.delivery_receipts)
    )
