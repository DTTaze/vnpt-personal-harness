"""Connect receipt decisions with their observed supplier, order and outcome."""

import re
from collections.abc import Iterable, Iterator
from urllib.parse import urljoin, urlsplit

from ..reader_program.receipt_preview import (
    receipt_confirmation_form,
    receipt_preview_tables,
)
from .reconciliation import remember_script_routes


def observed_receipt_lookup(pages, sources):
    if not pages:
        return None
    entry = pages[0]["url"]
    site = urlsplit(entry)[:2]
    listings = [
        source["data_path"]
        for url, source in sources.items()
        if urlsplit(url)[:2] == site and source.get("data_path") and source.get("tables")
    ]
    routes = {}
    remember_script_routes(routes, pages)
    details = [
        match[1]
        for route in routes.get(site, ())
        if (
            match := re.fullmatch(
                r"(/(?:[\w-]+/)*purchase-orders)/\$\{encodeURIComponent\([\w.]+\)\}",
                route,
            )
        )
    ]
    if not listings and len(details) != 1:
        return None
    return {
        "entry_url": entry,
        "listing_paths": list(dict.fromkeys(listings))[-12:],
        "detail_template": urljoin(entry, details[0] + "/{id}") if len(details) == 1 else None,
    }


def prepared_document_lines(prepared: Iterable[dict]) -> Iterator[Iterable[str]]:
    for source in prepared:
        if source.get("tool") == "read_document":
            yield source["result"].get("lines", ())


def invalid_receipt_order_code(prepared):
    codes = set()
    for lines in prepared_document_lines(prepared):
        policy = " ".join(" ".join(lines).split())
        for match in re.finditer(
            r"\bđơn mua\b[^.:]{0,140}\bđã h[ủu][yỷ]\b\s+hoặc\s+đã đóng\s*:\s*mã\s+([A-Z]+(?:_[A-Z]+)+)\b",
            policy,
            re.IGNORECASE,
        ):
            codes.add(match[1])
    return codes.pop() if len(codes) == 1 else None


def receipt_refusal_codes(prepared):
    supplier_codes = set()
    for lines in prepared_document_lines(prepared):
        policy = " ".join(" ".join(lines).split())
        supplier_codes.update(
            re.findall(
                r"nhà cung cấp ghi trên phiếu giao\b[^.]{0,250}\bkhác nhà cung cấp\b[^.]{0,180}?\bmã\s+([A-Z]+(?:_[A-Z]+)+)\b",
                policy,
                re.IGNORECASE,
            )
        )
    return {
        "invalid_order": invalid_receipt_order_code(prepared),
        "supplier_mismatch": supplier_codes.pop() if len(supplier_codes) == 1 else None,
    }


def receipt_discrepancy_codes(prepared):
    meanings = {
        "damaged": r"dòng có hàng hỏng|số lượng là số hỏng",
        "excess": r"số đạt lớn hơn còn phải giao",
        "shortage": r"số nhập nhỏ hơn còn phải giao",
    }
    matches = set()
    for lines in prepared_document_lines(prepared):
        policy = "\n".join(lines)
        entries = re.findall(r"^\s*([A-Z][A-Z_]+):\s*([^.;]+)", policy, re.MULTILINE)
        codes = {
            kind: {code for code, label in entries if re.search(meaning, " ".join(label.casefold().split()))}
            for kind, meaning in meanings.items()
        }
        if all(len(values) == 1 for values in codes.values()):
            matches.add(tuple((kind, values.pop()) for kind, values in codes.items()))
    if len(matches) == 1:
        return dict(matches.pop())
    return None


def receipt_api_routes(pages):
    routes = set()
    required_fields = {"deliveryNote", "warehouseId", "note"}
    for page in pages:
        for asset in page.get("script_files", ()):
            if urlsplit(asset["url"])[:2] != urlsplit(page["url"])[:2]:
                continue
            for action in asset.get("actions", ()):
                if (
                    action["label"].casefold() != "lập phiếu nhập kho"
                    or set(action.get("dialog_fields", ())) != required_fields
                ):
                    continue
                for write in action.get("json_writes", ()):
                    match = re.fullmatch(
                        r"(/(?:[\w-]+/)*)\$\{encodeURIComponent\([\w.$]+\.id\)\}(/[\w-]+)",
                        write["route"],
                    )
                    if (
                        match
                        and write["method"] == "POST"
                        and set(write.get("body_fields", ())) == required_fields | {"lines"}
                    ):
                        routes.add((urljoin(page["url"], match[1]), match[2]))
    return routes


def has_receipt_preview(confirmation: object) -> bool:
    return receipt_confirmation_form(confirmation) is not None and any(
        len(row) == 2 and row[0].casefold().startswith("số lượng nhập ")
        for table in receipt_preview_tables(confirmation)
        for row in table
    )
