"""Keep the report decisions and final readback protocol together."""

import re

_RECORDS_MARKER = "HARNESS_VERIFIED_RECORDS="
_COMPLETE_READBACK = re.compile(rf"{_RECORDS_MARKER}([1-9][0-9]*)")


def verified_record_count(stdout: str) -> int | None:
    final_line = stdout.rstrip().rpartition("\n")[2]
    if match := _COMPLETE_READBACK.fullmatch(final_line):
        try:
            return int(match[1])
        except ValueError:
            return None
    return None


SERVICE_READBACK = f"VERIFIED_RECORDS_MARKER = {_RECORDS_MARKER!r}\n" + r"""
from copy import deepcopy


def saved_report_decisions(report, requirements):
    if not isinstance(requirements, dict) or not (container := requirements.get('container_key')):
        return {}
    fields = set(requirements.get('entry_enums', ()))
    fields.update(field for field in requirements['entry_fields'] if field in {'reason_code', 'ma_ly_do'})
    if not fields:
        return {}
    return deepcopy({
        key: {field: entry[field] for field in fields}
        for key, entry in report[container].items()
    })


def matching_decision_count(expected, observed):
    if not isinstance(observed, dict) or observed.keys() != expected.keys():
        return 0
    for key, decision in expected.items():
        saved = observed[key]
        if not isinstance(saved, dict) or saved.keys() != decision.keys():
            return 0
        if any(type(saved[field]) is not type(value) or saved[field] != value for field, value in decision.items()):
            return 0
    return len(expected)
"""
