"""Review evidence and revisions for spreadsheet output."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from personal_harness.tools.parameters import valid_field
from personal_harness.tools.shell import SHELL_TOOL

from .tool_schemas import NUMERIC_EXPANSION_FIELDS

EXPANSION_NOTE_FIELDS = ("keep_notes", "exclude_notes")


@dataclass(frozen=True, slots=True)
class NumericExpansionReview:
    layout: dict
    notes: tuple[str, ...]

    @classmethod
    def from_write(cls, plan: dict, result: dict) -> NumericExpansionReview | None:
        try:
            observation = json.loads(result.get("stdout") or "{}")
        except (TypeError, ValueError):
            return None
        notes = observation.get("note_examples") if isinstance(observation, dict) else None
        if not notes or not valid_field(notes, NUMERIC_EXPANSION_FIELDS["keep_notes"]):
            return None
        if not all(note.strip() for note in notes) or len(set(notes)) != len(notes):
            return None
        layout = {field: value for field, value in plan.items() if field not in EXPANSION_NOTE_FIELDS}
        return cls(layout, tuple(notes))

    def revision_arguments(self, calls: list) -> dict | None:
        if len(calls) != 1 or calls[0].function.name != "write_outputs":
            return None
        try:
            arguments = json.loads(calls[0].function.arguments)
        except (TypeError, ValueError):
            return None
        if not isinstance(arguments, dict) or arguments.keys() - {"numeric_expansion", "timeout_sec"}:
            return None
        if "timeout_sec" in arguments and not valid_field(
            arguments["timeout_sec"], SHELL_TOOL["function"]["parameters"]["properties"]["timeout_sec"]
        ):
            return None
        plan = arguments.get("numeric_expansion")
        if not isinstance(plan, dict):
            return None
        proposed_layout = {field: value for field, value in plan.items() if field not in EXPANSION_NOTE_FIELDS}
        if proposed_layout and proposed_layout != self.layout:
            return None
        groups = {field: plan.get(field) for field in EXPANSION_NOTE_FIELDS}
        if not all(valid_field(notes, NUMERIC_EXPANSION_FIELDS[field]) for field, notes in groups.items()):
            return None
        classified = [note for notes in groups.values() for note in notes]
        if len(classified) != len(self.notes) or set(classified) != set(self.notes):
            return None
        return {**arguments, "numeric_expansion": {**self.layout, **groups}}


def workbook_tax_excerpt(prepared):
    for source in prepared:
        if source["tool"] != "read_document":
            continue
        document = source["result"]
        text = " ".join(" ".join(document.get("lines", ())).split())
        clauses = re.split(r"(?<=[.;])\s+", text)
        for index, clause in enumerate(clauses):
            if re.search(r"\b(?:miễn thuế|tax[- ]exempt)\b", clause, re.IGNORECASE):
                context = " ".join(clauses[max(0, index - 1) : index + 2])
                if re.search(r"\b(?:chịu thuế|taxable)\b", context, re.IGNORECASE) and len(context) <= 1800:
                    return {"path": source["arguments"]["path"], "text": context}
    return None
