"""Write reviewed copies, archive restores, and their reports."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from personal_harness.operations.tree.classification import CLASSIFY_PROGRAM
from personal_harness.operations.tree.version_selection import VERSION_PROGRAM

if TYPE_CHECKING:
    from personal_harness.operations.skills import VerifiedPlan


def temporary_restore_denials(documents):
    requests = set()
    date_text = r"\d{4}-\d{2}-\d{2}"
    for text in documents.values():
        requester = re.search(r"^\s*người yêu cầu:\s*([^\r\n]+)", text, re.IGNORECASE | re.MULTILINE)
        cutoff = re.search(
            rf"^\s*mốc (?:thời gian )?khôi phục:\s*({date_text})\s*$", text, re.IGNORECASE | re.MULTILINE
        )
        folders = re.search(
            r"^\s*thư mục (?:yêu cầu(?: khôi phục)?|cần khôi phục):\s*([^\r\n]+)",
            text,
            re.IGNORECASE | re.MULTILINE,
        )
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
        re.IGNORECASE,
    )
    grant = re.compile(
        r"\b(?:cấp(?: lại| bổ sung)?|gia hạn|khôi phục) quyền (?:khôi phục )?thư mục ([\w -]{1,110}?) "
        r"cho ([\w ]{1,90}?)(?= (?:từ|đến|kể từ)\b|[.;]|$)",
        re.IGNORECASE,
    )
    for text in documents.values():
        if not re.search(r"^\s*(?:phụ lục\s+)?điều chỉnh quyền\b", text, re.IGNORECASE | re.MULTILINE):
            continue
        policy = " ".join(text.split())
        competing_grants.update(
            re.sub(r"[\s_]+", "_", folder.casefold())
            for folder, person in grant.findall(policy)
            if person.casefold() == requester
        )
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
    return [
        name
        for name, normalized in zip(requested, canonical)
        if normalized in confirmed and canonical.count(normalized) == 1
    ]


def copy_tool(folder, report, keys, *, archive=False, manifest=False):
    if archive:
        names = {"type": "array", "items": {"type": "string"}}
        if manifest:
            fields = {
                "cutoff": {
                    "type": "string",
                    "description": "Mốc khôi phục trên phiếu, YYYY-MM-DD, tính hết ngày.",
                },
                "blocked": {
                    **names,
                    "description": "Tên các gói bị đình chỉ (✗ hoặc x ở cột lưu hành), không gồm cha của chúng.",
                },
                "directories": {
                    **names,
                    "description": "Tên thư mục vừa được yêu cầu vừa được phép sau điều chỉnh.",
                },
                "exclude_suffixes": {**names, "description": "Đuôi tệp tạm bỏ qua theo quy định."},
                "checksum_key": {
                    "type": "string",
                    **({"enum": ["", *keys]} if keys else {}),
                    "description": "Tên khóa JSON trong report chứa danh sách tệp sai SHA-256. "
                    "Không truyền tên tệp. Để rỗng nếu báo cáo không yêu cầu danh sách này.",
                },
                "report": {
                    "type": "object",
                    "description": f"Báo cáo theo {list(keys)} gồm mọi từ chối. Công cụ điền danh sách vào khóa đã chọn.",
                },
            }
            return {
                "type": "function",
                "function": {
                    "name": "restore_layers",
                    "description": f"Khôi phục {folder} và ghi {report}. Tự chọn bản đầy đủ mới nhất rồi theo liên kết "
                    "cha con tới mốc, bỏ nhánh bị đình chỉ hoặc lỗi SHA-256, kiểm tra đầu ra.",
                    "parameters": {"type": "object", "properties": fields, "required": list(fields)},
                },
            }
        return {
            "type": "function",
            "function": {
                "name": "restore_layers",
                "description": (
                    f"Ghi {report} theo khóa {list(keys)} và dựng lại {folder} từ MỘT bản TAR toàn phần "
                    "và các TAR tăng dần thuộc đúng chuỗi đó. Dùng đường dẫn tuyệt đối. Chỉ truyền gói đã "
                    "kiểm checksum, quyền, hiệu lực. Tự xử lý .wh. trong cùng thư mục và kiểm hash sau ghi."
                ),
                "parameters": {
                    "type": "object",
                    "required": ["base", "increments", "directories", "exclude_suffixes", "report"],
                    "properties": {
                        "base": {"type": "string", "description": "Bản đầy đủ hợp lệ mới nhất tại mốc."},
                        "increments": {**names, "description": "Lớp con theo thứ tự cha trước con sau."},
                        "directories": {**names, "description": "Tên các thư mục cấp đầu được phép xuất."},
                        "exclude_suffixes": {**names, "description": "Các đuôi tệp bỏ qua theo tài liệu."},
                        "report": {"type": "object", "description": "Báo cáo JSON hoàn chỉnh theo đề."},
                    },
                },
            },
        }
    return {
        "type": "function",
        "function": {
            "name": "save_copies",
            "description": (
                f"Ghi toàn bộ báo cáo {report} với khóa {list(keys)} và sao chép nguyên byte vào {folder}. "
                "Mỗi source là đường dẫn tuyệt đối trong chỉ mục, target là đường dẫn tương đối trong thư mục đích. "
                "Đưa đủ tất cả tệp cần giữ ở đích. Thay thế danh sách cũ, kiểm hash và đọc lại báo cáo."
            ),
            "parameters": {
                "type": "object",
                "required": ["report", "files"],
                "properties": {
                    "report": {"type": "object", "description": "Đối tượng JSON hoàn chỉnh theo đề."},
                    "files": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["source", "target"],
                            "properties": {"source": {"type": "string"}, "target": {"type": "string"}},
                        },
                    },
                },
            },
        },
    }


RESTORE_DENIAL_KEYS = ("tu_choi", "từ_chối", "denied", "rejected", "excluded_directories")


COPY_PROGRAM = (
    f"RESTORE_DENIAL_KEYS = {RESTORE_DENIAL_KEYS!r}\n"
    + r"""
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
"""
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TreeDestination:
    folder: str
    report: str
    report_keys: Sequence[str]

    def __post_init__(self) -> None:
        output_root = PurePosixPath("/app/output")
        for name in (self.folder, self.report):
            path = PurePosixPath(name)
            if output_root not in path.parents or ".." in path.parts:
                raise ValueError("Invalid output path")


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexedTree:
    index_path: str
    archive_manifest: list | None = None
    denied_directories: Sequence[str] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TreeWritePlan:
    arguments: dict
    operation: str | None = None
    revision_of: VerifiedPlan | None = None


def copy_command(destination: TreeDestination, source: IndexedTree, plan: TreeWritePlan) -> str:
    program = {"select_versions": VERSION_PROGRAM, "classify_tree": CLASSIFY_PROGRAM}.get(plan.operation, "")
    payload = json.dumps(
        [
            source.index_path,
            destination.folder,
            destination.report,
            plan.arguments,
            destination.report_keys,
            plan.operation,
            source.archive_manifest,
            plan.revision_of is not None,
            source.denied_directories,
        ],
        ensure_ascii=True,
    )
    return (
        "python3 -I -B - "
        + shlex.quote(payload)
        + " <<'PY'\n"
        + COPY_PROGRAM
        + program
        + "\nmaterialize(*json.loads(sys.argv[1]))\nPY"
    )
