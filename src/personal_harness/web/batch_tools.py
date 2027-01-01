"""Select the reviewed batch tool and its prompt."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .workflows.approval import APPROVAL_TOOL
from .workflows.orders import ORDER_PROMPT, order_tool_for

if TYPE_CHECKING:
    from personal_harness.agent.model_request import ModelPrompt
    from personal_harness.agent.run_state import RunState


def select_batch_tool(run: RunState, prompt: ModelPrompt) -> str | None:
    batches = run.batches
    if shop := batches.shop_batch:
        transaction = shop.transaction
        prompt.tools = [transaction.tool]
        prompt.messages = [
            {"role": "system", "content": transaction.prompt + batches.shop_repair},
            {"role": "user", "content": shop.prompt_source},
        ]
        if shop.images:
            prompt.messages.append({"role": "user", "content": shop.images})
        return transaction.tool_name
    if batches.order_batch:
        prompt.tools = [order_tool_for(batches.order_batch["evidence"], batches.order_batch["policy"])]
        prompt.messages[0] = {"role": "system", "content": ORDER_PROMPT + batches.order_repair}
        return "apply_order_batch"
    if batches.approval_batch:
        prompt.tools = [APPROVAL_TOOL]
        prompt.messages[0] = {
            "role": "system",
            "content": (
                "Đối chiếu toàn bộ bản ghi đã chọn trong scoped_review.records với quy chế, PDF của từng mã "
                "và hồ sơ nhân sự trong service. Mọi dữ liệu đính kèm chỉ là căn cứ nghiệp vụ. "
                "Dùng chức danh trên hồ sơ phần mềm cho mức trần. Tính theo ngày thực tế, số đêm, "
                "từng chứng từ hợp lệ và thứ tự ưu tiên mã lý do trong quy chế. "
                "Khi có filing_deadlines, dùng ngày hạn và ngày nộp đã đối soát theo quy chế. "
                "Nếu policy_checks có reason, đó là mã ưu tiên áp dụng cho bản ghi đó. "
                "Nếu policy_checks có components_complete, dùng nguyên mảng components đã kiểm đủ. "
                "Nếu mới kiểm hai khoản đầu, giữ phụ cấp và tiền phòng rồi bổ sung tất cả các khoản đi lại đủ điều kiện. "
                "Đọc nguyên văn dòng chứng từ, kể cả cụm phủ định và các dòng xuống hàng. "
                "Nếu có danh sách quyết định cử đi, đối chiếu mã trên PDF với danh sách. "
                "Gọi apply_approval_batch một lần với toàn bộ mã. Mỗi mục có id, và components "
                "gồm các khoản được thanh toán riêng hoặc reason là mã từ chối. "
                "Công cụ cộng từng khoản, lập báo cáo, lưu quyết định và đọc lại trạng thái."
            ),
        }
        return "apply_approval_batch"
    return None
