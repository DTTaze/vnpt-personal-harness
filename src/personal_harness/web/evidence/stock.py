"""Interpret the declared stock scope and validate evidence for the cutoff report."""

import re
from datetime import datetime
from urllib.parse import urlsplit


def inventory_count_window(instruction):
    date_token = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{4})"
    labels = (r"(?:cuối ngày|ngày chốt(?: kiểm kê)?(?: là)?)", r"hôm nay(?: là)?")
    days = []
    for label in labels:
        values = set(re.findall(rf"\b{label}\s+({date_token})\b", instruction, re.IGNORECASE))
        if len(values) != 1:
            return None
        value = values.pop().replace(".", "/")
        try:
            days.append(datetime.strptime(value, "%d/%m/%Y" if "/" in value else "%Y-%m-%d").date())
        except ValueError:
            return None
    if days[0] < days[1]:
        return tuple(day.isoformat() for day in days)
    return None


def named_stock_warehouse(instruction):
    warehouses = set(
        re.findall(r"\bkho\s+[^()\r\n]{1,80}\(([A-Z0-9]+(?:-[A-Z0-9]+)+)\)", instruction, re.IGNORECASE)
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
            re.IGNORECASE,
        )
    }
    if len(references) == 1:
        return {
            "warehouse": warehouse,
            "reference": references.pop(),
            "report_path": outputs[0],
        }
    return None


def stock_cutoff_sources(prepared, history, snapshot, specification, window):
    if urlsplit(history["listing_url"])[:2] != urlsplit(snapshot["listing_url"])[:2]:
        return None
    formula = re.compile(
        r"\btồn hiện tại[^.=]{0,160}(?:−|-|trừ) tổng số lượng các phiếu nhập kho\s*"
        r"(?:\+|cộng)\s*tổng số lượng các phiếu xuất kho của chính kho đó có ngày sau ngày kiểm kê\b",
        re.IGNORECASE,
    )
    if not any(
        formula.search(" ".join(" ".join(source["result"].get("lines", ())).split()))
        for source in prepared
        if source.get("tool") == "read_document"
    ):
        return None
    warehouse = specification["warehouse"]
    if len(history["documents"]) != history["count"] or (history["count"] and "batch_index" not in history):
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
    if report_exclusions and any(f'"{field}"' not in instruction for field in ("dong", "ma_ly_do")):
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
        table = re.search(r"nhóm hàng định mức hao hụt (.+?) mức hao hụt cho phép", text, re.IGNORECASE)
        if (
            not table
            or "làm tròn xuống" not in text.casefold()
            or not re.search(r"đơn vị kg", text, re.IGNORECASE)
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
                    " ".join(group.casefold().split()): rate.replace(",", ".") for group, rate in rates
                },
                "codes": codes,
            }
    return None
