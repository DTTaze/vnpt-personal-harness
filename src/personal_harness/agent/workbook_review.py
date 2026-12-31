"""Review evidence and revisions for spreadsheet output."""

import json
import re

EXPANSION_NOTE_FIELDS = ("keep_notes", "exclude_notes")


def numeric_expansion_review(plan, write_result):
    try:
        notes = json.loads(write_result.get("stdout") or "{}").get("note_examples")
    except (AttributeError, ValueError):
        return None
    if notes:
        layout = {
            field: value
            for field, value in plan.items()
            if field not in EXPANSION_NOTE_FIELDS
        }
        return layout, notes


def valid_expansion_review(calls, review):
    if len(calls) != 1 or calls[0].function.name != "write_outputs":
        return False
    try:
        plan = json.loads(calls[0].function.arguments)["numeric_expansion"]
        keep, exclude = (plan[field] for field in EXPANSION_NOTE_FIELDS)
    except (KeyError, TypeError, ValueError):
        return False
    layout, notes = review
    if not all(
        isinstance(group, list) and all(isinstance(note, str) for note in group)
        for group in (keep, exclude)
    ):
        return False
    proposed_layout = {
        field: value
        for field, value in plan.items()
        if field not in EXPANSION_NOTE_FIELDS
    }
    return (
        len(keep) + len(exclude) == len(notes)
        and set(keep + exclude) == set(notes)
        and (not proposed_layout or proposed_layout == layout)
    )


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
                if (
                    re.search(r"\b(?:chịu thuế|taxable)\b", context, re.IGNORECASE)
                    and len(context) <= 1800
                ):
                    return {"path": source["arguments"]["path"], "text": context}
    return None
