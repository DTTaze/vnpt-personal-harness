"""Keep a bounded sample from the start and end of a text value."""


def excerpt(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    tail = limit // 4
    head = limit - tail
    return f"{value[:head]}\n[… đã lược {len(value) - limit} ký tự …]\n{value[len(value) - tail:]}"
