"""Mixed-format log parsing and model-configured daily aggregation, executed in the task."""

import json
import re
import shlex
from collections import defaultdict
from pathlib import PurePosixPath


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
        elif isinstance(hours.get(name, []), list):
            hours[name] = sorted(set(map(int, hours.get(name, []))) | set(added))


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


LOG_PROGRAM = r"""
import json, re
from datetime import datetime, timezone, timedelta
from collections import Counter, defaultdict


def offset_zone(value):
    if value in ('UTC', 'Z', 'GMT'):
        return timezone.utc
    return datetime.strptime(value, '%z').tzinfo


def parse_event(line):
    if line.startswith('{'):
        obj = json.loads(line)
    elif line.startswith('ts='):
        obj = {key: quoted or value for key, quoted, value in
               re.findall(r'(\w+)=(?:"([^"]*)"|(\S+))', line)}
    else:
        m = re.fullmatch(r'(?:\[([^]]+)\]|(\S+))\s+(\w+)\s+(?:svc=)?([^\s\[\]()]+)'
                         r'(?:\s+[\[(]([\w.-]+)[\])])?(?:\s+.*)?', line)
        if not m:
            raise ValueError('Unknown log record')
        bracket, iso, level, service, code = m.groups()
        stamp = (datetime.strptime(bracket, '%d/%m/%Y %H:%M:%S %z') if bracket
                 else datetime.fromisoformat(iso.replace('Z', '+00:00')))
        obj = None
    if obj is not None:
        raw = obj.get('timestamp') or obj['ts']
        if re.match(r'\d\d[/-]\d\d[/-]', raw):
            stamp = datetime.strptime(raw.replace('/', '-'), '%d-%m-%Y %H:%M:%S')
        else:
            stamp = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if not stamp.tzinfo:
            stamp = stamp.replace(tzinfo=offset_zone(obj['tz']))
        level = obj.get('severity') or obj['level']
        service = obj.get('service') or obj['svc']
        code = obj.get('err_code') or obj.get('err')
    if not stamp.tzinfo or not level or not service:
        raise ValueError('Incomplete event')
    return [stamp.isoformat(), level, service, code, line]


def index_events(data):
    counts, failed = Counter(), {}
    for name, entry in data.items():
        if '.log' not in Path(name).suffixes:
            continue
        events = []
        for number, line in enumerate(entry.get('text', '').splitlines(), 1):
            if not line.strip() or line[0].isspace() or line.startswith('Caused by:'):
                continue
            try:
                event = parse_event(line)
                counts[event[2]] += 1
                events.append(event)
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                failed.setdefault(name, []).append(number)
        if entry.get('error'):
            failed.setdefault(name, []).append('read error')
        entry['events'] = events
    return {'services': counts, 'unparsed': failed} if counts else {}


def aggregate(data, plan):
    zone = offset_zone(plan['offset'])
    day = plan['date']
    changes = sorted(plan['changes'], key=lambda c: c['from_time'])
    covered, counts = defaultdict(set), Counter()
    incidents, gaps, excluded = [], [], Counter()
    exempt = {k: {int(h) for h in hours} for k, hours in plan['exempt'].items()}
    for entry in data.values():
        for stamp, level, raw, code, line in entry.get('events', []):
            local = datetime.fromisoformat(stamp).astimezone(zone)
            if local.date().isoformat() != day:
                continue
            name = plan['aliases'].get(raw, raw)
            for change in changes:
                if raw == change['alias'] and local.strftime('%H:%M:%S') >= change['from_time']:
                    name = change['target']
            covered[name].add(local.hour)
            if level not in plan['levels']:
                continue
            if any(label and label in line for label in plan['ignore']):
                excluded['ignored'] += 1
            elif local.hour in exempt.get(name, ()):
                excluded['exempt'] += 1
            else:
                counts[name] += 1
                incidents.append((local.strftime('%Y-%m-%d %H:%M:%S'), name, code))
    if not covered:
        raise ValueError('No events on requested day, check date and offset')
    for name, hours in sorted(covered.items()):
        start = 0
        for h in sorted(hours | exempt.get(name, set()) | {24}):
            if h - start >= plan['gap_hours']:
                gaps.append(dict(zip(plan['gap_fields'], [name, f'{day} {start:02}:00', f'{day} {h-1:02}:00'], strict=True)))
            start = h + 1
    events = [dict(zip(plan['event_fields'], [name, code, stamp], strict=True))
              for stamp, name, code in sorted(incidents, key=lambda event: event[0])]
    audit = {'excluded': excluded, 'hours_without_records': {
        name: sorted(set(range(24)) - hours) for name, hours in covered.items()}}
    report = dict(plan.get('extra_fields', {}))
    for key, value in zip(plan['fields'], [day, len(events), counts, events, gaps], strict=True):
        if key:
            if key in report:
                raise ValueError('Duplicate output field')
            report[key] = value
    return report, audit
"""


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
        + r"""
import sys
from pathlib import Path
import tempfile
index, report, plan = json.loads(sys.argv[1])
result, audit = aggregate(json.loads(Path(index).read_text()), plan)
dest = Path(report)
if dest.resolve() != dest:
    raise ValueError('Unexpected output link')
dest.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
    draft = Path(tmp) / "report"
    draft.write_text(json.dumps(result, ensure_ascii=False))
    saved = json.loads(draft.read_text())
    if saved != result:
        raise ValueError('Report readback differs')
    previous = Path(tmp) / "previous"
    if dest.is_file():
        previous.write_bytes(dest.read_bytes())
    draft.replace(dest)
    try:
        if json.loads(dest.read_text()) != result:
            raise ValueError('Saved report differs')
    except (ValueError, OSError):
        if previous.exists():
            previous.replace(dest)
        else:
            dest.unlink(missing_ok=True)
        raise
print(json.dumps(dict(saved=saved, audit=audit), ensure_ascii=False))
PY"""
    )
