"""Infer archive timelines from complete, unambiguous manifest tables."""

SOURCE = r"""
import csv
import io
from datetime import datetime
from itertools import islice
from pathlib import Path

ARCHIVE_SUFFIXES = ('.tar.gz', '.tgz', '.tar')
MAX_MANIFEST_ROWS = 250
MAX_MANIFEST_COLUMNS = 32
UNKNOWN_ARCHIVE_PARENT = '?'


def archive_timeline(data):
    tables = {}
    for path, entry in data.items():
        text = entry.get('text')
        if not path.lower().endswith(('.csv', '.tsv')) or not text or entry.get('error'):
            continue
        if rows := _archive_manifest_rows(path, text, data):
            tables[path] = rows
    return tables


def _archive_manifest_rows(path, text, indexed_files):
    columns = _archive_manifest_columns(text)
    folder = Path(path).parent
    filenames = [
        values for values in columns.values()
        if all(value.lower().endswith(ARCHIVE_SUFFIXES) and str(folder / value) in indexed_files for value in values)
    ]
    if len(filenames) != 1:
        return None
    (files,) = filenames
    if len(set(files)) != len(files):
        return None

    relations = [
        (ids, references)
        for ids in columns.values() if all(ids) and len(set(ids)) == len(ids)
        for references in columns.values() if '' in references and set(ids).intersection(references)
    ]
    dates = _archive_date_columns(columns)
    if len(relations) != 1 or len(dates) != 1:
        return None
    ((ids, references),) = relations
    (days,) = dates
    by_id = dict(zip(ids, files))
    return sorted([
        [day, file, by_id.get(reference, UNKNOWN_ARCHIVE_PARENT) if reference else None]
        for day, file, reference in zip(days, files, references)
    ], reverse=True)


def _archive_manifest_columns(text):
    separator = max(',;\t', key=text.splitlines()[0].count)
    try:
        reader = csv.DictReader(io.StringIO(text), delimiter=separator)
        fields = reader.fieldnames
        if not fields or len(fields) > MAX_MANIFEST_COLUMNS or len(set(fields)) != len(fields):
            return {}
        rows = list(islice(reader, MAX_MANIFEST_ROWS + 1))
    except csv.Error:
        return {}
    if not 2 <= len(rows) <= MAX_MANIFEST_ROWS:
        return {}
    if any(None in row or None in row.values() for row in rows):
        return {}
    return {field: [row[field].strip() for row in rows] for field in fields}


def _archive_date_columns(columns):
    dates = []
    for values in columns.values():
        for date_format in ('%Y-%m-%d', '%d/%m/%Y'):
            try:
                dates.append([datetime.strptime(value, date_format).date().isoformat() for value in values])
            except ValueError:
                continue
    return dates
"""
