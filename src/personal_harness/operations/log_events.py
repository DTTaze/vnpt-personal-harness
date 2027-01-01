"""Turn observed log policies into a scoped daily report request."""

import json
import re
import shlex
from collections import defaultdict
from pathlib import PurePosixPath

from .log_programs import LOG_PROGRAM, LOG_REPORT_PROGRAM


def apply_transcribed_aliases(plan, transcriptions):
    """Use a uniquely approved mapping from transcribed, labeled checkbox rows."""
    aliases = plan.get("aliases")
    if not isinstance(aliases, dict):
        return {}
    approved, rejected = defaultdict(set), defaultdict(set)
    names = (
        ("tên phụ trong log", "tên phụ"),
        ("tên chuẩn báo cáo", "tên chuẩn"),
        ("hiệu lực", "áp dụng", "đã duyệt"),
    )
    marks = re.compile(r"[✓✔☑✅✗✕✖☒❌]")
    identifier = re.compile(r"[\w.-]{1,80}")
    for text in transcriptions.values():
        columns = None
        for line in text.splitlines():
            cells = [cell.strip().strip("`*").strip() for cell in line.strip().strip("|").split("|")]
            cells[0] = re.sub(r"^(?:hàng|dòng|row)\s*\d+\s*:\s*", "", cells[0], flags=re.IGNORECASE).strip(
                "`* "
            )
            headings = [
                re.sub(r"^(?:\[[^\]]+\]\s*|cột\s*:\s*)", "", " ".join(cell.casefold().split()))
                for cell in cells
            ]
            matches = [[i for i, heading in enumerate(headings) if heading in options] for options in names]
            if len(cells) == 3 and all(len(choices) == 1 for choices in matches):
                columns = [choices[0] for choices in matches]
                width = len(cells)
                continue
            if columns is None:
                continue
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue
            if len(cells) != width:
                columns = None
                continue
            alias, target, status = (cells[i] for i in columns)
            if not identifier.fullmatch(alias) or not identifier.fullmatch(target):
                columns = None
                continue
            if not marks.match(status):
                continue
            signs = marks.findall(status)
            positive = any(mark in "✓✔☑✅" for mark in signs)
            negative = any(mark in "✗✕✖☒❌" for mark in signs)
            if positive:
                approved[alias].add(target)
            if negative:
                rejected[alias].add(target)
    corrections = {}
    for alias, targets in approved.items():
        if len(targets) == 1 and not targets & rejected[alias]:
            (target,) = targets
            if aliases.get(alias) != target:
                corrections[alias] = {"previous": aliases.get(alias), "approved": target}
                aliases[alias] = target
    return corrections


def maintenance_updates(documents):
    """Only take explicit whole-window cancellations and single-hour extensions."""
    cancel, extend = set(), {}
    for text in documents.values():
        for match in re.finditer(
            r"(?im)^\s*Hủy bảo trì dịch vụ ([\w.-]+):\s*Toàn bộ khung giờ bảo trì\b"
            r"[^.;]{0,120}?\bđối với \1 bị hủy\b",
            text,
        ):
            cancel.add(match[1])
        for match in re.finditer(
            r"(?im)^\s*Gia hạn bảo trì dịch vụ ([\w.-]+):[^.;]{0,120}?\b\1 được gia hạn bảo trì "
            r"thêm khung giờ ([01]?\d|2[0-3]):00(?=\s*[(.;]|\s*$)",
            text,
        ):
            extend.setdefault(match[1], set()).add(int(match[2]))
    return {name: None if name in cancel else sorted(extend[name]) for name in sorted(cancel ^ extend.keys())}


def apply_maintenance(plan, updates):
    hours = plan.get("exempt")
    if not isinstance(hours, dict):
        return
    for name, added in updates.items():
        if added is None:
            hours[name] = []
        elif isinstance(current := hours.get(name, []), list):
            hours[name] = [*current, *(hour for hour in added if hour not in current)]


def explicit_level(documents):
    """Use only an unambiguous exclusive severity, never sample log lines."""
    pattern = re.compile(
        r"(?i:\bchỉ\s+(?:tính|đếm)\s+(?:các\s+)?(?:bản ghi|dòng log)\s+có\s+"
        r"mức(?: độ)?(?: chính)?\s+(?:là\s+)?)`?([A-Z][A-Z0-9_]{1,20})`?"
        r"(?=\s*(?:[.;]|\(không tính\b|$))"
    )
    levels = {m[1] for text in documents.values() for m in pattern.finditer(" ".join(text.split()))}
    return levels.pop() if len(levels) == 1 else None


def log_tool(keys, level=None):
    strings = {"type": "array", "items": {"type": "string"}}
    props = {
        "date": {"type": "string", "description": "Ngày báo cáo YYYY-MM-DD theo giờ đích."},
        "offset": {"type": "string", "description": "Độ lệch UTC đích dạng ±HH:MM."},
        "aliases": {
            "type": "object",
            "description": "Tên phụ → tên chuẩn ở đầu ngày, theo tất cả bảng có hiệu lực.",
        },
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {k: {"type": "string"} for k in ("alias", "target", "from_time")},
                "required": ["alias", "target", "from_time"],
            },
            "description": "Chỉ bàn giao đã duyệt trong ngày, from_time là HH:MM:SS ở giờ đích. Không có dùng [].",
        },
        "exempt": {
            "type": "object",
            "description": "Tên chuẩn → list giờ nguyên 0..23 sau mọi gia hạn và hủy. "
            "Các giờ này miễn cả lỗi và khoảng trống.",
        },
        "levels": {**strings, "description": "Mức độ log cần đếm theo chính sách, không phải tên dịch vụ."},
        "ignore": {
            **strings,
            "description": "Chuỗi con nguyên văn trong thông điệp phải loại khi đếm lỗi, giữ cả ngoặc.",
        },
        "gap_hours": {"type": "integer", "minimum": 1, "description": "Số giờ trống liên tiếp tối thiểu."},
        "fields": {
            **strings,
            "minItems": 5,
            "maxItems": 5,
            "description": f"Vị trí ngày, tổng, theo nhóm, sự cố, khoảng trống từ {list(keys)}. "
            "Dùng chuỗi rỗng tại vị trí đề không yêu cầu.",
        },
        "event_fields": {**strings, "description": "3 khóa của sự cố theo thứ tự dịch vụ, mã, thời điểm."},
        "gap_fields": {
            **strings,
            "description": "3 khóa theo thứ tự dịch vụ, giờ trống đầu, giờ trống cuối (tính cả hai).",
        },
    }
    required = list(props)
    props["extra_fields"] = {
        "type": "object",
        "description": "Chỉ các trường bổ sung được đề yêu cầu, có căn cứ.",
    }
    if level:
        props["levels"].update(items={"type": "string", "enum": [level]}, minItems=1, maxItems=1)
    return {
        "type": "function",
        "function": {
            "name": "summarize_logs",
            "description": "Tổng hợp ngày từ toàn bộ log đã parse, mỗi bản ghi đúng mức tính một lần. "
            "Mọi mức đều tính hoạt động. Tự ghi và kiểm JSON. Không cần script.",
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


def log_command(index, report, plan, keys):
    path = PurePosixPath(report)
    fields = plan.get("fields")
    extra = plan.get("extra_fields", {})
    if (
        not isinstance(fields, list)
        or len(fields) != 5
        or not all(isinstance(k, str) for k in fields)
        or not isinstance(extra, dict)
    ):
        raise ValueError("Invalid field mapping")
    names = [k for k in fields if k] + list(extra)
    if (
        PurePosixPath("/app/output") not in path.parents
        or ".." in path.parts
        or not any(fields)
        or len(names) != len(set(names))
        or (keys and set(names) != set(keys))
    ):
        raise ValueError("Invalid report")
    payload = shlex.quote(json.dumps([index, report, plan]))
    return (
        "python3 -I -B - "
        + payload
        + " <<'PY'\n"
        + LOG_PROGRAM
        + LOG_REPORT_PROGRAM
        + "\nprint(json.dumps(save_log_report(*json.loads(sys.argv[1])), ensure_ascii=False))\nPY"
    )
