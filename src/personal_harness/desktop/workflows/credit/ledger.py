"""Validate and calculate credit exposure from the observed ledger."""

import json
import unicodedata
from datetime import date, datetime

from personal_harness.tools.parameters import valid_field

AMOUNT = {"type": "integer", "minimum": 0, "maximum": 10**15}


CODE = {"type": "string", "minLength": 1, "maxLength": 64}


DATE = {"type": "string", "minLength": 10, "maxLength": 10}


IDENTIFIER = r"[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}"


def rows(fields, limit):
    return {
        "type": "array",
        "minItems": 0,
        "maxItems": limit,
        "items": {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        },
    }


CREDIT_LEDGER_PARAMETERS = {
    "type": "object",
    "properties": {
        "customer": {**CODE, "description": "Mã khách đã đọc trên hồ sơ và bảng nguồn."},
        "as_of": {**DATE, "description": "Ngày xét theo đề, YYYY-MM-DD."},
        "overdue_after_days": {
            "type": "integer",
            "minimum": 0,
            "maximum": 3650,
            "description": "Chỉ tính quá hạn khi số ngày chậm vượt ngưỡng đọc từ quy chế.",
        },
        "limit": {**AMOUNT, "description": "Hạn mức áp dụng theo quy chế sau khi xét hạng và điều kiện."},
        "limit_basis": {
            "type": "string",
            "minLength": 12,
            "maxLength": 250,
            "description": "Đoạn nguyên văn trong quy chế cho phép thay hạn mức đọc từ hồ sơ.",
        },
        "invoices": rows({"id": CODE, "due": DATE, "amount": AMOUNT}, 40),
        "allocations": rows({"receipt": CODE, "invoice": CODE, "amount": AMOUNT}, 80),
        "orders": rows(
            {
                "id": CODE,
                "ordered_at": {"type": "string", "minLength": 16, "maxLength": 19},
                "amount": AMOUNT,
                "prepaid": {"type": "boolean"},
            },
            24,
        ),
    },
    "required": ["customer", "as_of", "overdue_after_days", "limit", "invoices", "allocations", "orders"],
    "additionalProperties": False,
}


CREDIT_LEDGER_TOOL = {
    "type": "function",
    "function": {
        "name": "check_credit_ledger",
        "description": "Tính số dư từng hóa đơn và hạn mức theo thứ tự giờ đặt cho một khách. Truyền hóa đơn "
        "và phân bổ khoản thu đủ điều kiện đã đối chiếu cùng khách, hạn mức áp dụng và các đơn "
        "đang chờ của khách. Trả phép tính để kiểm quyết định theo quy chế.",
        "parameters": CREDIT_LEDGER_PARAMETERS,
    },
}


def credit_ledger_tool_for(read_rows, base_limit=None):
    function = CREDIT_LEDGER_TOOL["function"]
    supplied = set(read_rows or ())
    properties = {
        field: schema
        for field, schema in CREDIT_LEDGER_PARAMETERS["properties"].items()
        if field not in supplied
    }
    if base_limit is not None:
        supplied.add("limit")
        properties["limit"] = {
            **AMOUNT,
            "description": f"Hồ sơ hiện {base_limit} đồng. Bỏ trường để dùng số này. "
            "Nếu điều chỉnh theo quy chế, truyền hạn mức áp dụng và trích nguyên văn limit_basis.",
        }
    parameters = {
        **CREDIT_LEDGER_PARAMETERS,
        "properties": properties,
        "required": [field for field in CREDIT_LEDGER_PARAMETERS["required"] if field not in supplied],
    }
    return {"type": "function", "function": {**function, "parameters": parameters}}


def words(text):
    normalized = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(char for char in normalized if not unicodedata.combining(char)).strip()


def apply_observed_limit(arguments, base_limit, policy_excerpts):
    if base_limit is None:
        return arguments, None
    requested = arguments.get("limit", base_limit)
    if requested == base_limit:
        return {**arguments, "limit": base_limit}, None
    basis = arguments.get("limit_basis")
    if isinstance(basis, str):
        evidence = " ".join(words(basis).split())
        if len(evidence) >= 12 and any(evidence in " ".join(words(part).split()) for part in policy_excerpts):
            return arguments, None
    return arguments, {
        "ok": False,
        "observed_base_limit": base_limit,
        "message": "Dùng hạn mức trên hồ sơ. Nếu quy chế áp dụng mức khác, "
        "đối chiếu điều khoản đọc được và trích đoạn cho phép điều chỉnh vào limit_basis.",
    }


def credit_ledger_inputs(arguments, observed_rows):
    normalized = {**arguments, **observed_rows}
    for field in ("invoices", "allocations", "orders"):
        value = normalized.get(field)
        if isinstance(value, str) and len(value) <= 24_000:
            try:
                normalized[field] = json.loads(value)
            except ValueError:
                pass  # The ledger schema will report incompatible input.
    return normalized


def matches_observed_order(order, observation, customer):
    if "customer" in observation and observation["customer"] != customer:
        return False
    if "ordered_at" in observation and datetime.fromisoformat(order["ordered_at"]) != datetime.fromisoformat(
        observation["ordered_at"]
    ):
        return False
    return all(key not in observation or observation[key] == order[key] for key in ("amount", "prepaid"))


def check_credit_ledger(arguments):
    if not valid_field(arguments, CREDIT_LEDGER_PARAMETERS):
        return {
            "ok": False,
            "message": "Cần đủ ngày xét, ngưỡng, hạn mức, hóa đơn, phân bổ và đơn cùng khách.",
        }
    invoices = arguments["invoices"]
    orders = arguments["orders"]
    balances = {row["id"]: row["amount"] for row in invoices}
    if len(balances) != len(invoices) or len({row["id"] for row in orders}) != len(orders):
        return {"ok": False, "message": "Mã hóa đơn hoặc đơn trùng. Đối chiếu lại các dòng đã đọc."}
    allocations = arguments["allocations"]
    pairs = {(row["receipt"], row["invoice"]) for row in allocations}
    if len(pairs) != len(allocations) or any(row["invoice"] not in balances for row in allocations):
        return {"ok": False, "message": "Phân bổ bị trùng hoặc không nối được mã hóa đơn cùng khách."}
    for row in allocations:
        balances[row["invoice"]] -= row["amount"]
    if any(value < 0 for value in balances.values()):
        return {"ok": False, "message": "Có khoản thu phân bổ vượt số tiền hóa đơn. Đọc lại các số nguồn."}
    try:
        as_of = date.fromisoformat(arguments["as_of"])
        ages = {row["id"]: (as_of - date.fromisoformat(row["due"])).days for row in invoices}
        ordered = sorted(orders, key=lambda row: datetime.fromisoformat(row["ordered_at"]))
    except (ValueError, TypeError):
        return {"ok": False, "message": "Kiểm ngày ISO YYYY-MM-DD và giờ đặt ISO YYYY-MM-DDTHH:MM."}
    if len({datetime.fromisoformat(row["ordered_at"]) for row in ordered}) != len(ordered):
        return {
            "ok": False,
            "message": "Có hai đơn cùng giờ đặt. Xác định thứ tự theo quy chế trước khi tính.",
        }
    overdue = [
        key for key, balance in balances.items() if balance and ages[key] > arguments["overdue_after_days"]
    ]
    current = sum(balances.values())
    exposure = current
    reviewed = []
    for order in ordered:
        projected = exposure + (0 if order["prepaid"] else order["amount"])
        exceeded = not order["prepaid"] and projected > arguments["limit"]
        blocked = not order["prepaid"] and bool(overdue)
        reviewed.append(
            {
                "id": order["id"],
                "prior_exposure": exposure,
                "projected_exposure": projected,
                "prepaid": order["prepaid"],
                "overdue": blocked,
                "above_limit": exceeded,
            }
        )
        if not (exceeded or blocked):
            exposure = projected
    return {
        "ok": True,
        "customer": arguments["customer"],
        "invoice_balances": balances,
        "overdue_invoice_ids": overdue,
        "balance": current,
        "limit": arguments["limit"],
        "orders": reviewed,
    }
