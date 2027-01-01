"""Keep observed web sources available for subsequent reads and writes."""

import re
from urllib.parse import urlsplit

from .forms import observed_forms, post_forms_with_fields
from .reconciliation import saved_json_sample


def observed_pages(reads: list[dict]) -> list[dict]:
    return [page for read in reads if read["tool"] == "read_web" for page in read["result"]["pages"]]


def saved_web_sources(pages, cookie_file, previous=None):
    sources = {}
    for page in pages:
        paths = {key: page[key] for key in ("data_path", "json_path") if key in page}
        if paths:
            sources[page["url"]] = {**paths, "cookie_file": cookie_file}
            if forms := observed_forms(page.get("forms")):
                sources[page["url"]]["forms"] = forms
            if page.get("tables"):
                sources[page["url"]]["tables"] = [
                    table["index"] for table in page["tables"] if "index" in table
                ]
                mail_tables = [
                    table["index"]
                    for table in page["tables"]
                    if "index" in table
                    and {"người gửi", "tiêu đề"}
                    <= {header.strip().casefold() for header in table.get("headers", ())}
                ]
                if mail_tables:
                    sources[page["url"]]["mail_tables"] = mail_tables
            earlier = (previous or {}).get(page["url"], {})
            if (
                earlier.get("data_path")
                and earlier["data_path"] != paths.get("data_path")
                and earlier.get("tables")
            ):
                old_tables = dict(earlier.get("previous_tables", {}))
                old_tables[earlier["data_path"]] = {
                    key: earlier[key] for key in ("tables", "mail_tables") if key in earlier
                }
                sources[page["url"]]["previous_tables"] = dict(list(old_tables.items())[-8:])
            elif earlier.get("previous_tables"):
                sources[page["url"]]["previous_tables"] = earlier["previous_tables"]
    return sources


def observed_table_source(path: object, web_sources: dict) -> dict | None:
    if not isinstance(path, str) or not path:
        return None
    for source in web_sources.values():
        if source.get("data_path") == path:
            return source
        if path in source.get("previous_tables", {}):
            return {
                **source["previous_tables"][path],
                "cookie_file": source.get("cookie_file"),
            }
    return None


def observed_mail_table(arguments, sources):
    table_index = arguments.get("table_index")
    if type(table_index) is not int:
        return False
    source = observed_table_source(arguments.get("data_path"), sources)
    return bool(source and table_index in source.get("mail_tables", ()))


def remember_web_batch(batches, result):
    batch = result.get("batch_index", {})
    if not batch.get("path") or not result.get("pages"):
        return
    pages = result["pages"]
    attachments = [asset for page in pages for asset in page.get("attachments", ())]
    invoices = any(asset.get("invoice") for asset in attachments)
    if batch.get("count", 0) < 2 and not invoices:
        return
    page = next(
        (page for page in pages if page.get("definitions") or page.get("tables")),
        pages[0],
    )
    batches[batch["path"]] = {
        "path": batch["path"],
        "count": batch["count"],
        "sample_url": page["url"],
        "fields": batch.get("definition_labels", []),
        "table_headers": [table["headers"] for table in page.get("tables", ()) if table.get("headers")][:2],
        "complete": not any(page.get("error") for page in pages),
    }
    if batch.get("listing_fields"):
        batches[batch["path"]]["listing_fields"] = batch["listing_fields"]
    if any(asset.get("file_path", "").casefold().endswith(".xml") for asset in attachments):
        batches[batch["path"]]["xml_attachments"] = True
    if invoices:
        batches[batch["path"]]["invoices"] = True
    if any(page.get("json_path") and re.search(r":\s*\[\s*\{", page.get("sample", "")) for page in pages):
        batches[batch["path"]]["json_records"] = True
    if any(
        page.get("json_path") and {"id", "type", "orderId", "lines"} <= saved_json_sample(page).keys()
        for page in pages
    ):
        batches[batch["path"]]["json_stock"] = True


def observed_post_forms(sources, *, limit=6):
    forms = {}
    for page_url, source in reversed(sources.items()):
        for form in post_forms_with_fields(source.get("forms")):
            fields = [field["name"] for field in form["fields"] if field.get("type", "").lower() != "hidden"]
            signature = tuple(dict.fromkeys(re.sub(r"\[[^\]]*\d[^\]]*\]", "[]", field) for field in fields))
            labels = tuple(form.get("submit_labels", ()))
            hint = {"page_url": page_url, "form_url": form["url"], "fields": fields[:6]}
            if heading := form.get("heading"):
                hint["heading"] = heading
            if labels:
                hint["submit_labels"] = list(labels)
            forms.setdefault((form["url"], signature, labels), hint)
            if len(forms) == limit:
                return list(forms.values())
    return list(forms.values())


def named_web_links(instruction, pages, *, limit=3, navigation_labels=(), seen=()):
    """Select visible same-origin navigation named in the task or its active workflow."""
    task = " ".join(instruction.casefold().split())
    visited = set(seen) | {page["url"] for page in pages}
    links = []
    for page in pages:
        origin = urlsplit(page["url"])[:2]
        for link in page.get("links", ()):
            label = " ".join(link["text"].casefold().split())
            url = link["url"]
            terms = {
                "thư": ("hộp thư",),
                "chứng từ kho": ("chứng từ kho", "phiếu kho"),
                "danh sách phiếu kho": (
                    "danh sách phiếu kho",
                    "phiếu kho",
                    "chứng từ kho",
                ),
            }.get(label, (label,))
            matched = [
                term
                for term in terms
                if len(term.split()) >= 2 and re.search(rf"(?<!\w){re.escape(term)}(?!\w)", task)
            ]
            if not matched and label not in navigation_labels:
                continue
            if any(
                re.search(
                    rf"\b(?:không|đừng)\s+(?:mở|đọc|vào|truy cập)\s+{re.escape(term)}(?!\w)",
                    task,
                )
                for term in (*terms, label)
            ):
                continue
            if re.search(
                r"\b(?:đăng xuất|thoát|hủy|xoá|xóa|logout|log out|sign out|delete|cancel)\b",
                label,
            ):
                continue
            if urlsplit(url)[:2] == origin and url not in visited:
                visited.add(url)
                links.append(url)
                if len(links) == limit:
                    return links
    return links


def reconciliation_reply_options(instruction, key_prefix):
    fields = re.findall(r"`([^`:\r\n]+):\s+([^`\r\n]+)`", instruction)
    by_type = {}
    for label, example in fields:
        if re.fullmatch("[A-Z][A-Z0-9_]+", example):
            by_type.setdefault("outcome", []).append((label, example))
        elif example.startswith("<" + key_prefix):
            by_type.setdefault("record", []).append((label, example))
        elif re.fullmatch(r"<[A-Z][A-Z0-9_]*(?:\s*\|\s*[A-Z][A-Z0-9_]*)+>", example):
            by_type.setdefault("reason", []).append((label, example))
    if by_type.keys() == {"outcome", "record", "reason"} and all(len(v) == 1 for v in by_type.values()):
        return [by_type[role][0][0] for role in ("outcome", "reason", "record")], by_type["outcome"][0][1]
    return None


def web_ocr_visual_source(name, arguments, result):
    path = arguments.get("path")
    if not result.get("ok") or not isinstance(path, str):
        return None
    suffix = path.casefold()
    if name == "ocr_image" and suffix.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")):
        return {"path": path}
    pdf_ocr = (name == "ocr_image" and suffix.endswith(".pdf")) or (
        name == "read_document" and result.get("ocr")
    )
    if not pdf_ocr or not result.get("page"):
        return None
    file_rows = [
        line
        for line in result.get("lines", ())
        if re.search(r"\.\s*(?:pdf|docx|xlsx|csv|png|jpe?g|zip)\b", line, re.IGNORECASE)
    ]
    if len(file_rows) >= 2:
        return {"path": path, "page": result["page"]}
    return None
