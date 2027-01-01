"""Read back output artifacts in the task container."""

from personal_harness.spreadsheets.programs.validation import WORKBOOK_OUTPUT_SHAPE
from personal_harness.tools.output.programs.json_validation import JSON_OUTPUT_CHECK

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


def package_directory_shape(path, shape):
    if path.is_symlink() or not path.exists():
        return {'status': 'missing_directory'}
    if not path.is_dir():
        return {'status': 'invalid_directory'}

    allowed = shape.get('allowed_filenames')
    files = []
    unexpected = []
    for child in sorted(path.iterdir()):
        if child.is_symlink() or not child.is_file():
            unexpected.append(child.name)
            continue
        files.append(child)
        if allowed is not None and child.name not in allowed:
            unexpected.append(child.name)
    record = {'status': 'ok'}
    if unexpected:
        record.update(status='unexpected_filenames', unexpected_filenames=unexpected[:20],
                      allowed_filenames=sorted(allowed or ()))
    if shape.get('unique_contents'):
        by_hash = {}
        for child in files:
            with child.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            by_hash.setdefault(digest, []).append(child.name)
        duplicates = [names for names in by_hash.values() if len(names) > 1]
        if duplicates:
            if record['status'] == 'ok':
                record['status'] = 'duplicate_contents'
            record['duplicate_contents'] = duplicates[:20]
    return record


results = []
requirements = json.loads(sys.argv[1])
for name in sys.argv[2:]:
    path = Path(name)
    record = {'path': name, 'status': 'ok'}
    shape = requirements.get(name, [])
    try:
        if isinstance(shape, dict) and ('allowed_filenames' in shape or shape.get('unique_contents')):
            record.update(package_directory_shape(path, shape))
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
