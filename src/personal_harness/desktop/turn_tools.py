"""Select tools and evidence for the current desktop action or report."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.turns.tool_choice import ToolChoice

from .workflows.credit.ledger import credit_ledger_tool_for

if TYPE_CHECKING:
    from personal_harness.agent.model_request import ModelPrompt
    from personal_harness.agent.run_state import RunState, TurnState
    from personal_harness.agent.turns.tool_choice import ToolRequirement


def select_desktop_priority_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> ToolRequirement:
    credit = run.credit
    desktop = run.desktop
    task = run.task
    opening_remote_screen = task.remote_desktop and turn.index == 1 and run.sources.initial_picture
    if opening_remote_screen or turn.credit_queue_departure:
        return "view_remote_screen"
    if credit.calculation_for and turn.remaining >= 3:
        _request_credit_calculation(run, turn, prompt)
        return ToolChoice.REQUIRED
    if turn.x11_batch_due or (
        desktop.x11_decision_panel
        and turn.verified_outputs
        and not desktop.x11_saved_decision
        and not desktop.x11_report_only_recovery
    ):
        desktop.x11_report_only_recovery |= turn.verified_outputs
        return "apply_screen_decisions"
    if desktop.x11_require_action or (task.screen_decisions and not turn.verified_outputs):
        return ToolChoice.REQUIRED
    return None


def _request_credit_calculation(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    credit = run.credit
    turn.credit_request_for = credit.calculation_for
    rows = credit.source_rows.get(turn.credit_request_for)
    base_limit = credit.profile_limits.get(turn.credit_request_for)
    prompt.tools = [credit_ledger_tool_for(rows, base_limit)]
    credit.calculation_attempts += 1
    if credit.calculation_attempts >= 2:
        credit.calculation_for = None
        credit.calculation_attempts = 0


def select_desktop_followup_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> str | None:
    if turn.correspondence_action or turn.close_action:
        _request_correspondence_action(turn, prompt)
        return "view_remote_screen"
    if turn.correspondence_report_due:
        _request_correspondence_report(run, turn, prompt)
        return "build_json"
    if turn.quotation_report_due:
        _request_quotation_report(run, prompt)
        return "build_json"
    return None


def _request_correspondence_action(turn: TurnState, prompt: ModelPrompt) -> None:
    record, actions = (
        (turn.correspondence_action[0], [turn.correspondence_action[1]])
        if turn.correspondence_action
        else turn.close_action
    )
    prompt.messages.append(
        {
            "role": "user",
            "content": (
                "Gọi view_remote_screen cho thao tác kế tiếp từ thông tin đã đối chiếu. "
                "Đọc ảnh sau thao tác và kiểm đã lưu đúng mã. "
                + json.dumps({"record": record, "actions": actions}, ensure_ascii=False)
            ),
        }
    )


def _request_correspondence_report(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    correspondence = run.correspondence
    correspondence.report_attempts += 1
    if turn.report_images:
        prompt.messages.append({"role": "user", "content": turn.report_images})
    prompt.messages.append(
        {
            "role": "user",
            "content": (
                "Đã có ảnh giấy chứng nhận và hồ sơ trong phạm vi. Ghi JSON theo các dữ kiện đã kiểm. "
                "Địa chỉ mới của hồ sơ bị từ chối là null, còn mã lý do của hồ sơ chấp nhận là null. "
                "Chép từng từ trong dòng địa chỉ trực tiếp từ ảnh giấy chứng nhận tương ứng. "
                "Đối chiếu từ và dấu với address_excerpt nếu có. "
                "Sau đó dùng từng mục để gửi thư, đóng phiếu đủ điều kiện và xác minh trạng thái."
            ),
        }
    )


def _request_quotation_report(run: RunState, prompt: ModelPrompt) -> None:
    quotations = run.quotations
    quotations.build_attempts += 1
    if quotations.images:
        prompt.messages.append({"role": "user", "content": quotations.images})
    prompt.messages.append(
        {
            "role": "user",
            "content": (
                "Dùng build_json. Kiểm ngày, chữ ký, dấu màu và thời gian giao trước khi xếp hạng. "
                "Đọc nguyên văn phần xác nhận ký và đóng dấu trên ảnh. Dấu xác nhận có thể ghi cả hai "
                "trạng thái, nên đối chiếu nội dung trong dấu cùng toàn vùng phía dưới chứng từ. "
                + (
                    "Chép số chiếc của từng kho. Với từng báo giá hợp lệ, gửi mã nhà cung cấp và "
                    "các trường chi phí còn thiếu trong costs. Nếu ảnh đọc rõ một giá trị khác, chép số trên ảnh. "
                    "Với báo giá bị loại, gửi mã nhà cung cấp và mã lý do trong quy chế. "
                    "Công cụ tự điền các ca có expired_code nếu bỏ qua và tự lấy trường đã có trong costs. "
                    if quotations.structured_quotation_tool
                    else "Tính từng kho từ giá kiện, lượng kiện làm tròn lên, chiết khấu và phí. "
                    "Gán result bằng các biến đã tính trong script. "
                )
                + "Giữ mã nguyên văn từ tiêu đề báo giá. "
                "Báo giá hợp lệ có giá cao hơn không bị loại. Harness sẽ gửi tờ trình sau khi báo cáo đúng dạng."
            ),
        }
    )
