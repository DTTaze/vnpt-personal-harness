"""Validate and normalize the model's plan before running a log report."""

from __future__ import annotations

import re
from collections.abc import Collection
from datetime import date, datetime, time


class LogPlanError(ValueError):
    def __init__(self, field: str, instruction: str):
        self.field = field
        super().__init__(f"{field}: {instruction}")

    def observation(self) -> dict:
        return {"ok": False, "error": "invalid_log_plan", "field": self.field, "message": str(self)}


def validate_log_plan(plan: dict, keys: Collection[str]) -> dict:
    _validate_report_fields(plan, keys)
    _validate_report_date(plan.get("date"))
    _validate_utc_offset(plan.get("offset"))

    for field in ("levels", "ignore"):
        if not _string_list(plan.get(field)):
            raise LogPlanError(field, "Dùng danh sách chuỗi theo quy tắc đã đọc.")
    aliases = plan.get("aliases")
    if not isinstance(aliases, dict) or any(
        not _service_name(source) or not _service_name(target) for source, target in aliases.items()
    ):
        raise LogPlanError("aliases", "Ánh xạ từng tên phụ sang một tên dịch vụ chuẩn.")
    gap_hours = plan.get("gap_hours")
    if type(gap_hours) is not int or gap_hours < 1:
        raise LogPlanError("gap_hours", "Dùng số nguyên dương cho số giờ trống liên tiếp tối thiểu.")
    return {
        **plan,
        "changes": _handover_rows(plan.get("changes")),
        "exempt": _exempt_hours(plan.get("exempt")),
    }


def _validate_report_fields(plan: dict, keys: Collection[str]) -> None:
    fields = plan.get("fields")
    if not _string_list(fields) or len(fields) != 5 or not any(fields):
        raise LogPlanError("fields", "Khai báo năm vị trí trong báo cáo, dùng chuỗi rỗng ở vị trí bỏ qua.")
    extras = plan.get("extra_fields", {})
    if not isinstance(extras, dict):
        raise LogPlanError("extra_fields", "Dùng một đối tượng JSON cho các trường bổ sung.")

    names = [key for key in fields if key] + list(extras)
    if len(names) != len(set(names)) or (keys and set(names) != set(keys)):
        raise LogPlanError("fields", "Dùng đúng bộ khóa đầu ra đã yêu cầu và tránh trùng tên.")
    for position, field in ((3, "event_fields"), (4, "gap_fields")):
        row_keys = plan.get(field)
        if not _string_list(row_keys):
            raise LogPlanError(field, "Dùng danh sách tên trường cho từng dòng.")
        if not fields[position] and not row_keys:
            continue
        if len(row_keys) != 3 or not all(row_keys) or len(set(row_keys)) != 3:
            raise LogPlanError(field, "Dùng ba tên trường khác nhau theo thứ tự được mô tả.")


def _validate_report_date(value: object) -> None:
    try:
        if date.fromisoformat(value).isoformat() == value:
            return
    except (TypeError, ValueError):
        pass
    raise LogPlanError("date", "Dùng ngày lịch hợp lệ theo dạng YYYY-MM-DD.")


def _validate_utc_offset(value: object) -> None:
    if value in ("UTC", "Z", "GMT"):
        return
    try:
        datetime.strptime(value, "%z")
    except (TypeError, ValueError) as error:
        raise LogPlanError("offset", "Dùng độ lệch UTC hợp lệ theo dạng ±HH:MM.") from error


def _handover_rows(changes: object) -> list[dict]:
    if not isinstance(changes, list):
        raise LogPlanError("changes", "Dùng danh sách bàn giao, dùng [] nếu không có.")
    handovers = {}
    for row in changes:
        if not isinstance(row, dict) or not all(_service_name(row.get(key)) for key in ("alias", "target")):
            raise LogPlanError("changes", "Mỗi lần bàn giao cần tên phụ và tên đích.")
        effective_at = _handover_time(row.get("from_time")).isoformat()
        target = handovers.setdefault((row["alias"], effective_at), row["target"])
        if target != row["target"]:
            raise LogPlanError("changes", "Đối chiếu lại các đích khác nhau tại cùng một mốc bàn giao.")
    return [
        {"alias": alias, "target": target, "from_time": effective_at}
        for (alias, effective_at), target in handovers.items()
    ]


def _handover_time(value: object) -> time:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?", value):
        try:
            return time(*map(int, value.split(":")))
        except ValueError as error:
            raise LogPlanError("changes", "Dùng giờ trong ngày theo dạng HH:MM hoặc HH:MM:SS.") from error
    raise LogPlanError("changes", "Dùng giờ trong ngày theo dạng HH:MM hoặc HH:MM:SS.")


def _exempt_hours(exempt: object) -> dict:
    if not isinstance(exempt, dict):
        raise LogPlanError("exempt", "Ánh xạ từng dịch vụ sang danh sách giờ miễn từ 0 đến 23.")
    result = {}
    for name, hours in exempt.items():
        if not _service_name(name) or not isinstance(hours, list):
            raise LogPlanError("exempt", "Mỗi dịch vụ cần một danh sách giờ miễn từ 0 đến 23.")
        result[name] = list(dict.fromkeys(_exempt_hour(hour) for hour in hours))
    return result


def _exempt_hour(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,2}", value):
        value = int(value)
    if type(value) is int and 0 <= value < 24:
        return value
    raise LogPlanError("exempt", "Giờ miễn phải là số nguyên từ 0 đến 23.")


def _service_name(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _string_list(values: object) -> bool:
    return isinstance(values, list) and all(isinstance(value, str) for value in values)
