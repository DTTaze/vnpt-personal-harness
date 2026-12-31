"""Follow a verified quotation report through the desktop reply."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .quotations import (
    MAX_QUOTATION_BUILD_ATTEMPTS,
    observed_quotation_reply,
    send_quotation_reply,
    supplier_reply,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

    from ..runtime_state import QuotationEvidence

QUOTATION_REPLY_RESERVE_SECONDS = 40


async def observe_quotation_report(run: RunState, turn: TurnState, tool: ToolState) -> None:
    quotations = run.quotations
    _verify_visible_reply(quotations, tool)
    if not _can_reply_from_report(run, tool):
        return
    reply = supplier_reply(run.outputs.json_outputs[0], tool.result.get("stdout", ""), quotations.evidence)
    if not reply:
        tool.result["quotation_report_issue"] = (
            "Đối chiếu mã nhà cung cấp nguyên văn và các mã lý do trong quy chế. Thư chưa gửi."
        )
        return

    delivery = await _send_report_reply(run, reply)
    tool.result["quotation_reply"] = delivery
    if not delivery["verified"]:
        turn.images.extend(quotations.current_image)


def _verify_visible_reply(quotations: QuotationEvidence, tool: ToolState) -> None:
    if (
        tool.remote_call
        and quotations.expected_reply
        and not quotations.reply_verified
        and tool.result.get("ok")
        and (readback := observed_quotation_reply(tool.result, quotations.expected_reply))
    ):
        quotations.reply_verified = True
        tool.result["quotation_reply_readback"] = readback


def _can_reply_from_report(run: RunState, tool: ToolState) -> bool:
    quotations = run.quotations
    return (
        bool(quotations.evidence)
        and tool.call.function.name == "build_json"
        and bool(tool.result.get("ok"))
        and not quotations.send_attempted
        and quotations.build_attempts <= MAX_QUOTATION_BUILD_ATTEMPTS
        and run.time.deadline - run.time.clock() >= QUOTATION_REPLY_RESERVE_SECONDS
    )


async def _send_report_reply(run: RunState, reply: list[str]) -> dict:
    quotations = run.quotations
    quotations.expected_reply = reply
    frame, attempted, verified = await send_quotation_reply(
        run.desktop.remote_view, reply, quotations.capture, quotations.draft_text
    )
    quotations.send_attempted = attempted
    quotations.reply_verified = verified
    if frame.get("frame_sha256"):
        run.desktop.remote_view = frame
    delivery = {
        "attempted": attempted,
        "verified": verified,
        "original": reply[2],
        "readback": frame.get("path"),
    }
    if not attempted and not verified:
        quotations.build_attempts = MAX_QUOTATION_BUILD_ATTEMPTS
        delivery["instructions"] = (
            "Thư chưa gửi. Đọc ảnh ở đường dẫn readback và tiếp tục soạn từ JSON đã lưu."
        )
    elif not verified:
        delivery["instructions"] = (
            "Đã bấm Gửi một lần. Kiểm tra thư đã gửi theo mã gốc trước khi thao tác thêm."
        )
    return delivery
