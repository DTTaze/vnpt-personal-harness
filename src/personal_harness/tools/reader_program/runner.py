"""Assemble the standalone task-container reader."""

from personal_harness.tools.container import EXCEL_DEPENDENCIES
from personal_harness.tools.reader_program import (
    common,
    dispatch,
    images,
    pdf_index,
    pdf_ocr,
    pdf_text,
    screen_labels,
    tables,
    x11_actions,
)

READER_PROGRAM = (
    common.SOURCE
    + tables.SOURCE
    + images.SOURCE
    + screen_labels.SOURCE
    + x11_actions.SOURCE
    + pdf_text.SOURCE
    + pdf_ocr.SOURCE
    + pdf_index.SOURCE
    + dispatch.SOURCE
).replace("__EXCEL_DEPENDENCIES__", EXCEL_DEPENDENCIES)
