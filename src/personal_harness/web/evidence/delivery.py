"""Track observed delivery decisions and build commands from verified evidence."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.parse import quote

from .receipt_readback import ReceiptKey, SavedReceipt, saved_receipt_observation
from .receipts import prepared_document_lines
from .write_observation import acknowledged_service_writes

RECEIPT_BATCH_LIMIT = 4


@dataclass(frozen=True, slots=True)
class ReceiptScope:
    plans: dict[ReceiptKey, dict]
    codes: dict[str, str]
    refusals: dict[str, str]


@dataclass(slots=True, repr=False)
class DeliveryEvidence:
    api_attempted: bool = False
    automatic_receipt_confirmations: set[str] = field(default_factory=set)
    codes: dict[str, str] | None = None
    html_attempted: bool = False
    plans: dict[ReceiptKey, dict] = field(default_factory=dict)
    preview: dict | None = None
    refusal_codes: dict[str, str | None] = field(default_factory=dict)
    rejections: dict[ReceiptKey, dict] = field(default_factory=dict)
    routes: set[tuple[str, str]] = field(default_factory=set)
    saved_delivery_receipts: dict[ReceiptKey, SavedReceipt] = field(default_factory=dict)
    sources: set[str] = field(default_factory=set)

    def record_decisions(self, observed: dict) -> None:
        if observed.get("reused_prefetch") is True:
            return
        rejected = dict(_receipt_entries(observed.get("receipt_rejections")))
        unverified = {
            (key, _receipt_source(entry)) for key, entry in _receipt_entries(observed.get("receipt_unverified"))
        }
        for key, entry in rejected.items():
            if key not in self.saved_delivery_receipts:
                self.rejections[key] = entry
                self.plans.pop(key, None)
        for key, source in unverified:
            plan = self.plans.get(key)
            if plan and key not in self.saved_delivery_receipts and _receipt_source(plan) == source:
                del self.plans[key]
        for key, plan in _receipt_entries(observed.get("receipt_plans")):
            if key not in rejected and (key, _receipt_source(plan)) not in unverified:
                self._record_plan(key, plan)

    def _record_plan(self, key: ReceiptKey, plan: dict) -> None:
        if key in self.saved_delivery_receipts or not isinstance(plan.get("lines"), dict):
            return
        if type(plan.get("total_value")) is not int:
            return
        rejection = self.rejections.get(key)
        previous = rejection or self.plans.get(key)
        if previous is not None and _receipt_source(previous) != _receipt_source(plan):
            return
        if rejection and not (plan.get("html_order") or plan.get("api_order")):
            return
        self.plans[key] = plan
        self.rejections.pop(key, None)

    def documented_refusals(self) -> list[dict]:
        delivery_counts = Counter(delivery for _, delivery in (*self.plans, *self.rejections))
        return [
            {**entry, "ma_ly_do": code}
            for (_, delivery), entry in self.rejections.items()
            if delivery_counts[delivery] == 1
            and isinstance(reason := entry.get("reason", "invalid_order"), str)
            and (code := self.refusal_codes.get(reason))
        ]

    def report_refusals(self) -> dict[str, str]:
        return {entry["delivery"]: entry["ma_ly_do"] for entry in self.documented_refusals()}

    def record_saved_receipt(self, tool: str, result: dict) -> None:
        writes = acknowledged_service_writes(result)
        if not writes:
            return
        if observed := saved_receipt_observation(result, self.plans):
            key, document = observed
            saved = self.saved_delivery_receipts.get(key)
            if saved is None or saved == document:
                self.saved_delivery_receipts[key] = document
                return
        if tool == "submit_web_form" and result.get("ok") is True and writes == 1:
            if result.get("confirmation"):
                return
            if self._confirms_order_closure(result):
                return
        self.saved_delivery_receipts.clear()

    def _confirms_order_closure(self, result: dict) -> bool:
        text = result.get("text")
        return (
            isinstance(text, str)
            and re.search(r"\bTrạng thái:\s*Đã đóng\b", text, re.IGNORECASE) is not None
            and any(plan["page_url"] == result.get("url") for plan in self.plans.values())
        )

    def report_script(self) -> str | None:
        scope = self._verified_scope()
        saved = self.saved_delivery_receipts
        if scope is None or scope.plans.keys() != saved.keys():
            return None
        audit_plans = {
            (delivery, order): {"lines": plan["lines"], "total_value": plan["total_value"]}
            for (order, delivery), plan in scope.plans.items()
        }
        observed = {(delivery, order): quantities for (order, delivery), (_, quantities) in saved.items()}
        return (
            "from task_web import checked_delivery_report\n"
            f"result = checked_delivery_report({audit_plans!r}, {observed!r}, {scope.codes!r}, {scope.refusals!r})"
        )

    def api_batch_script(self, cookie: str) -> str | None:
        scope = self._verified_batch_scope(cookie)
        if scope is None:
            return None
        entries = []
        for plan in scope.plans.values():
            targets = [
                plan["page_url"] + suffix
                for base, suffix in self.routes
                if plan["page_url"] == base + quote(plan["order"], safe="")
            ]
            if len(targets) != 1 or not plan.get("api_order"):
                return None
            entries.append({"plan": plan, "url": targets[0]})
        return (
            "from task_web import apply_receipt_api_batch\n"
            f"result = apply_receipt_api_batch({entries!r}, {scope.codes!r}, {scope.refusals!r}, {cookie!r})"
        )

    def html_batch_script(self, cookie: str, prepared: Iterable[dict]) -> str | None:
        preserves_open_orders = any(
            re.search(
                r"không ghi gì về phần còn thiếu\s*,?\s*thì không đóng\b",
                " ".join(lines),
                re.IGNORECASE,
            )
            for lines in prepared_document_lines(prepared)
        )
        scope = self._verified_batch_scope(cookie)
        if not preserves_open_orders or scope is None:
            return None
        plans = list(scope.plans.values())
        if any(not plan.get("html_order") or not plan.get("form_arguments") for plan in plans):
            return None
        return (
            "from task_web import apply_receipt_html_batch\n"
            f"result = apply_receipt_html_batch({plans!r}, {scope.codes!r}, {scope.refusals!r}, {cookie!r})"
        )

    def _verified_batch_scope(self, cookie: str) -> ReceiptScope | None:
        scope = self._verified_scope()
        if scope is None or not 1 <= len(scope.plans) <= RECEIPT_BATCH_LIMIT or not cookie:
            return None
        return scope

    def _verified_scope(self) -> ReceiptScope | None:
        decisions = [*self.plans.values(), *self.rejections.values()]
        if (
            not self.codes
            or len(decisions) != len(self.sources)
            or not decisions
            or {entry["image"] for entry in decisions} != self.sources
            or len({entry["delivery"] for entry in decisions}) != len(decisions)
        ):
            return None
        refusals = self.report_refusals()
        if len(refusals) != len(self.rejections):
            return None
        return ReceiptScope(self.plans, self.codes, refusals)


def _receipt_entries(value: object) -> Iterable[tuple[ReceiptKey, dict]]:
    if not isinstance(value, (list, tuple)):
        return
    for entry in value:
        if isinstance(entry, dict) and all(
            isinstance(entry.get(field), str) and entry[field] for field in ("order", "delivery", "image", "page_url")
        ):
            yield (entry["order"], entry["delivery"]), entry


def _receipt_source(entry: dict) -> tuple[str, str]:
    return entry["image"], entry["page_url"]
