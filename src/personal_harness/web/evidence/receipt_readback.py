"""Bind a saved stock receipt to its planned purchase and delivery."""

import re

from ..transport.origins import web_origin
from .forms import observed_forms

type ReceiptKey = tuple[str, str]
type SavedReceipt = tuple[str, dict[str, int]]

_RECEIPT_REFERENCE = re.compile(r"\b(?:Phiếu|Chứng từ) gốc:\s*([\w/-]+)", re.IGNORECASE)
_PURCHASE_REFERENCE = re.compile(r"\bĐơn mua:\s*([\w/-]+)", re.IGNORECASE)
_STOCK_RECEIPT = re.compile(r"\bLoại:\s*Nhập kho\b", re.IGNORECASE)
_ITEM_HEADERS = {"sku", "mã hàng", "mã vật tư"}
_QUANTITY_HEADER = "số lượng"


def saved_receipt_observation(result: dict, plans: dict[ReceiptKey, dict]) -> tuple[ReceiptKey, SavedReceipt] | None:
    saved = result.get("receipt_confirmation_result", result)
    if not isinstance(saved, dict) or saved.get("ok") is not True:
        return None
    if saved.get("confirmation") or saved.get("http_write_replays"):
        return None
    captured_page = saved.get("captured_page")
    if not isinstance(captured_page, str) or not captured_page:
        return None
    if not any(
        form["method"] == "POST" and "Hủy phiếu nhập" in form.get("submit_labels", ())
        for form in observed_forms(saved.get("forms"))
    ):
        return None
    key = _receipt_key(saved.get("text"))
    if key is None or not (plan := plans.get(key)):
        return None
    url = saved.get("url")
    if not isinstance(url, str) or not _same_receipt_origin(url, plan.get("page_url")):
        return None
    quantities = _observed_quantities(saved.get("tables"))
    if quantities and quantities == _planned_quantities(plan.get("lines")):
        return key, (url, quantities)
    return None


def _receipt_key(value: object) -> ReceiptKey | None:
    if not isinstance(value, str) or not _STOCK_RECEIPT.search(value):
        return None
    orders = set(_PURCHASE_REFERENCE.findall(value))
    references = set(_RECEIPT_REFERENCE.findall(value))
    if len(orders) != 1 or len(references) != 1:
        return None
    return orders.pop(), references.pop()


def _same_receipt_origin(url: str, order_url: object) -> bool:
    if not isinstance(order_url, str):
        return False
    try:
        return web_origin(url) == web_origin(order_url)
    except ValueError:
        return False


def _quantity_columns(headers: object) -> tuple[int, int] | None:
    if not isinstance(headers, (list, tuple)) or not all(isinstance(value, str) for value in headers):
        return None
    normalized = [name.strip().casefold() for name in headers]
    item = [index for index, name in enumerate(normalized) if name in _ITEM_HEADERS]
    if len(item) != 1 or normalized.count(_QUANTITY_HEADER) != 1:
        return None
    return item[0], normalized.index(_QUANTITY_HEADER)


def _observed_quantities(tables: object) -> dict[str, int] | None:
    if not isinstance(tables, (list, tuple)):
        return None
    matches = [
        (table, columns)
        for table in tables
        if isinstance(table, dict) and (columns := _quantity_columns(table.get("headers"))) is not None
    ]
    if len(matches) != 1:
        return None
    (table, (sku_column, quantity_column)), = matches
    rows, row_count = table.get("sample_rows"), table.get("row_count")
    if not isinstance(rows, (list, tuple)) or not rows or type(row_count) is not int or len(rows) != row_count:
        return None
    width = len(table["headers"])
    quantities = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != width:
            return None
        sku, quantity = row[sku_column], row[quantity_column]
        if not isinstance(sku, str) or not sku or sku in quantities or not isinstance(quantity, str):
            return None
        if not re.fullmatch(r"[1-9][0-9]*", quantity):
            return None
        try:
            quantities[sku] = int(quantity)
        except ValueError:
            return None
    return quantities


def _planned_quantities(lines: object) -> dict[str, int] | None:
    if not isinstance(lines, dict):
        return None
    quantities = {}
    for sku, line in lines.items():
        if not isinstance(line, dict) or not isinstance(sku, str) or not sku:
            return None
        quantity = line.get("to_receive")
        if type(quantity) is not int or quantity < 0:
            return None
        if quantity:
            quantities[sku] = quantity
    return quantities
