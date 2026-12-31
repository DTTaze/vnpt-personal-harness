"""Run output validation and return evidence about generated artifacts."""

import json
import shlex

from ..container_reader import exec_in_container
from .json_program import JSON_OUTPUT_CHECK
from ...spreadsheets.container_program import WORKBOOK_OUTPUT_SHAPE

CHECK_OUTPUTS = (
    JSON_OUTPUT_CHECK
    + WORKBOOK_OUTPUT_SHAPE
    + """
import csv
import hashlib


def csv_shape(path):
    try:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = csv.reader(stream, strict=True)
            header = next(rows, None)
            if not header:
                return {'status': 'empty_file'}
            for number, row in enumerate(rows, 2):
                if len(row) != len(header):
                    return {'status': 'csv_column_count', 'row': number,
                            'expected_columns': len(header), 'actual_columns': len(row)}
    except (csv.Error, UnicodeDecodeError):
        return {'status': 'invalid_csv'}
    return {'status': 'ok'}


results = []
requirements = json.loads(sys.argv[1])
for name in sys.argv[2:]:
    path = Path(name)
    record = {'path': name, 'status': 'ok'}
    shape = requirements.get(name, [])
    try:
        if isinstance(shape, dict) and ('allowed_filenames' in shape or shape.get('unique_contents')):
            if path.exists() and not path.is_dir():
                record['status'] = 'invalid_directory'
            elif path.is_dir():
                allowed = shape.get('allowed_filenames')
                children = sorted(path.iterdir())
                unexpected = [child.name for child in children if not child.is_file() or child.is_symlink()
                              or allowed is not None and child.name not in allowed]
                if unexpected:
                    record.update(status='unexpected_filenames', unexpected_filenames=unexpected[:20],
                                  allowed_filenames=sorted(allowed or ()))
                if shape.get('unique_contents'):
                    by_hash = {}
                    for child in children:
                        if child.is_file() and not child.is_symlink():
                            with child.open('rb') as stream:
                                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                            by_hash.setdefault(digest, []).append(child.name)
                    duplicates = [names for names in by_hash.values() if len(names) > 1]
                    if duplicates:
                        if record['status'] == 'ok':
                            record['status'] = 'duplicate_contents'
                        record['duplicate_contents'] = duplicates[:20]
        elif name.endswith('/'):
            if path.is_symlink() or not path.is_dir():
                record['status'] = 'missing_directory'
            elif not any(path.iterdir()):
                record['status'] = 'empty_directory'
            elif (path / path.name).is_dir() and all(item.name == path.name for item in path.iterdir()):
                record['status'] = 'possible_repeated_directory'
        elif not path.is_file():
            record['status'] = 'missing_file'
        elif path.suffix.lower() == '.json':
            with path.open(encoding='utf-8-sig') as stream:
                record.update(output_shape(json.load(stream), shape))
        elif isinstance(shape, dict) and 'workbook_source' in shape:
            record.update(workbook_shape(path, shape))
        elif isinstance(shape, dict) and shape.get('standard_csv'):
            record.update(csv_shape(path))
        else:
            with path.open('rb') as stream:
                if not stream.read(1):
                    record['status'] = 'empty_file'
    except ValueError:
        record['status'] = 'invalid_json'
    except OSError:
        record['status'] = 'unreadable_file'
    results.append(record)
print(json.dumps(results, ensure_ascii=False))
"""
)


async def check_outputs(environment, paths, requirements=None):
    try:
        command = shlex.join(
            [
                "python3",
                "-X",
                "utf8",
                "-c",
                CHECK_OUTPUTS,
                json.dumps(requirements or {}),
                *paths,
            ]
        )
        result = await exec_in_container(environment, command, 8)
        if result.return_code == 0:
            return json.loads(result.stdout)
    except (TimeoutError, ValueError):
        pass
    return [{"path": path, "status": "check_unavailable"} for path in paths]
