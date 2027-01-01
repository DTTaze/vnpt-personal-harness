"""Assemble a document package from a mail catalogue, amendments and local PDFs."""

import json
import re
import shlex
from types import SimpleNamespace

from personal_harness.documents.visual_frames import ObservedImage
from personal_harness.tools.container import exec_in_container
from personal_harness.tools.reader_program.runner import READER_PROGRAM
from personal_harness.tools.runtime import run_tool
from personal_harness.web.evidence.sources import observed_pages
from personal_harness.web.workflows.programs.tenders import (
    TENDER_ENTRYPOINT,
    TENDER_PROGRAM,
)


def tender_scope(instruction, output, entry, package, labels):
    source = set(re.findall(r"(?i)trong\s+\x60(/app/(?!output/)[^\x60\r\n]+/)\x60", instruction))
    if not package or len(labels) != 2 or len(source) != 1 or "✓" not in instruction:
        return None
    if not all(
        re.search(r'"' + key + r'"\s*:\s*\[', instruction) for key in ("hop_le", "het_han", "trung_lap")
    ):
        return None
    if not re.search(r"\bthư mời thầu gốc\b", instruction, re.IGNORECASE):
        return None
    return {"entry": entry, "output": output, "package": package, "directory": source.pop(), "labels": labels}


TENDER_PROMPT = (
    "Chép tất cả hàng danh mục từ thư mời vào catalog, gồm mã loại, tên tài liệu và tên tệp nộp bắt buộc "
    "từng ký tự, giữ số 0 và dấu gạch dưới. Nếu có ảnh danh mục, dùng ảnh để sửa OCR. "
    "Lấy opening là ngày mở thầu chính thức hoặc điều chỉnh từ công văn làm rõ, dạng YYYY-MM-DD. "
    "Lấy validity_days từ duy nhất dòng dấu tích ở phụ lục, bỏ dòng dấu chéo. "
    "audit_code là mã loại cần kiểm toán độc lập. contract gồm mã loại cần nghiệm thu, "
    "số tháng tính từ ngày nghiệm thu đến ngày mở thầu, và giá trị tối thiểu theo đồng nguyên. "
    "Công cụ sẽ nối danh mục với hồ sơ, áp điều kiện, sao chép đúng tên, ghi báo cáo và trả lời thư gốc. "
    "Gọi apply_tender_package khi đã đọc đủ."
)


TENDER_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_tender_package",
        "description": "Áp dụng danh mục và quy chế từ thư vào bộ hồ sơ đã lập chỉ mục.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["catalog", "opening", "validity_days", "audit_code", "contract"],
            "properties": {
                "catalog": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["code", "title", "name"],
                        "properties": {key: {"type": "string"} for key in ("code", "title", "name")},
                    },
                },
                "opening": {"type": "string"},
                "validity_days": {"type": "integer", "minimum": 0},
                "audit_code": {"type": "string"},
                "contract": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["code", "months", "minimum"],
                    "properties": {
                        "code": {"type": "string"},
                        "months": {"type": "integer", "minimum": 1},
                        "minimum": {"type": "integer", "minimum": 1},
                    },
                },
            },
        },
    },
}


async def run_tenders(environment, helper, operation, **arguments):
    try:
        reader_path = ""
        if operation == "collect":
            install = shlex.join(["python3", "-X", "utf8", "-c", TENDER_READER_INSTALL, READER_PROGRAM])
            reader = await exec_in_container(environment, install, 10)
            if reader.return_code != 0:
                return {"ok": False, "error": "tender_reader_install_failed"}
            reader_path = reader.stdout.strip()
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                TENDER_ENTRYPOINT,
                helper + "/task_web.py",
                TENDER_PROGRAM,
                operation,
                json.dumps(arguments, ensure_ascii=False),
                reader_path,
            ]
        )
        result = await exec_in_container(environment, command, 80)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith("HARNESS_WEB_WRITE=")]
            return json.loads("\n".join(lines))
    except (TimeoutError, ValueError):
        pass
    return {"ok": False, "error": "tender_tool_failed", "terminal": operation == "apply"}


async def prepare_tender(environment, helper, scope, prepared, cookie, trace):
    pages = observed_pages(prepared)
    indices = [
        read
        for read in prepared
        if read["tool"] == "index_pdfs"
        and read["arguments"].get("path", "").rstrip("/") == scope["directory"].rstrip("/")
    ]
    if not pages or len(indices) != 1:
        return None, []
    (read,) = indices
    index = read["result"]
    if not complete_tender_index(index):
        args = {**read["arguments"], "ocr": True}
        _, retried = await run_tool(
            environment, SimpleNamespace(name="index_pdfs", arguments=json.dumps(args))
        )
        trace(
            "Đọc lại chỉ mục hồ sơ dự thầu còn thiếu trang.",
            {
                "ok": complete_tender_index(retried),
                "index_path": retried.get("index_path"),
                "ocr_error": retried.get("ocr_error"),
                "unindexed_files": retried.get("unindexed_files", []),
                "unread_files": [item["file"] for item in retried.get("documents", ()) if item.get("unread")],
            },
        )
        if not complete_tender_index(retried):
            return None, []
        index = read["result"] = retried
    batch = await run_tenders(
        environment, helper, "collect", scope=scope, pages=pages, cookie=cookie, pdf_index=index["index_path"]
    )
    trace("Thu thư gốc, phụ lục và công văn từ hộp thư.", batch)
    if not batch.get("ok") or len(batch["images"]) > 4:
        return None, []
    images = []
    for item in batch["images"]:
        args = {key: item[key] for key in ("path", "page") if key in item}
        _, result = await run_tool(
            environment, SimpleNamespace(name="view_image", arguments=json.dumps(args))
        )
        image = ObservedImage.take(result, item["path"])
        trace("Đọc trang phụ lục hoặc tài liệu không có lớp chữ.", {"mail": item["mail"], **result})
        if image is None or result.get("ok") is False:
            return None, []
        images.extend(
            [
                {"type": "text", "text": f"{item['role']} · {item['mail']} · {item['name']}"},
                image.image_part(),
            ]
        )
    return {**batch, "cookie": cookie}, images


def complete_tender_index(index):
    return bool(
        index.get("ok")
        and index.get("index_path")
        and index.get("documents")
        and not index.get("ocr_error")
        and not index.get("unindexed_files")
        and all(not item.get("unread") for item in index["documents"])
    )


TENDER_READER_INSTALL = """
import sys
from tempfile import NamedTemporaryFile

with NamedTemporaryFile(mode='w', encoding='utf-8', dir='/tmp', prefix='tender-reader-',
                        suffix='.py', delete=False) as reader:
    reader.write(sys.argv[1])
    print(reader.name)
"""
