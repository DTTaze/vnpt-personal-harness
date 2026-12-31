"""Apply receipt corrections and totals supported by saved transcriptions."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from .receipt_tables import (
    receipt_number_matches,
    receipt_number_observation,
    receipt_payer_observation,
    receipt_payer_update_command,
    receipt_reason_observation,
    receipt_workbook_command,
    receipt_workbook_rows,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

    from .runtime_state import DocumentEvidence

RECEIPT_PAYER_WRITE_TIMEOUT_SECONDS = 12
RETAIL_WORKBOOK_RESERVE_SECONDS = 45
RETAIL_WORKBOOK_WRITE_TIMEOUT_SECONDS = 40


async def review_receipt_transcription(run: RunState, turn: TurnState, tool: ToolState) -> None:
    documents = run.documents
    task = run.task.document_task
    if task.review_receipt_reasons and not (
        turn.document_visual_review or turn.resolve_payers or turn.read_reasons
    ):
        _remember_receipt_numbers(documents, tool.arguments["sources"])
    if turn.read_reasons:
        _remember_receipt_reasons(documents, turn, tool.arguments["sources"])
    elif task.review_receipt_names:
        corrections = _review_payer_names(documents, turn, tool.arguments["sources"])
        if corrections:
            await _write_reviewed_payers(run, tool, corrections)


def _remember_receipt_numbers(documents: DocumentEvidence, sources: list[dict]) -> None:
    for item in sources:
        if number := receipt_number_observation(item["text"]):
            documents.receipt_source_numbers.setdefault(item["path"], number)


def _remember_receipt_reasons(documents: DocumentEvidence, turn: TurnState, sources: list[dict]) -> None:
    for item in sources:
        path, text = item["path"], item["text"]
        number = documents.receipt_source_numbers.get(path)
        if (
            path in turn.pending_reasons
            and number
            and (reason := receipt_reason_observation(text))
            and receipt_number_matches(text, number)
        ):
            documents.receipt_reasons.setdefault(path, set()).add(reason)


def _review_payer_names(documents: DocumentEvidence, turn: TurnState, sources: list[dict]) -> dict:
    confirmed = {}
    for entry in sources:
        path, text = entry["path"], entry["text"]
        observed = receipt_payer_observation(text)
        previous = documents.receipt_payer_sources.get(path)
        if (
            turn.resolve_payers
            and path in turn.pending_payers
            and previous
            and observed
            and receipt_number_matches(text, previous["receipt"])
        ):
            confirmed.setdefault(previous["receipt"], set()).add(observed["name"])
        elif (
            turn.document_visual_review
            and previous
            and (not observed or observed["name"] != previous["name"])
        ):
            documents.disputed_payers[path] = {**previous, "crop_read": observed and observed["name"]}
        elif not turn.document_visual_review and not turn.resolve_payers and observed and observed["receipt"]:
            documents.receipt_payer_sources[path] = observed
    return {number: next(iter(names)) for number, names in confirmed.items() if len(names) == 1}


async def _write_reviewed_payers(run: RunState, tool: ToolState, corrections: dict) -> None:
    outputs = run.outputs
    documents = run.documents
    command = receipt_payer_update_command(outputs.expected_outputs[0], corrections)
    writer = SimpleNamespace(
        name="write_outputs",
        arguments=json.dumps({"command": command, "timeout_sec": RECEIPT_PAYER_WRITE_TIMEOUT_SECONDS}),
    )
    _, written = await run.run_tool(
        run.environment,
        writer,
        expected_outputs=outputs.expected_outputs,
        json_requirements=outputs.json_requirements,
    )
    tool.result["receipt_payer_readback"] = {"numbers": sorted(corrections), "result": written}
    if not written.get("ok"):
        return
    _remember_output_checks(run, written)
    documents.receipt_review_written.update(corrections)
    if (
        all(
            entry["receipt"] in documents.receipt_review_written
            for entry in documents.disputed_payers.values()
        )
        and not documents.receipt_source_numbers.keys() - documents.receipt_reason_attempted
    ):
        run.context.metadata["stop_reason"] = "receipt_payer_verified"


async def write_retail_receipt_workbook(run: RunState, tool: ToolState) -> None:
    scope = run.task.document_task.retail_receipts
    if not scope:
        return
    documents = run.documents
    documents.retail_transcriptions.update(
        (entry["path"], entry["text"])
        for entry in tool.arguments.get("sources", ())
        if entry["path"] in documents.read_retail_images
    )
    if run.time.deadline - run.time.clock() <= RETAIL_WORKBOOK_RESERVE_SECONDS:
        return
    rows = receipt_workbook_rows(scope, documents.retail_images, documents.retail_transcriptions)
    if not rows:
        return
    command = receipt_workbook_command(run.outputs.expected_outputs[0], scope, rows)
    writer = SimpleNamespace(
        name="write_outputs",
        arguments=json.dumps({"command": command, "timeout_sec": RETAIL_WORKBOOK_WRITE_TIMEOUT_SECONDS}),
    )
    _, written = await run.run_tool(run.environment, writer, expected_outputs=run.outputs.expected_outputs)
    tool.result["retail_receipt_workbook"] = written
    if written.get("ok"):
        _remember_output_checks(run, written)
        run.context.metadata["stop_reason"] = "workbook_values_verified"


def _remember_output_checks(run: RunState, written: dict) -> None:
    run.context.metadata["output_checks"] = written["output_checks"]
    run.outputs.output_check_current = True
