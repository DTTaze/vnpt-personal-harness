"""Discover and validate the initial document paths in the task container."""

from __future__ import annotations

import json
import shlex
from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.file_schemas import PATH
from personal_harness.tools.parameters import valid_field

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from harbor.environments.base import BaseEnvironment

SOURCE_PDF_LIMIT = 3
SOURCE_IMAGE_LIMIT = 4
SOURCE_PDF_PAGES = 4
_LIST_TIMEOUT_SECONDS = 12
_MAX_LISTED_DOCUMENTS = 24
_SOURCE_ROOT = PurePosixPath("/app/files")
_DOCUMENT_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp")

LIST_SOURCE_DOCUMENTS = f"""
import json
import sys
from pathlib import Path

root = Path({str(_SOURCE_ROOT)!r})
resolved_root = root.resolve()
extensions = {_DOCUMENT_SUFFIXES!r}
sources = dict()
for directory in json.loads(sys.argv[1]):
    path = Path(directory)
    if not path.is_relative_to(root) or '..' in path.parts or not path.is_dir():
        continue
    if not path.resolve().is_relative_to(resolved_root):
        continue
    for child in sorted(path.iterdir()):
        if (child.suffix.casefold() in extensions and len(str(child)) <= {PATH['maxLength']}
                and child.is_file() and child.resolve().is_relative_to(resolved_root)):
            sources[str(child)] = None
            if len(sources) == {_MAX_LISTED_DOCUMENTS}:
                break
    if len(sources) == {_MAX_LISTED_DOCUMENTS}:
        break
print(json.dumps(list(sources), ensure_ascii=False))
"""


def source_listing_call(directories: Sequence[str]) -> SimpleNamespace:
    command = shlex.join(["python3", "-X", "utf8", "-c", LIST_SOURCE_DOCUMENTS, json.dumps(directories)])
    return SimpleNamespace(name="run_shell", arguments=json.dumps({
        "command": command, "timeout_sec": _LIST_TIMEOUT_SECONDS,
    }))


def partition_document_paths(paths: Iterable[str]) -> tuple[list[str], list[str]]:
    pdf_paths = []
    other_paths = []
    for path in paths:
        if path.casefold().endswith(".pdf"):
            pdf_paths.append(path)
        else:
            other_paths.append(path)
    return pdf_paths, other_paths


async def read_source_listing(environment: BaseEnvironment, command: str) -> dict:
    """Read the bounded JSON response without the display limit for shell excerpts."""
    try:
        result = await exec_in_container(environment, command, _LIST_TIMEOUT_SECONDS)
    except TimeoutError:
        return {"ok": False, "error": "timeout", "message": "Hết thời gian liệt kê tài liệu nguồn."}
    if result.return_code != 0:
        return {"ok": False, "error": "read_failed", "message": "Không liệt kê được tài liệu nguồn."}
    try:
        paths = json.loads(result.stdout)
    except (TypeError, ValueError):
        paths = None
    if not isinstance(paths, list) or len(paths) > _MAX_LISTED_DOCUMENTS or not all(map(_listed_document, paths)):
        return {"ok": False, "error": "read_failed", "message": "Danh sách đường dẫn tài liệu nguồn không hợp lệ."}
    return {"ok": True, "source_paths": list(dict.fromkeys(paths))}


def _listed_document(value: object) -> bool:
    if not isinstance(value, str) or not valid_field(value, PATH):
        return False
    path = PurePosixPath(value)
    return (
        str(path) == value
        and path.is_relative_to(_SOURCE_ROOT)
        and ".." not in path.parts
        and path.suffix.casefold() in _DOCUMENT_SUFFIXES
    )
