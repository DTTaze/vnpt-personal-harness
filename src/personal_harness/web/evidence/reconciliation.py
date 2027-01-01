"""Use observed service records and documented routes for reconciliation."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit

if TYPE_CHECKING:
    from personal_harness.agent.run_state import OutputProgress, RunState


def invoice_batch_paths(batches: dict[str, dict]) -> tuple[str, ...]:
    return tuple(path for path, batch in batches.items() if batch.get("invoices"))


def bind_report_invoice_indexes(outputs: OutputProgress, invoice_paths: tuple[str, ...]) -> None:
    shape = outputs.single_json_shape if outputs.has_single_json_report else None
    if (
        invoice_paths
        and shape is not None
        and {"listing_scope", "dated_references"} <= shape.keys()
        and shape.get("invoice_indexes") != invoice_paths
    ):
        shape["invoice_indexes"] = invoice_paths
        outputs.note_output_change()


def requires_reconciliation_report(run: RunState) -> bool:
    task = run.task.web_task
    if not (task.reconcile_xml and task.service_write and run.outputs.has_single_json_report):
        return False
    shape = run.outputs.single_json_shape
    return shape is not None and bool(shape.keys() & {"dated_references", "listing_scope"})


def remember_pending_report_scope(instruction: str, shape: dict | None, pages: list[dict]) -> bool:
    if shape is None or "listing_scope" in shape:
        return False
    scope = pending_report_scope(instruction, shape, pages)
    if scope is None:
        return False
    shape["listing_scope"] = scope
    return True


def package_json_requirements(requirements, package):
    if not package or not package[2]:
        return requirements
    _, catalog, reports, _ = package
    checks = requirements.copy()
    for report, fields in reports.items():
        keys = requirements.get(report)
        if isinstance(keys, (list, tuple)) and set(fields) <= set(keys):
            checks[report] = {
                "root_keys": keys,
                "catalog_fields": fields,
                "catalog_codes": sorted({code for code, _ in catalog}),
            }
    return checks


def ledger_reference_rule(instruction, shape, table):
    cutoff = re.search(r"\bngày\s+chốt\s*(?:[:*]\s*)*(\d{4}-\d{2}-\d{2})\b", instruction, re.IGNORECASE)
    fields = re.findall(r'"([\w]+)"\s*:\s*\[\s*<?mã\s+dòng\s+sổ\b', instruction, re.IGNORECASE)
    if not cutoff or len(set(fields)) != 1 or fields[0] not in shape.get("entry_lists", ()):
        return None
    rows = table.get("rows") or []
    path = table.get("path", "")
    if not rows or not path.casefold().endswith((".csv", ".tsv")):
        return None
    headers = rows[0].get("values") or []
    codes = [name for name in headers if name.casefold() in {"ma_dong", "mã dòng", "entry_id", "posting_id"}]
    dates = [
        name
        for name in headers
        if name.casefold() in {"ngay_hach_toan", "ngày hạch toán", "posting_date", "posted_date"}
    ]
    if len(codes) != 1 or len(dates) != 1:
        return None
    try:
        date = datetime.strptime(cutoff[1], "%Y-%m-%d").date().isoformat()
    except ValueError:
        return None
    result = {
        "field": fields[0],
        "path": path,
        "delimiter": "\t" if path.casefold().endswith(".tsv") else ",",
        "reference_column": codes[0],
        "date_column": dates[0],
        "cutoff": date,
    }
    if {"mst_ban", "ky_hieu", "so_hoa_don", "trang_thai", "loai", "so_tien"} <= set(headers):
        result["electronic_invoice_keys"] = True
    return result


def pending_report_scope(instruction, shape, pages):
    """Identify a saved listing with the explicit group and pending state from the request."""
    match = re.search(r"\bđang\s+chờ\s+duyệt\s+của\s+\*\*([^*\n]+)\*\*", instruction, re.IGNORECASE)
    prefix = shape.get("key_prefix")
    if not match or not prefix:
        return None
    for page in pages:
        if (
            page.get("json_path")
            and (rows := saved_json_sample(page).get("items"))
            and all(isinstance(row, dict) for row in rows)
            and any(
                {"id", "department", "status", "purpose", "amount"} <= row.keys()
                and isinstance(row["id"], str)
                and row["id"].startswith(prefix)
                for row in rows
            )
        ):
            return {
                "path": page["json_path"],
                "format": "json_items",
                "url": page["url"],
                "key_prefix": prefix,
                "scope_value": match[1].strip().casefold(),
                "state": "chờ duyệt",
            }
        if not page.get("data_path"):
            continue
        for table in page.get("tables", ()):
            headers = {header.strip().casefold() for header in table["headers"]}
            if (
                "index" in table
                and {"bộ phận", "tình trạng"} <= headers
                and any(cell.startswith(prefix) for row in table.get("sample_rows", ()) for cell in row)
            ):
                return {
                    "path": page["data_path"],
                    "table_index": table["index"],
                    "key_prefix": prefix,
                    "scope_column": "bộ phận",
                    "scope_value": match[1].strip().casefold(),
                    "state_column": "tình trạng",
                    "state": "chờ duyệt",
                }
    return None


def saved_json_sample(page):
    try:
        parsed = json.loads(page.get("sample", ""))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def remember_script_routes(by_origin, pages):
    for page in pages:
        base = urlsplit(page["url"])[:2]
        routes = [
            record["route"]
            for asset in page.get("script_files", ())
            if urlsplit(asset["url"])[:2] == base
            for record in asset.get("routes", ())
        ]
        if routes:
            by_origin.setdefault(base, set()).update(routes)


def observed_price_sources(pages):
    """Select the pricing dialog and listing endpoints exposed by the loaded UI."""
    observed = {}
    for page in pages:
        base = page["url"]
        assets = [
            asset
            for asset in page.get("script_files", ())
            if urlsplit(asset["url"])[:2] == urlsplit(base)[:2]
        ]
        routes = {entry["route"] for asset in assets for entry in asset.get("routes", ())}
        for asset in assets:
            for action in asset.get("actions", ()):
                fields = set(action.get("dialog_fields", ())) | set(
                    action.get("conditional_dialog_fields", ())
                )
                for write in action.get("json_writes", ()):
                    template = re.fullmatch(r"(/(?:[\w-]+/)*[\w-]+)/\$\{([^/{}]+)\}/price", write["route"])
                    if not (
                        template
                        and write["method"] == "POST"
                        and {"price", "cost"} <= fields
                        and template[1] in routes
                    ):
                        continue
                    collection = template[1]
                    siblings = {
                        name: urljoin(base, route)
                        for name in ("suppliers", "promotions")
                        if (route := collection.rsplit("/", 1)[0] + "/" + name) in routes
                    }
                    observed[base, write["route"], write["method"]] = {
                        "method": write["method"],
                        "route": urljoin(base, write["route"]),
                        "record_binding": action.get("route_values", {}).get(template[2], template[2]),
                        "fields": action["dialog_fields"],
                        "conditional_fields": action.get("conditional_dialog_fields", ()),
                        "listings": {"products": urljoin(base, collection), **siblings},
                    }
    return next(iter(observed.values())) if len(observed) == 1 else None


def reconciliation_api_reads(base, routes):
    """Resolve collection and detail templates from the loaded client."""
    collections = {}
    for route in routes:
        if re.fullmatch(r"/(?:[\w-]+/)+(?:payment-vouchers|stock-documents|mails)", route):
            name = route.rsplit("/", 1)[-1]
            if name in collections:
                return []
            collections[name] = route
    if collections.keys() != {"payment-vouchers", "stock-documents", "mails"}:
        return []
    requests = [("vouchers", urljoin(base, collections["payment-vouchers"]), None, None)]
    for kind, resource in (("stock", "stock-documents"), ("attachments", "mails")):
        path = collections[resource]
        if not any(re.fullmatch(re.escape(path) + r"/\$\{[^/{}]+\}", route) for route in routes):
            return []
        attachment = None
        if kind == "attachments":
            candidates = {
                route.split("${", 1)[0]
                for route in routes
                if re.fullmatch(r"/(?:[\w-]+/)+\$\{encodeURIComponent\(\w+\.attachment\)\}", route)
            }
            if len(candidates) != 1:
                return []
            attachment = urljoin(base, candidates.pop() + "{filename}")
        requests.append((kind, urljoin(base, path), urljoin(base, path + "/{id}"), attachment))
    return requests


def json_stock_listing(pages):
    for page in pages:
        sample = saved_json_sample(page) if page.get("json_path") else {}
        items = sample.get("items", [])
        total = sample.get("total")
        if (
            isinstance(items, list)
            and items
            and all(
                isinstance(item, dict)
                and {"id", "type", "orderId"} <= item.keys()
                and item["type"] in {"Nhập kho", "Xuất trả"}
                for item in items
            )
            and sample.get("nextOffset") is None
            and type(total) is int
            and total == len(items)
        ):
            return page["json_path"]
    return None


def reconciliation_listing_reads(pages, scope):
    """Resolve detail batches from observed inventory, inbox and pending-record tables."""
    for page in pages:
        if not (path := page.get("data_path")):
            continue
        for table in page.get("tables", ()):
            count = table.get("row_count", 0)
            if not 1 <= count <= 32 or "index" not in table or not table.get("first_row_links"):
                continue
            headers = {label.strip().casefold() for label in table["headers"]}
            args = {"data_path": path, "table_index": table["index"]}
            if scope and (path, table["index"]) == (
                scope["path"],
                scope["table_index"],
            ):
                yield (
                    args,
                    [
                        (scope["scope_column"], "equals", scope["scope_value"]),
                        (scope["state_column"], "equals", scope["state"]),
                    ],
                )
            elif {"số chứng từ", "đơn bán", "loại"} <= headers:
                yield args, []
            elif {"người gửi", "tiêu đề", "tệp kèm"} <= headers:
                yield (
                    {**args, "download_attachments": True},
                    [("tệp kèm", "contains", ".xml")],
                )
