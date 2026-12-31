"""Check output tree overlap before replacing or extending a report."""

import asyncio
import json
import shlex

from personal_harness.tools.container import exec_in_container

OVERLAP_PROGRAM = r"""
import hashlib, json, sys
from pathlib import Path


def report_overlap(index, roots, folder, report):
    paths = json.loads(Path(index).read_text(encoding="utf-8"))
    data = json.loads(Path(report).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}
    selected = {}
    for key, values in data.items():
        if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
            continue
        for value in values:
            matches = {paths[str(Path(root) / value)].get("sha256") for root in roots
                       if str(Path(root) / value) in paths}
            if len(matches) == 1 and None not in matches:
                selected.setdefault(key, {})[value] = matches.pop()
    if not selected:
        return {}
    hashes = set()
    for path in Path(folder).rglob("*"):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(65536), b""):
                    digest.update(chunk)
                hashes.add(digest.hexdigest())
    return {key: sum(h in hashes for h in items.values()) for key, items in selected.items()
            if any(h in hashes for h in items.values())}
"""


async def check_report_overlap(environment, index, roots, folder, report):
    args = shlex.quote(json.dumps([index, roots, folder, report]))
    command = "python3 -I -B - " + args + " <<'PY'\n" + OVERLAP_PROGRAM
    command += "\nprint(json.dumps(report_overlap(*json.loads(sys.argv[1]))))\nPY"
    try:
        async with asyncio.timeout(5):
            reply = await exec_in_container(environment, command, 4)
        if reply.return_code == 0:
            counts = json.loads(reply.stdout)
            if counts:
                return (
                    "Số đường dẫn báo cáo có nội dung trùng SHA-256 với tệp đích theo khóa: "
                    + json.dumps(counts, ensure_ascii=False)[:500]
                    + ". Đối chiếu định nghĩa từng khóa. Nếu chỉ liệt kê ngoại lệ không được sao chép, "
                    "không gộp các bản đã chọn vào đó. Nếu đề yêu cầu liệt kê bản đã sao chép thì giữ nguyên."
                )
    except (ValueError, RuntimeError, OSError):
        pass
    return ""
