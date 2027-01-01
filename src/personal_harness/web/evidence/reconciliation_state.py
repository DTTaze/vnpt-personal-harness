"""Keep order, stock and route evidence together for one reconciliation run."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .reconciliation import json_stock_listing, remember_script_routes

MAX_RECONCILIATION_RULE_ATTEMPTS = 2


@dataclass(frozen=True, slots=True)
class ReconciliationOrderIndex:
    path: str
    indexed_files: tuple[str, ...]
    visual_files: tuple[str, ...]


@dataclass(slots=True, repr=False)
class ReconciliationEvidence:
    _order_index_seen: bool = field(default=False, init=False)
    _order_index: ReconciliationOrderIndex | None = field(default=None, init=False)
    _routes: dict[tuple[str, str], set[str]] = field(default_factory=dict, init=False)
    _stock_listing: str | None = field(default=None, init=False)
    _rule_attempts: int = field(default=0, init=False)

    @property
    def has_observed_order_index(self) -> bool:
        return self._order_index_seen

    @property
    def order_index(self) -> ReconciliationOrderIndex | None:
        return self._order_index

    @property
    def visual_order_files(self) -> tuple[str, ...]:
        return self._order_index.visual_files if self._order_index else ()

    def observe_order_index(self, result: dict) -> None:
        index_path = result.get("index_path")
        if not isinstance(index_path, str) or not index_path:
            return
        self._order_index_seen = True
        if result.get("unindexed_files"):
            return

        documents = result.get("documents", ())
        unread = tuple(document["file"] for document in documents if document.get("unread"))
        observed = {panel["file"] for frame in result.get("checkpoints", ()) for panel in frame.get("panels", ())}
        if not set(unread) <= observed:
            return
        indexed = tuple(document["file"] for document in documents)
        duplicates = tuple(name for group in (result.get("duplicates") or {}).values() for name in group)
        self._order_index = ReconciliationOrderIndex(index_path, indexed + duplicates, unread)

    def observe_routes(self, pages: list[dict]) -> None:
        remember_script_routes(self._routes, pages)

    def routes_for(self, url: str) -> frozenset[str]:
        return frozenset(self._routes.get(urlsplit(url)[:2], ()))

    @property
    def stock_listing(self) -> str | None:
        return self._stock_listing

    def observe_stock_listing(self, pages: list[dict]) -> None:
        if listing := json_stock_listing(pages):
            self._stock_listing = listing

    @property
    def can_attempt_rules(self) -> bool:
        return self._rule_attempts < MAX_RECONCILIATION_RULE_ATTEMPTS

    def record_rule_attempt(self) -> None:
        self._rule_attempts += 1
