"""Prepare model instructions for document workflows."""

from personal_harness.agent.turns.prompts import DOCUMENT_PROMPT, HANDWRITTEN_FIELDS

from .task_profile import DocumentTask


def document_system_prompt(system_prompt: str, task: DocumentTask) -> str:
    if task.enabled:
        system_prompt = DOCUMENT_PROMPT + (" " + HANDWRITTEN_FIELDS if task.handwritten else "")
        if task.standard_csv:
            system_prompt += (
                " Ghi CSV bằng csv.writer với newline='' để giữ nguyên ranh giới cột khi trường chứa dấu phẩy, "
                "dấu ngoặc kép hoặc xuống dòng. Đọc lại bằng csv.reader và so số cột từng dòng với tiêu đề."
            )
    return system_prompt
