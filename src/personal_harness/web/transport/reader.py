"""Standard-library HTML reader installed in a temporary task-container directory."""

from ..reader_program import (
    attachments,
    calendar_dates,
    forms,
    html_parser,
    http_transport,
    listings,
    mail_evidence,
    mail_rows,
    page_collection,
    preamble,
    receipt_preview,
    receipts,
    reviewed_writes,
    stock_counts,
    stock_ledger,
    stock_reports,
    stock_sources,
)

WEB_READER_PROGRAM = (
    preamble.SOURCE
    + calendar_dates.SOURCE
    + mail_rows.SOURCE
    + html_parser.SOURCE
    + http_transport.SOURCE
    + forms.SOURCE
    + stock_counts.SOURCE
    + attachments.SOURCE
    + stock_sources.SOURCE
    + listings.SOURCE
    + reviewed_writes.SOURCE
    + stock_ledger.SOURCE
    + stock_reports.SOURCE
    + receipt_preview.SOURCE
    + receipts.SOURCE
    + mail_evidence.SOURCE
    + page_collection.SOURCE
)
