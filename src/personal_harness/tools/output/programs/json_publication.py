"""Read strict JSON and atomically publish verified files in the task container."""

STRICT_JSON_READER = """
import json
import math


def read_report_json(data):
    def unique_members(pairs):
        members = {}
        for key, value in pairs:
            if key in members:
                raise ValueError(f'Phát hiện trùng khóa JSON {key!r}.')
            members[key] = value
        return members

    def finite_number(raw):
        number = float(raw)
        if not math.isfinite(number):
            raise ValueError(f'Số JSON phải hữu hạn. Đã nhận {raw}.')
        return number

    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique_members,
                      parse_constant=finite_number, parse_float=finite_number)
"""


JSON_REPORT_WRITER = """
from pathlib import Path
from tempfile import TemporaryDirectory


def publish_json_report(path, report):
    content = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    serialized = (content + '\\n').encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        staged.write_bytes(serialized)
        saved = staged.read_bytes()
        if saved != serialized:
            raise OSError('Đọc lại tệp JSON tạm không khớp dữ liệu vừa ghi.')
        read_report_json(saved)
        staged.replace(path)
    return content
"""

JSON_REPORT_PUBLICATION = STRICT_JSON_READER + JSON_REPORT_WRITER
