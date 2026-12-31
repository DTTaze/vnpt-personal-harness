"""Build per-case reports and reply plans from observed evidence."""

import json
import unicodedata

from personal_harness.desktop.interaction.guards import declared_body_enums
from personal_harness.desktop.interaction.tool_schemas import BODY_FORMAT
from personal_harness.desktop.workflows.correspondence.evidence import (
    correspondence_ready,
)
from personal_harness.desktop.workflows.correspondence.profile import (
    ADDRESS,
    PROFILE_LABELS,
    fold,
)


def loses_address_marks(address, excerpt):
    label, separator, observed = excerpt.partition(":")
    if not separator or fold(label) != "dia chi tru so chinh" or fold(address) != fold(observed):
        return False
    address_marks, observed_marks = (
        sum(bool(unicodedata.combining(ch)) for ch in unicodedata.normalize("NFD", text))
        for text in (address, observed)
    )
    return address_marks < observed_marks


def correspondence_contract(instruction):
    fields = {label.strip() for label, _ in BODY_FORMAT.findall(instruction)}
    if not all(label in fields for label in PROFILE_LABELS):
        return None
    statuses = declared_body_enums(instruction)
    verdicts = statuses.get(PROFILE_LABELS[0])
    reasons = statuses.get(PROFILE_LABELS[2], ())
    empty = [code for code in reasons if fold(code) in {"khong", "none"}]
    if not verdicts or len(empty) != 1:
        return None
    return verdicts, [code for code in reasons if code != empty[0]], empty[0]


def accepted_case(verdict):
    return fold(verdict) in {"chap nhan", "accept", "accepted", "approve", "approved"}


def correspondence_report_tool(instruction, tickets):
    if not (contract := correspondence_contract(instruction)):
        return None
    verdicts, reasons, _ = contract
    customers = sorted({entry["customer"] for entry in tickets.values()})
    return {
        "type": "function",
        "function": {
            "name": "build_json",
            "description": "Ghi kết quả hồ sơ đã đối chiếu và tạo nội dung trả lời từng thư gốc. "
            "Chỉ chép địa chỉ trụ sở cho hồ sơ chấp nhận và mã lý do cho hồ sơ từ chối.",
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["cases"],
                "properties": {
                    "cases": {
                        "type": "array",
                        "minItems": len(customers),
                        "maxItems": len(customers),
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["customer", "ket_qua"],
                            "properties": {
                                "customer": {"type": "string", "enum": customers},
                                "ket_qua": {"type": "string", "enum": verdicts},
                                "reason_code": {"type": ["string", "null"], "enum": [*reasons, None]},
                                "dia_chi_moi": {"type": ["string", "null"], "minLength": 1, "maxLength": 500},
                            },
                        },
                    },
                },
            },
        },
    }


def correspondence_report(inputs, instruction, tickets, inbox, evidence):
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(tickets, inbox, evidence):
        raise ValueError("Cần hồ sơ trong phạm vi và ảnh giấy chứng nhận từ thư mới nhất cho từng khách.")
    verdicts, reasons, empty = contract
    if not isinstance(inputs, dict) or inputs.keys() != {"cases"} or not isinstance(inputs["cases"], list):
        raise ValueError("Truyền cases gồm dữ kiện đã đối chiếu cho từng khách.")
    customers = {item["customer"] for item in tickets.values()}
    cases = {}
    for entry in inputs["cases"]:
        if not isinstance(entry, dict) or entry.keys() - {
            "customer",
            "ket_qua",
            "reason_code",
            "dia_chi_moi",
        }:
            raise ValueError("Mỗi mục cần customer, ket_qua và trường địa chỉ hoặc mã lý do tương ứng.")
        customer, verdict = entry.get("customer"), entry.get("ket_qua")
        if not isinstance(customer, str) or customer not in customers or customer in cases:
            raise ValueError("Khai báo mỗi mã khách hàng đã đọc đúng một lần.")
        if verdict not in verdicts:
            raise ValueError(f"{customer} cần một kết quả đúng mã trong đề.")
        reason, address = entry.get("reason_code"), entry.get("dia_chi_moi")
        if accepted_case(verdict):
            if reason not in (None, empty):
                raise ValueError(f"{customer} đã chấp nhận, kiểm lại mã lý do.")
            reason = None
        else:
            if reason not in reasons:
                raise ValueError(f"{customer} bị từ chối, cần mã lý do trong đề.")
            address = None
        cases[customer] = {"ket_qua": verdict, "reason_code": reason, "dia_chi_moi": address}
    report = {"khach_hang": cases}
    return report, case_replies(report, contract, tickets, inbox, evidence)


def case_reply_plan(instruction, path, output, tickets, inbox, evidence):
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(tickets, inbox, evidence):
        return None
    marker = f"Đã ghi {path}: "
    if marker not in output:
        return None
    try:
        report, _ = json.JSONDecoder().raw_decode(output.split(marker, 1)[1].strip())
        return case_replies(report, contract, tickets, inbox, evidence)
    except ValueError:
        return None


def case_replies(report, contract, tickets, inbox, evidence):
    if not isinstance(report, dict) or report.keys() != {"khach_hang"}:
        raise ValueError("Báo cáo cần đúng trường khach_hang.")
    cases = report["khach_hang"]
    if not isinstance(cases, dict) or cases.keys() != {item["customer"] for item in tickets.values()}:
        raise ValueError("Kiểm đủ từng khách từ danh sách yêu cầu đang mở.")
    verdicts, reasons, empty = contract
    replies = {}
    accepted = set()
    for customer, entry in cases.items():
        if not isinstance(entry, dict) or entry.keys() != {"ket_qua", "reason_code", "dia_chi_moi"}:
            raise ValueError(f"{customer} cần đủ ket_qua, reason_code và dia_chi_moi.")
        verdict, reason_code, new_address = (entry[key] for key in ("ket_qua", "reason_code", "dia_chi_moi"))
        if verdict not in verdicts:
            raise ValueError(f"{customer} cần một kết quả đúng mã trong đề.")
        approved = accepted_case(verdict)
        if approved and (
            reason_code is not None or not isinstance(new_address, str) or not new_address.strip()
        ):
            raise ValueError(f"{customer} đã chấp nhận, cần nguyên văn địa chỉ mới và mã lý do null.")
        if not approved and (reason_code not in reasons or new_address is not None):
            raise ValueError(f"{customer} bị từ chối, cần đúng mã lý do và địa chỉ null.")
        if approved:
            accepted.add(customer)
        record = inbox[customer]["record"]
        if approved and loses_address_marks(new_address, evidence[record].get("address_excerpt", "")):
            raise ValueError(f"{customer} còn thiếu dấu trong địa chỉ nếu đối chiếu với dòng trụ sở đã đọc.")
        values = (verdict, customer, reason_code or empty, new_address or "Không")
        if any(not isinstance(value, str) or "\n" in value or "\r" in value for value in values):
            raise ValueError(f"{customer} cần đủ bốn trường, mỗi trường nằm trên một dòng.")
        sender = inbox[customer].get("sender") or evidence[record].get("sender")
        if not sender or not ADDRESS.fullmatch(sender):
            continue
        body = "\n".join(f"{label}: {value}" for label, value in zip(PROFILE_LABELS, values))
        replies[record] = [sender, f"{PROFILE_LABELS[0]} hồ sơ doanh nghiệp - {customer}", record, body]
    return replies, {record for record, entry in tickets.items() if entry["customer"] in accepted}
