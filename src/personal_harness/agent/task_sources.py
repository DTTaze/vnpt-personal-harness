"""Identify data sources and prepare initial reads from task instructions."""

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace

from personal_harness.documents.source_listing import (
    SOURCE_IMAGE_LIMIT,
    SOURCE_PDF_LIMIT,
    SOURCE_PDF_PAGES,
    source_listing_call,
)

SIGNER_REQUEST = re.compile(r"\b(?:người ký|người kí|ký công văn|chữ ký|signatory)\b", re.IGNORECASE)


APP_WRITE = re.compile(r"\b(?:cập nhật|lập phiếu|đóng đơn|gửi thư|thay đổi|điền|lưu|chỉnh sửa|xóa)\b")


APP_DECISION = re.compile(r"\b(?:duyệt|từ chối)\s+(?:hoặc|với|kèm|từng)\b")


WEB_FORM_WRITE = re.compile(
    r"\b(?:tạo\s+(?:\*\*)?(?:một\s+)?(?:đơn|phiếu|bản ghi)|"
    r"trả lời\s+(?:đúng|thư|vào)|đóng\s+(?:ticket|yêu cầu hỗ trợ))\b"
)


TASK_URL = re.compile(r"https?://[\w.-]+\.local(?![\w-]|\.[\w-])(?::[0-9]+)?(?:/[^\s`'\"<>]*)?")


SOURCE_PDF = re.compile(r"`(/app/files/[^`\r\n]+\.pdf)`|(/app/files/[^\s`<>]+\.pdf)\b", re.IGNORECASE)


SOURCE_DELIMITED = re.compile(
    r"`(/app/files/[^`\r\n]+\.(?:csv|tsv))`|(/app/files/[^\s`<>]+\.(?:csv|tsv))\b", re.IGNORECASE
)


XML_ATTACHMENT = r"hóa đơn\s+XML(?:\s+`[^`\r\n]+\.xml`)?"


SOURCE_IMAGE = re.compile(
    r"`(/app/files/[^`\r\n]+\.(?:png|jpe?g|tiff?|webp|bmp))`|"
    r"(/app/files/[^\s`<>]+\.(?:png|jpe?g|tiff?|webp|bmp))\b",
    re.IGNORECASE,
)


SOURCE_DOCUMENT_DIRECTORY = re.compile(
    r"`(/app/files/(?:[^`\r\n]*/)?)`|(/app/files/(?:[^\s`'\"<>]*/)?)(?=$|[\s`'\"<>.,;:)])"
)


WEB_SOURCE_DIRECTORY = re.compile(
    r"`(/app/(?!output/)[^`\r\n]+/)`|(/app/(?!output/)[^\s`'\"<>]+/)(?=$|[\s`'\"<>.,;:)])"
)


SOURCE_WORKBOOK = re.compile(
    r"`(/app/(?!output/)[^`\r\n]+\.(?:xlsx|xlsm))`|"
    r"(/app/(?!output/)[^\s`'<>]+\.(?:xlsx|xlsm))\b",
    re.IGNORECASE,
)


LOCAL_SOURCE_FILE = re.compile(
    r"`/app/(?!output/)[^`\r\n]+\.(?:pdf|docx|csv|tsv|xlsx|xlsm)`|"
    r"/app/(?!output/)[^\s`<>]+\.(?:pdf|docx|csv|tsv|xlsx|xlsm)\b|/app/files/",
    re.IGNORECASE,
)


DOCUMENT_SOURCE_DESCRIPTION = re.compile(
    r"\b(?:ảnh|scan|chụp|photo|image|screenshot|pdf|chứng từ)\b", re.IGNORECASE
)


EXCLUDED_SOURCE_LINE = re.compile(r"\b(?:không|đừng)\s+(?:mở|đọc|dùng|truy cập)\b", re.IGNORECASE)
SUPPLEMENTARY_POLICY = re.compile(r"\b(?:chính sách|quy chế|quy định|hướng dẫn)\s+bổ sung\b", re.IGNORECASE)


COOKIE_PATH = re.compile(r"`(/app/[^`\r\n]*\.(?:session|cookie))`")


LOCAL_DISPLAY = re.compile(r"\bDISPLAY\s*=\s*['\"]?(:[0-9]{1,4}(?:\.[0-9]{1,2})?)\b", re.IGNORECASE)


X11_UI_ONLY = re.compile(
    r"\b(?:dữ liệu|bản ghi)\s+chỉ\s+(?:có thể\s+)?xem\s+và\s+sửa\s+(?:được\s+)?"
    r"(?:qua|trong)\s+(?:phần mềm|ứng dụng|giao diện)\b"
)


X11_RECORD_PREVIEW = re.compile(
    r"\b(?:khung\s+chi tiết|ảnh\s+(?:của\s+)?từng|(?:ảnh|chi tiết)[^.\n]{0,140}\bkhi\s+chọn\s+(?:một\s+)?(?:dòng|hàng))\b"
)


def requires_web_write(instruction, *, include_form_actions=False):
    """Identify instructions that require service changes as well as a file."""
    text = instruction.casefold()
    if not re.search(r"https?://", text):
        return False
    authenticated_service = COOKIE_PATH.search(instruction) and TASK_URL.search(instruction)
    for clause in re.split(r"[\n.!?;]", text):
        prefix = clause.strip(" -*\t")
        if prefix.startswith(("không ", "nếu ", "đừng ")) or "/app/output/" in clause:
            continue
        if (
            APP_WRITE.search(clause)
            or authenticated_service
            and (APP_DECISION.search(clause) or include_form_actions and WEB_FORM_WRITE.search(clause))
        ):
            return True
    return False


def needs_web_plan(instruction):
    """Identify scoped writes that depend on comparing values before sending."""
    return bool(
        re.search(
            r"\bkhông\s+(?:thực hiện|làm)\s+(?:thao tác|việc)\s+(?:nào\s+)?khác\b",
            instruction,
            re.IGNORECASE,
        )
        and re.search(r"\b(?:đối chiếu|áp dụng|tuân thủ|tính theo)\b", instruction, re.IGNORECASE)
        and re.search(r"\b(?:số tiền|đơn giá|số lượng|hiệu lực|mã lý do)\b", instruction, re.IGNORECASE)
    )


def reads_web_attachments(instruction):
    attachment = rf"\b(?:tệp|file|ảnh|tem(?: thiết bị)?|tài liệu|{XML_ATTACHMENT})\s+đính kèm\b"
    exclusion = rf"\b(?:(?:không|đừng)\s+(?:mở|đọc|tải)|bỏ qua)\s+(?:các\s+)?{attachment}"
    if re.search(exclusion, instruction, re.IGNORECASE):
        return False
    return bool(
        re.search(
            rf"\b(?:mở|đọc|tải)\b[^\n.]{{0,160}}{attachment}|{attachment}[^\n.]{{0,60}}\bmở\b",
            instruction,
            re.IGNORECASE,
        )
    )


def requested_inbox_day(instruction):
    date_token = r"\d{1,2}/\d{1,2}/\d{4}\b"
    scope = rf"\bthư nhận(?: được)? trong ngày\s+({date_token})"
    if re.search(rf"{scope}[*\s]*(?:đến|và|hoặc)\s*(?:ngày\s+)?{date_token}", instruction, re.IGNORECASE):
        return None
    dates = set(re.findall(scope, instruction, re.IGNORECASE))
    if len(dates) == 1:
        try:
            return datetime.strptime(dates.pop(), "%d/%m/%Y").date()
        except ValueError:
            pass
    return None


def initial_reads(
    instruction: str,
    *,
    spreadsheet: bool = False,
    local_documents: bool = False,
    web_workflow: bool = False,
    image_limit: int = SOURCE_IMAGE_LIMIT,
) -> list[SimpleNamespace]:
    """Plan initial reads for callers using the Harbor entry point."""
    if spreadsheet:
        return initial_workbook_reads(instruction)
    planner = initial_web_reads if web_workflow else initial_document_reads
    return planner(instruction, image_limit=image_limit, require_entry_url=not local_documents)


def initial_workbook_reads(instruction: str) -> list[SimpleNamespace]:
    lines = _source_lines(instruction)
    workbooks = _workbooks(lines)
    if not workbooks:
        return []
    options = {"overview": True}
    if re.search(r"\b(?:ngoặc|parentheses)\b", instruction, re.IGNORECASE):
        options["embedded_notes"] = True
    pdfs = _literal_paths(_named_paths(lines, SOURCE_PDF), SOURCE_PDF_LIMIT)
    return [
        *(_read_call("read_table", {"path": path, **options}) for path in workbooks),
        *_pdf_reads(pdfs),
    ]


def initial_document_reads(
    instruction: str, *, image_limit: int = SOURCE_IMAGE_LIMIT, require_entry_url: bool = False
) -> list[SimpleNamespace]:
    lines = _source_lines(instruction)
    urls = _entry_urls(lines)
    if require_entry_url and not urls:
        return []
    directory_lines = filter(DOCUMENT_SOURCE_DESCRIPTION.search, lines)
    documents = _document_sources(lines, directory_lines, image_limit)
    if not (documents.pdfs or documents.images or documents.directories):
        return []
    return [*_pdf_reads(documents.pdfs), *_entry_read(lines, urls), *_visual_reads(documents, image_limit)]


def initial_web_reads(
    instruction: str, *, image_limit: int = SOURCE_IMAGE_LIMIT, require_entry_url: bool = True
) -> list[SimpleNamespace]:
    lines = _source_lines(instruction)
    urls = _entry_urls(lines)
    if require_entry_url and not urls:
        return []
    directory_lines = (
        line for line in lines if DOCUMENT_SOURCE_DESCRIPTION.search(line) or SUPPLEMENTARY_POLICY.search(line)
    )
    documents = _document_sources(lines, directory_lines, image_limit)
    xml_reconciliation = bool(
        re.search(XML_ATTACHMENT, instruction, re.IGNORECASE) and reads_web_attachments(instruction)
    )
    indexes = [
        *_pattern_pdf_indexes(documents.pdf_patterns, xml_reconciliation),
        *_directory_pdf_index(instruction, lines),
    ]
    return [
        *_pdf_reads(documents.pdfs),
        *_entry_read(lines, urls),
        *_web_table_reads(lines, xml_reconciliation),
        *(_read_call("index_pdfs", arguments) for arguments in indexes),
        *_visual_reads(documents, image_limit, indexes),
    ]


@dataclass(frozen=True, slots=True)
class _DocumentSources:
    pdfs: tuple[str, ...]
    pdf_patterns: tuple[str, ...]
    images: tuple[str, ...]
    directories: tuple[str, ...]


def _document_sources(lines: tuple[str, ...], directory_lines: Iterable[str], image_limit: int) -> _DocumentSources:
    pdf_paths = _named_paths(lines, SOURCE_PDF)
    return _DocumentSources(
        pdfs=_literal_paths(pdf_paths, SOURCE_PDF_LIMIT),
        pdf_patterns=tuple(path for path in pdf_paths if _has_wildcard(path)),
        images=_named_paths(lines, SOURCE_IMAGE)[:image_limit],
        directories=_named_paths(directory_lines, SOURCE_DOCUMENT_DIRECTORY)[:3],
    )


def _source_lines(instruction: str) -> tuple[str, ...]:
    return tuple(line for line in instruction.splitlines() if not EXCLUDED_SOURCE_LINE.search(line))


def _named_paths(lines: Iterable[str], pattern: re.Pattern[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(match[1] or match[2] for line in lines for match in pattern.finditer(line)))


def _has_wildcard(path: str) -> bool:
    return any(marker in path for marker in "*?[")


def _literal_paths(paths: Iterable[str], limit: int) -> tuple[str, ...]:
    return tuple(path for path in paths if not _has_wildcard(path))[:limit]


def _workbooks(lines: tuple[str, ...]) -> tuple[str, ...]:
    return _literal_paths(_named_paths(lines, SOURCE_WORKBOOK), 2)


def _pdf_reads(paths: tuple[str, ...]) -> Iterator[SimpleNamespace]:
    for path in paths:
        yield _read_call("read_document", {"path": path, "max_pages": SOURCE_PDF_PAGES})


def _entry_urls(lines: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(match[0].rstrip(".,;)") for line in lines for match in TASK_URL.finditer(line)))[:3]


def _entry_read(lines: tuple[str, ...], urls: tuple[str, ...]) -> Iterator[SimpleNamespace]:
    cookie = next((match[1] for line in lines if (match := COOKIE_PATH.search(line))), None)
    if cookie and urls:
        yield _read_call("read_web", {"urls": list(urls), "cookie_file": cookie, "inspect_scripts": True})


def _web_table_reads(lines: tuple[str, ...], xml_reconciliation: bool) -> Iterator[SimpleNamespace]:
    for path in _workbooks(lines):
        yield _read_call("read_table", {"path": path, "overview": True, "snapshot": True})
    if xml_reconciliation:
        for path in _literal_paths(_named_paths(lines, SOURCE_DELIMITED)[:2], 2):
            yield _read_call("read_table", {"path": path, "max_rows": 5})


def _pattern_pdf_indexes(paths: tuple[str, ...], row_layout: bool) -> Iterator[dict]:
    for path in paths:
        folder, pattern = path.rsplit("/", 1)
        if _has_wildcard(folder) or ".." in folder.split("/"):
            continue
        arguments = {"path": folder, "file_pattern": pattern, "max_pages": 3, "visual_check": True}
        if row_layout:
            arguments["row_layout"] = True
        yield arguments


def _directory_pdf_index(instruction: str, lines: tuple[str, ...]) -> Iterator[dict]:
    if folder := web_source_index(lines):
        arguments = {"path": folder, "max_pages": 3}
        if "✓" in instruction and "✗" in instruction:
            arguments["visual_check"] = True
        yield arguments


def web_source_index(source_lines: Iterable[str]) -> str | None:
    """Prefetch a named input folder when the task tells the agent to compare its documents."""
    for line in source_lines:
        scopes = re.finditer(
            r"\b(?:tài liệu|hồ sơ|chứng từ)\s+(?:nguồn\s+)?(?:nằm\s+)?(?:trong|tại)\s+",
            line,
            re.IGNORECASE,
        )
        for scope in scopes:
            match = WEB_SOURCE_DIRECTORY.match(line, scope.end())
            if not match:
                continue
            path = match[1] or match[2]
            if not any(marker in path for marker in "*?[]<>") and ".." not in path.split("/"):
                return path
    return None


def _visual_reads(
    documents: _DocumentSources, image_limit: int, indexes: Sequence[dict] = ()
) -> Iterator[SimpleNamespace]:
    for path in documents.images:
        yield _read_call("view_image", {"path": path})
    if documents.directories and (len(documents.images) < image_limit or len(documents.pdfs) < SOURCE_PDF_LIMIT):
        indexed = {arguments["path"] for arguments in indexes if "file_pattern" not in arguments}
        pattern_folders = {arguments["path"] for arguments in indexes if "file_pattern" in arguments}
        directories = tuple(
            path for path in documents.directories
            if path not in indexed and path.rstrip("/") not in pattern_folders
        )
        if directories:
            yield source_listing_call(directories)


def _read_call(name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(name=name, arguments=json.dumps(arguments))


def declared_mail_labels(instruction):
    if not re.search(r"\b(?:gửi|trả lời|phản hồi)\b[^\n.]{0,90}\bthư\b", instruction, re.IGNORECASE):
        return ()
    labels = []
    for label, example in re.findall(r"`([^`:\r\n]{2,80}):\s+([^`\r\n]+)`", instruction):
        if example.startswith("<") or re.fullmatch(r"[A-Z0-9_]+(?:\s*\|\s*[A-Z0-9_]+)+", example):
            labels.append(label.strip())
    return tuple(dict.fromkeys(labels))
