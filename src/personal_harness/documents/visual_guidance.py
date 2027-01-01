"""Build reminders and scoped visual review requests for documents."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .tool_schema import IMAGE_TEXT_TOOL

if TYPE_CHECKING:
    from personal_harness.agent.model_request import ModelPrompt
    from personal_harness.agent.run_state import RunState, TurnState

    from .runtime_state import DocumentEvidence


def add_document_reminders(run: RunState, turn: TurnState) -> None:
    documents = run.documents
    task = run.task
    if turn.transcribe_now:
        turn.reminders.append(
            "Dùng record_image_text ngay để lưu dữ liệu nguồn vừa nhìn thấy. Tách từng tài liệu. "
            "Ghi mỗi hàng cùng mã, tiêu đề cột và số liệu; giữ ô trống, đánh dấu số còn mơ hồ. "
            "Sau đó dùng chính tệp này khi nối với dữ liệu ứng dụng hoặc đối chiếu số liệu."
        )
        if task.web_task.delivery_receipts:
            turn.reminders.append(
                "Chép số phiếu và số đơn mua trên hai dòng có nhãn gốc, rồi chép bảng dùng dấu |, "
                "gồm cả STT, Mã hàng, Thực nhận và Hỏng nếu có trên ảnh. Giữ nguyên mã và số, "
                "giữ dấu gạch ghi trong ô Hỏng. Chép nguyên tên và mã số thuế bên giao, "
                "kèm ghi chú về phần còn thiếu sau dòng cuối."
            )
        if task.document_task.handwritten:
            turn.reminders.append(
                "Chỉ chép các trường đầu ra cùng các giá trị nguồn cần đối chiếu, theo nhãn trên ảnh. "
                "Giữ nguyên mã, ngày và tên. Chép đủ từng tiếng trong lý do và kiểm nghĩa của cả cụm. "
                "Ghi riêng số tiền viết bằng số và nguyên văn số tiền bằng chữ, kèm chữ số hoặc "
                "từ còn nghi ngờ để chọn đúng vùng phóng to."
            )
            if turn.verified_outputs:
                turn.reminders.append("Ảnh mới cần được đối chiếu và cập nhật vào tệp đích đã lưu.")
    if (
        documents.image_text_paths
        and run.outputs.expected_outputs
        and not turn.verified_outputs
        and (
            turn.index in (documents.last_image_turn + 3, max(2, run.agent.max_turns // 2)) or turn.write_due
        )
    ):
        turn.reminders.append(
            "Bản chép nguồn đã lưu ở " + ", ".join(documents.image_text_paths) + ". "
            "Đọc tệp này trong script để dùng lại đúng mã và số lượng. Chỉ mở lại vùng ảnh có ô mơ hồ."
        )


def apply_visual_review_prompt(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    if _needs_image_crop(turn) and not _image_crop_tools(prompt):
        return
    if turn.crop_candidates:
        _request_crop_regions(run, turn, prompt)
    elif turn.refine_payers:
        _request_payer_crops(run, turn, prompt)
    elif turn.resolve_payers:
        _request_payer_resolution(run, turn, prompt)
    elif turn.refine_reasons or turn.read_reasons:
        _request_reason_review(run, turn, prompt)
    elif turn.document_visual_review:
        _request_document_review(run, turn, prompt)


def select_visual_review_tool(run: RunState, turn: TurnState, prompt: ModelPrompt) -> str | None:
    documents = run.documents
    if _needs_image_crop(turn):
        image_tools = _image_crop_tools(prompt)
        if not image_tools:
            return None
        prompt.tools = image_tools
        if turn.crop_candidates:
            documents.document_crop_rounds += 1
            documents.document_name_crops_before_request = len(documents.document_name_crops)
        return "view_image"
    if turn.document_visual_review or turn.resolve_payers or turn.read_reasons:
        prompt.tools = [IMAGE_TEXT_TOOL]
        return "record_image_text"
    return None


def _needs_image_crop(turn: TurnState) -> bool:
    return bool(turn.crop_candidates or turn.refine_payers or turn.refine_reasons)


def _image_crop_tools(prompt: ModelPrompt) -> list[dict]:
    return [tool for tool in prompt.tools if tool["function"]["name"] == "view_image"]


def _request_crop_regions(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    documents = run.documents
    task = run.task
    crop_focus = (
        "Tìm dòng ghi họ tên người mà đề yêu cầu. Gọi một view_image riêng cho mỗi ảnh "
        "trong lượt này, ưu tiên trường hợp chưa đọc rõ, với enhance=true. "
        if task.document_task.handwritten_names
        else "Tìm nhãn in và vùng nét viết tương ứng với trường cần kiểm. "
    )
    _set_review_messages(
        prompt,
        (
            "Chọn vùng chữ viết tay cần phóng to để kiểm theo yêu cầu đầu ra. "
            + crop_focus
            + "Giữ đủ cả dòng và nhãn, dùng tối đa một vùng mỗi ảnh. Vùng họ tên chỉ cần một dòng, "
            "để đủ chỗ cho dấu phía trên và dưới. Gọi view_image với region "
            "[x, y, rộng, cao] theo kích thước ảnh gốc. Không chép nội dung ở bước chọn vùng."
        ),
        (
            [
                {"type": "text", "text": run.instruction},
                *(part for key in turn.crop_candidates for part in documents.document_review_frames[key]),
            ]
        ),
    )
    prompt.image_limit = len(turn.crop_candidates)


def _request_payer_crops(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    documents = run.documents
    parts = [part for source in turn.refine_payers for part in _full_frame_parts(documents, source)]
    _set_review_messages(
        prompt,
        (
            "Tên trên phiếu cần thêm ảnh rõ hơn. Gọi view_image cho từng ảnh với region chỉ bao "
            "phần tên viết tay và khoảng trống quanh các dấu. Bỏ các dòng địa chỉ và lý do. "
            "Giữ màu mực gốc bằng enhance=false và adaptive=false. Dùng tọa độ pixel gốc."
        ),
        parts,
    )
    prompt.image_limit = len(turn.refine_payers)


def _request_payer_resolution(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    documents = run.documents
    turn.review_image_paths = turn.pending_payers
    parts = []
    for source in turn.pending_payers:
        full_frame = _full_frame_parts(documents, source)
        detail = documents.receipt_refined_crops.get(source)
        if not detail:
            detail = next(
                (
                    documents.document_review_frames.get(key)
                    for key in documents.document_name_crops.values()
                    if key[0] == source
                ),
                None,
            )
        parts.extend(
            [
                {
                    "type": "text",
                    "text": json.dumps(documents.disputed_payers[source], ensure_ascii=False),
                },
                *full_frame[:2],
                *(detail or ()),
            ]
        )
    _set_review_messages(
        prompt,
        (
            "Hai lần đọc trên cùng phiếu chưa trùng. So ảnh toàn phiếu và vùng phóng to. "
            "Xác định từng chữ đệm, phần thân chữ cuối và dấu ngay trên giấy. "
            "Nếu nhìn thấy, dùng chữ ký người nộp để đối chiếu tên gọi. "
            "Gọi record_image_text với đúng đường dẫn và chỉ một dòng "
            "'Họ và tên người nộp tiền: <tên đủ dấu>' cho mỗi ảnh. "
            "Bỏ qua ảnh nếu vẫn không nhìn rõ chữ cần phân biệt."
        ),
        parts,
    )
    prompt.image_limit = sum(part["type"] == "image_url" for part in parts)


def _request_reason_review(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    documents = run.documents
    turn.review_image_paths = turn.refine_reasons or turn.pending_reasons
    full_frames = {key[0]: frames for key, frames in documents.document_review_frames.items() if not key[2]}
    parts = []
    for source in turn.review_image_paths:
        frame = full_frames.get(source, ())
        if turn.read_reasons:
            frame = documents.receipt_reason_crops.get(source, frame)
        parts.extend(frame)
    _set_review_messages(
        prompt,
        (
            "Tìm dòng in Lý do nộp và toàn bộ chữ viết tay tương ứng. Gọi view_image một lần "
            "cho mỗi phiếu với region ôm đúng dòng lý do, giữ đủ dấu và từ cuối. "
            "Dùng tọa độ ảnh gốc, giữ màu mực bằng enhance=false và adaptive=false."
            if turn.refine_reasons
            else "Đọc riêng lý do nộp trên mỗi ảnh được gửi. Chép đủ chữ theo nét viết, gồm dấu và từ cuối. "
            "Gọi record_image_text theo đường dẫn đã thấy, dùng một dòng 'Lý do nộp: <nội dung>'. "
            "Nếu chưa đọc được trọn dòng, ghi 'Lý do nộp: ?'."
        ),
        parts,
    )
    prompt.image_limit = len(turn.review_image_paths)


def _request_document_review(run: RunState, turn: TurnState, prompt: ModelPrompt) -> None:
    documents = run.documents
    task = run.task
    if task.document_task.handwritten_names:
        focus = (
            "Đọc họ tên tại nhãn đề yêu cầu, từng tiếng và dấu, giữ cả chữ đệm. "
            "Chép kèm mã chứng từ nếu xuất hiện trong vùng đang đọc."
        )
        if task.document_task.review_receipt_names:
            focus += (
                " Ghi một dòng 'Họ và tên người nộp tiền: <tên đủ dấu>'. "
                "Nếu vùng cắt thiếu hoặc tên còn mơ hồ, ghi 'Họ và tên người nộp tiền: ?'."
            )
        selected_by_page = {key[:2]: key for key in documents.document_review_frames}
        selected_by_page.update({key[:2]: key for key in documents.document_review_frames if not key[2]})
        selected_by_page.update(documents.document_name_crops)
        review_keys = list(selected_by_page.values())[-4:]
    else:
        focus = (
            "Đọc họ tên in và chức danh trong khối ký. Kiểm từng tiếng và dấu."
            if task.document_task.review_signer
            else "Chép mã chứng từ nếu nhìn thấy, họ tên và các trường nằm trên ảnh. "
            "Đọc từng tiếng và dấu theo nét viết, kể cả chữ đệm và các từ ngắn."
        )
        eligible = [
            key for key in documents.document_review_frames if key[2] or key[:2] not in turn.pages_with_crops
        ]
        latest_by_page = {key[:2]: key for key in eligible}
        primary = set(latest_by_page.values())
        review_keys = ([key for key in eligible if key not in primary] + list(latest_by_page.values()))[-4:]
    turn.review_image_paths = tuple(dict.fromkeys(key[0] for key in review_keys))
    _set_review_messages(
        prompt,
        (
            f"{focus} Chỉ chép chữ nhìn thấy, kể cả các từ ngắn. Đánh dấu phần chưa đọc rõ. "
            "Dùng record_image_text để lưu bản đọc theo đường dẫn ảnh. Nếu một ảnh có nhiều "
            "vùng, ghi nội dung của mỗi vùng riêng theo tọa độ trong cùng một mục."
        ),
        [part for key in review_keys for part in documents.document_review_frames[key]],
    )
    prompt.image_limit = len(review_keys)


def _set_review_messages(prompt: ModelPrompt, instructions: str, parts: list[dict]) -> None:
    prompt.messages = [{"role": "system", "content": instructions}, {"role": "user", "content": parts}]


def _full_frame_parts(documents: DocumentEvidence, source: str) -> list[dict]:
    return [
        part
        for key, frames in documents.document_review_frames.items()
        if key[0] == source and not key[2]
        for part in frames
    ]
