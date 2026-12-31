"""Constrain a local screen operation before interacting with the X11 target."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.decisions import (
    invalid_decision_control,
    observed_x11_option_commit,
    uses_decision_panel,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState
    from personal_harness.desktop.runtime_state import DesktopEvidence

SAVE_FORM_FIELDS = frozenset(
    {"display", "fields", "click_label", "whole_label", "region", "coordinates", "labels", "prepare_ocr"}
)
FORM_SUBMIT_LABEL = re.compile(r"^\s*(?:lưu|luu|save|submit)\b", re.IGNORECASE)
CAPTURE_FIELDS = frozenset({"display", "region", "coordinates", "labels", "prepare_ocr"})


def prepare_x11_action(run: RunState, turn: TurnState, tool: ToolState) -> None:
    try:
        tool.pointer = json.loads(tool.call.function.arguments)
        if not isinstance(tool.pointer, dict):
            return
        arguments = _scope_x11_arguments(run, turn, tool)
        if arguments is not tool.pointer:
            tool.pointer = arguments
            tool.replace_arguments(arguments)
        if tool.call.function.name == "view_screen":
            _check_x11_pointer(run, tool, arguments)
    except (ValueError, TypeError):
        return


def _scope_x11_arguments(run: RunState, turn: TurnState, tool: ToolState) -> dict:
    task = run.task
    provided = tool.pointer
    arguments = provided
    if task.display and "display" not in provided:
        arguments = {**provided, "display": task.display[1]}
    if tool.call.function.name != "view_screen":
        return arguments
    if task.irreversible_menu and (
        menu := observed_x11_option_commit(arguments, run.desktop.x11_view, task.x11_reason_codes)
    ):
        arguments = menu
        turn.step["extra"]["x11_observed_option"] = menu["option"]
    if label := _submit_label_during_fill(provided):
        arguments = {
            key: value for key, value in arguments.items() if key not in {"click_label", "whole_label"}
        }
        turn.step["extra"]["x11_save_deferred"] = label
    return arguments


def _submit_label_during_fill(provided: dict) -> str | None:
    label = provided.get("click_label")
    if (
        provided.get("fields")
        and isinstance(label, str)
        and FORM_SUBMIT_LABEL.match(label)
        and provided.keys() <= SAVE_FORM_FIELDS
    ):
        return label
    return None


def _check_x11_pointer(run: RunState, tool: ToolState, arguments: dict) -> None:
    desktop = run.desktop
    if desktop.x11_decision_panel:
        tool.x11_write_blocked = uses_decision_panel(arguments, desktop.x11_decision_panel)
    if arguments.keys() & {"click", "clicks", "click_label", "fields"} and not arguments.keys() & {
        "fill",
        "keys",
    }:
        tool.x11_action = arguments
        tool.replay = arguments == desktop.x11_unchanged_action


def x11_write_rejection(run: RunState, turn: TurnState, tool: ToolState) -> dict | None:
    arguments = tool.pointer
    if not isinstance(arguments, dict):
        return None
    desktop = run.desktop
    name = tool.call.function.name
    if tool.x11_call and turn.x11_form_edited and arguments.keys() - CAPTURE_FIELDS:
        return {
            "ok": False,
            "error": "form_readback_required",
            "message": "Xem ảnh các ô vừa điền trước khi tiếp tục thao tác hoặc bấm lưu.",
        }
    if tool.x11_write_blocked:
        return {
            "ok": False,
            "error": "use_screen_decisions",
            "observed_controls": desktop.x11_decision_panel["observed_controls"],
            "message": "Dùng apply_screen_decisions cho các điều khiển này để xác minh mã hàng "
            "và lý do trước khi ghi. view_screen vẫn có thể chụp khung điều khiển.",
        }
    if run.task.irreversible_menu and name == "view_screen" and _opens_menu_after_multiple_clicks(arguments):
        return {
            "ok": False,
            "error": "separate_menu_selection_required",
            "message": "Chọn hàng và đọc lại trước. Dùng click cho đúng ô mở menu và option "
            "cho mã cần chọn. Truyền nút ghi bằng commit_click để kiểm mã trước khi lưu.",
        }
    if name == "apply_screen_decisions":
        return _decision_batch_rejection(arguments, desktop)
    return None


def _opens_menu_after_multiple_clicks(arguments: dict) -> bool:
    clicks = arguments.get("clicks")
    return "option" in arguments and isinstance(clicks, list) and len(clicks) > 1


def _decision_batch_rejection(arguments: dict, desktop: DesktopEvidence) -> dict | None:
    if desktop.x11_running_balance and not arguments.get("balance"):
        return {
            "ok": False,
            "error": "decision_balance_required",
            "message": "Truyền balance và amount từng hàng để tính số dư trước khi lưu.",
        }
    panel = desktop.x11_decision_panel
    if panel and (invalid_control := invalid_decision_control(arguments, panel)):
        return {
            "ok": False,
            "error": "decision_control_unverified",
            "control": invalid_control,
            "observed_controls": panel["observed_controls"],
            "message": "Đối chiếu lại tọa độ nút trên ảnh toàn màn hình.",
        }
    return None
