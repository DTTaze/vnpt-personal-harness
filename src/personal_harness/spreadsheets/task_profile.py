"""Identify the sources, edit scope and plan for workbook tasks."""

import json
import re
from dataclasses import dataclass
from types import SimpleNamespace

from personal_harness.agent.task_sources import initial_workbook_reads
from personal_harness.tools.output.requirements import workbook_output_requirements


@dataclass(frozen=True)
class WorkbookTask:
    reads: list[SimpleNamespace]
    requirements: dict
    edits: bool = False
    cancellations: bool = False
    period_ledger: bool = False
    numeric_expansion: bool = False
    monthly_maxima: bool = False
    reviewed_updates: bool = False
    merged_group_steps: bool = False
    plan: str | None = None


def analyze_workbook(
    instruction: str,
    expected_outputs: list[str],
    *,
    desktop: bool,
    app_write: bool,
) -> WorkbookTask:
    file_workflow = not (desktop or app_write)
    workbook_outputs = bool(expected_outputs) and all(
        path.lower().endswith((".xlsx", ".xlsm")) for path in expected_outputs
    )
    reads = initial_workbook_reads(instruction) if file_workflow and workbook_outputs else []
    sources = [json.loads(read.arguments)["path"] for read in reads if read.name == "read_table"]
    requirements = workbook_output_requirements(instruction, expected_outputs, sources)
    edits = len(expected_outputs) == 1 and any(scope["same_sheets"] for scope in requirements.values())
    if not edits:
        return WorkbookTask(reads=reads, requirements=requirements)
    return _scoped_workbook_task(instruction, reads, requirements)


def _scoped_workbook_task(instruction: str, reads: list[SimpleNamespace], requirements: dict) -> WorkbookTask:
    task_text = instruction.casefold()
    single_edit_range = any(
        scope.get("workbook_edit_ranges_explicit") and len(scope["workbook_edit_ranges"]) == 1
        for scope in requirements.values()
    )
    cancellations = bool(
        re.search(r"\b(?:chứng từ|giao dịch|transaction)\b", task_text)
        and re.search(r"\b(?:hủy|huỷ|void|cancel(?:led|ed)?)\b", task_text)
    )
    period_ledger = bool(
        cancellations
        and single_edit_range
        and re.search(r"\b(?:kỳ kế toán|accounting period)\b", task_text)
        and re.search(r"\b(?:chốt|closing date)\b", task_text)
    )
    numeric_expansion = bool(
        mentions_item_expansion(task_text)
        and re.search(r"\bdạng số\b", task_text)
        and re.search(r"\bkhông có gì khác trên sheet\b", task_text)
        and any(
            scope["protected_sheets"] and not scope.get("workbook_edit_ranges")
            for scope in requirements.values()
        )
    )
    monthly_maxima = bool(
        single_edit_range and mentions_monthly_maxima(task_text) and re.search(r"\bđiều chỉnh\b", task_text)
    )
    reviewed_updates, merged_group_steps = _reviewed_update_steps(instruction, task_text)
    plans = (
        ("period_ledger", period_ledger),
        ("numeric_expansion", numeric_expansion),
        ("monthly_maxima", monthly_maxima),
        ("reviewed_updates", reviewed_updates),
    )
    return WorkbookTask(
        reads=reads,
        requirements=requirements,
        edits=True,
        cancellations=cancellations,
        period_ledger=period_ledger,
        numeric_expansion=numeric_expansion,
        monthly_maxima=monthly_maxima,
        reviewed_updates=reviewed_updates,
        merged_group_steps=merged_group_steps,
        plan=next((plan for plan, matches in plans if matches), None),
    )


def _reviewed_update_steps(instruction: str, task_text: str) -> tuple[bool, bool]:
    steps = list(re.finditer(r"(?m)^[ \t]*(\d+)[.)][ \t]+", task_text))
    if not steps or int(steps[-1][1]) <= 1:
        return False, False
    final_step = steps[-1]
    review_cues = (
        r"\b(?:phúc khảo|appeal)\b",
        r"\b(?:trạng thái|status)\b",
        r"\b(?:muộn nhất|mới nhất|latest)\b",
    )
    if not all(re.search(pattern, task_text[final_step.end() :]) for pattern in review_cues):
        return False, False
    previous_steps = task_text[steps[0].end() : final_step.start()]
    merged_columns = re.findall(r"\bcột\s+`([^`\r\n]+)`\s+(?:được\s+)?gộp\s+ô\b", instruction, re.IGNORECASE)
    return True, any(
        re.search(rf"(?<!\w){re.escape(column.casefold())}(?!\w)", previous_steps)
        for column in merged_columns
    )


def mentions_monthly_maxima(task_text: str) -> bool:
    return bool(
        re.search(r"\b(?:lớn nhất|cao nhất)\b", task_text) and re.search(r"\bcùng tháng\b", task_text)
    )


def mentions_item_expansion(task_text: str) -> bool:
    return bool(re.search(r"\b(?:ngoặc|parentheses)\b", task_text) and re.search(r"\bmỗi dòng\b", task_text))
