"""Read observed table rows or reuse pages from a saved batch index."""

from personal_harness.tools.context import ToolRequest
from personal_harness.tools.parameters import invalid_arguments, valid_field

from ..evidence.sources import observed_table_source
from .reads import collect_page_batch, selected_mail_evidence
from .tool_schemas import WEB_ROWS_TOOL

_ROW_SELECTION_PARAMETERS = WEB_ROWS_TOOL["function"]["parameters"]
_OPTIONAL_ROW_SELECTORS = frozenset({"row_indices", "cell_prefix"})
_INDEX_PARAMETERS = frozenset({"data_path", "table_index", "row_indices", "download_attachments"})
_MAX_SELECTED_PAGES = _ROW_SELECTION_PARAMETERS["properties"]["row_indices"]["maxItems"]


async def read_task_web_rows(request: ToolRequest) -> tuple[dict, dict]:
    arguments = request.arguments
    web = request.context.web
    if web.prefetched_batch and (saved := _reuse_saved_rows(arguments, web.prefetched_batch)) is not None:
        if (
            saved.get("ok")
            and arguments.get("row_indices")
            and (evidence := await selected_mail_evidence(request.environment, saved))
        ):
            saved["mail_evidence"] = evidence
        return arguments, saved

    path = arguments.get("data_path")
    if (
        isinstance(path, str)
        and (batch := (web.observed_batches or {}).get(path))
        and (saved := _reuse_saved_rows(arguments, batch)) is not None
    ):
        return arguments, saved
    return arguments, await read_observed_rows(request)


async def read_observed_rows(request: ToolRequest, *, cell_filters=()) -> dict:
    arguments = request.arguments
    if not _valid_row_selection(arguments):
        return invalid_arguments("Chọn bảng và hàng đã quan sát bằng chỉ số từ 0.")

    path = arguments["data_path"]
    web = request.context.web
    source = observed_table_source(path, web.sources or {})
    if source is None:
        return {
            "ok": False,
            "error": "unobserved_page",
            "message": "Dùng data_path của trang có bảng. Nếu đã có batch_index.path, đọc tệp chỉ mục để dùng lại trang đã tải.",
        }
    if "tables" in source and arguments["table_index"] not in source["tables"]:
        return {
            "ok": False,
            "error": "unobserved_table",
            "message": "Trang đã đọc không hiển thị bảng có chỉ số này.",
            "data_path": path,
            "table_indices": source["tables"],
        }
    cookie_file = source.get("cookie_file")
    table = {**arguments, "path": path}
    attachments = table.pop("download_attachments", False)
    del table["data_path"]
    if cell_filters:
        table["cell_filters"] = cell_filters
    options = {
        "table": table,
        "download_attachments": attachments,
        "cookie_file": cookie_file,
    }
    if web.inherit_listing_fields:
        options["inherit_listing_fields"] = True
    if web.receipt_transcriptions:
        options["receipt_transcriptions"] = web.receipt_transcriptions
    result = await collect_page_batch(request.environment, options)
    return {**result, "cookie_file": cookie_file}


def _valid_row_selection(arguments: dict) -> bool:
    provided = {
        key: value
        for key, value in arguments.items()
        if value is not None or key not in _OPTIONAL_ROW_SELECTORS
    }
    if not valid_field(provided, _ROW_SELECTION_PARAMETERS) or not provided["data_path"]:
        return False
    prefix = provided.get("cell_prefix")
    return not prefix or ("row_indices" not in provided and bool(prefix["value"].strip()))


def _reuse_saved_rows(arguments: dict, batch: dict) -> dict | None:
    original = batch["arguments"]
    result = batch["result"]
    if arguments == original and _valid_row_selection(arguments):
        return {**result, "reused_prefetch": True}

    path = (result.get("batch_index") or {}).get("path")
    if not path or arguments.get("data_path") != path:
        return None
    # Index positions refer to successfully saved pages, excluding failed requests.
    pages = [page for page in result["pages"] if page.get("data_path") or page.get("json_path")]
    if not _valid_index_read(arguments):
        return {
            **invalid_arguments(
                "Chỉ mục đã nạp dùng table_index=0. Để chọn hàng trong bảng, dùng data_path của trang chứa bảng."
            ),
            "table_sources": _index_table_sources(pages),
        }
    if arguments.get("download_attachments") and not original.get("download_attachments"):
        return {
            "ok": False,
            "error": "attachments_not_downloaded",
            "message": "Dùng data_path của bảng nguồn để tải tệp.",
            "source_arguments": original,
        }
    indices = arguments.get("row_indices")
    if indices is None:
        return {**result, "pages": pages, "reused_prefetch": True}
    if (
        not isinstance(indices, list)
        or not 1 <= len(indices) <= _MAX_SELECTED_PAGES
        or any(type(index) is not int or not 0 <= index < len(pages) for index in indices)
    ):
        return {
            **invalid_arguments(
                "row_indices của chỉ mục chọn trang. Để chọn hàng, dùng data_path của trang chứa bảng."
            ),
            "page_count": len(pages),
            "table_sources": _index_table_sources(pages),
        }
    return {
        **result,
        "pages": [pages[index] for index in dict.fromkeys(indices)],
        "reused_prefetch": True,
    }


def _valid_index_read(arguments: dict) -> bool:
    table_index = arguments.get("table_index")
    return (
        arguments.keys() <= _INDEX_PARAMETERS
        and type(table_index) is int
        and table_index == 0
        and type(arguments.get("download_attachments", False)) is bool
    )


def _index_table_sources(pages: list[dict]) -> list[dict]:
    return [
        {
            "data_path": page["data_path"],
            "url": page["url"],
            "tables": [
                {key: table[key] for key in ("index", "headers", "row_count") if key in table}
                for table in page["tables"][:4]
            ],
        }
        for page in pages
        if page.get("data_path") and page.get("tables")
    ][:6]
