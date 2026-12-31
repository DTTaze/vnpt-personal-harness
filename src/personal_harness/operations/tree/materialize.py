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
from personal_harness.operations.tree.publication import COPY_PROGRAM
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
