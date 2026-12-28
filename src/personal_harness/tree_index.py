"""Build a read-only inventory of explicitly named input trees in the task container."""

import asyncio
import json
import re
import shlex

from .container_reader import READER_PROGRAM, exec_in_container
from .version_selection import VERSION_PROGRAM
from .tree_classification import CLASSIFY_PROGRAM
from .table_marks import MARK_PROGRAM
from .log_events import LOG_PROGRAM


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


COPY_PROGRAM = r'''
import hashlib, json, os, shutil, sys, tarfile, tempfile
from pathlib import Path


def resolve_layers(plan, manifest):
    from datetime import date
    cutoff = date.fromisoformat(plan['cutoff']).isoformat()
    path, rows, mismatches = manifest
    folder = Path(path).parent
    invalid = {Path(name).name for name in plan['blocked']}
    if invalid.difference(name for _,name,_ in rows):
        raise ValueError('Unknown blocked archive, check spelling against manifest')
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


def permitted_directories(plan):
    allowed = set(plan['directories'])
    denied = set()
    for key, rows in plan.get('report', {}).items():
        if key.casefold() not in {'tu_choi', 'từ_chối', 'denied', 'rejected', 'excluded_directories'}:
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
    if denied & allowed:
        print(json.dumps({'excluded_by_report': sorted(denied & allowed)}))
    return allowed - denied


def restore_layers(plan, source_data, new):
    base = plan['base']
    layers = [base, *plan['increments']]
    if len(layers) != len(set(layers)):
        raise ValueError('Repeated archive')
    allowed = permitted_directories(plan)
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


def materialize(index, folder, report, plan, keys, operation=None, manifest=None, protected=False):
    folder, report = Path(folder), Path(report)
    source_data = json.loads(Path(index).read_text(encoding='utf-8'))
    if operation == "select_versions":
        skipped = select_versions(plan, source_data)
        if protected and skipped:
            raise ValueError('Revision left unresolved versions')
    elif operation == "classify_tree":
        missing = classify_tree(plan, source_data)
        if protected and missing:
            raise ValueError('Revision left unresolved labels')
    elif operation == "restore_layers" and manifest:
        resolve_layers(plan, manifest)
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
        hashes = restore_layers(plan, source_data, new) if 'base' in plan else {}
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


def copy_command(index, folder, report, plan, keys, *, operation=None, manifest=None, protected=False):
    from pathlib import PurePosixPath
    for name in (folder, report):
        path = PurePosixPath(name)
        if PurePosixPath('/app/output') not in path.parents or '..' in path.parts:
            raise ValueError('Invalid output path')
    payload = json.dumps([index, folder, report, plan, keys, operation, manifest, protected], ensure_ascii=True)
    return ("python3 -I -B - " + shlex.quote(payload) + " <<'PY'\n" + COPY_PROGRAM
            + {"select_versions": VERSION_PROGRAM, "classify_tree": CLASSIFY_PROGRAM}.get(operation, "")
            + "\nmaterialize(*json.loads(sys.argv[1]))\nPY")


INDEX_PROGRAM = r'''
import hashlib
import gzip
import tarfile
from datetime import date
from concurrent.futures import ThreadPoolExecutor


def labelled_dates(text):
    # Preserve the local context of each date, without choosing a business rule.
    flat = ' '.join(unicodedata.normalize('NFC', text).split())
    pattern = r'(?<!\d)(\d{1,2})(?:\s*[/.-]\s*|\s+th[aá]ng\s+)(\d{1,2})(?:\s*[/.-]\s*|\s+n[aă]m\s+)(\d{4})(?!\d)'
    values = []
    for match in re.finditer(pattern, flat, re.I):
        day, month, year = map(int, match.groups())
        try:
            value = date(year, month, day).isoformat()
        except ValueError:
            continue
        values.append({'before': flat[max(0, match.start()-55):match.start()].strip(), 'iso': value})
        if len(values) >= 32:
            break
    return values


def extract(path):
    suffix = path.suffix.lower()
    if suffix == '.docx':
        return '\n'.join(read_docx(path))
    if suffix in ('.xlsx', '.xlsm'):
        workbook = open_excel(path, False)
        try:
            rows = []
            for sheet in workbook:
                rows.append('[' + sheet.title + ']')
                for row in sheet.values:
                    rows.append('\t'.join('' if v is None else str(v) for v in row))
                    if len(rows) > 4000:
                        return '\n'.join(rows) + '\n[truncated]'
            return '\n'.join(rows)
        finally:
            workbook.close()
    if path.name.endswith(('.tar.gz', '.tgz', '.tar')):
        with tarfile.open(path, 'r:*') as archive:
            return '\n'.join(member.name for member in archive if member.isfile())
    if suffix == '.gz' or '.log' in path.suffixes:
        with (gzip.open(path, 'rb') if suffix == '.gz' else path.open('rb')) as stream:
            return stream.read(80001).decode('utf-8-sig')
    if suffix == '.pdf':
        text = execute(['pdftotext', '-layout', str(path), '-'])
        return text.removesuffix('\f')
    if suffix in IMAGE_FORMATS:
        return ''
    if suffix in ('.txt', '.csv', '.tsv', '.md', '.ini', '.conf', '.env', '.service', '.jobs', '.json'):
        return path.read_text(encoding='utf-8-sig')
    return None


def table_bounds(rows, width):
    """Find sets of horizontal rules, ignoring isolated page borders."""
    rule = re.compile(rb'[\x00-\xcd]{%d,}' % max(40, width // 6))
    lines = []
    for y, row in enumerate(rows):
        if rule.search(row) and (not lines or y > lines[-1] + 4):
            lines.append(y)
    if len(lines) >= 3:
        return max(0, lines[0] - 50), min(len(rows), lines[-1] + 12)


def table_preview(path):
    raw = subprocess.run(['convert', str(path), '-resize', '760x520', '-depth', '8', 'pgm:-'],
                         timeout=4, capture_output=True, check=True).stdout
    header = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', raw)
    if not header:
        return None
    width, height = map(int, header.groups())
    pixels = raw[header.end():]
    if len(pixels) != width * height:
        return None
    rows = [pixels[y:y + width] for y in range(0, len(pixels), width)]
    bounds = table_bounds(rows, width)
    if bounds:
        return [row.ljust(760, b'\xff') for row in rows[slice(*bounds)]]


def make_sheets(previews):
    sheets, refs, rows = [], [], []
    capacity = min(2050, max(1550, sum(len(image) + 5 for _, _, image in previews) // 4 + 180))
    def flush():
        if not rows:
            return
        with tempfile.NamedTemporaryFile(dir=TEMP_DIR, suffix='.png', delete=False) as target:
            destination = target.name
        execute(['convert', 'pgm:-', destination],
                stdin=b'P5\n760 %d\n255\n' % len(rows) + b''.join(rows))
        sheets.append({'path': destination, 'top_to_bottom': refs.copy()})
        rows.clear()
        refs.clear()
    for name, number, preview in previews:
        if len(rows) + len(preview) + 5 > capacity:
            flush()
        if len(sheets) >= 10:
            break
        rows.extend([b'\x55' * 760] * 5)
        rows.extend(preview)
        refs.append([name, number])
    flush()
    return sheets


def inventory(roots, deadline, classify=False):
    entries, unique, scans, previews = {}, {}, [], []
    for root in map(Path, roots):
        if root.name.casefold() in PRIVATE_PARTS or root.is_symlink() or not root.is_dir():
            continue
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d.casefold() not in PRIVATE_PARTS)
            for name in sorted(files):
                if len(entries) >= 250 or time.monotonic() >= deadline:
                    return entries, True, []
                path = Path(folder) / name
                if path.is_symlink() or name.casefold() in PRIVATE_PARTS:
                    continue
                entry = entries[str(path)] = {}
                try:
                    path = safe_path(path)
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    if digest in unique:
                        entries[str(path)] = unique[digest]
                        continue
                    unique[digest] = entry
                    entry['sha256'] = digest
                    text = extract(path)
                    if text is None:
                        entry['error'] = 'binary or unindexed format'
                        continue
                    entry['text'] = text[:80000]
                    if len(text) > 80000:
                        entry['error'] = 'truncated'
                    if path.suffix.lower() in IMAGE_FORMATS or path.suffix.lower() == '.pdf':
                        for number, page in enumerate(entry['text'].split('\f'), 1):
                            if not page.strip():
                                scans.append((path, entry, number))
                except Exception as exc:
                    entry['error'] = type(exc).__name__

    if scans:
        try:
            ensure_ocr('vie+eng')
        except Exception:
            for _, entry, _ in scans:
                entry['error'] = 'OCR unavailable'
            return entries, False, []

        def recognize(item):
            path, record, number = item
            if time.monotonic() >= deadline:
                return '', None
            try:
                with tempfile.TemporaryDirectory(dir=TEMP_DIR) as tmp:
                    if not classify and path.suffix.lower() in IMAGE_FORMATS and shutil.which('convert'):
                        try:
                            matrix = read_matrix(path)
                            if matrix:
                                record['matrix'] = matrix
                        except (OSError, ValueError, subprocess.SubprocessError):
                            pass
                    if path.suffix.lower() == '.pdf':
                        path = render_pdf_page(path, number, Path(tmp) / 'p')
                    elif shutil.which('convert'):
                        enlarged = Path(tmp) / 'large.png'
                        try:
                            execute(['convert', str(path), '-resize', '1750x1750<', str(enlarged)], timeout=4)
                            path = enlarged
                        except (OSError, ReadError, subprocess.TimeoutExpired):
                            pass
                    text = execute(['tesseract', str(path), 'stdout', '-l', 'vie+eng'], timeout=8).strip()
                    if classify and time.monotonic() < deadline:
                        try:
                            marks = read_marked_rows(path)
                            if marks:
                                record.setdefault('marks', {})[str(number)] = marks
                        except (OSError, ReadError, ValueError, subprocess.SubprocessError):
                            pass
                    try:
                        return text, table_preview(path)
                    except Exception:
                        return text, None
            except Exception:
                return '', None

        with ThreadPoolExecutor(max_workers=3) as pool:
            for (path, entry, number), (text, preview) in zip(scans, pool.map(recognize, scans)):
                if preview and len(previews) < 80:
                    previews.append((str(path), number, preview))
                pages = entry['text'].split('\f')
                pages[number - 1] = text.replace('\f', '\n')
                entry['text'] = '\f'.join(pages)
                entry.setdefault('ocr_pages', []).append(number)
                if not text:
                    entry['error'] = 'unreadable scan'
    try:
        sheets = make_sheets(previews)
    except Exception:
        sheets = []
    return entries, False, sheets


def checksum_discrepancies(data):
    """Compare unambiguous manifest rows with sibling files. Leave policy to the agent."""
    mismatches = []
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')):
            continue
        for line in entry.get('text', '').splitlines():
            fields = [s.strip().strip('"') for s in re.split(r'[,;\t]', line)]
            digests = [s.lower() for s in fields if re.fullmatch('[a-fA-F0-9]{64}', s)]
            if len(digests) != 1:
                continue
            paths = [str(Path(name).parent / field) for field in fields if field]
            hits = [path for path in paths if path != name and data.get(path, {}).get('sha256')]
            if len(hits) == 1 and digests[0] != data[hits[0]]['sha256']:
                mismatches.append(hits[0])
    return sorted(set(mismatches))


def archive_timeline(data):
    """Infer a self-referencing ID column from manifest values, without assuming column names."""
    from datetime import datetime
    tables = {}
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')) or not entry.get('text'):
            continue
        text = entry['text']
        sep = max(',;\t', key=text.splitlines()[0].count)
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=sep)
            rows = list(reader)
        except csv.Error:
            continue
        if not 2 <= len(rows) <= 250 or len(reader.fieldnames or []) > 32:
            continue
        columns = {key: [(r.get(key) or '').strip() for r in rows] for key in reader.fieldnames}
        filenames = [k for k, vals in columns.items()
                     if all(f.endswith(('.tar.gz','.tgz','.tar')) and str(Path(name).parent/f) in data for f in vals)]
        if len(filenames) != 1:
            continue
        relations = [(key,parent) for key, ids in columns.items() if all(ids) and len(set(ids)) == len(rows)
                     for parent, refs in columns.items() if '' in refs and set(ids).intersection(refs)]
        if len(relations) != 1:
            continue
        dates = []
        for vals in columns.values():
            for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
                try:
                    dates.append([datetime.strptime(v, fmt).date().isoformat() for v in vals])
                except ValueError:
                    continue
        if len(dates) != 1:
            continue
        key, parent = relations[0]
        files = columns[filenames[0]]
        by_id = dict(zip(columns[key], files))
        tables[name] = sorted([[day, file, by_id.get(ref, '?') if ref else None]
                               for day, file, ref in zip(dates[0], files, columns[parent])], reverse=True)
    return tables


def related_tables(data):
    """Show candidate joins across different schemas without assigning business meaning."""
    tables = {}
    for name, entry in data.items():
        if not name.lower().endswith(('.csv', '.tsv')) or not entry.get('text'):
            continue
        text = entry['text']
        sep = max(',;\t', key=text.splitlines()[0].count)
        try:
            reader = csv.DictReader(io.StringIO(text), delimiter=sep)
            fields = set(reader.fieldnames or ())
            if 2 <= len(fields) <= 60:
                tables[name] = fields, list(reader)[:2000]
        except csv.Error:
            continue
    matches = []
    for name, (fields, rows) in tables.items():
        for ref, (other, lookup) in tables.items():
            common = sorted(fields & other)
            if len(common) < 2 or fields == other or len(rows) > len(lookup):
                continue
            def key(row):
                return tuple((row.get(field) or '').strip() for field in common)
            by_key = {}
            for row in lookup:
                if all(key(row)):
                    by_key.setdefault(key(row), []).append(row)
            candidates = [{'row': row, 'matches': by_key.get(key(row), [])[:25]} for row in rows[:100]]
            if any(row['matches'] for row in candidates):
                data[name].setdefault('joins', {})[ref] = candidates
                matches.append([name, ref, common])
                if len(matches) >= 40:
                    return matches
    return matches


def document_context(data, named, limit=8000):
    context = {}
    parents = {Path(path).parent for path in named}
    companions = [name for name in data if Path(name).parent in parents and name not in named
                  and Path(name).suffix.lower() in ('.pdf', '.csv', '.txt') and not data[name].get('ocr_pages')]
    if len(companions) <= 5:
        named = [*named, *companions]
    for path in named:
        text = data.get(path, {}).get('text', '')
        if text and limit > 0:
            text = re.sub(r'[ \t]{3,}', '  ', text.strip())
            context[path] = text[:limit] + (' [truncated]' if len(text) > limit else '')
            limit -= len(text)
    return context


def prefix_ranges(data, named):
    """Find explicit numeric prefix intervals in labelled rule descriptions."""
    pattern = (r'^[ \t*-]*\x60([\w.-]+)\x60\s*:[^\n]{0,180}?\b(\d{1,2})\s+(?:chữ số|digits)\b'
               r'[^\n]{0,180}?(?:bắt đầu|đầu số|tiền tố|prefix|starting)[^\n]{0,60}?'
               r'\x60?(\d+)\x60?\s+(?:đến|to|through)\s+\x60?(\d+)\b')
    return [(label, int(size), lo, hi) for path in named
            for label, size, lo, hi in re.findall(pattern, data.get(path, {}).get('text',''), re.M | re.I)
            if len(lo) == len(hi) and len(lo) <= int(size) and lo <= hi]


def exemption_values(data, named):
    """Only use separate exemption lists, not examples in a general rule document."""
    refs = {Path(path).parent for path in named}
    values = set()
    for name, row in data.items():
        path = Path(name)
        if path.parent not in refs or not re.search(
            r'(?:list|table|b[aả]ng|danh[ _-]s[aá]ch)[ _-].*(?:exempt|exclu|lo[aạ]i[ _-]tr[uừ]|mi[eễ]n[ _-]tr[uừ])',
            path.stem, re.I
        ):
            continue
        for token in re.findall(r'(?<!\w)(?:[A-Za-z]|\+)?\d(?:[ .-]?\d){6,17}(?!\w)', row.get('text', '')):
            values.add(re.sub(r'[ .-]', '', token))
    return values


def number_evidence(text, ranges=(), exemptions=()):
    def expand(match):
        digits = re.sub(r'\D', '', match.group())
        hits = [f'{label}? {lo}<={digits[:len(lo)]}<={hi}' for label,size,lo,hi in ranges
                  if not match.group()[0].isalpha() and len(digits) == size and lo <= digits[:len(lo)] <= hi]
        if re.sub(r'[ .-]', '', match.group()) in exemptions:
            hits.append('trùng bảng miễn trừ')
        note = ', ' + ', '.join(hits) if hits else ''
        return match.group() + ' [' + str(len(digits)) + ' digits: ' + digits + note + ']'
    return re.sub(r'(?<!\w)(?:[A-Za-z]|\+)?\d(?:[ .-]?\d){6,17}(?!\w)', expand, text)


def compact_numbers(text):
    # Normalize inside fields only. A tab/newline can separate unrelated values.
    return re.sub(r'(?<!\w)\+?\d(?:[ .-]?\d){6,17}(?!\w)',
                  lambda m: re.sub(r'[ .-]', '', m.group()), text)


def classification_evidence(data, named, limit=16000):
    # Preserve table headers and alignment while keeping repeated dictionary keys out of the prompt.
    refs = {Path(path).parent for path in named}
    ranges = prefix_ranges(data, named)
    exemptions = exemption_values(data, named)
    result = {}
    for path, entry in data.items():
        if entry.get('marks'):
            text = json.dumps({page: [[flag, number_evidence(value, ranges, exemptions)] for flag, value in rows]
                               for page, rows in entry['marks'].items()}, ensure_ascii=False)
            if limit > 0:
                result[path] = text[:limit]
                limit -= len(text)
            continue
        if Path(path).parent in refs or not entry.get('text'):
            continue
        text = entry['text'][:900]
        if not entry.get('joins') and not entry.get('ocr_pages'):
            entry['compact_text'] = compact_numbers(entry['text'])
        if entry.get('ocr_pages'):
            text = '\n'.join(line for line in entry['text'].splitlines()
                             if sum(c.isdigit() for c in line) >= 5)[:450]
        if not entry.get('joins'):
            text = number_evidence(text, ranges, exemptions)
        for table, rows in entry.get('joins', {}).items():
            candidates = list({tuple(m.items()): m for r in rows for m in r['matches']}.values())
            if candidates:
                text += '\n' + Path(table).name + ':\n' + '|'.join(candidates[0])
                text += ''.join('\n' + '|'.join(str(v) for v in m.values()) for m in candidates)
        if limit <= 0:
            break
        result[path] = text[:limit]
        limit -= len(text)
    return result


def save_inventory(roots, named, classify):
    os.environ['OMP_THREAD_LIMIT'] = '1'
    data, partial, sheets = inventory(roots, time.monotonic() + 80, classify)
    joins = related_tables(data)
    logs = index_events(data)
    archive_count = sum(n.lower().endswith(('.tar.gz','.tgz','.tar')) for n in data)
    archives = archive_timeline(data) if archive_count else {}
    if logs:
        # Policies may be referenced by basename inside a named directory.
        named += [name for name in data if name.endswith('.pdf') and name not in named
                  and not data[name].get('events') and len(data[name].get('text', '')) > 900]
    for entry in data.values():
        if 'text' in entry and 'dates' not in entry:
            entry['dates'] = labelled_dates(entry['text'])
    evidence = classification_evidence(data, named) if classify else {}
    with tempfile.NamedTemporaryFile('w', dir=TEMP_DIR, suffix='.json', delete=False, encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False)
    groups = {}
    for name, entry in data.items():
        if 'sha256' in entry:
            groups.setdefault(entry['sha256'], []).append(name)
    duplicates = [names for names in groups.values() if len(names) > 1]
    with tempfile.NamedTemporaryFile('w', dir=TEMP_DIR, suffix='.json', delete=False, encoding='utf-8') as summary:
        json.dump(dict(duplicates=duplicates, sheets=sheets, joins=joins,
                       sha256_mismatch=checksum_discrepancies(data)), summary, ensure_ascii=False)
    print(json.dumps(dict(index=stream.name, summary=summary.name, count=len(data), partial=partial, sheets=sheets,
                          joins=joins, logs=logs, archive_timeline=archives, archives=archive_count,
                          dated_groups=sum(bool(row.get('dates')) for row in data.values()) > 1,
                          text_files=[p for p, row in data.items() if p.endswith(('.env','.ini','.service','.jobs','.json','.conf'))][:80],
                          matrices={k: v['matrix'] for k,v in data.items() if v.get('matrix')},
                          documents=document_context(data, named),
                          evidence=evidence,
                          sha256_mismatch=checksum_discrepancies(data)[:40],
                          duplicates=duplicates[:12],
                          errors=[name for name, row in data.items() if 'error' in row][:20],
                          scans=sum(len(row.get('ocr_pages', [])) for row in data.values()))))
'''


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
