"""Extract output destinations and validation requirements from task instructions."""

import json
import re
from pathlib import PurePosixPath

# Only concrete file paths in the task's output directory are checked automatically.
OUTPUT_PATH = re.compile(r"`(/app/output/[^`\r\n]+)`|(/app/output/[^\s`'\"<>|,;()]+)")


PACKAGE_PATH = re.compile(r"`(/app/output/[^`<>\r\n]+/)<[^`<>\r\n]+>`")


PACKAGE_HEADER = re.compile(
    r"\btên\s+(?:tệp|file)\s+(?:nộp\s+)?bắt buộc\b|\brequired\s+(?:file\s+name|filename)\b",
    re.I,
)


PACKAGE_ROW = re.compile(
    r"^[ \t]*([A-Z0-9][A-Z0-9_.-]{1,30})[ \t]{2,}.*?[ \t]{2,}([^\s/\\]+\.[a-zA-Z0-9]{2,5})[ \t]*$"
)


KEY_LIST = re.compile(
    r"(?:\bkhóa|\bkeys?)\s*\(\s*(`[^`\r\n]+`(?:\s*,\s*`[^`\r\n]+`)+)\s*\)",
    re.IGNORECASE,
)


JSON_FENCE = re.compile(
    r"^[ \t]*```json[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*\r?$",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)


JSON_TEMPLATE_VALUE = r'"(?:\\.|[^"\\])*"|<[^<>\r\n]+>|\b(?:null|true|false)\b'


JSON_TEMPLATE_TOKEN = re.compile(
    rf"(?P<value>{JSON_TEMPLATE_VALUE})(?P<choices>(?:[ \t]*\|[ \t]*(?:{JSON_TEMPLATE_VALUE}))+)?"
    r"|(?P<ellipsis>,\s*\.\.\.(?=\s*[}\]]))"
)


WORKBOOK_EDIT_RANGES = {
    "type": "array",
    "minItems": 1,
    "maxItems": 16,
    "description": "Vùng được đề cho sửa của workbook nguồn. Dùng tên sheet nguyên văn và địa chỉ ô hoặc vùng A1 hữu hạn.",
    "items": {
        "type": "object",
        "required": ["sheet", "cells"],
        "additionalProperties": False,
        "properties": {
            "sheet": {"type": "string", "minLength": 1, "maxLength": 31},
            "cells": {"type": "string", "minLength": 2, "maxLength": 26},
        },
    },
}


WORKBOOK_RANGE = re.compile(
    r"\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}(?::\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})?", re.I
)


def output_paths(instruction):
    files = []
    for match in OUTPUT_PATH.finditer(instruction):
        quoted, bare = match.groups()
        name = quoted or bare.rstrip(".?!:")
        if name.endswith("/") or any(char in name for char in "*?[]{}\\`\x00"):
            continue
        path = PurePosixPath(name)
        if path.suffix and ".." not in path.parts:
            files.append(str(path))
    return list(dict.fromkeys(files))


def output_directories(instruction):
    """Only explicit, quoted destinations, including relative path templates."""
    directories = []
    for name in re.findall(r"`(/app/output/[^`\r\n]+)`", instruction):
        prefix, marker, _ = name.partition("/<")
        if not marker and not prefix.endswith("/"):
            continue
        path = PurePosixPath(prefix)
        if (
            len(path.parts) > 3
            and ".." not in path.parts
            and not re.search(r"[<>*?{}\[\]\\\x00]", prefix)
        ):
            directories.append(str(path) + "/")
    return list(dict.fromkeys(directories))


def package_output_path(instruction):
    paths = {
        str(PurePosixPath(match[1]))
        for match in PACKAGE_PATH.finditer(instruction)
        if not set(PurePosixPath(match[1]).parts) & {"..", "."}
    }
    return paths.pop() if len(paths) == 1 else None


def document_package_catalog(result):
    if result.get("format") != "pdf" or result.get("ocr"):
        return {}
    if result.get("page", 1) != 1 or result.get("next_page") or result.get("next_line"):
        return {}
    lines = result.get("lines", [])
    for index, line in enumerate(lines):
        if PACKAGE_HEADER.search(line):
            rows = (
                PACKAGE_ROW.fullmatch(candidate)
                for candidate in lines[index + 1 : index + 65]
            )
            catalog = {match[1]: match[2] for match in rows if match}
            return catalog if len(catalog) >= 2 else {}
    return {}


def package_report_code_fields(instruction, path):
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(
            r"\r?\n[ \t]*\r?\n", instruction[: match.start()].rstrip()
        )[-1]
        if path in preceding:
            return re.findall(
                r'"([\w]+)"\s*:\s*\[\s*"<mã(?: loại)?>"\s*(?:,\s*\.\.\.)?\s*\]',
                match[1],
                flags=re.I,
            )
    return []


def template_entry_types(template, fields, *, with_sibling_fields=False):
    enums = {}
    dates = {}
    integers = []
    arrays = (
        [field for field, value in fields.items() if isinstance(value, list)]
        if with_sibling_fields
        else []
    )
    for field, example in fields.items():
        if with_sibling_fields and type(example) is int:
            integers.append(field)
            continue
        start = re.search(rf'"{re.escape(field)}"\s*:\s*', template)
        if start is None:
            continue
        token = JSON_TEMPLATE_TOKEN.match(template, start.end())
        if token is None:
            continue
        value = token["value"]
        if (
            with_sibling_fields
            and value.startswith("<")
            and not token["choices"]
            and re.search(r"\bsố(?:\s+đồng)?\s+nguyên\b", value, re.I)
        ):
            integers.append(field)
            continue
        try:
            options = [
                json.loads(value) for value in re.findall(JSON_TEMPLATE_VALUE, token[0])
            ]
        except ValueError:
            continue
        if "YYYY-MM-DD" in options and all(
            value is None or value == "YYYY-MM-DD" for value in options
        ):
            dates[field] = None in options
        elif token["choices"] and (
            not with_sibling_fields
            or not any(
                isinstance(option, str) and ("..." in option or option.startswith("<"))
                for option in options
            )
        ):
            enums[field] = options
    return {
        name: values
        for name, values in (
            ("entry_enums", enums),
            ("entry_dates", dates),
            ("entry_integers", integers),
            ("entry_lists", arrays),
        )
        if values
    }


def dynamic_record_requirement(schema, template):
    maps = [(None, schema)] if len(schema) == 1 else []
    maps.extend(
        (name, value)
        for name, value in schema.items()
        if "..." not in name and isinstance(value, dict) and len(value) == 1
    )
    candidates = []
    for container, entries in maps:
        key, example = next(iter(entries.items()))
        marker = re.fullmatch(r"([A-Z][A-Z0-9_-]*-)\.\.\.", key)
        if (
            not marker
            or not isinstance(example, dict)
            or not example
            or not all(re.fullmatch(r"[a-zA-Z_]\w*", field) for field in example)
        ):
            continue
        types = template_entry_types(
            template, example, with_sibling_fields=len(schema) > 1
        )
        requirement = {"key_prefix": marker[1], "entry_fields": list(example), **types}
        if container is not None:
            requirement["container_key"] = container
            if len(schema) > 1:
                requirement["root_keys"] = list(schema)
                requirement["root_lists"] = [
                    name for name, value in schema.items() if isinstance(value, list)
                ]
        candidates.append(requirement)
    return candidates[0] if len(candidates) == 1 else None


def json_output_requirements(
    instruction, outputs, *, allow_examples=False, dynamic_maps=False
):
    """Recognize an explicit key list or an adjacent fenced JSON template."""
    requirements = {}
    for paragraph in re.split(r"\r?\n\s*\r?\n", instruction):
        paths = [path for path in outputs if path in paragraph]
        matches = KEY_LIST.findall(paragraph)
        if len(paths) == len(matches) == 1:
            requirements[paths[0]] = tuple(re.findall(r"`([^`]+)`", matches[0]))
    for match in JSON_FENCE.finditer(instruction):
        preceding = re.split(
            r"\r?\n[ \t]*\r?\n", instruction[: match.start()].rstrip()
        )[-1]
        paths = [path for path in outputs if path in preceding]
        if len(paths) != 1 or paths[0] in requirements:
            continue

        def json_token(token):
            if token["ellipsis"]:
                if not (allow_examples or dynamic_maps) and output_directories(
                    instruction
                ):
                    return token[0]
                return ""
            return (
                "null"
                if token["choices"] or token["value"].startswith("<")
                else token["value"]
            )

        template = JSON_TEMPLATE_TOKEN.sub(json_token, match[1])
        if allow_examples:
            # Ignore collection continuation and alternative string values outside quoted text.
            template = re.sub(
                r'"(?:\\.|[^"\\])*"|,\s*\.\.\.(?=\s*[\]}])|\|\s*"(?:\\.|[^"\\])*"',
                lambda m: m[0] if m[0].startswith('"') else "",
                template,
            )
        try:
            schema = json.loads(template)
        except ValueError:
            continue
        if not isinstance(schema, dict) or not schema:
            continue
        if dynamic_maps and (
            requirement := dynamic_record_requirement(schema, match[1])
        ):
            requirements[paths[0]] = requirement
            continue
        if all("..." not in key and not key.startswith("<") for key in schema):
            requirements[paths[0]] = tuple(schema)
    return requirements


def declared_workbook_edit_ranges(instruction):
    if not re.search(
        r"\b(?:không\s+(?:được\s+)?(?:đổi|sửa|thay đổi)\s+(?:ô nào khác|các ô khác)"
        r"|do not (?:change|edit) (?:any )?other cells)\b",
        instruction,
        re.I,
    ):
        return []
    sheets = list(
        dict.fromkeys(
            re.findall(r"\b(?:sheet|trang tính)\s+`([^`\r\n]+)`", instruction, re.I)
        )
    )
    cells = list(
        dict.fromkeys(
            re.findall(
                rf"^[ \t]*(?:[-*][ \t]+)?(?:điền|cập nhật|fill|update)\s+(?:vùng\s+)?`?({WORKBOOK_RANGE.pattern})"
                r"`?(?=[\s:.,;]|$)",
                instruction,
                re.I | re.M,
            )
        )
    )
    if len(sheets) == 1 and cells:
        return [{"sheet": sheets[0], "cells": area.upper()} for area in cells]
    tables = re.findall(
        r"\b(?:bảng|table)\s+(?:ở|trong|in|on)\s+(?:sheet|trang tính)\s+`([^`\r\n]+)`"
        r"\s*\([^()\r\n]{0,100}?\bdữ liệu\s+(?:ở|từ)\s+dòng\s+(\d+)\s+(?:tới|đến)\s+(\d+)\)",
        instruction,
        re.I,
    )
    columns = re.findall(
        r"^[ \t]*(?:[-*][ \t]+)?(?:ở|tại|trong)\s+cột\s+`?([A-Z]{1,3})`?\b[^\r\n]{0,120}\b(?:ghi|điền)\b",
        instruction,
        re.I | re.M,
    )
    if len(tables) == len(columns) == 1:
        sheet, first, last = tables[0]
        column = columns[0].upper()
        area = f"{column}{first}:{column}{last}"
        if WORKBOOK_RANGE.fullmatch(area) and int(first) <= int(last):
            return [{"sheet": sheet, "cells": area}]
    return []


def workbook_output_requirements(instruction, outputs, sources):
    same_sheets = bool(
        re.search(
            r"\b(?:không|do not)\s+(?:được\s+)?(?:thêm|add)\s+(?:sheet|trang tính)\b",
            instruction,
            re.I,
        )
    )
    protected = re.findall(
        r"\b(?:không\s+(?:đổi|sửa)|giữ nguyên)\s+(?:sheet|trang tính)\s+`([^`\r\n]+)`"
        r"|\b(?:sheet|trang tính)\s+`([^`\r\n]+)`\s+(?:giữ nguyên|không đổi)",
        instruction,
        re.I,
    )
    if not (same_sheets or protected):
        return {}
    edits = declared_workbook_edit_ranges(instruction) if same_sheets else []
    closing = re.search(r"\bchốt\s+sổ\s+ngày\s+(\d{1,2})\b", instruction, re.I)
    interval = re.search(
        r"\btừ\s+ngày\s+(\d{1,2})\s+của\s+tháng\s+(?:liền\s+)?trước\s+"
        r"(?:đến|tới)\s+hết\s+ngày\s+(\d{1,2})\b",
        instruction,
        re.I,
    )
    closing_day = int(closing[1]) if closing else 0
    monthly_closing = (
        1 <= closing_day <= 28
        and interval
        and tuple(map(int, interval.groups()))
        == (
            closing_day + 1,
            closing_day,
        )
    )
    journal_rows = None
    if monthly_closing and len(edits) == 1:
        ranges = re.findall(
            r"(?im)^\s*(?:[-*][ \t]+)?(?:\*\*)?(?:nhật ký|sổ nhật ký|journal)\b[^\r\n]{0,65}?"
            r"(?:tiêu đề (?:ở )?dòng|header (?:at |on )?row)\s+(\d{1,7})\b[^\r\n]{0,1000}?"
            r"\b(?:dòng|rows?)\s+(\d{1,7})\s+(?:tới|đến|through|to)\s+(\d{1,7})\b",
            instruction,
        )
        if len(ranges) == 1:
            header, first, last = map(int, ranges[0])
            if 0 < header < first <= last <= 1048576 and last - first < 50000:
                journal_rows = [first, last]
    requirements = {}
    for output in outputs:
        matches = [
            source
            for source in sources
            if PurePosixPath(source).name.casefold()
            == PurePosixPath(output).name.casefold()
        ]
        if len(matches) == 1:
            requirements[output] = {
                "workbook_source": matches[0],
                "same_sheets": same_sheets,
                "protected_sheets": list(
                    dict.fromkeys(left or right for left, right in protected)
                ),
            }
            if edits:
                requirements[output].update(
                    workbook_edit_ranges=edits, workbook_edit_ranges_explicit=True
                )
            if monthly_closing:
                requirements[output]["workbook_monthly_closing_day"] = closing_day
                if journal_rows:
                    requirements[output]["workbook_journal_rows"] = journal_rows
                if re.search(
                    r"\b(?:ghi chú|chứng từ)\b[^\r\n.]{0,160}\bchi hộ\b[^\r\n.]{0,160}\bkhông cộng\b",
                    instruction,
                    re.I,
                ) and re.search(
                    r"\bkhông phải chi hộ\b[^\r\n.]{0,60}\b(?:vẫn cộng|vẫn tính|được cộng)\b",
                    instruction,
                    re.I,
                ):
                    requirements[output]["workbook_excludes_proxy_payments"] = True
    return requirements
