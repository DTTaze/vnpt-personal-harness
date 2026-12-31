"""Guide image reads, transcription, and document review."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.turns.prompts import (
    WEB_RECORD_BATCH_PROMPT,
    WEB_STATE_PROMPT,
    WEB_WORKFLOW_PROMPT,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def add_visual_guidance(run: RunState, turn: TurnState) -> None:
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
    if turn.build_now:
        turn.reminders.append(
            f"Đã có mẫu các bảng. Hoàn thành {run.outputs.json_outputs[0]} bằng build_json ngay lượt này. "
            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
        )
        if task.planned_keys:
            turn.reminders.append(f"result phải chứa các khóa {list(task.planned_keys)}.")
    if turn.plan_now:
        turn.reminders.append(
            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
        )
    if run.gateway.truncation_streak >= 2:
        turn.reminders.append(
            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
        )
    if turn.app_state_pending:
        base_web_prompt = WEB_RECORD_BATCH_PROMPT if task.web_task.record_batch else WEB_WORKFLOW_PROMPT
        task_requirements = run.history.system_prompt.removeprefix(base_web_prompt)
        if turn.web_state_update:
            turn.reminders.append(
                "Dùng update_web_state với report đã nạp sẵn. Nối các mục trong báo cáo với ID, "
                "trạng thái và người nhận đã lưu. Truyền script vào công cụ và dùng trực tiếp "
                "submit_form, fetch_page, load_web_records đã có trong script. "
                "Chỉ kiểm nguồn cần cho thao tác ghi. "
                + json.dumps(list(run.web.record_batches.values())[-5:], ensure_ascii=False)
            )
            if run.web.stock_forms_path:
                turn.reminders.append(
                    f"Các form của đúng kho và từng trang đã lưu trong {run.web.stock_forms_path}. "
                    "Dùng plan_stock_snapshot_posts từ task_web với forms_path, dict mã hàng → chênh lệch "
                    "còn thiếu và count_reference là số biên bản. So với các phiếu đã ghi cùng số biên bản. "
                    "Gửi từng page_url, form_url và fields công cụ trả về bằng submit_form(capture_forms=True), "
                    "kiểm và xác nhận preview nếu có, rồi đọc lại phiếu."
                )
        turn.request_messages[0] = {
            "role": "system",
            "content": " ".join([WEB_STATE_PROMPT + task_requirements, *turn.reminders]),
        }
    elif turn.reminders:
        turn.request_messages[0] = {
            "role": "system",
            "content": " ".join([run.history.system_prompt, *turn.reminders]),
        }
    if turn.crop_candidates:
        crop_focus = (
            "Tìm dòng ghi họ tên người mà đề yêu cầu. Gọi một view_image riêng cho mỗi ảnh "
            "trong lượt này, ưu tiên trường hợp chưa đọc rõ, với enhance=true. "
            if task.document_task.handwritten_names
            else "Tìm nhãn in và vùng nét viết tương ứng với trường cần kiểm. "
        )
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    "Chọn vùng chữ viết tay cần phóng to để kiểm theo yêu cầu đầu ra. "
                    + crop_focus
                    + "Giữ đủ cả dòng và nhãn, dùng tối đa một vùng mỗi ảnh. Vùng họ tên chỉ cần một dòng, "
                    "để đủ chỗ cho dấu phía trên và dưới. Gọi view_image với region "
                    "[x, y, rộng, cao] theo kích thước ảnh gốc. Không chép nội dung ở bước chọn vùng."
                ),
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": run.instruction},
                    *(part for key in turn.crop_candidates for part in documents.document_review_frames[key]),
                ],
            },
        ]
        turn.image_limit = len(turn.crop_candidates)
    elif turn.refine_payers:
        parts = [
            part
            for source in turn.refine_payers
            for key, frames in documents.document_review_frames.items()
            if key[0] == source and not key[2]
            for part in frames
        ]
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    "Tên trên phiếu cần thêm ảnh rõ hơn. Gọi view_image cho từng ảnh với region chỉ bao "
                    "phần tên viết tay và khoảng trống quanh các dấu. Bỏ các dòng địa chỉ và lý do. "
                    "Giữ màu mực gốc bằng enhance=false và adaptive=false. Dùng tọa độ pixel gốc."
                ),
            },
            {"role": "user", "content": parts},
        ]
        turn.image_limit = len(turn.refine_payers)
    elif turn.resolve_payers:
        turn.review_image_paths = turn.pending_payers
        parts = []
        for source in turn.pending_payers:
            crops = [
                part
                for key, frames in documents.document_review_frames.items()
                if key[0] == source and not key[2]
                for part in frames
            ]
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
                    *crops[:2],
                    *(detail or ()),
                ]
            )
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    "Hai lần đọc trên cùng phiếu chưa trùng. So ảnh toàn phiếu và vùng phóng to. "
                    "Xác định từng chữ đệm, phần thân chữ cuối và dấu ngay trên giấy. "
                    "Nếu nhìn thấy, dùng chữ ký người nộp để đối chiếu tên gọi. "
                    "Gọi record_image_text với đúng đường dẫn và chỉ một dòng "
                    "'Họ và tên người nộp tiền: <tên đủ dấu>' cho mỗi ảnh. "
                    "Bỏ qua ảnh nếu vẫn không nhìn rõ chữ cần phân biệt."
                ),
            },
            {"role": "user", "content": parts},
        ]
        turn.image_limit = sum(part["type"] == "image_url" for part in parts)
    elif turn.refine_reasons or turn.read_reasons:
        turn.review_image_paths = turn.refine_reasons or turn.pending_reasons
        full_frames = {
            key[0]: frames for key, frames in documents.document_review_frames.items() if not key[2]
        }
        parts = []
        for source in turn.review_image_paths:
            frame = full_frames.get(source, ())
            if turn.read_reasons:
                frame = documents.receipt_reason_crops.get(source, frame)
            parts.extend(frame)
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    "Tìm dòng in Lý do nộp và toàn bộ chữ viết tay tương ứng. Gọi view_image một lần "
                    "cho mỗi phiếu với region ôm đúng dòng lý do, giữ đủ dấu và từ cuối. "
                    "Dùng tọa độ ảnh gốc, giữ màu mực bằng enhance=false và adaptive=false."
                    if turn.refine_reasons
                    else "Đọc riêng lý do nộp trên mỗi ảnh được gửi. Chép đủ chữ theo nét viết, gồm dấu và từ cuối. "
                    "Gọi record_image_text theo đường dẫn đã thấy, dùng một dòng 'Lý do nộp: <nội dung>'. "
                    "Nếu chưa đọc được trọn dòng, ghi 'Lý do nộp: ?'."
                ),
            },
            {"role": "user", "content": parts},
        ]
        turn.image_limit = len(turn.review_image_paths)
    elif turn.document_visual_review:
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
                key
                for key in documents.document_review_frames
                if key[2] or key[:2] not in turn.pages_with_crops
            ]
            latest_by_page = {key[:2]: key for key in eligible}
            primary = set(latest_by_page.values())
            review_keys = ([key for key in eligible if key not in primary] + list(latest_by_page.values()))[
                -4:
            ]
        turn.review_image_paths = tuple(dict.fromkeys(key[0] for key in review_keys))
        turn.request_messages = [
            {
                "role": "system",
                "content": (
                    f"{focus} Chỉ chép chữ nhìn thấy, kể cả các từ ngắn. Đánh dấu phần chưa đọc rõ. "
                    "Dùng record_image_text để lưu bản đọc theo đường dẫn ảnh. Nếu một ảnh có nhiều "
                    "vùng, ghi nội dung của mỗi vùng riêng theo tọa độ trong cùng một mục."
                ),
            },
            {
                "role": "user",
                "content": [part for key in review_keys for part in documents.document_review_frames[key]],
            },
        ]
        turn.image_limit = len(review_keys)
