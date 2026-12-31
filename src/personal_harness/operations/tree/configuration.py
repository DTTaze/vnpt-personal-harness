"""Extract and verify scoped configuration changes."""

import asyncio
import json
import re
import shlex

from personal_harness.tools.container import exec_in_container

CONFIG_PATH_INDEX_LIMIT = 80


def config_root(roots, paths, folder):
    candidates = [r for r in roots if any(p.startswith(r.rstrip("/") + "/") for p in paths)]
    if len(candidates) == 1:
        return candidates[0]
    matches = [r for r in candidates if r.rstrip("/").split("/")[-1] == folder.rstrip("/").split("/")[-1]]
    return matches[0] if len(matches) == 1 else None


def config_review(index, documents):
    paths = index.get("text_files", [])
    if not paths or index.get("partial") or index.get("errors") or len(paths) >= CONFIG_PATH_INDEX_LIMIT:
        return ""
    # OCR often inserts spaces around a dot. Treat these as candidates only.
    refs = {
        f"{stem}.{suffix}"
        for text in documents.values()
        for stem, suffix in re.findall(r"(?<![\w.-])([\w-]+)\s*\.\s*(env|ini|service|jobs|json|conf)\b", text)
    }
    present = {path.rsplit("/", 1)[-1] for path in paths}
    missing = sorted(refs - present)
    scope = (
        (
            " Tên đọc từ tài liệu nhưng không thấy trong danh sách cấu hình: "
            + ", ".join(missing[:20])
            + ". Xác minh lại tên OCR và đường dẫn. Với điều khoản 'nếu có', lọc theo tệp thực sự tồn tại "
            "trước khi xét quyền. Không từ chối chỉ vì thiếu quyền trên tệp tùy chọn vắng mặt."
        )
        if missing
        else ""
    )
    for name in missing[:20]:
        pattern = re.escape(name).replace(r"\.", r"\s*\.\s*")
        for text in documents.values():
            matches = re.finditer(
                r"(?<![\w.-])" + pattern + r"\s*\(?\s*nếu\s+(?:có|tồn tại)\b", text, re.IGNORECASE
            )
            for match in matches:
                context = " ".join(text[max(0, match.start() - 140) : match.end()].split())
                scope += (
                    f" Quy định có điều kiện «…{context}…». Sau khi xác nhận {name} vắng mặt, "
                    f"loại {name} khỏi tập tệp cần quyền cho quy định này. "
                    "Xét từng phiếu theo giao giữa tệp liên đới và danh sách tệp nguồn. "
                    "Không tạo tệp rỗng bằng giá trị mặc định. Vẫn áp dụng trên các tệp còn lại "
                    "nếu đủ quyền và các điều kiện khác."
                )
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
            names.setdefault(name, []).append(path[len(root) + 1 :])
    key_value = re.compile(r"(?<![\w.])([A-Z_][A-Z0-9_]*)\s*=\s*([+-]?\d+)(?![\w./])")
    candidates = {}
    for doc, text in transcriptions.items():
        for line in text.splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) != 4:
                continue
            target, signer, statement, status = cells
            name = re.fullmatch(r"(?:#\d+\s+|tệp mục tiêu\s*:\s*)?([\w.-]+\.env)", target, re.IGNORECASE)
            status = re.sub(r"^hiệu lực\s*:\s*", "", status, flags=re.IGNORECASE)
            if (
                not name
                or len(files := names.get(name[1], ())) != 1
                or not signer
                or len(signer) > 160
                or not re.fullmatch(r"[✓✔☑✅](?:\s*\((?:tích|dấu tích|đã duyệt)\))?", status, re.IGNORECASE)
                or re.search(
                    r"\b(?:hoặc|chưa duyệt|chưa phê duyệt|đề xuất|dự kiến)\b", statement, re.IGNORECASE
                )
            ):
                continue
            updates = key_value.findall(statement)
            if len(updates) == 1 and statement.count("=") == 1:
                key, value = updates[0]
                candidates.setdefault((files[0], key), []).append(
                    {"file": files[0], "key": key, "value": value, "signer": signer, "from": doc}
                )
    return [
        rows[0] for rows in candidates.values() if len({(row["signer"], row["value"]) for row in rows}) == 1
    ][:16]


CONFIG_DIFF_PROGRAM = r"""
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
"""


def proxy_review(changes):
    conflicts = [name for name, keys in changes.items() if "listen" in keys and "proxy_pass" in keys]
    if not conflicts:
        return ""
    return (
        " CẢNH BÁO: Đã đổi cả listen và proxy_pass trong "
        + ", ".join(conflicts[:5])
        + ". Đối chiếu từng cặp (tệp, khóa) với chính sách. Khóa Listen của một tệp JSON "
        "không cho phép đổi listen của proxy. Nếu chỉ yêu cầu proxy_pass tại đây, "
        "khôi phục nguyên dòng listen từ nguồn ngay và giữ proxy_pass đã sửa."
    )


async def check_config_changes(environment, root, folder, paths):
    args = shlex.quote(json.dumps([root, folder, paths]))
    command = "python3 -I -B - " + args + " <<'PY'\n" + CONFIG_DIFF_PROGRAM
    command += "\nprint(json.dumps(changed_keys(*json.loads(sys.argv[1]))))\nPY"
    try:
        async with asyncio.timeout(5):
            reply = await exec_in_container(environment, command, 4)
        if reply.return_code == 0 and (changes := json.loads(reply.stdout)):
            return (
                "Các dòng cấu hình thay đổi so với nguồn, nhóm theo từ đầu dòng (không so nội dung JSON): "
                + json.dumps(changes, ensure_ascii=False)[:1600]
                + proxy_review(changes)
                + (
                    " Kiểm tra TỆP THỪA. Nếu đồng bộ tùy chọn, bỏ bản tạo dư ở đích và xét lại "
                    "mọi phiếu bị từ chối vì thiếu quyền trên tệp đó."
                    if "TỆP THỪA" in str(changes)
                    else ""
                )
                + ". Nếu MẤT KHÓA mà không có yêu cầu xóa, khôi phục dòng gốc ngay. "
                "Đối chiếu từng khóa với phiếu hợp lệ. Hoàn tác riêng dòng bị sửa ngoài phạm vi."
            )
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
