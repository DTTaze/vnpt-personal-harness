"""Turn observed log policies into a scoped daily report request."""

import json
import shlex
from pathlib import PurePosixPath

from .log_plan import LogPlanError, validate_log_plan
from .log_programs import LOG_PROGRAM, LOG_REPORT_PROGRAM


def log_tool(keys, level=None):
    strings = {"type": "array", "items": {"type": "string"}}
    props = {
        "date": {"type": "string", "description": "Ngày báo cáo YYYY-MM-DD theo giờ đích."},
        "offset": {"type": "string", "description": "Độ lệch UTC đích dạng ±HH:MM."},
        "aliases": {
            "type": "object",
            "description": "Tên phụ → tên chuẩn ở đầu ngày, theo tất cả bảng có hiệu lực.",
        },
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {k: {"type": "string"} for k in ("alias", "target", "from_time")},
                "required": ["alias", "target", "from_time"],
            },
            "description": "Chỉ bàn giao đã duyệt trong ngày, from_time là HH:MM:SS ở giờ đích. Không có dùng [].",
        },
        "exempt": {
            "type": "object",
            "description": "Tên chuẩn → list giờ nguyên 0..23 sau mọi gia hạn và hủy. "
            "Các giờ này miễn cả lỗi và khoảng trống.",
        },
        "levels": {**strings, "description": "Mức độ log cần đếm theo chính sách, không phải tên dịch vụ."},
        "ignore": {
            **strings,
            "description": "Chuỗi con nguyên văn trong thông điệp phải loại khi đếm lỗi, giữ cả ngoặc.",
        },
        "gap_hours": {"type": "integer", "minimum": 1, "description": "Số giờ trống liên tiếp tối thiểu."},
        "fields": {
            **strings,
            "minItems": 5,
            "maxItems": 5,
            "description": f"Vị trí ngày, tổng, theo nhóm, sự cố, khoảng trống từ {list(keys)}. "
            "Dùng chuỗi rỗng tại vị trí đề không yêu cầu.",
        },
        "event_fields": {**strings, "description": "3 khóa của sự cố theo thứ tự dịch vụ, mã, thời điểm."},
        "gap_fields": {
            **strings,
            "description": "3 khóa theo thứ tự dịch vụ, giờ trống đầu, giờ trống cuối (tính cả hai).",
        },
    }
    required = list(props)
    props["extra_fields"] = {
        "type": "object",
        "description": "Chỉ các trường bổ sung được đề yêu cầu, có căn cứ.",
    }
    if level:
        props["levels"].update(items={"type": "string", "enum": [level]}, minItems=1, maxItems=1)
    return {
        "type": "function",
        "function": {
            "name": "summarize_logs",
            "description": "Tổng hợp ngày từ toàn bộ log đã parse, mỗi bản ghi đúng mức tính một lần. "
            "Mọi mức đều tính hoạt động. Tự ghi và kiểm JSON. Không cần script.",
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


def log_command(index, report, plan, keys):
    path = PurePosixPath(report)
    if PurePosixPath("/app/output") not in path.parents or ".." in path.parts:
        raise LogPlanError("report", "Dùng đường dẫn báo cáo đã khai báo trong /app/output.")
    validated = validate_log_plan(plan, keys)
    try:
        payload = shlex.quote(json.dumps([index, report, validated], allow_nan=False))
    except ValueError as error:
        raise LogPlanError("arguments", "Dùng các giá trị biểu diễn được bằng JSON hợp lệ.") from error
    return (
        "python3 -I -B - "
        + payload
        + " <<'PY'\n"
        + LOG_PROGRAM
        + LOG_REPORT_PROGRAM
        + "\nprint(json.dumps(save_log_report(*json.loads(sys.argv[1])), ensure_ascii=False))\nPY"
    )
