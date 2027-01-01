"""Collect pricing lists for the price change observed in the task interface."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.trajectory import record_system_step

from .compaction import compact_web_observation
from .sources import saved_web_sources

if TYPE_CHECKING:
    from collections.abc import Iterator

    from personal_harness.agent.run_state import RunState

PRICE_LIST_READ_RESERVE_SECONDS = SERVICE_OUTPUT_RESERVE_SECONDS + 30
_PRICE_ROUTE = re.compile(r"(/(?:[\w-]+/)*[\w-]+)/\$\{([^/{}]+)\}/price")


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceUpdateSources:
    route: str
    record_binding: str
    fields: tuple[str, ...]
    conditional_fields: tuple[str, ...]
    listings: tuple[tuple[str, str], ...]
    cookie_file: str | None
    records: tuple[tuple[str, dict], ...] = ()

    def prompt_evidence(self) -> dict:
        return {
            "method": "POST",
            "route": self.route,
            "record_binding": self.record_binding,
            "fields": list(self.fields),
            "conditional_fields": list(self.conditional_fields),
            "listings": dict(self.listings),
            "records": dict(self.records),
        }


def observed_price_sources(pages: list[dict], cookie_file: str | None) -> PriceUpdateSources | None:
    observed = {}
    for page in pages:
        base = page["url"]
        origin = urlsplit(base)[:2]
        assets = [asset for asset in page.get("script_files", ()) if urlsplit(asset["url"])[:2] == origin]
        routes = {entry["route"] for asset in assets for entry in asset.get("routes", ())}
        for asset in assets:
            for action in asset.get("actions", ()):
                for source in _price_actions(base, action, routes, cookie_file):
                    observed[base, source.route] = source
    return next(iter(observed.values())) if len(observed) == 1 else None


def _price_actions(base: str, action: dict, routes: set[str], cookie_file: str | None) -> Iterator[PriceUpdateSources]:
    fields = tuple(action.get("dialog_fields", ()))
    conditional = tuple(action.get("conditional_dialog_fields", ()))
    if not {"price", "cost"} <= set(fields + conditional):
        return
    for write in action.get("json_writes", ()):
        template = _PRICE_ROUTE.fullmatch(write["route"])
        if not template or write["method"] != "POST" or template[1] not in routes:
            continue
        collection, binding = template.groups()
        prefix = collection.rsplit("/", 1)[0]
        listings = [("products", urljoin(base, collection))]
        listings.extend(
            (name, urljoin(base, path)) for name in ("suppliers", "promotions")
            if (path := f"{prefix}/{name}") in routes
        )
        yield PriceUpdateSources(
            route=urljoin(base, write["route"]),
            record_binding=action.get("route_values", {}).get(binding, binding),
            fields=fields,
            conditional_fields=conditional,
            listings=tuple(listings),
            cookie_file=cookie_file,
        )


async def collect_pricing_listings(run: RunState) -> None:
    web = run.web
    if (pricing := web.price_sources) is None:
        return
    records = {}
    for name, url in pricing.listings:
        if run.time.remaining_seconds() <= PRICE_LIST_READ_RESERVE_SECONDS:
            break
        call = _pricing_read(url, pricing.cookie_file)
        arguments, batch = await run.run_tool(run.environment, call)
        record_system_step(
            run,
            "Đọc danh sách phục vụ cập nhật giá từ giao diện.",
            {"initial_read": {"tool": call.name, "arguments": arguments, "result": batch}, "resource": name},
        )
        if not batch.get("ok") or not (pages := batch["pages"]):
            continue
        web.sources.update(saved_web_sources(pages, arguments.get("cookie_file"), web.sources))
        if saved := _listing_records(pages[0]):
            records[name] = saved
        elif "records" in pages[0]:
            page = {key: value for key, value in pages[0].items() if key != "records"}
            batch = {**batch, "pages": [page, *pages[1:]]}
        run.sources.prepared.append({"tool": call.name, "arguments": arguments, "result": compact_web_observation(batch)})
    web.price_sources = replace(pricing, records=tuple(records.items()))


def _pricing_read(url: str, cookie_file: str | None) -> SimpleNamespace:
    arguments = {"urls": [url]}
    if cookie_file is not None:
        arguments["cookie_file"] = cookie_file
    arguments["pagination"] = {
        "rows_key": "items",
        "next_key": "nextOffset",
        "cursor_key": "offset",
        "allow_array": True,
    }
    return SimpleNamespace(name="read_web", arguments=json.dumps(arguments))


def _listing_records(page: dict) -> dict | None:
    records = page.get("records")
    if (
        not page.get("error")
        and isinstance(records, dict)
        and isinstance(records.get("path"), str)
        and records["path"]
        and type(records.get("count")) is int
        and records["count"] >= 0
    ):
        return records
    return None
