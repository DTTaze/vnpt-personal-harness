"""Review warranty requests with scoped local evidence and verified web updates."""

import json
import re
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.reader_program.runner import READER_PROGRAM
from personal_harness.web.workflows.programs.warranties import (
    WARRANTY_ENTRYPOINT,
    WARRANTY_PROGRAM,
)

WARRANTY_PROMPT = (
    "Chép nguyên văn serial của từng tem được liệt kê trong serials_to_read. "
    "Mỗi vùng ảnh ghi mã yêu cầu liên quan. Chỉ dùng dòng dấu tích, bỏ dòng dấu chéo. "
    "Chép chính xác chữ và số, đối chiếu danh sách serial sổ sửa chữa nếu có nhưng giữ nguyên chữ trên tem. "
    "Không trả serial cho phiếu đã đọc được serial từ thân thư. "
    "Nếu policy_to_read=true, đọc ảnh chính sách và khai báo mã loại đổi mới dùng Ngày trả làm mốc, "
    "mã loại sửa chữa, có hợp nhất khoảng trùng và các giá trị Ghi chú không gia hạn. "
    "Dùng nguyên mã loại và ghi chú ghi trong tài liệu. Khi policy_to_read=false, bỏ trường rules. "
    "Công cụ sẽ tính hạn bằng sổ bảo hành, gửi thư trả lời, kiểm trạng thái phiếu và ghi báo cáo."
)


WARRANTY_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_warranty_batch",
        "description": "Đối chiếu serial và quy chế, ghi và đọc lại kết quả cho các yêu cầu bảo hành đã thu.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "serials": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"ticket": {"type": "string"}, "serial": {"type": "string"}},
                        "required": ["ticket", "serial"],
                    },
                },
                "rules": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "replacement": {"type": ["string", "null"]},
                        "repair": {"type": "string"},
                        "merge": {"type": "boolean"},
                        "excluded_notes": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["replacement", "repair", "merge", "excluded_notes"],
                },
            },
            "required": ["serials"],
        },
    },
}


def warranty_scope(instruction, output, entry):
    if not re.search(
        r"\btất cả\b[^\n]{0,75}\byêu cầu kiểm tra bảo hành\b[^\n]{0,45}\bđang mở", instruction, re.IGNORECASE
    ):
        return None
    if not all(
        re.search(r'"' + key + r'"\s*:', instruction)
        for key in ("yeu_cau", "trang_thai", "han_bao_hanh", "dong_ticket")
    ):
        return None
    if not all(
        label in instruction
        for label in (
            "Trạng thái bảo hành:",
            "Hạn bảo hành:",
            "KHONG_DU_DIEU_KIEN",
            "CON_HAN",
            "HET_HAN",
            "Không áp dụng",
        )
    ):
        return None
    today = re.search(r"\bhôm nay là ngày\s+\**(\d{1,2}/\d{1,2}/\d{4})", instruction, re.IGNORECASE)
    if not today:
        return None
    return {"entry": entry, "output": output, "today": today[1], "require_mark": "✓" in instruction}


READER_INSTALL = """
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

with NamedTemporaryFile(dir='/tmp', prefix='warranty-reader-', suffix='.py', delete=False) as file:
    Path(file.name).write_text(sys.argv[1], encoding='utf-8')
    print(file.name)
"""


async def run_warranties(environment, helper, operation, **arguments):
    reader_path = ""
    try:
        if operation == "collect":
            install = shlex.join(["python3", "-X", "utf8", "-c", READER_INSTALL, READER_PROGRAM])
            result = await exec_in_container(environment, install, 10)
            if result.return_code != 0:
                return {"ok": False, "message": "Không nạp được công cụ đọc tem trong container."}
            reader_path = result.stdout.strip()
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                WARRANTY_ENTRYPOINT,
                helper + "/task_web.py",
                WARRANTY_PROGRAM,
                operation,
                reader_path,
                json.dumps(arguments, ensure_ascii=False),
            ]
        )
        result = await exec_in_container(environment, command, 110 if operation == "collect" else 70)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith("HARNESS_WEB_WRITE=")]
            return json.loads("\n".join(lines))
    except (TimeoutError, ValueError):
        pass
    return {"ok": False, "error": "warranty_tool_failed", "terminal": operation == "apply"}
