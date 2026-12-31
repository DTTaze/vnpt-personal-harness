"""Compose model guidance from a workbook task profile."""

import json

from personal_harness.agent.turns.prompts import SYSTEM_PROMPT, WORKBOOK_PROMPT

from .task_profile import WorkbookTask, mentions_item_expansion, mentions_monthly_maxima


def workbook_system_prompt(workbook: WorkbookTask, expected_outputs: list[str], task_text: str) -> str:
    system_prompt = WORKBOOK_PROMPT if workbook.reads else SYSTEM_PROMPT
    if workbook.requirements:
        workbook_copies = {
            output: scope["workbook_source"] for output, scope in workbook.requirements.items()
        }
        system_prompt += (
            " Nạp workbook nguồn ở chế độ sửa để lưu bản sao vào đích theo cặp đường dẫn: "
            + json.dumps(workbook_copies, ensure_ascii=False)
            + ". Khi script báo sheet bị thiếu hoặc đổi, sửa lại từ workbook nguồn rồi ghi lại."
        )
    if workbook.edits:
        system_prompt += _editing_guidance(workbook, expected_outputs, task_text)
    return system_prompt


def _editing_guidance(workbook: WorkbookTask, expected_outputs: list[str], task_text: str) -> str:
    editing = (
        " Dùng write_outputs với workbook_script là Python thuần. Biến workbook đã mở từ nguồn, "
        "truy cập workbook[tên sheet] và cập nhật trực tiếp. Công cụ tự kiểm rồi lưu. "
        "Nếu ghi chú trong một cột quyết định cách tính, gọi classify_workbook_notes(sheet, classifications, "
        "column=..., first_row=..., last_row=...) trong workbook_script. classifications là dict ghi chú "
        "nguyên văn → loại theo nghĩa, gồm cả ghi chú trung tính. Hàm trả loại theo số dòng, bỏ ô trống "
        "và báo số dòng còn thiếu phân loại. Dùng kết quả này để tổng hợp và ghi lại tệp đích. "
        "Khi đề giới hạn ô được sửa, truyền workbook_edit_ranges theo đúng vùng đích đã đọc, "
        "gồm tên sheet và địa chỉ A1 hữu hạn. Dùng nhiều vùng nếu cần. Công cụ đối chiếu các ô, kiểu và vùng gộp "
        "ở ngoài phạm vi với workbook nguồn. Khi tính tổng, lưu bảng trung gian theo khóa, số tiền đã chuẩn hóa "
        "và lý do giữ hoặc loại rồi đối chiếu lại trước khi ghi."
    )
    sections = [editing]
    if fixed_ranges := next(
        (
            scope["workbook_edit_ranges"]
            for scope in workbook.requirements.values()
            if scope.get("workbook_edit_ranges_explicit")
        ),
        None,
    ):
        sections.append(" Vùng ghi đã nêu trong đề: " + json.dumps(fixed_ranges, ensure_ascii=False) + ".")
    if workbook.reviewed_updates:
        sections.append(
            " Dùng workbook_script cho các việc trước bước áp dụng phiếu, theo đúng thứ tự đề. "
            "Sửa biến workbook đã mở, đọc giá trị mới ở mỗi việc. Giao việc cuối và thao tác lưu cho công cụ. "
            "Truyền reviewed_updates cho bước cuối và chép nguyên văn từng trạng thái vào apply hoặc ignore "
            "theo nghĩa toàn câu. Trường hợp câu có phủ định hoặc bác một đề nghị, xác định đối tượng bị bác "
            "và hiệu lực của quyết định sửa điểm sau cùng. Công cụ chọn ngày muộn nhất trong các phiếu áp dụng, "
            "ghép theo mã, giữ nguyên sheet phiếu và đọc lại các thay đổi của cả hai giai đoạn."
        )
    if workbook.merged_group_steps:
        sections.append(
            " Với cột phân nhóm đã gộp ô, lấy nhóm từng dòng bằng "
            "workbook_merged_column(sheet, column), trả dict số dòng → giá trị ô neo trong vùng gộp. "
            "Ngoài vùng gộp, đọc ô của chính dòng đó. Đối chiếu số dòng đủ điều kiện theo từng nhóm "
            "trước khi tính cực đại, điền điểm hoặc lọc theo lớp."
        )
    if workbook.period_ledger:
        sections.append(_period_ledger_guidance(workbook.requirements[expected_outputs[0]]))
    if workbook.cancellations:
        sections.append(
            " Trước khi tính tổng theo kỳ, đọc các ghi chú nguyên văn trong text_profiles "
            "và phân loại theo quy tắc trong đề. Nếu danh sách chưa đủ, đọc riêng cột ghi chú. "
            "Trong write_outputs.workbook_script, dùng workbook_cancelled_ids(identifiers, cancellation_notes). "
            "identifiers là các mã trên mọi dòng dữ liệu của phạm vi đề, trước khi lọc kỳ. cancellation_notes "
            "là dict số dòng → ghi chú của các dòng được xác định là phiếu hủy. Hàm tìm mã cả trước và sau "
            "chữ hủy, báo dòng không khớp hoặc khớp nhiều mã. Đối chiếu các dòng đó với nguồn. "
            "Dùng workbook_record_key(mã) cho cả kiểm trùng và kiểm tập mã đã hủy. Nếu đề hủy cả chứng từ "
            "gốc, áp dụng tập mã này cho mọi bản nhập trùng trước khi cộng và kiểm kết quả."
        )
    if mentions_monthly_maxima(task_text):
        sections.append(
            " Khi cần giá trị cực đại theo nhóm sau điều chỉnh theo tháng, workbook_script có "
            "monthly_group_maxima(rows, transfers). Mỗi dòng là (số dòng gốc, nhóm đã chuẩn hóa, "
            "(năm, tháng), loại 'base'/'adjustment'/'skip', số tiền đã quy đổi theo tháng của dòng). "
            "Mỗi chuyển nhóm là (nhóm cũ, nhóm nhận, (năm, tháng) hiệu lực). Hàm cộng điều chỉnh "
            "vào dòng gốc trước khi chuyển nhóm, trả row và total của dòng cực đại từng nhóm. "
            "Phân loại ghi chú trước khi ghép chuyển nhóm. Ghi đúng cột đích theo đề."
        )
    if workbook.monthly_maxima:
        sections.append(
            " Nếu write_outputs chấp nhận monthly_maxima, cung cấp các cột dữ liệu, quy ước ghi tiền và "
            "nhóm của tất cả ghi chú nguyên văn đã thấy. Đọc nghĩa của cả câu, kể cả cụm phủ định. "
            "Nếu đề có bảng chuyển nhóm và tỷ giá, truyền vị trí dòng dữ liệu đầu tiên cùng các cột tương ứng. "
            "Công cụ đọc trực tiếp các sheet nguồn, quy đổi, tính lại và xác minh cột đã lưu."
        )
    if mentions_item_expansion(task_text):
        sections.append(
            " Khi tách nhiều mục trong một ô thành từng dòng, workbook_script có "
            "expand_workbook_items(rows, parse_item, include_notes). rows là các cặp khóa nhóm và ô nguồn "
            "theo thứ tự đọc. parse_item nhận phần giá trị trước ghi chú, trả mã ở kiểu dữ liệu đề yêu cầu "
            "hoặc None nếu chưa đọc được. include_notes ánh xạ ghi chú nguyên văn sang True để giữ hoặc False "
            "để bỏ, dựa vào các ghi chú đã đọc. Hàm tách tại dấu phẩy, chấm phẩy hoặc xuống dòng ngoài ngoặc, "
            "giữ thứ tự, khử trùng theo khóa nhóm và tạo một cặp (khóa, None) khi nhóm không còn mục."
        )
    if workbook.numeric_expansion:
        sections.append(
            " Khi write_outputs chấp nhận numeric_expansion, cung cấp các sheet, khoảng dòng, cột khóa và cột mục, "
            "tiêu đề và tiền tố theo đề. Phân loại toàn bộ embedded_notes quan sát được thành keep_notes "
            "hoặc exclude_notes theo nghĩa đầy đủ, kể cả ghi chú có phủ định. Công cụ ghi khóa trên từng dòng."
        )
    return "".join(sections)


def _period_ledger_guidance(scope: dict) -> str:
    guidance = (
        " Khi write_outputs chấp nhận period_ledger, truyền vị trí cột, phạm vi dòng của nhật ký, "
        "ngày bắt đầu kỳ đầu và phân loại nguyên văn từng ghi chú trong text_profiles. "
        "Mỗi ghi chú thuộc một nhóm keep, exclude hoặc cancel. Tách trường hợp đã hoàn tất, chưa hoàn tất "
        "và phủ định theo quy định. Dùng read_table bổ sung cột hoặc dòng chưa thấy. "
        "Sau khi công cụ tính tổng và lưu, kiểm bảng tổng cùng các mã đã loại."
    )
    if journal_rows := scope.get("workbook_journal_rows"):
        guidance += (
            f" Phạm vi dữ liệu nhật ký theo đề là từ dòng {journal_rows[0]} đến dòng {journal_rows[1]}. "
            "Công cụ đọc đủ phạm vi này. Phân loại cả ghi chú ở các dòng cuối."
        )
    return guidance
