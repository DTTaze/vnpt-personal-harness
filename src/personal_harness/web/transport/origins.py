"""Compare task service origins and select their observed sources."""

from collections.abc import Iterator
from urllib.parse import urlsplit

type WebOrigin = tuple[str, str, int]


def web_origin(url: str) -> WebOrigin:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("Cần URL HTTP(S) tuyệt đối của ứng dụng.")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def sources_at_origin(sources: dict, origin: WebOrigin) -> dict[str, dict]:
    return {url: source for url, site, source in observed_web_sources(sources) if site == origin}


def observed_web_sources(sources: dict) -> Iterator[tuple[str, WebOrigin, dict]]:
    for url, source in sources.items():
        if not isinstance(url, str) or not isinstance(source, dict):
            continue
        try:
            source_origin = web_origin(url)
        except ValueError:
            continue
        yield url, source_origin, source


def observed_cookie(source: dict) -> str | None:
    cookie_file = source.get("cookie_file")
    return cookie_file if isinstance(cookie_file, str) and cookie_file else None
