"""Identify document inputs, output shape and visual review needs."""

import re
from dataclasses import dataclass
from types import SimpleNamespace

from ..tools.document_tables import receipt_workbook_scope
from .task_sources import SIGNER_REQUEST, initial_reads


@dataclass(frozen=True)
class DocumentTask:
    image_limit: int
    reads: list[SimpleNamespace]
    enabled: bool
    retail_receipts: dict | None
    standard_csv: bool
    handwritten: bool
    handwritten_names: bool
    review_receipt_names: bool
    review_receipt_reasons: bool
    review_signer: bool


def analyze_document_task(
    instruction: str,
    expected_outputs: list[str],
    *,
    desktop: bool,
    workbook_reads: list[SimpleNamespace],
) -> DocumentTask:
    task_text = instruction.casefold()
    handwritten_input = bool(
        re.search(r"\b(?:viết tay|chữ tay|handwritten)\b", task_text)
    )
    document_image_limit = 1 if handwritten_input else 4
    document_reads = []
    if (
        not desktop
        and not workbook_reads
        and not re.search(r"https?://", instruction, re.I)
        and (
            expected_outputs
            and all(
                output.lower().endswith((".csv", ".tsv", ".xlsx", ".xlsm", ".txt"))
                for output in expected_outputs
            )
        )
    ):
        document_reads = initial_reads(
            instruction, local_documents=True, image_limit=document_image_limit
        )
    document_workflow = bool(document_reads)
    retail_receipts = (
        receipt_workbook_scope(instruction)
        if document_workflow
        and len(expected_outputs) == 1
        and expected_outputs[0].casefold().endswith(".xlsx")
        else None
    )
    standard_csv = (
        document_workflow
        and len(expected_outputs) == 1
        and expected_outputs[0].casefold().endswith(".csv")
        and re.search(
            r"\b(?:chuẩn\s+csv|(?:phân|ngăn)\s+cách\s+bằng\s+dấu\s+phẩy|rfc\s*4180)\b",
            task_text,
        )
    )
    handwritten = document_workflow and handwritten_input
    handwritten_names = handwritten and bool(
        re.search(r"\bhọ\s+(?:và\s+)?tên\b", task_text)
    )
    receipt_columns = (
        set(re.findall(r"\b[\w]+\b", task_text))
        if handwritten and standard_csv
        else set()
    )
    receipt_name_review = (
        handwritten_names and {"so_phieu", "nguoi_nop"} <= receipt_columns
    )
    receipt_reason_review = bool(receipt_name_review and "ly_do" in receipt_columns)
    signer_review = document_workflow and bool(SIGNER_REQUEST.search(instruction))
    return DocumentTask(
        image_limit=document_image_limit,
        reads=document_reads,
        enabled=document_workflow,
        retail_receipts=retail_receipts,
        standard_csv=bool(standard_csv),
        handwritten=handwritten,
        handwritten_names=handwritten_names,
        review_receipt_names=receipt_name_review,
        review_receipt_reasons=receipt_reason_review,
        review_signer=signer_review,
    )
