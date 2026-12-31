"""Resolve archive manifests and access decisions from indexed task sources."""

import re
from dataclasses import dataclass
from datetime import date

RESTORE_DENIAL_KEYS = ("tu_choi", "từ_chối", "denied", "rejected", "excluded_directories")


@dataclass(frozen=True, slots=True)
class ArchiveManifest:
    table_path: str
    rows: list
    checksum_mismatches: list[str]
    holds: dict

    def container_arguments(self) -> list:
        return [self.table_path, self.rows, self.checksum_mismatches, list(self.holds)]


def observed_archive_manifest(inventory: dict, documents: dict[str, str]) -> ArchiveManifest | None:
    tables = inventory.get("archive_timeline", {})
    if len(tables) != 1 or inventory.get("partial"):
        return None
    table_path, rows = next(iter(tables.items()))
    holds = {}
    if any(
        re.search(r"\b[dđ][iì]nh ch[ỉi]\s+lưu hành\b", text, re.IGNORECASE) for text in documents.values()
    ):
        names = {row[1] for row in rows}
        holds = {
            name: sources for name, sources in inventory.get("archive_holds", {}).items() if name in names
        }
    return ArchiveManifest(table_path, rows, inventory.get("sha256_mismatch", []), holds)


def temporary_restore_denials(documents: dict[str, str]) -> list[str]:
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
