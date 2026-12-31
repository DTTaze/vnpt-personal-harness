"""Identify stock sources, warehouses and reconciliation windows."""

import json
import re
import shlex
from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qsl, urljoin, urlsplit

from ..tools.runtime import run_tool
from .reconciliation_evidence import remember_script_routes


def inventory_count_window(instruction):
    date_token = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{4})"
    labels = (r"(?:cuối ngày|ngày chốt(?: kiểm kê)?(?: là)?)", r"hôm nay(?: là)?")
    days = []
    for label in labels:
        values = set(re.findall(rf"\b{label}\s+({date_token})\b", instruction, re.I))
        if len(values) != 1:
            return None
        value = values.pop().replace(".", "/")
        try:
            days.append(
                datetime.strptime(
                    value, "%d/%m/%Y" if "/" in value else "%Y-%m-%d"
                ).date()
            )
        except ValueError:
            return None
    if days[0] < days[1]:
        return tuple(day.isoformat() for day in days)
    return None


def named_stock_warehouse(instruction):
    warehouses = set(
        re.findall(
            r"\bkho\s+[^()\r\n]{1,80}\(([A-Z0-9]+(?:-[A-Z0-9]+)+)\)", instruction, re.I
        )
    )
    return next(iter(warehouses)) if len(warehouses) == 1 else None


def declared_stock_write_scope(instruction, outputs):
    if (
        len(outputs) != 1
        or '"dieu_chinh"' not in instruction
        or not (warehouse := named_stock_warehouse(instruction))
    ):
        return None
    references = {
        value.rstrip(".")
        for value in re.findall(
            r"\bbiên bản(?: kiểm kê)?\s+số\s*[:`]?\s*([A-Z0-9]+(?:[-./][A-Z0-9]+)+)\b",
            instruction,
            re.I,
        )
    }
    if len(references) == 1:
        return {
            "warehouse": warehouse,
            "reference": references.pop(),
            "report_path": outputs[0],
        }
    return None


def observed_page_fields(page):
    parsed = urlsplit(page["url"])
    return {
        name
        for link in page.get("links", ())
        if re.fullmatch(r"[1-9][0-9]*", link.get("text", ""))
        and urlsplit(link["url"])[:3] == parsed[:3]
        for name, value in parse_qsl(urlsplit(link["url"]).query)
        if value == link["text"]
    }


def documented_stock_query(page, warehouse, window):
    fields = dict(
        re.findall(
            r"\?([a-z][a-z_0-9]*)=([A-Z]+(?:-[A-Z]+)*)?(?=[\s,;]|$)",
            page.get("text", ""),
        )
    )
    locations = fields.keys() & {"ma_kho", "kho", "warehouse", "warehouse_id"}
    starts = fields.keys() & {"tu_ngay", "tu", "from_date", "start_date"}
    ends = fields.keys() & {"den_ngay", "den", "to_date", "end_date"}
    if len(locations) != 1 or len(starts) != 1 or len(ends) != 1:
        return None
    start, end = starts.pop(), ends.pop()
    if fields[start] != "YYYY-MM-DD" or fields[end] != "YYYY-MM-DD":
        return None
    return {
        locations.pop(): warehouse,
        start: (datetime.fromisoformat(window[0]) + timedelta(days=1))
        .date()
        .isoformat(),
        end: window[1],
    }


def observed_stock_history(instruction, window, pages):
    """Find a stock history with either a visible filter or rows that can be filtered locally."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    candidates, saved_candidates = [], []
    for page in pages:
        forms = [
            form
            for form in page.get("forms", ())
            if form.get("method") == "GET"
            and urlsplit(form["url"])[:2] == urlsplit(page["url"])[:2]
            and {"kho", "tu", "den"}
            <= {
                field["name"]
                for field in form.get("fields", ())
                if field["type"] != "hidden"
            }
        ]
        if len(forms) > 1 or len(page_fields := observed_page_fields(page)) > 1:
            continue
        for table in page.get("tables", ()):
            headers = table["headers"]
            names = {label.casefold(): label for label in headers}
            references = names.keys() & {"số ct", "số chứng từ", "số phiếu"}
            if (
                len(references) != 1
                or not {"ngày", "kho", "loại"} <= names.keys()
                or not table.get("first_row_links")
            ):
                continue
            cutoff, as_of = window
            specification = {
                "url": page["url"],
                "warehouse": warehouse,
                "cutoff": cutoff,
                "as_of": as_of,
                "columns": [names[references.pop()], names["kho"], names["ngày"]],
                "page_field": next(iter(page_fields), None),
            }
            if not forms:
                if query := documented_stock_query(page, warehouse, window):
                    candidates.append({**specification, "documented_query": query})
                elif page.get("data_path"):
                    saved_candidates.append(
                        {**specification, "saved_page": page["data_path"]}
                    )
                continue
            day_column = headers.index(names["ngày"])
            sample = table.get("sample_rows", ())
            date_formats = [
                pattern
                for regex, pattern in (
                    (r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}", "%d.%m.%Y"),
                    (r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", "%d/%m/%Y"),
                    (r"[0-9]{4}-[0-9]{2}-[0-9]{2}", "%Y-%m-%d"),
                )
                if sample
                and all(
                    len(row) > day_column and re.fullmatch(regex, row[day_column])
                    for row in sample
                )
            ]
            if len(date_formats) != 1:
                continue
            dates = [
                datetime.fromisoformat(cutoff) + timedelta(days=1),
                datetime.fromisoformat(as_of),
            ]
            candidates.append(
                {
                    **specification,
                    "form_url": forms[0]["url"],
                    "filters": {
                        "kho": warehouse,
                        **dict(
                            zip(
                                ("tu", "den"),
                                (day.strftime(date_formats[0]) for day in dates),
                            )
                        ),
                    },
                }
            )
    candidates = candidates or saved_candidates
    return candidates[0] if len(candidates) == 1 else None


def observed_stock_api(instruction, window, pages):
    """Resolve the stock endpoints only when a same-origin UI script exposes all three reads."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    routes_by_origin = {}
    remember_script_routes(routes_by_origin, pages)
    candidates = []
    for (scheme, netloc), routes in routes_by_origin.items():
        inventory = [
            route for route in routes if re.fullmatch(r"/(?:[\w-]+/)*inventory", route)
        ]
        documents = [
            route
            for route in routes
            if re.fullmatch(r"/(?:[\w-]+/)*stock-documents", route)
        ]
        if len(inventory) != 1 or len(documents) != 1:
            continue
        detail = re.escape(documents[0]) + r"/\$\{encodeURIComponent\([\w.]+\)\}"
        if not any(re.fullmatch(detail, route) for route in routes):
            continue
        base = f"{scheme}://{netloc}"
        candidates.append(
            {
                "inventory_url": urljoin(base, inventory[0]),
                "listing_url": urljoin(base, documents[0]),
                "detail_template": urljoin(base, documents[0] + "/{id}"),
                "warehouse": warehouse,
                "cutoff": window[0],
                "snapshot_date": window[1],
            }
        )
    return candidates[0] if len(candidates) == 1 else None


def observed_stock_snapshot(instruction, pages):
    """Find the current stock table using a warehouse filter or the table heading."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    candidates, saved_candidates = [], []
    warehouse_heading = re.compile(
        rf"^{re.escape(warehouse)}(?=\s*(?:[·:|–—]|$))", re.I
    )
    for page in pages:
        filters = [
            (form, field["name"])
            for form in page.get("forms", ())
            if form.get("method") == "GET"
            and urlsplit(form["url"])[:2] == urlsplit(page["url"])[:2]
            for field in form.get("fields", ())
            if field.get("type") != "hidden"
            and (
                field["name"] == "kho"
                or any(
                    option.get("value") == warehouse
                    for option in field.get("options", ())
                )
            )
        ]
        if len(filters) > 1 or len(page_fields := observed_page_fields(page)) > 1:
            continue
        for table in page.get("tables", ()):
            names = {label.strip().casefold(): label for label in table["headers"]}
            products = names.keys() & {"mã vt", "mã hàng", "sku"}
            quantities = names.keys() & {"tồn", "tồn hiện tại", "số lượng tồn"}
            if len(products) != 1 or len(quantities) != 1:
                continue
            specification = {
                "url": page["url"],
                "warehouse": warehouse,
                "columns": [
                    names.get("kho", "Kho"),
                    names[products.pop()],
                    names[quantities.pop()],
                ],
                "page_field": next(iter(page_fields), None),
            }
            if filters and "kho" in names:
                ((form, filter_name),) = filters
                candidates.append(
                    {
                        **specification,
                        "form_url": form["url"],
                        "filter_name": filter_name,
                    }
                )
            elif page.get("data_path") and warehouse_heading.match(
                heading := table.get("heading", "").strip()
            ):
                saved_candidates.append(
                    {
                        **specification,
                        "saved_page": page["data_path"],
                        "table_heading": heading,
                    }
                )
    candidates = candidates or saved_candidates
    return candidates[0] if len(candidates) == 1 else None


def stock_cutoff_sources(prepared, history, snapshot, specification, window):
    if urlsplit(history["listing_url"])[:2] != urlsplit(snapshot["listing_url"])[:2]:
        return None
    formula = re.compile(
        r"\btồn hiện tại[^.=]{0,160}(?:−|-|trừ) tổng số lượng các phiếu nhập kho\s*"
        r"(?:\+|cộng)\s*tổng số lượng các phiếu xuất kho của chính kho đó có ngày sau ngày kiểm kê\b",
        re.I,
    )
    if not any(
        formula.search(" ".join(" ".join(source["result"].get("lines", ())).split()))
        for source in prepared
        if source.get("tool") == "read_document"
    ):
        return None
    warehouse = specification["warehouse"]
    if len(history["documents"]) != history["count"] or (
        history["count"] and "batch_index" not in history
    ):
        return None
    kinds = {"nhập kho": 1, "xuất kho": -1}
    documents = {}
    for row in history["documents"]:
        kind = row.get("Loại", "")
        reference = row.get("Số CT") or row.get("Số chứng từ") or row.get("Số phiếu")
        if (
            not reference
            or not row.get("Ngày")
            or kind.casefold() not in kinds
            or row.get("Kho") != warehouse
            or row["url"] in documents
        ):
            return None
        documents[row["url"]] = {
            "reference": reference,
            "kind": kind,
            "sign": kinds[kind.casefold()],
            "date": row["Ngày"],
        }
    if len({row["reference"] for row in documents.values()}) != len(documents):
        return None
    return {
        "warehouse": warehouse,
        "columns": specification["columns"],
        "snapshot_path": snapshot["records"]["path"],
        "history_index": (history.get("batch_index") or {}).get("path"),
        "documents": documents,
        "cutoff": window[0],
        "snapshot_date": window[1],
    }


def observed_stock_report_sources(instruction, prepared, snapshot):
    required_fields = ("dieu_chinh", "ma_hang", "so_luong", "phan_loai")
    if any(f'"{field}"' not in instruction for field in required_fields):
        return None
    report_exclusions = '"loai_khoi_bien_ban"' in instruction
    report_total = '"tong_gia_tri_chenh_lech"' in instruction
    if report_exclusions and any(
        f'"{field}"' not in instruction for field in ("dong", "ma_ly_do")
    ):
        return None
    records = snapshot["records"]
    fields = {field.casefold().strip(): field for field in records["fields"]}
    groups = fields.keys() & {"nhóm hàng", "nhóm vt", "nhóm vật tư"}
    units = fields.keys() & {"đvt", "đơn vị", "đơn vị tính"}
    if len(groups) != 1 or len(units) != 1 or report_total and "giá vốn" not in fields:
        return None
    for source in prepared:
        if source.get("tool") != "read_document":
            continue
        lines = source["result"].get("lines", ())
        text = " ".join(" ".join(lines).split())
        table = re.search(
            r"nhóm hàng định mức hao hụt (.+?) mức hao hụt cho phép", text, re.I
        )
        if (
            not table
            or "làm tròn xuống" not in text.casefold()
            or not re.search(r"đơn vị kg", text, re.I)
        ):
            continue
        bindings = {
            "allowed": r"mã thiếu\b",
            "other": r"mọi trường hợp còn lại\b",
            "absent": r"mã hàng không có dòng tồn\b",
            "held": r"dòng ghi là hàng giữ hộ\b",
        }
        codes = {
            key: match[1]
            for key, phrase in bindings.items()
            if (match := re.search(rf"\b([A-Z]+(?:_[A-Z]+)+)\s*:\s*{phrase}", text))
        }
        rates = re.findall(r"([^%]+?)\s+(\d+(?:[,.]\d+)?)\s*%", table[1])
        if {"allowed", "other"} <= codes.keys() and rates:
            return {
                "stock_path": records["path"],
                "cutoff_path": snapshot["cutoff_balances"]["path"],
                "unit_field": fields[units.pop()],
                "group_field": fields[groups.pop()],
                "cost_field": fields["giá vốn"] if report_total else None,
                "report_exclusions": report_exclusions,
                "rates": {
                    " ".join(group.casefold().split()): rate.replace(",", ".")
                    for group, rate in rates
                },
                "codes": codes,
            }
    return None


def observed_stock_adjustment_page(pages, listing_url):
    origin = urlsplit(listing_url)[:2]
    candidates = {
        link["url"]
        for page in pages
        if urlsplit(page["url"])[:2] == origin
        for link in page.get("links", ())
        if urlsplit(link["url"])[:2] == origin
        and re.fullmatch(
            r"(?:lập (?:chứng từ|phiếu) )?điều chỉnh kiểm kê",
            link["text"].strip(),
            re.I,
        )
    }
    return candidates.pop() if len(candidates) == 1 else None


async def apply_saved_stock_count(environment, web_helper, scope, inputs):
    program = (
        "import json\nfrom task_web import apply_stock_count_snapshot\n"
        f"print(json.dumps(apply_stock_count_snapshot(**{inputs!r}), ensure_ascii=False))"
    )
    operation = SimpleNamespace(
        name="run_shell",
        arguments=json.dumps(
            {
                "command": shlex.join(["python3", "-X", "utf8", "-c", program]),
                "timeout_sec": 60,
            }
        ),
    )
    _, result = await run_tool(
        environment, operation, web_helper=web_helper, stock_write_scope=scope
    )
    if result.get("ok") and result.get("stdout"):
        try:
            result["read_back"] = json.loads(result["stdout"])
        except ValueError:
            pass
    return result
