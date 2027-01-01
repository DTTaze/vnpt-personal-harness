"""Summarize web reads while preserving references to saved observations."""

import json

WEB_READ_TOOLS = frozenset({"read_web", "read_web_rows"})

_BATCH_FIELDS = ("helper_dir", "pdf_batch", "batch_index", "inbox_batch")
_PAGE_FIELDS = ("url", "data_path", "json_path", "records", "file_path", "filename", "error")
_TABLE_FIELDS = ("index", "heading", "headers", "row_count")
_ASSET_FIELDS = ("filename", "file_path", "url", "error")
_ASSET_COLLECTIONS = ("attachments", "script_files")
_PAGE_PREVIEW_LIMIT = 6


def compact_web_observation(observation: dict) -> dict:
    pointer = _observation_pointer(observation)
    if pointer and len(_json_text(pointer)) <= len(_json_text(observation)):
        return pointer
    return observation


def compact_web_reply(content: str) -> str:
    pointer = _reply_pointer(content)
    return min((_json_text(pointer), content), key=len) if pointer is not None else content


def web_reply_references(content: str) -> str | None:
    """Remove previews from a web reply that has saved references."""
    pointer = _reply_pointer(content, references_only=True)
    return _json_text(pointer) if pointer is not None else None


def _reply_pointer(content: str, *, references_only: bool = False) -> dict | None:
    try:
        observation = json.loads(content)
    except ValueError:
        return None
    if isinstance(observation, dict):
        return _observation_pointer(observation, references_only=references_only)
    return None


def _observation_pointer(observation: dict, *, references_only: bool = False) -> dict | None:
    pages = [
        _page_pointer(page, references_only=references_only)
        for page in _objects(observation.get("pages"))
    ]
    if pages:
        return {**{key: observation[key] for key in _BATCH_FIELDS if observation.get(key) is not None}, "pages": pages}
    return None


def _page_pointer(page: dict, *, references_only: bool) -> dict:
    pointer = _fields(page, _PAGE_FIELDS)
    if not references_only:
        forms = [form for form in _objects(page.get("forms")) if form.get("method") == "POST"]
        if forms:
            pointer["forms"] = forms[:_PAGE_PREVIEW_LIMIT]
        if tables := _objects(page.get("tables")):
            pointer["tables"] = [_fields(table, _TABLE_FIELDS) for table in tables[:_PAGE_PREVIEW_LIMIT]]

    for key in _ASSET_COLLECTIONS:
        if assets := _objects(page.get(key)):
            pointer[key] = [_asset_pointer(asset, references_only=references_only) for asset in assets]
    return pointer


def _asset_pointer(asset: dict, *, references_only: bool) -> dict:
    if references_only and (asset.get("file_path") or asset.get("url")):
        return _fields(asset, _ASSET_FIELDS)
    return _fields(asset, ("text", *_ASSET_FIELDS))


def _fields(data: dict, names: tuple[str, ...]) -> dict:
    return {name: data[name] for name in names if name in data}


def _objects(items: object) -> list[dict]:
    return [item for item in items if isinstance(item, dict)] if isinstance(items, (list, tuple)) else []


def _json_text(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False)
