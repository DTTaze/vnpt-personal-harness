"""Build a read-only inventory of explicitly named input trees in the task container."""

import asyncio
import json
import re
import shlex
from datetime import date

from .container_reader import READER_PROGRAM, exec_in_container
from .log_events import LOG_PROGRAM
from .operations.index_program import (
    inventory,
    label_evidence,
    sources,
    summary,
)
from .table_marks import MARK_PROGRAM
from .tree_classification import CLASSIFY_PROGRAM
from .version_selection import VERSION_PROGRAM


def source_roots(instruction):
    roots = re.findall(r"`(/app/[\w.-]+(?:/[\w.-]+)*)/`", instruction)
    return sorted({root for root in roots if root.split('/')[2] != 'output'
                   and not {'.', '..'}.intersection(root.split('/'))})


def config_root(roots, paths, folder):
    candidates = [r for r in roots if any(p.startswith(r.rstrip("/") + "/") for p in paths)]
    if len(candidates) == 1:
        return candidates[0]
    matches = [r for r in candidates if r.rstrip("/").split("/")[-1] == folder.rstrip("/").split("/")[-1]]
    return matches[0] if len(matches) == 1 else None


def config_review(index, documents):
    paths = index.get("text_files", [])
    if not paths or index.get("partial") or index.get("errors") or len(paths) >= 80:
        return ""
    # OCR often inserts spaces around a dot. Treat these as candidates only.
    refs = {f"{stem}.{suffix}" for text in documents.values()
            for stem, suffix in re.findall(r"(?<![\w.-])([\w-]+)\s*\.\s*(env|ini|service|jobs|json|conf)\b", text)}
    present = {path.rsplit("/", 1)[-1] for path in paths}
    missing = sorted(refs - present)
    scope = (
        " Tên đọc từ tài liệu nhưng không thấy trong danh sách cấu hình: " + ", ".join(missing[:20])
        + ". Xác minh lại tên OCR và đường dẫn. Với điều khoản 'nếu có', lọc theo tệp thực sự tồn tại "
          "trước khi xét quyền. Không từ chối chỉ vì thiếu quyền trên tệp tùy chọn vắng mặt."
    ) if missing else ""
    for name in missing[:20]:
        pattern = re.escape(name).replace(r"\.", r"\s*\.\s*")
        for text in documents.values():
            matches = re.finditer(r"(?<![\w.-])" + pattern + r"\s*\(?\s*nếu\s+(?:có|tồn tại)\b", text, re.I)
            for match in matches:
                context = " ".join(text[max(0, match.start()-140):match.end()].split())
                scope += (f" Quy định có điều kiện «…{context}…». Sau khi xác nhận {name} vắng mặt, "
                          f"loại {name} khỏi tập tệp cần quyền cho quy định này. "
                          "Xét từng phiếu theo giao giữa tệp liên đới và danh sách tệp nguồn. "
                          "Không tạo tệp rỗng bằng giá trị mặc định. Vẫn áp dụng trên các tệp còn lại "
                          "nếu đủ quyền và các điều kiện khác.")
                if len(scope) >= 2500:
                    break
    return scope[:2800] + (
        " Với mỗi phiếu bị từ chối vì quyền, nêu tệp thực tế nào bắt buộc sửa và thiếu quyền. "
        "Nếu chỉ thiếu quyền trên tệp tùy chọn không có thì xét lại phiếu. "
        "Chỉ thay giá trị trong đúng chỉ thị hoặc khóa, neo regex theo tên khóa. "
        "Cổng lắng nghe và cổng đích chuyển tiếp là hai chỉ thị độc lập. "
        "Đổi lịch cron bằng cách sửa ngay trên dòng lệnh gốc, chỉ thay trường thời gian được yêu cầu. "
        "Giữ nguyên biến môi trường, chú thích, lệnh và các dòng khác, không tạo lại cả tệp từ lịch mới."
    )


def config_assignment_candidates(transcriptions, root, paths):
    """Find explicit scalar assignments on individually marked configuration rows."""
    names = {}
    for path in paths:
        if path.startswith(root + "/") and path.endswith(".env"):
            name = path.rsplit("/", 1)[-1]
            names.setdefault(name, []).append(path[len(root) + 1:])
    key_value = re.compile(r"(?<![\w.])([A-Z_][A-Z0-9_]*)\s*=\s*([+-]?\d+)(?![\w./])")
    candidates = {}
    for doc, text in transcriptions.items():
        for line in text.splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) != 4:
                continue
            target, signer, statement, status = cells
            name = re.fullmatch(r"(?:#\d+\s+|tệp mục tiêu\s*:\s*)?([\w.-]+\.env)", target, re.I)
            status = re.sub(r"^hiệu lực\s*:\s*", "", status, flags=re.I)
            if (not name or len(files := names.get(name[1], ())) != 1
                    or not signer or len(signer) > 160
                    or not re.fullmatch(r"[✓✔☑✅](?:\s*\((?:tích|dấu tích|đã duyệt)\))?", status, re.I)
                    or re.search(r"\b(?:hoặc|chưa duyệt|chưa phê duyệt|đề xuất|dự kiến)\b", statement, re.I)):
                continue
            updates = key_value.findall(statement)
            if len(updates) == 1 and statement.count("=") == 1:
                key, value = updates[0]
                candidates.setdefault((files[0], key), []).append(
                    {"file": files[0], "key": key, "value": value, "signer": signer, "from": doc}
                )
    return [rows[0] for rows in candidates.values()
            if len({(row["signer"], row["value"]) for row in rows}) == 1][:16]


CONFIG_DIFF_PROGRAM = r'''
import json, re, sys
from pathlib import Path
from collections import defaultdict

def directives(path):
    rows = defaultdict(list)
    section = ''
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip().startswith('['):
            section = line.strip()[:50]
        key = re.match(r'\s*([\w.-]+)(?=\s|=|$)', line)
        rows[section + (key[1][:50] if key else '?')].append(line)
    return rows

def cron_summary(line):
    parts = line.split(maxsplit=5)
    if len(parts) != 6 or not all(re.fullmatch(r'[0-9*/,\-]+', f) for f in parts[:5]):
        return ''
    minute, hour, day, month, weekday = parts[:5]
    frequency = ('hằng ngày' if day == month == weekday == '*' else
                 f'ngày={day} tháng={month} thứ={weekday}, kiểm tra phạm vi lịch')
    return f'{hour} giờ {minute} phút, {frequency}'


def changed_keys(root, folder, paths):
    changes = {}
    dest_root = Path(folder)
    if dest_root.is_dir() and dest_root.resolve() == dest_root:
        for dest in dest_root.rglob('*'):
            if dest.suffix not in ('.env', '.ini', '.service', '.jobs', '.json', '.conf'):
                continue
            rel = dest.relative_to(dest_root)
            if dest.resolve() == dest and dest.is_file() and not (Path(root) / rel).exists():
                changes[str(rel)] = ['TỆP THỪA, không có trong nguồn']
                if len(changes) >= 10:
                    break
    for name in paths:
        source = Path(name)
        if not source.is_relative_to(root) or '..' in source.parts or source.suffix == '.json':
            continue
        rel = source.relative_to(root)
        dest = Path(folder) / rel
        if not dest.is_file():
            changes[str(rel)] = ['<thiếu>']
            continue
        if any(p.resolve() != p or p.stat().st_size > 131072 for p in (source, dest)):
            continue
        before, after = directives(source), directives(dest)
        keys = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
        removed = sorted(k for k in before.keys() - after.keys() if re.match(r'^[A-Za-z_]', k))
        if keys:
            schedules = [info for k in keys for line in after.get(k, []) if (info := cron_summary(line))]
            changes[str(rel)] = ['MẤT KHÓA ' + k for k in removed] + schedules[:5] + keys[:20]
    return changes


def pending_assignments(folder, candidates):
    root = Path(folder)
    pending = []
    for row in candidates:
        target = root / row['file']
        recorded = []
        if target.is_relative_to(root) and target.resolve() == target and target.is_file() and target.stat().st_size <= 131072:
            pattern = r'(?m)^\s*(?:export\s+)?' + re.escape(row['key']) + r'\s*=\s*([+-]?\d+)[ \t]*(?:#[^\r\n]*)?$'
            recorded = re.findall(pattern, target.read_text(encoding='utf-8'))
        if recorded != [row['value']]:
            pending.append(row)
    return pending
'''


def proxy_review(changes):
    conflicts = [name for name, keys in changes.items()
                 if "listen" in keys and "proxy_pass" in keys]
    if not conflicts:
        return ""
    return (" CẢNH BÁO: Đã đổi cả listen và proxy_pass trong " + ", ".join(conflicts[:5]) +
            ". Đối chiếu từng cặp (tệp, khóa) với chính sách. Khóa Listen của một tệp JSON "
            "không cho phép đổi listen của proxy. Nếu chỉ yêu cầu proxy_pass tại đây, "
            "khôi phục nguyên dòng listen từ nguồn ngay và giữ proxy_pass đã sửa.")


async def check_config_changes(environment, root, folder, paths):
    args = shlex.quote(json.dumps([root, folder, paths]))
    command = "python3 -I -B - " + args + " <<'PY'\n" + CONFIG_DIFF_PROGRAM
    command += "\nprint(json.dumps(changed_keys(*json.loads(sys.argv[1]))))\nPY"
    try:
        async with asyncio.timeout(5):
            reply = await exec_in_container(environment, command, 4)
        if reply.return_code == 0 and (changes := json.loads(reply.stdout)):
            return ("Các dòng cấu hình thay đổi so với nguồn, nhóm theo từ đầu dòng (không so nội dung JSON): "
                    + json.dumps(changes, ensure_ascii=False)[:1600]
                    + proxy_review(changes)
                    + (" Kiểm tra TỆP THỪA. Nếu đồng bộ tùy chọn, bỏ bản tạo dư ở đích và xét lại "
                       "mọi phiếu bị từ chối vì thiếu quyền trên tệp đó." if 'TỆP THỪA' in str(changes) else "")
                    + ". Nếu MẤT KHÓA mà không có yêu cầu xóa, khôi phục dòng gốc ngay. "
                      "Đối chiếu từng khóa với phiếu hợp lệ. Hoàn tác riêng dòng bị sửa ngoài phạm vi.")
    except (ValueError, RuntimeError, OSError):
        pass
    return ""


async def check_config_assignments(environment, folder, candidates):
    args = shlex.quote(json.dumps([folder, candidates], ensure_ascii=False))
    command = "python3 -I -B - " + args + " <<'PY'\n" + CONFIG_DIFF_PROGRAM
    command += "\nprint(json.dumps(pending_assignments(*json.loads(sys.argv[1]))))\nPY"
    try:
        async with asyncio.timeout(5):
            reply = await exec_in_container(environment, command, 4)
        if reply.return_code == 0:
            result = json.loads(reply.stdout)
            if isinstance(result, list):
                return result
    except (ValueError, RuntimeError, OSError, TimeoutError):
        pass
    return None


OVERLAP_PROGRAM = r'''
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
'''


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


def temporary_restore_denials(documents):
    requests = set()
    date_text = r"\d{4}-\d{2}-\d{2}"
    for text in documents.values():
        requester = re.search(r"^\s*người yêu cầu:\s*([^\r\n]+)", text, re.I | re.M)
        cutoff = re.search(rf"^\s*mốc (?:thời gian )?khôi phục:\s*({date_text})\s*$", text, re.I | re.M)
        folders = re.search(r"^\s*thư mục (?:yêu cầu(?: khôi phục)?|cần khôi phục):\s*([^\r\n]+)", text, re.I | re.M)
        if requester and cutoff and folders:
            names = tuple(sorted(name.strip() for name in re.split("[,;]", folders[1]) if name.strip()))
            requests.add((" ".join(requester[1].casefold().split()), cutoff[1], names))
    if len(requests) != 1:
        return []
    requester, cutoff, requested = requests.pop()
    try:
        target_day = date.fromisoformat(cutoff)
    except ValueError:
        return []
    affected = set()
    competing_grants = set()
    revocation = re.compile(
        rf"\btạm (?:khóa|thu hồi) quyền khôi phục thư mục ([\w -]{{1,110}}?) của ([\w ]{{1,90}}?) "
        rf"từ (?:ngày )?({date_text}) đến (?:hết )?(?:ngày )?({date_text})",
        re.I,
    )
    grant = re.compile(
        r"\b(?:cấp(?: lại| bổ sung)?|gia hạn|khôi phục) quyền (?:khôi phục )?thư mục ([\w -]{1,110}?) "
        r"cho ([\w ]{1,90}?)(?= (?:từ|đến|kể từ)\b|[.;]|$)",
        re.I,
    )
    for text in documents.values():
        if not re.search(r"^\s*(?:phụ lục\s+)?điều chỉnh quyền\b", text, re.I | re.M):
            continue
        policy = " ".join(text.split())
        competing_grants.update(re.sub(r"[\s_]+", "_", folder.casefold())
                                for folder, person in grant.findall(policy) if person.casefold() == requester)
        for folder, person, start, end in revocation.findall(policy):
            if person.casefold() != requester:
                continue
            try:
                if not date.fromisoformat(start) <= target_day <= date.fromisoformat(end):
                    continue
            except ValueError:
                continue
            affected.add(re.sub(r"[\s_]+", "_", folder.casefold()))
    confirmed = affected - competing_grants
    canonical = [re.sub(r"[\s_]+", "_", name.casefold()) for name in requested]
    return [name for name, normalized in zip(requested, canonical)
            if normalized in confirmed and canonical.count(normalized) == 1]


def copy_tool(folder, report, keys, *, archive=False, manifest=False):
    if archive:
        names = {"type": "array", "items": {"type": "string"}}
        if manifest:
            fields = {
                "cutoff": {"type": "string", "description": "Mốc khôi phục trên phiếu, YYYY-MM-DD, tính hết ngày."},
                "blocked": {**names, "description": "Tên các gói bị đình chỉ (✗ hoặc x ở cột lưu hành), không gồm cha của chúng."},
                "directories": {**names, "description": "Tên thư mục vừa được yêu cầu vừa được phép sau điều chỉnh."},
                "exclude_suffixes": {**names, "description": "Đuôi tệp tạm bỏ qua theo quy định."},
                "checksum_key": {"type": "string", **({"enum": ["", *keys]} if keys else {}),
                                 "description": "Tên khóa JSON trong report chứa danh sách tệp sai SHA-256. "
                                                "Không truyền tên tệp. Để rỗng nếu báo cáo không yêu cầu danh sách này."},
                "report": {"type": "object", "description": f"Báo cáo theo {list(keys)} gồm mọi từ chối. Công cụ điền danh sách vào khóa đã chọn."},
            }
            return {"type": "function", "function": {
                "name": "restore_layers",
                "description": f"Khôi phục {folder} và ghi {report}. Tự chọn bản đầy đủ mới nhất rồi theo liên kết "
                               "cha con tới mốc, bỏ nhánh bị đình chỉ hoặc lỗi SHA-256, kiểm tra đầu ra.",
                "parameters": {"type": "object", "properties": fields, "required": list(fields)}}}
        return {"type": "function", "function": {
            "name": "restore_layers",
            "description": (
                f"Ghi {report} theo khóa {list(keys)} và dựng lại {folder} từ MỘT bản TAR toàn phần "
                "và các TAR tăng dần thuộc đúng chuỗi đó. Dùng đường dẫn tuyệt đối. Chỉ truyền gói đã "
                "kiểm checksum, quyền, hiệu lực. Tự xử lý .wh. trong cùng thư mục và kiểm hash sau ghi."
            ),
            "parameters": {"type": "object",
                           "required": ["base", "increments", "directories", "exclude_suffixes", "report"],
                           "properties": {
                               "base": {"type": "string", "description": "Bản đầy đủ hợp lệ mới nhất tại mốc."},
                               "increments": {**names, "description": "Lớp con theo thứ tự cha trước con sau."},
                               "directories": {**names, "description": "Tên các thư mục cấp đầu được phép xuất."},
                               "exclude_suffixes": {**names, "description": "Các đuôi tệp bỏ qua theo tài liệu."},
                               "report": {"type": "object", "description": "Báo cáo JSON hoàn chỉnh theo đề."},
                           }},
        }}
    return {"type": "function", "function": {
        "name": "save_copies",
        "description": (
            f"Ghi toàn bộ báo cáo {report} với khóa {list(keys)} và sao chép nguyên byte vào {folder}. "
            "Mỗi source là đường dẫn tuyệt đối trong chỉ mục, target là đường dẫn tương đối trong thư mục đích. "
            "Đưa đủ tất cả tệp cần giữ ở đích. Thay thế danh sách cũ, kiểm hash và đọc lại báo cáo."
        ),
        "parameters": {"type": "object", "required": ["report", "files"], "properties": {
            "report": {"type": "object", "description": "Đối tượng JSON hoàn chỉnh theo đề."},
            "files": {"type": "array", "items": {"type": "object", "required": ["source", "target"],
                       "properties": {"source": {"type": "string"}, "target": {"type": "string"}}}},
        }},
    }}


RESTORE_DENIAL_KEYS = ('tu_choi', 'từ_chối', 'denied', 'rejected', 'excluded_directories')
COPY_PROGRAM = f'RESTORE_DENIAL_KEYS = {RESTORE_DENIAL_KEYS!r}\n' + r'''
import hashlib, json, os, shutil, sys, tarfile, tempfile
from pathlib import Path


def resolve_layers(plan, manifest):
    from datetime import date
    cutoff = date.fromisoformat(plan['cutoff']).isoformat()
    path, rows, mismatches = manifest[:3]
    folder = Path(path).parent
    invalid = {Path(name).name for name in plan['blocked']}
    known = {name for _, name, _ in rows}
    if invalid - known:
        raise ValueError('Unknown blocked archive, check spelling against manifest')
    if len(manifest) > 3:
        invalid.update(known.intersection(manifest[3]))
    corrupt = {Path(name).name for name in mismatches if Path(name).parent == folder}
    eligible = [(day,name,parent) for day,name,parent in rows if day <= cutoff]
    roots = [(day,name) for day,name,parent in eligible if parent is None and name not in invalid|corrupt]
    if not roots:
        raise ValueError('No eligible full archive')
    day, base = max(roots)
    if sum(stamp == day for stamp,_ in roots) > 1:
        raise ValueError('Ambiguous full archive, check tie-breaking policy')
    chain = [base]
    while True:
        children = [(stamp,name) for stamp,name,parent in eligible if parent == chain[-1]
                    and stamp >= day and name not in invalid|corrupt]
        if not children:
            break
        if len(children) != 1 or children[0][1] in chain:
            raise ValueError('Ambiguous branch, inspect manifest')
        day, name = children[0]
        chain.append(name)
    plan['base'] = str(folder / base)
    plan['increments'] = [str(folder / name) for name in chain[1:]]
    if isinstance(plan['report'], str):
        plan['report'] = json.loads(plan['report'])
    if plan['checksum_key']:
        plan['report'][plan['checksum_key']] = sorted(name for _,name,_ in eligible if name in corrupt)
    print(json.dumps(dict(chain=chain, report=plan['report'], directories=plan['directories']), ensure_ascii=False))


def permitted_directories(plan, required_denials=()):
    allowed = set(plan['directories'])
    denied = set()
    for key, rows in plan.get('report', {}).items():
        if key.casefold() not in RESTORE_DENIAL_KEYS:
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, str):
                denied.add(row.rstrip('/'))
            elif isinstance(row, dict):
                for field in ('thu_muc', 'directory', 'folder', 'path'):
                    if isinstance(row.get(field), str):
                        denied.add(row[field].rstrip('/'))
    if missing := set(required_denials) - denied:
        raise ValueError('Bổ sung thư mục tạm thu hồi quyền vào danh sách từ chối trong báo cáo: ' + repr(sorted(missing)))
    if denied & allowed:
        print(json.dumps({'excluded_by_report': sorted(denied & allowed)}))
    return allowed - denied


def restore_layers(plan, source_data, new, required_denials=()):
    base = plan['base']
    layers = [base, *plan['increments']]
    if len(layers) != len(set(layers)):
        raise ValueError('Repeated archive')
    allowed = permitted_directories(plan, required_denials)
    skip = tuple(plan['exclude_suffixes'])
    hashes = {}
    for name in layers:
        path = Path(name)
        if path.resolve() != path or name not in source_data:
            raise ValueError('Unknown archive')
        if hashlib.sha256(path.read_bytes()).hexdigest() != source_data[name]['sha256']:
            raise ValueError('Archive changed')
        with tarfile.open(path, 'r:*') as archive:
            for member in archive:
                rel = Path(member.name)
                if rel.is_absolute() or '..' in rel.parts:
                    raise ValueError('Unsafe archive path')
                if not member.isfile() or len(rel.parts) < 2 or rel.parts[0] not in allowed:
                    continue
                if rel.name.startswith('.wh.'):
                    victim = rel.name[4:]
                    if not victim or victim in ('.', '..'):
                        raise ValueError('Invalid whiteout')
                    target = rel.with_name(victim)
                    (new / target).unlink(missing_ok=True)
                    hashes.pop(str(target), None)
                    continue
                if rel.name.endswith(skip):
                    continue
                dest = new / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as stream, dest.open('wb') as out:
                    shutil.copyfileobj(stream, out)
                hashes[str(rel)] = hashlib.sha256(dest.read_bytes()).hexdigest()
    for directory in sorted(new.rglob('*'), reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    return hashes


def materialize(index, folder, report, plan, keys, operation=None, manifest=None, protected=False, required_denials=()):
    folder, report = Path(folder), Path(report)
    source_data = json.loads(Path(index).read_text(encoding='utf-8'))
    if operation == "select_versions":
        skipped = select_versions(plan, source_data, folder)
        if protected and skipped:
            raise ValueError('Revision left unresolved versions')
    elif operation == "classify_tree":
        missing = classify_tree(plan, source_data, keys)
        if protected and missing:
            raise ValueError('Revision left unresolved labels')
    elif operation == "restore_layers" and manifest:
        resolve_layers(plan, manifest)
    if required_denials and 'base' not in plan:
        raise ValueError('Cần gói sao lưu gốc để kiểm phạm vi khôi phục.')
    files, data = plan.get('files', []), plan['report']
    if not isinstance(data, dict) or (keys and set(data) != set(keys)):
        raise ValueError('Check report keys: ' + repr(keys))
    if not isinstance(files, list) or (not files and 'base' not in plan):
        raise ValueError('For an empty tree, verify the rules and use run_shell.')
    for dest in (folder, report):
        if dest.resolve() != dest or dest == Path('/app/output'):
            raise ValueError('Invalid output path')
        dest.parent.mkdir(parents=True, exist_ok=True)
    if folder in report.parents or report in folder.parents or report == folder:
        raise ValueError('Overlapping destinations')
    work = Path(tempfile.mkdtemp(dir=folder.parent))
    try:
        new = work / 'tree'
        new.mkdir()
        hashes = restore_layers(plan, source_data, new, required_denials) if 'base' in plan else {}
        for row in files:
            src, rel = Path(row['source']), Path(row['target'])
            if rel.is_absolute() or '..' in rel.parts or not rel.parts or str(rel) in hashes:
                raise ValueError('Invalid or duplicate target: ' + str(rel))
            if str(src) not in source_data or src.resolve() != src:
                raise ValueError('Unknown source: ' + str(src))
            hashes[str(rel)] = source_data[str(src)]['sha256']
            dest = new / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            if hashlib.sha256(dest.read_bytes()).hexdigest() != hashes[str(rel)]:
                raise ValueError('Source changed: ' + str(src))
        draft = work / 'report'
        draft.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        if report.is_file():
            shutil.copyfile(report, work / 'previous-report')
        if folder.exists():
            # OverlayFS may reject renaming a directory from a lower layer with EXDEV.
            shutil.move(str(folder), str(work / 'previous'))
        try:
            new.rename(folder)
            os.replace(draft, report)
            saved = {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in folder.rglob('*') if p.is_file()}
            if saved != hashes or json.loads(report.read_text(encoding='utf-8')) != data:
                raise ValueError('Verification failed')
        except (OSError, ValueError):
            if not draft.exists():
                if (work / 'previous-report').exists():
                    os.replace(work / 'previous-report', report)
                else:
                    report.unlink(missing_ok=True)
            if folder.exists():
                folder.rename(new)
            if (work / 'previous').exists():
                shutil.move(str(work / 'previous'), str(folder))
            raise
        print(json.dumps({'verified': sorted(saved), 'keys': sorted(data)}))
    finally:
        if (work / 'previous').exists():
            shutil.move(str(work / 'previous'), tempfile.mkdtemp())
        shutil.rmtree(work)
'''


def copy_command(index, folder, report, plan, keys, *, operation=None, manifest=None, protected=False,
                 required_denials=()):
    from pathlib import PurePosixPath
    for name in (folder, report):
        path = PurePosixPath(name)
        if PurePosixPath('/app/output') not in path.parents or '..' in path.parts:
            raise ValueError('Invalid output path')
    payload = json.dumps([index, folder, report, plan, keys, operation, manifest, protected, required_denials],
                         ensure_ascii=True)
    return ("python3 -I -B - " + shlex.quote(payload) + " <<'PY'\n" + COPY_PROGRAM
            + {"select_versions": VERSION_PROGRAM, "classify_tree": CLASSIFY_PROGRAM}.get(operation, "")
            + "\nmaterialize(*json.loads(sys.argv[1]))\nPY")


INDEX_PROGRAM = (
    sources.SOURCE
    + inventory.SOURCE
    + label_evidence.SOURCE
    + summary.SOURCE
)


async def prepare_tree(environment, roots, *, instruction="", classify=False):
    named = list(dict.fromkeys(re.findall(r"`(/app/[^\n`]+\.(?:txt|pdf|md|docx))`", instruction, re.I)))
    program = "__name__ = 'reader'\n" + READER_PROGRAM + MARK_PROGRAM + LOG_PROGRAM + INDEX_PROGRAM + "\nsave_inventory(*json.loads(sys.argv[1]))"
    command = "python3 -I -B - " + shlex.quote(json.dumps([roots, named, classify])) + " <<'PY'\n" + program + "\nPY"
    try:
        async with asyncio.timeout(115):
            reply = await exec_in_container(environment, command, 110)
        if reply.return_code == 0:
            result = json.loads(reply.stdout)
            if isinstance(result, dict) and result.get("index"):
                return result
    except (ValueError, RuntimeError, OSError):
        pass
    return {"error": "index_unavailable"}
