"""Track the declared package and the catalog used to verify its outputs."""

import re
from dataclasses import dataclass, field

from .requirements import package_report_code_fields

_UNIQUE_PACKAGE_CONTENTS = re.compile(
    r"\b(?:bản|tệp)\s+trùng\s+nội dung[^.\n]{0,100}\bchỉ\s+(?:nộp|sao chép|giữ)\s+một\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PackageOutput:
    path: str
    report_code_fields: dict[str, list[str]] = field(default_factory=dict)
    unique_contents: bool = False
    catalog: set[tuple[str, str]] = field(default_factory=set)

    @classmethod
    def from_instruction(cls, path: str, instruction: str, json_outputs: tuple[str, ...]) -> "PackageOutput":
        reports = {
            report: fields for report in json_outputs if (fields := package_report_code_fields(instruction, report))
        }
        return cls(path, report_code_fields=reports, unique_contents=bool(_UNIQUE_PACKAGE_CONTENTS.search(instruction)))

    @property
    def check_path(self) -> str | None:
        return self.path if self.catalog or self.unique_contents else None

    def remember_catalog(self, catalog: dict[str, str]) -> bool:
        count = len(self.catalog)
        self.catalog.update(catalog.items())
        return len(self.catalog) != count

    def review_requirements(self, declared: dict) -> dict:
        if not self.report_code_fields and self.check_path is None:
            return declared

        checks = {**declared, **self._report_requirements(declared)}
        if self.check_path is not None:
            directory: dict[str, object] = {"unique_contents": True} if self.unique_contents else {}
            if self.catalog:
                directory["allowed_filenames"] = sorted({name for _, name in self.catalog})
            checks[self.path] = directory
        return checks

    def _report_requirements(self, declared: dict) -> dict:
        codes = sorted({code for code, _ in self.catalog})
        return {
            report: {"root_keys": keys, "catalog_fields": fields, "catalog_codes": codes}
            for report, fields in self.report_code_fields.items()
            if isinstance(keys := declared.get(report), (list, tuple)) and set(fields) <= set(keys)
        }
