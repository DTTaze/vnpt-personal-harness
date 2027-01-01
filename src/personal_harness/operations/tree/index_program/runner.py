"""Assemble the filesystem indexing program."""

from personal_harness.operations.log_programs import LOG_INDEX_PROGRAM
from personal_harness.operations.tree.index_program import (
    archive_timeline,
    inventory,
    label_evidence,
    sources,
    summary,
)

INDEX_PROGRAM = (
    LOG_INDEX_PROGRAM
    + sources.SOURCE
    + archive_timeline.SOURCE
    + inventory.SOURCE
    + label_evidence.SOURCE
    + summary.SOURCE
)
