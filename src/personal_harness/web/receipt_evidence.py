"""Connect receipt decisions with their observed supplier, order and outcome."""

import re
from urllib.parse import quote, urljoin, urlsplit

from .reconciliation_evidence import remember_script_routes


def observed_receipt_lookup(pages, sources):
    if not pages:
        return None
    entry = pages[0]["url"]
    site = urlsplit(entry)[:2]
    listings = [
        source["data_path"]
        for url, source in sources.items()
        if urlsplit(url)[:2] == site
        and source.get("data_path")
        and source.get("tables")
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
        "detail_template": urljoin(entry, details[0] + "/{id}")
        if len(details) == 1
        else None,
    }


def invalid_receipt_order_code(prepared):
    codes = set()
    for source in prepared:
        if source.get("tool") != "read_document":
            continue
        policy = " ".join(" ".join(source["result"].get("lines", ())).split())
        for match in re.finditer(
            r"\bđơn mua\b[^.:]{0,140}\bđã h[ủu][yỷ]\b\s+hoặc\s+đã đóng\s*:\s*mã\s+([A-Z]+(?:_[A-Z]+)+)\b",
            policy,
            re.I,
        ):
            codes.add(match[1])
    return codes.pop() if len(codes) == 1 else None


def receipt_refusal_codes(prepared):
    supplier_codes = set()
    for source in prepared:
        if source.get("tool") == "read_document":
            policy = " ".join(" ".join(source["result"].get("lines", ())).split())
            supplier_codes.update(
                re.findall(
                    r"nhà cung cấp ghi trên phiếu giao\b[^.]{0,250}\bkhác nhà cung cấp\b[^.]{0,180}?\bmã\s+([A-Z]+(?:_[A-Z]+)+)\b",
                    policy,
                    re.I,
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
    for source in prepared:
        if source.get("tool") != "read_document":
            continue
        policy = "\n".join(source["result"].get("lines", ()))
        entries = re.findall(r"^\s*([A-Z][A-Z_]+):\s*([^.;]+)", policy, re.M)
        codes = {
            kind: {
                code
                for code, label in entries
                if re.search(meaning, " ".join(label.casefold().split()))
            }
            for kind, meaning in meanings.items()
        }
        if all(len(values) == 1 for values in codes.values()):
            matches.add(tuple((kind, values.pop()) for kind, values in codes.items()))
    if len(matches) == 1:
        return dict(matches.pop())
    return None


def remember_receipt_decisions(observed, plans, rejected):
    for entry in observed.get("receipt_rejections", ()):
        key = entry["order"], entry["delivery"]
        rejected[key] = entry
        plans.pop(key, None)
    for plan in observed.get("receipt_plans", ()):
        key = plan["order"], plan["delivery"]
        if key not in rejected:
            plans.setdefault(key, plan)


def saved_receipt_observation(result, plans):
    saved = result.get("receipt_confirmation_result", result)
    if (
        not saved.get("ok")
        or not saved.get("captured_page")
        or saved.get("confirmation")
    ):
        return None
    if not any(
        form.get("method") == "POST"
        and "Hủy phiếu nhập" in form.get("submit_labels", ())
        for form in saved.get("forms", ())
    ):
        return None
    body = saved.get("text", "")
    reference = re.search(r"\b(?:Phiếu|Chứng từ) gốc:\s*([\w/-]+)", body, re.I)
    order = re.search(r"\bĐơn mua:\s*([\w/-]+)", body, re.I)
    if not reference or not order or not re.search(r"\bLoại:\s*Nhập kho\b", body, re.I):
        return None
    key = order[1], reference[1]
    plan = plans.get(key)
    if not plan or urlsplit(saved.get("url", ""))[:2] != urlsplit(plan["page_url"])[:2]:
        return None
    positions = []
    for table in saved.get("tables", ()):
        headers = [name.casefold().strip() for name in table["headers"]]
        sku = [
            index
            for index, name in enumerate(headers)
            if name in {"sku", "mã hàng", "mã vật tư"}
        ]
        if len(sku) == 1 and headers.count("số lượng") == 1:
            positions.append((table, sku[0], headers.index("số lượng")))
    if len(positions) != 1:
        return None
    ((table, sku, quantity),) = positions
    rows = table.get("sample_rows", ())
    if not rows or len(rows) != table.get("row_count"):
        return None
    quantities = {}
    for row in rows:
        if (
            len(row) != len(table["headers"])
            or not row[sku]
            or row[sku] in quantities
            or not re.fullmatch(r"[1-9][0-9]*", row[quantity])
        ):
            return None
        quantities[row[sku]] = int(row[quantity])
    expected = {
        sku: line["to_receive"]
        for sku, line in plan["lines"].items()
        if line["to_receive"]
    }
    if quantities == expected:
        return key, (saved["url"], quantities)
    return None


def remember_saved_delivery_receipt(tool, result, plans, saved):
    writes = result.get("http_write_responses")
    if not writes:
        return
    if observed := saved_receipt_observation(result, plans):
        key, document = observed
        if key not in saved or saved[key] == document:
            saved[key] = document
            return
    if tool == "submit_web_form" and result.get("ok") and writes["total"] == 1:
        if result.get("confirmation"):
            return
        if any(
            plan["page_url"] == result.get("url") for plan in plans.values()
        ) and re.search(r"\bTrạng thái:\s*Đã đóng\b", result.get("text", ""), re.I):
            return
    saved.clear()


def receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes):
    decisions = [*plans.values(), *rejected.values()]
    if (
        not sources
        or not codes
        or not decisions
        or len(decisions) != len(sources)
        or {entry["image"] for entry in decisions} != sources
        or len({entry["delivery"] for entry in decisions}) != len(decisions)
    ):
        return None
    refusals = {
        delivery: refusal_codes.get(entry.get("reason", "invalid_order"))
        for (_, delivery), entry in rejected.items()
    }
    return refusals if all(refusals.values()) else None


def receipt_report_script(sources, plans, rejected, saved, codes, refusal_codes):
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if refusals is None or plans.keys() != saved.keys():
        return None
    audit_plans = {
        (delivery, order): {"lines": plan["lines"], "total_value": plan["total_value"]}
        for (order, delivery), plan in plans.items()
    }
    observed = {
        (delivery, order): quantities
        for (order, delivery), (_, quantities) in saved.items()
    }
    return (
        "from task_web import checked_delivery_report\n"
        f"result = checked_delivery_report({audit_plans!r}, {observed!r}, {codes!r}, {refusals!r})"
    )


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
                        and set(write.get("body_fields", ()))
                        == required_fields | {"lines"}
                    ):
                        routes.add((urljoin(page["url"], match[1]), match[2]))
    return routes


def receipt_api_script(sources, plans, rejected, codes, refusal_codes, routes, cookie):
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if refusals is None or not 1 <= len(plans) <= 4 or not cookie:
        return None
    entries = []
    for plan in plans.values():
        targets = [
            plan["page_url"] + suffix
            for base, suffix in routes
            if plan["page_url"] == base + quote(plan["order"], safe="")
        ]
        if len(targets) != 1 or not plan.get("api_order"):
            return None
        entries.append({"plan": plan, "url": targets[0]})
    return (
        "from task_web import apply_receipt_api_batch\n"
        f"result = apply_receipt_api_batch({entries!r}, {codes!r}, {refusals!r}, {cookie!r})"
    )


def receipt_html_script(
    sources, plans, rejected, codes, refusal_codes, cookie, prepared
):
    no_close_without_note = any(
        re.search(
            r"không ghi gì về phần còn thiếu\s*,?\s*thì không đóng\b",
            " ".join(source["result"].get("lines", ())),
            re.I,
        )
        for source in prepared
        if source.get("tool") == "read_document"
    )
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if (
        not no_close_without_note
        or refusals is None
        or not 1 <= len(plans) <= 4
        or not cookie
        or any(
            not plan.get("html_order") or not plan.get("form_arguments")
            for plan in plans.values()
        )
    ):
        return None
    return (
        "from task_web import apply_receipt_html_batch\n"
        f"result = apply_receipt_html_batch({list(plans.values())!r}, {codes!r}, {refusals!r}, {cookie!r})"
    )


def verified_receipt_confirmation(confirmation, submitted, plans):
    if not isinstance(confirmation, dict) or not isinstance(
        submitted.get("fields"), dict
    ):
        return None
    if not all(
        isinstance(confirmation.get(key), str)
        for key in ("page_url", "form_url", "captured_page")
    ):
        return None
    tables = confirmation.get("preview", ())
    rows = [row for table in tables for row in table]
    if len(tables) != 1 or any(len(row) != 2 for row in rows):
        return None
    preview = dict(rows)
    if len(preview) != len(rows):
        return None
    key = preview.get("Số chứng từ"), preview.get("Số phiếu giao hàng")
    plan = plans.get(key, {})
    if not (suggested := plan.get("form_arguments")) or not confirmation.get(
        "captured_page"
    ):
        return None
    action = suggested["form_url"]
    if (
        confirmation["page_url"] != action
        or confirmation["form_url"] != action
        or urljoin(submitted.get("page_url", ""), submitted.get("form_url", ""))
        != action
    ):
        return None
    fields = suggested["fields"]
    warehouse = fields.get("kho_nhap", fields.get("warehouse_id"))
    quantities = {
        f"Số lượng nhập {field.partition('_')[2]}": value
        for field, value in fields.items()
        if field.startswith(("nhap_", "qty_"))
    }
    if not warehouse or not quantities:
        return None
    expected = {
        "Số chứng từ": key[0],
        "Kho nhập": warehouse,
        "Số phiếu giao hàng": key[1],
        **quantities,
    }
    if "Ghi chú" in preview:
        expected["Ghi chú"] = " ".join(
            submitted["fields"]
            .get("ghi_chu", submitted["fields"].get("note", ""))
            .split()
        )
    if preview != expected or not isinstance(confirmation.get("fields"), dict):
        return None
    return {
        field: confirmation[field]
        for field in ("page_url", "form_url", "captured_page", "fields")
    }
