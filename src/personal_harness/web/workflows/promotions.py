"""Scoped calculation and verified HTML writes for order discounts."""

import json
import re
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.web.workflows.programs.promotions import (
    DISCOUNT_ENTRYPOINT,
    DISCOUNT_PROGRAM,
)

DISCOUNT_CHECKS = (
    "unknown_code",
    "before_start",
    "after_end",
    "usage_limit",
    "excluded_groups",
    "minimum_subtotal",
    "cannot_combine",
)


DISCOUNT_PROMPT = (
    "Đọc thể lệ PDF để chuyển thứ tự ưu tiên mã lý do sang các phép kiểm trong apply_discount_batch. "
    "Mỗi điều kiện phải dùng đúng mã ký tự và thứ tự ghi trong phần ưu tiên của thể lệ. "
    "Công cụ tự đối chiếu ngày, từng nhóm dòng hàng và lịch sử khách dùng đúng mã, "
    "tính số tiền nguyên đồng, kiểm phạm vi phiếu, ghi biểu mẫu và GET lại từng đơn. "
    "Công cụ hỗ trợ thời hạn bao gồm hai ngày đầu/cuối, ngưỡng theo tiền hàng đủ điều kiện, "
    "bỏ đơn đã hủy khi tính lượt, làm tròn xuống với tỷ lệ, trần số tiền và cờ cho phép cộng dồn. "
    "Dùng date_basis=order_date khi thể lệ lấy ngày đặt; chỉ dùng today khi thể lệ lấy ngày xử lý. "
    "Chỉ dùng supported=true nếu các phép kiểm và cách tính trên phù hợp với thể lệ. "
    "Chỉ gọi công cụ một lần với thứ tự phép kiểm, không gửi giá trị suy đoán từ nội dung khách viết."
)


DISCOUNT_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_discount_batch",
        "description": "Áp đúng thể lệ cho toàn bộ phiếu đã đọc và kiểm lại các khoản đã lưu.",
        "parameters": {
            "type": "object",
            "properties": {
                "supported": {"type": "boolean"},
                "date_basis": {"type": "string", "enum": ["order_date", "today"]},
                "priority": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "check": {"type": "string", "enum": list(DISCOUNT_CHECKS)},
                            "code": {"type": "string"},
                        },
                        "required": ["check", "code"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["supported", "date_basis", "priority"],
            "additionalProperties": False,
        },
    },
}


def discount_scope(instruction, output, entry):
    if not re.search(r"\b(?:áp|đổi)\b[^.\n]{0,45}\bmã giảm giá\b", instruction, re.IGNORECASE):
        return None
    if not all(
        re.search(r'"' + key + r'"\s*:', instruction) for key in ("status", "discount_vnd", "reason_code")
    ):
        return None
    tickets = list(dict.fromkeys(re.findall(r"\*\*([A-Z][A-Z0-9]*-\d+)\*\*", instruction)))
    if not 1 <= len(tickets) <= 32:
        return None
    declared_today = re.search(r"\bhôm nay là ngày\s+([\d./-]+)", instruction, re.IGNORECASE)
    return {
        "entry": entry,
        "tickets": tickets,
        "output": output,
        "today": declared_today[1].rstrip(".") if declared_today else None,
    }


def discount_policy(documents):
    if len(documents) != 1 or documents[0].get("next_args"):
        return None
    text = " ".join(documents[0].get("lines", ()))
    priority = re.search(r"\bthứ tự ưu tiên\s*:\s*([A-Z0-9_]+(?:\s*,\s*[A-Z0-9_]+)+)", text, re.IGNORECASE)
    if not priority:
        return None
    codes = [code.strip() for code in priority[1].split(",")]
    if (
        len(codes) != len(DISCOUNT_CHECKS)
        or len(set(codes)) != len(codes)
        or any(not re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", code) for code in codes)
    ):
        return None
    return {"text": text, "codes": codes}


async def run_discounts(environment, helper, operation, **arguments):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            DISCOUNT_ENTRYPOINT,
            helper + "/task_web.py",
            DISCOUNT_PROGRAM,
            operation,
            json.dumps(arguments, ensure_ascii=False),
        ]
    )
    try:
        result = await exec_in_container(environment, command, 65)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith("HARNESS_WEB_WRITE=")]
            return json.loads("\n".join(lines))
    except (TimeoutError, ValueError):
        pass
    return {"ok": False, "error": "discount_tool_failed", "terminal": operation == "apply"}
