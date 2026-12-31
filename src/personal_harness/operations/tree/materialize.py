"""Write reviewed copies, archive restores, and their reports."""

from __future__ import annotations

import json
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from personal_harness.operations.tree.archive_manifest import ArchiveManifest
from personal_harness.operations.tree.classification import CLASSIFY_PROGRAM
from personal_harness.operations.tree.restore_program import SOURCE as RESTORE_SOURCE
from personal_harness.operations.tree.version_selection import VERSION_PROGRAM

if TYPE_CHECKING:
    from personal_harness.operations.skills import VerifiedPlan


def copy_tool(folder: str, report: str, keys: Sequence[str]) -> dict:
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


def restore_layers_tool(folder: str, report: str, keys: Sequence[str]) -> dict:
    names = {"type": "array", "items": {"type": "string"}}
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


def restore_manifest_tool(folder: str, report: str, keys: Sequence[str]) -> dict:
    names = {"type": "array", "items": {"type": "string"}}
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


COPY_PROGRAM = (
    RESTORE_SOURCE
    + r"""
import hashlib, json, os, shutil, sys, tempfile
from pathlib import Path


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
    archive_manifest: ArchiveManifest | None = None
    denied_directories: Sequence[str] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TreeWritePlan:
    arguments: dict
    operation: str | None = None
    revision_of: VerifiedPlan | None = None


def copy_command(destination: TreeDestination, source: IndexedTree, plan: TreeWritePlan) -> str:
    program = {"select_versions": VERSION_PROGRAM, "classify_tree": CLASSIFY_PROGRAM}.get(plan.operation, "")
    manifest = source.archive_manifest
    payload = json.dumps(
        [
            source.index_path,
            destination.folder,
            destination.report,
            plan.arguments,
            destination.report_keys,
            plan.operation,
            manifest.container_arguments() if manifest is not None else None,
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
