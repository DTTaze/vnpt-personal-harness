"""Validate local desktop actions and prepare a decision batch for the reader."""

import re
from collections.abc import Iterable

from personal_harness.tools.parameters import has_positive_area, invalid_arguments

_POINTER_ACTIONS = frozenset({"click", "clicks", "click_label", "drag"})
_ENTRY_ACTIONS = frozenset({"fill", "keys"})
_DECISION_CONTROLS = ("approve", "reason_control", "reject")
_SUBMIT_LABEL = re.compile(r"^\s*(?:lưu|luu|save|submit|gửi|gui)(?:\s|$)", re.IGNORECASE)


def screen_action_issue(arguments: dict) -> str | None:
    issue = _pointer_issue(arguments) or _menu_issue(arguments)
    return issue or _form_entry_issue(arguments)


def prepare_screen_decisions(arguments: dict) -> tuple[dict, dict | None]:
    items = arguments["items"]
    list_region = _decision_list_region(arguments["list_region"], arguments["region"][0], items)
    if issue := _decision_batch_issue(arguments, list_region):
        return arguments, invalid_arguments(issue)

    prepared = {**arguments, "list_region": list_region}
    if balance := arguments.get("balance"):
        if any("amount" not in item for item in items):
            return arguments, invalid_arguments("Khi dùng balance, truyền amount dạng số nguyên cho mỗi mục.")
        if conflict := _decision_balance_conflict(items, balance):
            return arguments, conflict
        del prepared["balance"]
    return prepared, None


def _pointer_issue(arguments: dict) -> str | None:
    keys = arguments.keys()
    if len(keys & _POINTER_ACTIONS) > 1:
        return "Chọn một thao tác con trỏ trong click, clicks, click_label hoặc drag."
    if "whole_label" in keys and "click_label" not in keys:
        return "whole_label cần click_label."
    if arguments.get("capture_each_click") and (
        len(arguments.get("clicks", ())) < 2 or "region" not in keys or keys & {"option", *_ENTRY_ACTIONS}
    ):
        return "capture_each_click cần 2–4 điểm đọc và một region cố định."
    return None


def _menu_issue(arguments: dict) -> str | None:
    keys = arguments.keys()
    if "option" in keys and (
        not keys & {"click", "clicks", "option_region"} or keys & {"click_label", "drag", *_ENTRY_ACTIONS}
    ):
        return "option cần điểm bấm mở menu hoặc option_region của danh sách đang mở."
    if "option_region" in keys and (
        "option" not in keys or not has_positive_area(arguments["option_region"])
    ):
        return "option_region cần option và một vùng có diện tích dương."
    if "commit_click" in keys and "option" not in keys:
        return "commit_click cần option. Khi đã kiểm mã trên ảnh, dùng click ở nút ghi."
    return None


def _form_entry_issue(arguments: dict) -> str | None:
    fields = arguments.get("fields", ())
    if fields:
        if arguments.keys() & (_POINTER_ACTIONS | _ENTRY_ACTIONS | {"option"}):
            return "Gọi fields riêng để điền và xem lại trước khi bấm nút lưu."
        if len({tuple(field["point"]) for field in fields}) != len(fields):
            return "Mỗi ô trong fields cần một tọa độ riêng."
        if (region := arguments.get("region")) and not _contains_points(
            region, (field["point"] for field in fields)
        ):
            return "region cần bao toàn bộ các ô trong fields để đọc lại."
    values = (*arguments.get("fill", ()), *(field["value"] for field in fields))
    if any("\n" in value or "\r" in value for value in values):
        return "Công cụ điền chỉ nhận giá trị của ô một dòng."
    if arguments.get("fill") and _SUBMIT_LABEL.match(arguments.get("click_label", "")):
        return "click_label bấm trước khi nhập. Điền vào ô, đọc lại rồi gọi riêng nút lưu."
    return None


def _decision_list_region(region: list[int], detail_left: int, items: list[dict]) -> list[int]:
    left, top, width, height = region
    if left < detail_left < left + width and all(item["row"][0] < detail_left for item in items):
        return [left, top, detail_left - left, height]
    return region


def _decision_batch_issue(arguments: dict, list_region: list[int]) -> str | None:
    items = arguments["items"]
    if not _contains_points(list_region, (item["row"] for item in items)):
        return "Mọi điểm chọn hàng phải thuộc list_region."
    for item in items:
        controls = {"reason_control", "reject"} if "reason" in item else {"approve"}
        if not controls <= arguments.keys():
            return "Thiếu tọa độ nút hoặc ô mở menu cho một quyết định."
    positions = [tuple(arguments[key]) for key in _DECISION_CONTROLS if key in arguments]
    unique_records = {item["id"].casefold() for item in items}
    if len(set(positions)) != len(positions) or len(unique_records) != len(items):
        return "Các nút và mã hàng trong lô phải phân biệt được."
    return None


def _contains_points(region: list[int], points: Iterable[list[int]]) -> bool:
    left, top, width, height = region
    right, bottom = left + width, top + height
    return all(left <= x < right and top <= y < bottom for x, y in points)


def _decision_balance_conflict(items: list[dict], balance: dict) -> dict | None:
    remaining = balance["remaining"]
    insufficient_reason = balance["insufficient_reason"]
    for item in items:
        amount = item["amount"]
        reason = item.get("reason")
        approves = reason is None
        has_funds = amount <= remaining
        if (approves and not has_funds) or (reason == insufficient_reason and has_funds):
            return {
                "ok": False,
                "error": "decision_balance_conflict",
                "record": item["id"],
                "amount": amount,
                "remaining_before": remaining,
                "message": "Mâu thuẫn với số dư tính lần lượt. Kiểm quy chế, sửa kế hoạch rồi gửi lại cả lô.",
            }
        if approves:
            remaining -= amount
    return None
