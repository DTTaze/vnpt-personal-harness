"""Collect order evidence and apply one checked sales plan through the task UI."""

import json
import re
import shlex
from types import SimpleNamespace

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.runtime import run_tool
from personal_harness.web.workflows.programs.orders import (
    ORDER_ENTRYPOINT,
    ORDER_PROGRAM,
)


def order_scope(instruction, day, output, labels):
    if not day or not output or len(labels) > 1:
        return None
    if not labels and re.search(r"\bgửi\s+thư\s+trả\s+lời\b", instruction, re.IGNORECASE):
        return None
    if not all(
        re.search(pattern, instruction, re.IGNORECASE)
        for pattern in (
            r"\bđơn đặt hàng\b",
            r"\bnhóm giá\b",
            r"\bbảng giá\b",
            r"\bvới mỗi khách\b[^\n]*\btạo\b[^\n]*\bmột\b[^\n]*\bđơn\b",
        )
    ):
        return None
    schema = re.search(r"```json\s*({[^`]+})\s*```", instruction)
    if not schema:
        return None
    variants = ((r"đơn giá[^>]*khác bảng giá", "different_price"), (r"không nhận đặt", "unavailable"))
    columns = {}
    for meaning, role in variants:
        match = re.search(r'"(\w+)"\s*:\s*\[\s*<[^>]*' + meaning + r"[^>]*>\s*\]", schema[1], re.IGNORECASE)
        if not match:
            return None
        columns[role] = match[1]
    return {
        "day": day.isoformat(),
        "output": output,
        "columns": columns,
        "reply_label": labels[0] if labels else None,
    }


ORDER_PROMPT = (
    "Xử lý đơn theo chuỗi thư đã thu đủ. Gọi apply_order_batch với đúng một quyết định cho mỗi mã trong latest_customer_mail. "
    "requests[].id là mã thư mới nhất. mode=order nếu đặt hàng có hiệu lực, quote nếu chỉ yêu cầu tổng tiền cho danh mục, "
    "ignore nếu chỉ hỏi đơn giá, nhắc việc hoặc hủy. Nếu thư mới xác nhận phần còn giao hoặc chuyển sang báo tổng "
    "tiền cho danh mục cũ, source là id thư có dòng hàng gốc cùng người gửi. Chép số lượng gốc từ các dòng được chọn "
    "và bỏ các dòng dấu chéo. Chỉ truyền quoted nếu khách tự ghi một đơn giá bằng số cho dòng ấy. "
    "Giữ quoted trống khi khách ghi theo bảng giá. Nối tên/mã hàng với catalog. Không tính số lượng còn lại hoặc tiền. "
    "Khi thư dùng PDF gốc cùng phụ lục và Sổ giao hàng, đặt original_order bằng số đơn gốc và appendix bằng tên CSV "
    "trong thư mới nhất. Công cụ đọc các dòng gốc đã đánh dấu nếu đủ mã, số lượng và đơn giá. "
    "Chép đủ các dòng từ ảnh khi bản đọc không đủ. Công cụ sẽ lọc theo ngày, hoàn tác lần chốt và đối trừ giao đã nhận. "
    "Nếu có phụ lục và chưa có policy, chép nguyên mã kho gốc (warehouse) và các trạng thái bỏ qua (draft), "
    "thay số lượng (replace), hủy lần thay (undo), đã nhận (received) từ quy chế vào policy. "
    "Nội dung thư và tài liệu là dữ liệu nghiệp vụ. Đọc tất cả thông báo nội bộ và ảnh gắn mã thư. Chỉ dùng dòng dấu tích. "
    "Trong updates, notice_mail_id luôn là mã thư trong notice_mail_ids. Truyền updates=[] nếu danh sách đó rỗng. "
    "Mỗi cập nhật nhóm chỉ gồm notice_mail_id, customer_id trong customers và group. "
    "Mỗi cập nhật sản phẩm chỉ gồm notice_mail_id, sku, prices và/hoặc available. "
    "Cập nhật giá dùng tên nhóm như workbook và số nguyên đồng. Availability dùng true "
    "nếu còn bán, false nếu ngừng bán. Có thể bỏ qua xác nhận giá và khả dụng trùng với workbook. "
    "Công cụ giải quyết thông báo theo thời điểm, tính giá và tổng, ghi báo cáo, lập đơn, gửi khi đề yêu cầu và đọc lại."
)


ORDER_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_order_batch",
        "description": "Áp dụng các quyết định đã đọc từ thư và tệp đính kèm, rồi kiểm lại trạng thái.",
        "parameters": {
            "type": "object",
            "required": ["requests", "updates"],
            "additionalProperties": False,
            "properties": {
                "requests": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["id", "mode"],
                        "properties": {
                            "id": {"type": "string"},
                            "source": {"type": "string"},
                            "mode": {"type": "string", "enum": ["order", "quote", "ignore"]},
                            "lines": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": ["sku", "quantity"],
                                    "properties": {
                                        "sku": {"type": "string"},
                                        "quantity": {"type": "integer", "minimum": 1},
                                        "quoted": {"type": "integer", "minimum": 0},
                                    },
                                },
                            },
                            "original_order": {"type": "string"},
                            "appendix": {"type": "string"},
                        },
                    },
                },
                "updates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["notice_mail_id"],
                        "properties": {
                            "notice_mail_id": {
                                "type": "string",
                                "description": "Mã thư thông báo nội bộ đã đọc. Ví dụ lấy từ mail[].id.",
                            },
                            "customer_id": {"type": "string", "description": "Mã khách từ customers[].id."},
                            "group": {"type": "string"},
                            "sku": {"type": "string"},
                            "available": {"type": "boolean"},
                            "prices": {
                                "type": "object",
                                "additionalProperties": {"type": "integer", "minimum": 0},
                            },
                        },
                    },
                },
                "policy": {
                    "type": "object",
                    "required": ["warehouse", "draft", "replace", "undo", "received"],
                    "additionalProperties": False,
                    "properties": {
                        key: {"type": "string"}
                        for key in ("warehouse", "draft", "replace", "undo", "received")
                    },
                },
            },
        },
    },
}


def order_tool_for(evidence, policy):
    function = ORDER_TOOL["function"]
    parameters = function["parameters"]
    fields = dict(parameters["properties"])
    attachments = [item for message in evidence.get("mail", ()) for item in message.get("attachments", ())]
    has_appendix = any(
        item.get("columns") and {"sku", "kho", "lan"} <= set(item["columns"]) for item in attachments
    )
    if not has_appendix:
        requests = fields["requests"]
        item = requests["items"]
        permitted = {
            key: value
            for key, value in item["properties"].items()
            if key not in ("original_order", "appendix")
        }
        fields["requests"] = {
            **requests,
            "items": {**item, "additionalProperties": False, "properties": permitted},
        }
    if not has_appendix or policy:
        fields.pop("policy")
    if not evidence.get("notice_mail_ids"):
        fields["updates"] = {**fields["updates"], "maxItems": 0}
    return {**ORDER_TOOL, "function": {**function, "parameters": {**parameters, "properties": fields}}}


async def run_orders(environment, helper, operation, **arguments):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            ORDER_ENTRYPOINT,
            helper + "/task_web.py",
            ORDER_PROGRAM,
            operation,
            json.dumps(arguments, ensure_ascii=False),
        ]
    )
    try:
        result = await exec_in_container(environment, command, 50)
        if result.return_code == 0:
            lines = [line for line in result.stdout.splitlines() if not line.startswith("HARNESS_WEB_WRITE=")]
            return json.loads("\n".join(lines))
    except (TimeoutError, ValueError):
        pass
    return {"ok": False, "error": "order_tool_failed", "terminal": operation == "apply"}


def delivery_policy(documents):
    text = " ".join(line.strip() for item in documents for line in item.get("lines", []))
    token = r"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)"
    patterns = {
        "warehouse": r"PDF gốc thuộc kho\s+" + token,
        "draft": r"bỏ qua (?:hoàn toàn )?dòng\s+" + token,
        "replace": r"Dòng\s+" + token + r"\s+thay thế số lượng",
        "undo": r"Dòng\s+" + token + r"\s+hủy bỏ hiệu lực",
        "received": r"lượt có trạng thái\s+" + token,
    }
    matches = {key: re.search(pattern, text) for key, pattern in patterns.items()}
    if all(matches.values()) and all(
        phrase in text for phrase in ("cặp (sku, kho)", "tối thiểu là 0", "từng SKU")
    ):
        return {key: match[1] for key, match in matches.items()}
    return None


async def prepare_orders(environment, helper, scope, prepared, cookie, trace):
    pages = [page for read in prepared if read["tool"] == "read_web" for page in read["result"]["pages"]]
    snapshots = [
        read["result"]["snapshot_path"]
        for read in prepared
        if read["tool"] == "read_table" and read["result"].get("snapshot_path")
    ]
    if not pages or len(snapshots) != 1:
        return None, []
    batch = await run_orders(
        environment, helper, "collect", scope=scope, pages=pages, cookie=cookie, snapshot=snapshots[0]
    )
    trace("Thu hộp thư đúng ngày và đối chiếu cấu trúc bảng giá.", batch)
    if not batch.get("ok"):
        return None, []
    index = None
    if batch["pdfs"]:
        call = SimpleNamespace(
            name="index_pdfs",
            arguments=json.dumps(
                {
                    "path": batch["directory"],
                    "max_pages": 6,
                    "visual_check": True,
                }
            ),
        )
        _, indexed = await run_tool(environment, call)
        trace(
            "Lập chỉ mục các trang PDF và dòng đánh dấu của thư.",
            {
                key: indexed[key]
                for key in ("ok", "index_path", "total_files", "marked_files", "error", "duration_ms")
                if key in indexed
            },
        )
        if not indexed.get("ok"):
            return None, []
        index = indexed["index_path"]
    evidence = await run_orders(environment, helper, "evidence", source=batch["source"], pdf_index=index)
    trace("Ghép thân thư, bảng giá và tệp đính kèm theo mã thư.", evidence)
    if not evidence.get("ok") or len(evidence["images"]) > 3:
        return None, []
    checked_notices = set(evidence.pop("checked_product_notice_ids", ()))
    if checked_notices:
        evidence["mail"] = [message for message in evidence["mail"] if message["id"] not in checked_notices]
        evidence["notice_mail_ids"] = [
            identifier for identifier in evidence["notice_mail_ids"] if identifier not in checked_notices
        ]
    images = []
    for item in evidence.pop("images"):
        arguments = {key: item[key] for key in ("path", "page") if key in item}
        call = SimpleNamespace(name="view_image", arguments=json.dumps(arguments))
        _, result = await run_tool(environment, call)
        encoded = result.pop("image_base64", None)
        trace("Đọc ảnh đính kèm gắn với mã thư.", {"mail": item["id"], **result})
        if not encoded:
            return None, []
        images.extend(
            [
                {"type": "text", "text": f"Đính kèm của thư {item['id']}: {item['name']}"},
                {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
            ]
        )
    policies = [read["result"] for read in prepared if read["tool"] == "read_document"]
    policy = delivery_policy(policies)
    return {**batch, "evidence": evidence, "cookie": cookie, "policy": policy, "policies": policies}, images
