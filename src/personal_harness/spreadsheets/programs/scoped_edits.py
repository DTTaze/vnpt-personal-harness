"""Assemble the standalone scoped workbook edit program."""

from . import (
    edit_helpers,
    entrypoint,
    monthly_maxima,
    numeric_expansion,
    period_ledger,
    reviewed_updates,
)
from .validation import WORKBOOK_OUTPUT_SHAPE

WRITE_SCOPED_WORKBOOK = (
    WORKBOOK_OUTPUT_SHAPE
    + edit_helpers.SOURCE
    + reviewed_updates.SOURCE
    + period_ledger.SOURCE
    + numeric_expansion.SOURCE
    + monthly_maxima.SOURCE
    + entrypoint.SOURCE
)
