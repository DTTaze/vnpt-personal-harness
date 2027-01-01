"""Publish document CSV files after reading the staged rows back."""

import json
import shlex

CSV_PUBLICATION = """
import csv
from pathlib import Path
from tempfile import TemporaryDirectory


def publish_verified_csv(path, rows, *, encoding='utf-8', previous=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent, prefix='.harness-csv-') as directory:
        staged = Path(directory) / path.name
        with staged.open('w', encoding=encoding, newline='') as stream:
            csv.writer(stream).writerows(rows)
        with staged.open(encoding=encoding, newline='') as stream:
            if list(csv.reader(stream, strict=True)) != rows:
                raise ValueError('Đọc lại CSV không khớp.')
        if previous is not None and path.read_bytes() != previous:
            raise ValueError('CSV đã thay đổi trong lúc đối chiếu. Đọc lại trước khi sửa.')
        staged.replace(path)
"""


RECEIPT_FIELD_WRITER = CSV_PUBLICATION + """
import io
import json
import sys
from codecs import BOM_UTF8


def corrected_receipts(rows, field, values):
    fields = next(rows, [])
    if (field not in {'nguoi_nop', 'ly_do'} or len(set(fields)) != len(fields)
            or not {'so_phieu', field} <= set(fields)):
        raise ValueError('Thiếu cột số phiếu hoặc cột cần đối chiếu trong CSV.')
    number_index, value_index = fields.index('so_phieu'), fields.index(field)
    updated = [fields]
    seen = set()
    for row in rows:
        if not row:
            continue
        if len(row) != len(fields):
            raise ValueError('CSV có dòng thiếu hoặc thừa ô.')
        number = row[number_index]
        if number in values:
            if number in seen:
                raise ValueError('Cần đúng một dòng CSV cho mỗi số phiếu được đọc lại.')
            row[value_index] = values[number]
            seen.add(number)
        updated.append(row)
    if seen != values.keys():
        raise ValueError('Cần đúng một dòng CSV cho mỗi số phiếu được đọc lại.')
    return updated


path = Path(sys.argv[1])
field = sys.argv[2]
values = json.loads(sys.argv[3])
previous = path.read_bytes()
encoding = 'utf-8-sig' if previous.startswith(BOM_UTF8) else 'utf-8'
with io.StringIO(previous.decode(encoding), newline='') as stream:
    rows = corrected_receipts(csv.reader(stream, strict=True), field, values)
publish_verified_csv(path, rows, encoding=encoding, previous=previous)
"""


def purchase_table_command(output: str, rows: list[tuple[str, str, int]]) -> str:
    program = (
        CSV_PUBLICATION
        + f"\nrows = {rows!r}\n"
        + f"publish_verified_csv(Path({output!r}), [[code, name, str(amount)] for code, name, amount in rows])\n"
    )
    return shlex.join(["python3", "-X", "utf8", "-c", program])


def receipt_field_update_command(output: str, field: str, values: dict[str, str]) -> str:
    return shlex.join([
        "python3", "-X", "utf8", "-c", RECEIPT_FIELD_WRITER, output, field,
        json.dumps(values, ensure_ascii=False),
    ])
