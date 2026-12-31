"""Recognize stock pages, filters and links from observed web evidence."""

import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urljoin, urlsplit

from .reconciliation import remember_script_routes
from .stock import named_stock_warehouse


def observed_page_fields(page):
    parsed = urlsplit(page["url"])
    return {
        name
        for link in page.get("links", ())
        if re.fullmatch(r"[1-9][0-9]*", link.get("text", "")) and urlsplit(link["url"])[:3] == parsed[:3]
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
        start: (datetime.fromisoformat(window[0]) + timedelta(days=1)).date().isoformat(),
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
            <= {field["name"] for field in form.get("fields", ()) if field["type"] != "hidden"}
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
                    saved_candidates.append({**specification, "saved_page": page["data_path"]})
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
                and all(len(row) > day_column and re.fullmatch(regex, row[day_column]) for row in sample)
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
        inventory = [route for route in routes if re.fullmatch(r"/(?:[\w-]+/)*inventory", route)]
        documents = [route for route in routes if re.fullmatch(r"/(?:[\w-]+/)*stock-documents", route)]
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
    warehouse_heading = re.compile(rf"^{re.escape(warehouse)}(?=\s*(?:[·:|–—]|$))", re.IGNORECASE)
    for page in pages:
        filters = [
            (form, field["name"])
            for form in page.get("forms", ())
            if form.get("method") == "GET" and urlsplit(form["url"])[:2] == urlsplit(page["url"])[:2]
            for field in form.get("fields", ())
            if field.get("type") != "hidden"
            and (
                field["name"] == "kho"
                or any(option.get("value") == warehouse for option in field.get("options", ()))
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
            re.IGNORECASE,
        )
    }
    return candidates.pop() if len(candidates) == 1 else None
