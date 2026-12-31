"""Collect and verify scoped refunds through the shop's published interface."""

import json
import re
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.web.workflows.programs.refunds import (
    REFUND_ENTRYPOINT,
    REFUND_PROGRAM,
)

REFUND_PROMPT = (
    "Công cụ đã đối chiếu SKU theo cụm sản phẩm trong yêu cầu hoàn và trích câu mô tả của từng SKU. "
    "Phân loại từng mục trong requested_items theo chính sách. Trả đúng một mục gồm sku và issue cho mỗi SKU. "
    "Chỉ phân loại lời mô tả của khách. issue nhận defect, wrong_delivery, other hoặc unclear. "
    "Chỉ dùng wrong_delivery khi khách nêu rõ cửa hàng giao sai. "
    "Khi requested_items rỗng, trả items rỗng. Dùng unclear nếu khách chỉ yêu cầu hoàn một phần số lượng "
    "của cùng SKU hoặc câu mô tả thiếu căn cứ để phân loại. "
    "Công cụ đối chiếu hạn theo ngày giao và ngày gửi phiếu, lịch sử hoàn, quà tặng, số tiền và phí vận chuyển, "
    "rồi chỉ lập và kiểm lại phiếu cho dòng đủ điều kiện. Không đề xuất sửa đơn hoặc đóng yêu cầu."
)


REFUND_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_refund_batch",
        "description": "Lập phiếu hoàn theo đúng sản phẩm có căn cứ và kiểm lại kết quả đã lưu.",
        "parameters": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "sku": {"type": "string"},
                            "issue": {
                                "type": "string",
                                "enum": ["defect", "wrong_delivery", "other", "unclear"],
                            },
                        },
                        "required": ["sku", "issue"],
                    },
                },
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    },
}


def refund_scope(instruction, output, entry):
    if not re.search(r"\b(?:lập|tạo)\s+phiếu hoàn tiền\b", instruction, re.IGNORECASE):
        return None
    if not all(
        re.search(r'"' + key + r'"\s*:', instruction) for key in ("status", "refund_vnd", "reason_code")
    ):
        return None
    tickets = set(re.findall(r"\*\*([A-Z][A-Z0-9]*-\d+)\*\*", instruction))
    if len(tickets) != 1:
        return None
    return {"entry": entry, "ticket": tickets.pop(), "output": output}


def refund_policy(documents):
    if len(documents) != 1 or documents[0].get("next_args"):
        return None
    text = " ".join(" ".join(documents[0].get("lines", ())).split())
    articles = re.split(r"\bĐiều\s+\d+\.\s*", text)
    defects = next((item for item in articles if item.startswith("Sản phẩm lỗi.")), "")
    wrong = next((item for item in articles if item.startswith("Giao sai hàng.")), "")
    shipping = next((item for item in articles if item.startswith("Phí vận chuyển.")), "")
    refusal = next((item for item in articles if item.startswith("Từ chối.")), "")
    limit = re.search(r"\bvòng (\d+) ngày; riêng nhóm [^(]+\(([^)]+)\) trong vòng (\d+) ngày", defects)
    reasons = [re.search(r'Lý do ghi trên phiếu:\s*["“]([^"”]+)["”]', item) for item in (defects, wrong)]
    reason_patterns = {
        "late": r"sau thời hạn[^;,]*",
        "other": r"sản phẩm không có lỗi kỹ thuật",
        "undelivered": r"đơn hàng chưa giao",
        "already": r"sản phẩm đã có phiếu hoàn tiền[^,.]+",
    }
    codes = {
        name: re.search(pattern + r", mã ([A-Z][A-Z0-9_]+)\b", refusal)
        for name, pattern in reason_patterns.items()
    }
    if (
        not limit
        or not all(reasons)
        or not all(codes.values())
        or "100% giá trị" not in defects
        or "giá trị sản phẩm đã đặt và phí vận chuyển" not in wrong
        or "mọi sản phẩm có tính tiền" not in shipping
        or "sản phẩm có giá cao nhất" not in shipping
        or "số tiền lớn hơn 0 đồng" not in refusal
    ):
        return None
    if "ngày làm việc kể từ ngày sau ngày giao hàng; không tính Chủ nhật" in defects:
        clock = "working_after_delivery"
        holidays = re.findall(r"\b\d{1,2}/\d{1,2}/\d{4}\b", defects)
    elif "kể từ ngày giao hàng, tính cả ngày giao" in defects:
        clock, holidays = "calendar_including_delivery", []
    else:
        return None
    return {
        "text": text,
        "clock": clock,
        "holidays": holidays,
        "days": int(limit[1]),
        "special_days": int(limit[3]),
        "special_products": [name.strip().casefold() for name in limit[2].split(",")],
        "reasons": {"defect": reasons[0][1], "wrong_delivery": reasons[1][1]},
        "codes": {name: match[1] for name, match in codes.items()},
    }


async def run_refunds(environment, helper, operation, **arguments):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            REFUND_ENTRYPOINT,
            helper + "/task_web.py",
            REFUND_PROGRAM,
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
    return {"ok": False, "error": "refund_tool_failed", "terminal": operation == "apply"}
