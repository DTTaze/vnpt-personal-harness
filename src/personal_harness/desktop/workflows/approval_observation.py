"""Confirm visible approval actions and save their verified report entries."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ..frames import DesktopTransition, desktop_viewport_connection
from .approval_reports import (
    APPROVAL_REPORT_EXISTS_MARKER,
    APPROVAL_REPORT_RESTORED_MARKER,
    approval_checkpoint_report,
    approval_checkpoint_script,
    approval_report_cleanup_script,
    approval_report_readback,
    attempted_approval_records,
    final_approval_confirmation,
    remember_approval_detail,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

APPROVAL_CONFIRMATION_RESERVE_SECONDS = 40
APPROVAL_REPORT_RESERVE_SECONDS = 8
APPROVAL_REPORT_TIMEOUT_SECONDS = 5
NON_MUTATING_APPROVAL_ERRORS = frozenset({"invalid_arguments", "outside_viewport", "desktop_taskbar"})


async def finish_visible_approval(
    run: RunState, turn: TurnState, transition: DesktopTransition
) -> DesktopTransition:
    if turn.remaining > 1 or run.time.deadline - run.time.clock() <= APPROVAL_CONFIRMATION_RESERVE_SECONDS:
        return transition
    desktop = run.desktop
    preview = transition.after
    confirm = final_approval_confirmation(
        preview, transition.actions, desktop.approval_details, desktop.confirmed
    )
    if not confirm:
        return transition

    call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [confirm]}))
    connection = desktop_viewport_connection(run.task.remote_desktop, preview)
    _, confirmed_frame = await run.run_tool(run.environment, call, remote_desktop=connection)
    if confirmed_frame.get("frame_sha256"):
        preview.pop("image_base64", None)
        transition = DesktopTransition(preview, confirmed_frame, [confirm])
    transition.after["last_turn_confirmation"] = {
        "action": confirm,
        "before": preview.get("path"),
        "ok": confirmed_frame.get("ok"),
    }
    return transition


async def record_approval_observation(run: RunState, tool: ToolState, transition: DesktopTransition) -> None:
    desktop = run.desktop
    result = transition.after
    remember_approval_detail(desktop.approval_details, result, run.task.approval_department)
    if desktop.approval_attempted is not None:
        attempts = attempted_approval_records(
            desktop.approval_details, transition.before, result, transition.actions
        )
        if attempts is None:
            desktop.approval_attempted = None
        else:
            desktop.approval_attempted.update(attempts)
    approval_report_readback(
        desktop.approval_details,
        desktop.approval_readbacks,
        transition.before,
        result,
        transition.actions,
        desktop.confirmed,
    )
    if desktop.approval_readbacks and run.time.deadline - run.time.clock() > APPROVAL_REPORT_RESERVE_SECONDS:
        await _checkpoint_report(run, tool)


def invalidate_approval_attempts(run: RunState, tool: ToolState) -> None:
    if tool.call.function.name in {"run_shell", "write_outputs"} or (
        tool.remote_call
        and not tool.result.get("frame_sha256")
        and tool.result.get("error") not in NON_MUTATING_APPROVAL_ERRORS
    ):
        run.desktop.approval_attempted = None


async def _checkpoint_report(run: RunState, tool: ToolState) -> None:
    desktop = run.desktop
    tool.report = approval_checkpoint_report(desktop.approval_readbacks)
    if tool.report == desktop.saved_approval_report:
        return
    script = approval_checkpoint_script(
        run.outputs.json_outputs[0], tool.report, desktop.saved_approval_report
    )
    written = await _write_report(run, script)
    if not written.get("ok"):
        return
    desktop.saved_approval_report = tool.report
    if APPROVAL_REPORT_EXISTS_MARKER not in written.get("stdout", ""):
        tool.result["approval_report_readback"] = tool.report
        tool.result["approval_report_notice"] = (
            "Đã ghi báo cáo tạm từ các quyết định đã đọc lại. "
            "Tiếp tục xử lý mọi phiếu còn chờ đúng phòng ban."
        )


async def restore_approval_report_scope(run: RunState, tool: ToolState) -> None:
    desktop = run.desktop
    if not (
        run.task.approval_department
        and tool.call.function.name == "build_json"
        and tool.result.get("ok")
        and desktop.approval_readbacks
        and desktop.approval_attempted == desktop.approval_readbacks.keys()
        and run.time.deadline - run.time.clock() > APPROVAL_REPORT_RESERVE_SECONDS
    ):
        return
    tool.report = approval_checkpoint_report(desktop.approval_readbacks)
    script = approval_report_cleanup_script(run.outputs.json_outputs[0], tool.report)
    checked = await _write_report(run, script)
    if checked.get("ok") and APPROVAL_REPORT_RESTORED_MARKER in checked.get("stdout", ""):
        desktop.saved_approval_report = tool.report
        tool.result["approval_report_readback"] = tool.report
        tool.result["approval_report_notice"] = (
            "Đã ghi lại báo cáo theo các phiếu được xử lý trong phiên này."
        )


async def _write_report(run: RunState, script: str) -> dict:
    outputs = run.outputs
    writer = SimpleNamespace(
        name="build_json",
        arguments=json.dumps({"script": script, "timeout_sec": APPROVAL_REPORT_TIMEOUT_SECONDS}),
    )
    _, result = await run.run_tool(
        run.environment,
        writer,
        json_outputs=outputs.json_outputs,
        json_requirements=outputs.output_requirements,
    )
    return result
