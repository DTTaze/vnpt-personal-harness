"""Build per-case reports and reply plans from observed evidence."""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from ...runtime_state import CorrespondenceEvidence

MAX_ADDRESS_CHARS = 500


@dataclass(frozen=True, slots=True)
class CorrespondenceContract:
    verdicts: tuple[str, ...]
    reasons: tuple[str, ...]
    no_reason: str


@dataclass(frozen=True, slots=True)
class CorrespondenceReplyPlan:
    replies: dict[str, list[str]]
    accepted_tickets: frozenset[str]
    source_messages: dict[str, str]


def loses_address_marks(address, excerpt):
    label, separator, observed = excerpt.partition(":")
    if not separator or fold(label) != "dia chi tru so chinh" or fold(address) != fold(observed):
        return False
    address_marks, observed_marks = (
        sum(bool(unicodedata.combining(ch)) for ch in unicodedata.normalize("NFD", text))
        for text in (address, observed)
    )
    return address_marks < observed_marks


def correspondence_contract(instruction: str) -> CorrespondenceContract | None:
    fields = {label.strip() for label, _ in BODY_FORMAT.findall(instruction)}
    if not all(label in fields for label in PROFILE_LABELS):
        return None
    statuses = declared_body_enums(instruction)
    verdicts = statuses.get(PROFILE_LABELS[0])
    reasons = statuses.get(PROFILE_LABELS[2], ())
    empty = [code for code in reasons if fold(code) in {"khong", "none"}]
    if not verdicts or len(empty) != 1:
        return None
    return CorrespondenceContract(tuple(verdicts), tuple(code for code in reasons if code != empty[0]), empty[0])


def accepted_case(verdict):
    return fold(verdict) in {"chap nhan", "accept", "accepted", "approve", "approved"}


def correspondence_report_tool(instruction, tickets):
    if not (contract := correspondence_contract(instruction)):
        return None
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
                                "ket_qua": {"type": "string", "enum": list(contract.verdicts)},
                                "reason_code": {"type": ["string", "null"], "enum": [*contract.reasons, None]},
                                "dia_chi_moi": {
                                    "type": ["string", "null"], "minLength": 1, "maxLength": MAX_ADDRESS_CHARS,
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def correspondence_report(
    inputs: dict, instruction: str, evidence: CorrespondenceEvidence
) -> tuple[dict, CorrespondenceReplyPlan]:
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(evidence.tickets, evidence.inbox, evidence.frames):
        raise ValueError("Cần hồ sơ trong phạm vi và ảnh giấy chứng nhận từ thư mới nhất cho từng khách.")
    if not isinstance(inputs, dict) or inputs.keys() != {"cases"} or not isinstance(inputs["cases"], list):
        raise ValueError("Truyền cases gồm dữ kiện đã đối chiếu cho từng khách.")
    customers = {item["customer"] for item in evidence.tickets.values()}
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
        if verdict not in contract.verdicts:
            raise ValueError(f"{customer} cần một kết quả đúng mã trong đề.")
        reason, address = entry.get("reason_code"), entry.get("dia_chi_moi")
        if accepted_case(verdict):
            if reason not in (None, contract.no_reason):
                raise ValueError(f"{customer} đã chấp nhận, kiểm lại mã lý do.")
            reason = None
        else:
            if reason not in contract.reasons:
                raise ValueError(f"{customer} bị từ chối, cần mã lý do trong đề.")
            address = None
        cases[customer] = {"ket_qua": verdict, "reason_code": reason, "dia_chi_moi": address}
    report = {"khach_hang": cases}
    return report, case_replies(report, contract, evidence)


def case_reply_plan(
    instruction: str, path: str, output: str, evidence: CorrespondenceEvidence
) -> CorrespondenceReplyPlan | None:
    contract = correspondence_contract(instruction)
    if not contract or not correspondence_ready(evidence.tickets, evidence.inbox, evidence.frames):
        return None
    marker = f"Đã ghi {path}: "
    if marker not in output:
        return None
    try:
        report, _ = json.JSONDecoder().raw_decode(output.split(marker, 1)[1].strip())
        return case_replies(report, contract, evidence)
    except ValueError:
        return None


def case_replies(
    report: object, contract: CorrespondenceContract, evidence: CorrespondenceEvidence
) -> CorrespondenceReplyPlan:
    if not isinstance(report, dict) or report.keys() != {"khach_hang"}:
        raise ValueError("Báo cáo cần đúng trường khach_hang.")
    cases = report["khach_hang"]
    if not isinstance(cases, dict) or cases.keys() != {item["customer"] for item in evidence.tickets.values()}:
        raise ValueError("Kiểm đủ từng khách từ danh sách yêu cầu đang mở.")
    replies = {}
    accepted = set()
    source_messages = {}
    for customer, entry in cases.items():
        if not isinstance(entry, dict) or entry.keys() != {"ket_qua", "reason_code", "dia_chi_moi"}:
            raise ValueError(f"{customer} cần đủ ket_qua, reason_code và dia_chi_moi.")
        verdict, reason_code, new_address = (entry[key] for key in ("ket_qua", "reason_code", "dia_chi_moi"))
        if verdict not in contract.verdicts:
            raise ValueError(f"{customer} cần một kết quả đúng mã trong đề.")
        approved = accepted_case(verdict)
        if approved and (
            reason_code is not None or not isinstance(new_address, str) or not new_address.strip()
        ):
            raise ValueError(f"{customer} đã chấp nhận, cần nguyên văn địa chỉ mới và mã lý do null.")
        if approved and len(new_address) > MAX_ADDRESS_CHARS:
            raise ValueError(f"{customer} cần địa chỉ mới dài tối đa {MAX_ADDRESS_CHARS} ký tự.")
        if not approved and (reason_code not in contract.reasons or new_address is not None):
            raise ValueError(f"{customer} bị từ chối, cần đúng mã lý do và địa chỉ null.")
        if approved:
            accepted.add(customer)
        mail = evidence.inbox[customer]
        record = mail["record"]
        source_messages[customer] = record
        frame = evidence.frames[record]
        if approved and loses_address_marks(new_address, frame.get("address_excerpt", "")):
            raise ValueError(f"{customer} còn thiếu dấu trong địa chỉ nếu đối chiếu với dòng trụ sở đã đọc.")
        values = (verdict, customer, reason_code or contract.no_reason, new_address or "Không")
        if any(not isinstance(value, str) or "\n" in value or "\r" in value for value in values):
            raise ValueError(f"{customer} cần đủ bốn trường, mỗi trường nằm trên một dòng.")
        sender = mail.get("sender") or frame.get("sender")
        if not sender or not ADDRESS.fullmatch(sender):
            continue
        body = "\n".join(f"{label}: {value}" for label, value in zip(PROFILE_LABELS, values, strict=True))
        replies[record] = [sender, f"{PROFILE_LABELS[0]} hồ sơ doanh nghiệp - {customer}", record, body]
    accepted_tickets = frozenset(record for record, entry in evidence.tickets.items() if entry["customer"] in accepted)
    return CorrespondenceReplyPlan(replies, accepted_tickets, source_messages)
