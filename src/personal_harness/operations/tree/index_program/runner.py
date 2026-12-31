"""Assemble the filesystem indexing program."""

from personal_harness.operations.tree.index_program import (
    inventory,
    label_evidence,
    sources,
    summary,
)

INDEX_PROGRAM = sources.SOURCE + inventory.SOURCE + label_evidence.SOURCE + summary.SOURCE
