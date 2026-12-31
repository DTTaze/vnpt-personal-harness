"""Identify data sources and prepare initial reads from task instructions."""

import json
import re
import shlex
from datetime import datetime
from types import SimpleNamespace

SIGNER_REQUEST = re.compile(
    r"\b(?:người ký|người kí|ký công văn|chữ ký|signatory)\b", re.I
)


APP_WRITE = re.compile(
    r"\b(?:cập nhật|lập phiếu|đóng đơn|gửi thư|thay đổi|điền|lưu|chỉnh sửa|xóa)\b"
)


APP_DECISION = re.compile(r"\b(?:duyệt|từ chối)\s+(?:hoặc|với|kèm|từng)\b")


WEB_FORM_WRITE = re.compile(
    r"\b(?:tạo\s+(?:\*\*)?(?:một\s+)?(?:đơn|phiếu|bản ghi)|"
    r"trả lời\s+(?:đúng|thư|vào)|đóng\s+(?:ticket|yêu cầu hỗ trợ))\b"
)


TASK_URL = re.compile(
    r"https?://[\w.-]+\.local(?![\w-]|\.[\w-])(?::[0-9]+)?(?:/[^\s`'\"<>]*)?"
)


SOURCE_PDF = re.compile(
    r"`(/app/files/[^`\r\n]+\.pdf)`|(/app/files/[^\s`<>]+\.pdf)\b", re.IGNORECASE
)


SOURCE_DELIMITED = re.compile(
    r"`(/app/files/[^`\r\n]+\.(?:csv|tsv))`|(/app/files/[^\s`<>]+\.(?:csv|tsv))\b", re.I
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
    re.I,
)


DOCUMENT_SOURCE_DESCRIPTION = re.compile(
    r"\b(?:ảnh|scan|chụp|photo|image|screenshot|pdf|chứng từ)\b", re.IGNORECASE
)


LIST_SOURCE_DOCUMENTS = """
import json
import sys
from pathlib import Path

root = Path('/app/files').resolve()
extensions = {'.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp'}
sources = []
for directory in json.loads(sys.argv[1]):
    path = Path(directory).resolve()
    if not path.is_relative_to(root) or not path.is_dir():
        continue
    for child in sorted(path.iterdir()):
        if child.suffix.casefold() in extensions and child.is_file() and child.resolve().is_relative_to(root):
            sources.append(str(child))
print(json.dumps(list(dict.fromkeys(sources))[:24], ensure_ascii=False))
"""


COOKIE_PATH = re.compile(r"`(/app/[^`\r\n]*\.(?:session|cookie))`")


LOCAL_DISPLAY = re.compile(
    r"\bDISPLAY\s*=\s*['\"]?(:[0-9]{1,4}(?:\.[0-9]{1,2})?)\b", re.IGNORECASE
)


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
    authenticated_service = COOKIE_PATH.search(instruction) and TASK_URL.search(
        instruction
    )
    for clause in re.split(r"[\n.!?;]", text):
        prefix = clause.strip(" -*\t")
        if prefix.startswith(("không ", "nếu ", "đừng ")) or "/app/output/" in clause:
            continue
        if (
            APP_WRITE.search(clause)
            or authenticated_service
            and (
                APP_DECISION.search(clause)
                or include_form_actions
                and WEB_FORM_WRITE.search(clause)
            )
        ):
            return True
    return False


def needs_web_plan(instruction):
    """Identify scoped writes that depend on comparing values before sending."""
    return bool(
        re.search(
            r"\bkhông\s+(?:thực hiện|làm)\s+(?:thao tác|việc)\s+(?:nào\s+)?khác\b",
            instruction,
            re.I,
        )
        and re.search(
            r"\b(?:đối chiếu|áp dụng|tuân thủ|tính theo)\b", instruction, re.I
        )
        and re.search(
            r"\b(?:số tiền|đơn giá|số lượng|hiệu lực|mã lý do)\b", instruction, re.I
        )
    )


def reads_web_attachments(instruction):
    attachment = (
        rf"\b(?:tệp|file|ảnh|tem(?: thiết bị)?|tài liệu|{XML_ATTACHMENT})\s+đính kèm\b"
    )
    exclusion = (
        rf"\b(?:(?:không|đừng)\s+(?:mở|đọc|tải)|bỏ qua)\s+(?:các\s+)?{attachment}"
    )
    if re.search(exclusion, instruction, re.I):
        return False
    return bool(
        re.search(
            rf"\b(?:mở|đọc|tải)\b[^\n.]{{0,160}}{attachment}|{attachment}[^\n.]{{0,60}}\bmở\b",
            instruction,
            re.I,
        )
    )


def requested_inbox_day(instruction):
    date_token = r"\d{1,2}/\d{1,2}/\d{4}\b"
    scope = rf"\bthư nhận(?: được)? trong ngày\s+({date_token})"
    if re.search(
        rf"{scope}[*\s]*(?:đến|và|hoặc)\s*(?:ngày\s+)?{date_token}", instruction, re.I
    ):
        return None
    dates = set(re.findall(scope, instruction, re.I))
    if len(dates) == 1:
        try:
            return datetime.strptime(dates.pop(), "%d/%m/%Y").date()
        except ValueError:
            pass
    return None


def web_source_index(source_lines):
    """Prefetch a named input folder when the task tells the agent to compare its documents."""
    for line in source_lines:
        scopes = re.finditer(
            r"\b(?:tài liệu|hồ sơ|chứng từ)\s+(?:nguồn\s+)?(?:nằm\s+)?(?:trong|tại)\s+",
            line,
            re.I,
        )
        for scope in scopes:
            match = WEB_SOURCE_DIRECTORY.match(line, scope.end())
            if not match:
                continue
            path = match[1] or match[2]
            if not any(
                marker in path for marker in "*?[]<>"
            ) and ".." not in path.split("/"):
                return path
    return None


def initial_reads(
    instruction,
    *,
    spreadsheet=False,
    local_documents=False,
    web_workflow=False,
    image_limit=4,
):
    """Seed the model with explicitly named sources and the task's entry pages."""
    source_lines = tuple(
        line
        for line in instruction.splitlines()
        if not re.search(r"\b(?:không|đừng)\s+(?:mở|đọc|dùng|truy cập)\b", line, re.I)
    )
    pdf_paths = tuple(
        dict.fromkeys(
            match[1] or match[2]
            for line in source_lines
            for match in SOURCE_PDF.finditer(line)
        )
    )
    docs = tuple(
        path for path in pdf_paths if not any(marker in path for marker in "*?[")
    )[:3]
    paths = (
        match[1] or match[2]
        for line in source_lines
        for match in SOURCE_WORKBOOK.finditer(line)
    )
    workbooks = tuple(
        dict.fromkeys(
            path for path in paths if not any(marker in path for marker in "*?[")
        )
    )[:2]
    if spreadsheet:
        if not workbooks:
            return []
        options = {"overview": True}
        if re.search(r"\b(?:ngoặc|parentheses)\b", instruction, re.I):
            options["embedded_notes"] = True
        return [
            *(
                SimpleNamespace(
                    name="read_table", arguments=json.dumps({"path": path, **options})
                )
                for path in workbooks
            ),
            *(
                SimpleNamespace(
                    name="read_document",
                    arguments=json.dumps({"path": path, "max_pages": 4}),
                )
                for path in docs
            ),
        ]
    images = tuple(
        dict.fromkeys(
            match[1] or match[2]
            for line in source_lines
            for match in SOURCE_IMAGE.finditer(line)
        )
    )[:image_limit]
    directories = tuple(
        dict.fromkeys(
            match[1] or match[2]
            for line in source_lines
            if DOCUMENT_SOURCE_DESCRIPTION.search(line)
            or web_workflow
            and re.search(
                r"\b(?:chính sách|quy chế|quy định|hướng dẫn)\s+bổ sung\b", line, re.I
            )
            for match in SOURCE_DOCUMENT_DIRECTORY.finditer(line)
        )
    )[:3]
    urls = tuple(
        dict.fromkeys(
            match[0].rstrip(".,;)")
            for line in source_lines
            for match in TASK_URL.finditer(line)
        )
    )[:3]
    if (not urls and not local_documents) or not (
        web_workflow or docs or images or directories
    ):
        return []
    reads = [("read_document", {"path": path, "max_pages": 4}) for path in docs]
    cookie = COOKIE_PATH.search(instruction)
    if cookie and urls:
        reads.append(
            (
                "read_web",
                {"urls": list(urls), "cookie_file": cookie[1], "inspect_scripts": True},
            )
        )
    if web_workflow:
        reads.extend(
            ("read_table", {"path": path, "overview": True, "snapshot": True})
            for path in workbooks
        )
        xml_reconciliation = bool(
            re.search(XML_ATTACHMENT, instruction, re.I)
            and reads_web_attachments(instruction)
        )
        if xml_reconciliation:
            tables = tuple(
                dict.fromkeys(
                    match[1] or match[2]
                    for line in source_lines
                    for match in SOURCE_DELIMITED.finditer(line)
                )
            )
            reads.extend(
                ("read_table", {"path": path, "max_rows": 5})
                for path in tables[:2]
                if not any(marker in path for marker in "*?[")
            )
        for path in pdf_paths:
            if not any(marker in path for marker in "*?["):
                continue
            folder, pattern = path.rsplit("/", 1)
            if any(marker in folder for marker in "*?[") or ".." in folder.split("/"):
                continue
            index_args = {
                "path": folder,
                "file_pattern": pattern,
                "max_pages": 3,
                "visual_check": True,
            }
            if xml_reconciliation:
                index_args["row_layout"] = True
            reads.append(("index_pdfs", index_args))
            directories = tuple(
                path for path in directories if path.rstrip("/") != folder
            )
        if source_index := web_source_index(source_lines):
            index_args = {"path": source_index, "max_pages": 3}
            if "✓" in instruction and "✗" in instruction:
                index_args["visual_check"] = True
            reads.append(("index_pdfs", index_args))
            directories = tuple(path for path in directories if path != source_index)
    reads.extend(("view_image", {"path": path}) for path in images)
    if directories and (len(images) < image_limit or len(docs) < 3):
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                LIST_SOURCE_DOCUMENTS,
                json.dumps(directories),
            ]
        )
        reads.append(("run_shell", {"command": command, "timeout_sec": 12}))
    return [
        SimpleNamespace(name=name, arguments=json.dumps(arguments))
        for name, arguments in reads
    ]


def declared_mail_labels(instruction):
    if not re.search(
        r"\b(?:gửi|trả lời|phản hồi)\b[^\n.]{0,90}\bthư\b", instruction, re.I
    ):
        return ()
    labels = []
    for label, example in re.findall(
        r"`([^`:\r\n]{2,80}):\s+([^`\r\n]+)`", instruction
    ):
        if example.startswith("<") or re.fullmatch(
            r"[A-Z0-9_]+(?:\s*\|\s*[A-Z0-9_]+)+", example
        ):
            labels.append(label.strip())
    return tuple(dict.fromkeys(labels))
