"""Prepare model instructions for documents and filesystem outputs."""

from ..agent.turns.prompts import DOCUMENT_PROMPT, HANDWRITTEN_FIELDS


def document_system_prompt(
    system_prompt,
    expected_outputs,
    *,
    tree_workflow,
    document_workflow,
    handwritten,
    standard_csv,
):
    if tree_workflow:
        system_prompt = (
            "Thực hiện đề trong container. Không đọc bộ chấm, lời giải mẫu hay truy cập mạng. "
            "Giữ nguyên mọi nguồn. Chỉ ghi ở /tmp và đích theo đề. "
            "Dùng run_shell với python3 theo lô. Ưu tiên chỉ mục đã trích trong container nếu có. "
            "Gọi công cụ cho đến khi tạo và kiểm đủ kết quả thực. Lưu script ở /tmp để sửa và chạy lại. "
            "Tạo bản đầu bằng write_outputs trong 6 lượt đầu, sau đó đối soát. "
            "Khi chọn phiên bản, trích ngày theo đúng NHÃN có hiệu lực, kể cả ngày viết bằng chữ "
            "hay bị xuống dòng. Tuyệt đối tránh lấy max mọi ngày trong tệp vì ngày nháp có thể muộn hơn. "
            "Với bảng tra, dùng csv.DictReader, kiểm tra cột, dấu phân cách, ngày và toàn bộ khóa ghép. "
            "Đường dẫn cần kiểm: " + ", ".join(expected_outputs) + ". "
            "Gom bản trùng theo hash trước khi đọc, giữ ánh xạ tới mọi đường dẫn. Trích chữ PDF theo lô "
            "bằng pdftotext -layout input.pdf - (bắt buộc dấu - cuối để tránh tạo .txt cạnh nguồn). "
            "Nếu thiếu chữ, render các trang scan bằng pdftoppm vào /tmp và OCR hàng loạt bằng "
            "OMP_THREAD_LIMIT=1 tesseract page.png stdout -l vie+eng. Đọc mọi sheet và XML DOCX/XLSX để giữ "
            "cả dấu gạch bỏ. Lưu chỉ mục đường dẫn → nội dung theo trang ở /tmp, "
            "chỉ xem ảnh cho phần chưa rõ. Với gói nén, kiểm toàn vẹn và quyền trước khi ghi, "
            "phân biệt phạm vi kiểm checksum với phạm vi khôi phục. Bản toàn phần thay thế toàn bộ "
            "trạng thái cũ: chọn bản hợp lệ gần nhất tại mốc rồi chỉ nối các gói tăng dần thuộc chuỗi đó. "
            "Kiểm tra điều kiện của từng gói cha trước khi áp gói con, giữ đường dẫn con và áp dấu xóa "
            "đúng cấp. Tính trạng thái cuối trong bộ nhớ trước khi sao chép, tránh tệp sót từ lần trước. "
            "Với log, đọc cả file nén và xoay vòng kể cả tên ghi ngày trước, đổi múi giờ trước khi lọc "
            "ngày, kiểm dòng chưa parse theo định dạng. Tách giờ có hoạt động khỏi tập lỗi cần đếm. "
            "Khi tìm khoảng thiếu, nếu quy chế miễn trừ bảo trì thì trừ các giờ được miễn theo từng "
            "dịch vụ trước khi ghép giờ thiếu liên tiếp và xét độ dài tối thiểu. "
            "Khi xuất toàn bộ cấu hình, dùng shutil.copytree(..., dirs_exist_ok=True) sao chép toàn bộ "
            "cây gốc trước khi sửa bản sao, kể cả tệp ẩn và đuôi ngoài ví dụ. So diff từng khóa và kiểm "
            "thứ tự trường cron (phút, giờ, ngày, tháng, thứ). "
            "Dùng write_outputs sớm để ghi cả cây đích nếu có và báo cáo từ cùng kế hoạch. "
            "Chỉ tạo thư mục cha khi có tệp cần ghi, trừ khi đề yêu cầu thư mục rỗng. "
            "Mở lại JSON và so danh sách đường dẫn thực với kế hoạch, kiểm hash bản sao và sửa sai lệch."
        )
    if document_workflow:
        system_prompt = DOCUMENT_PROMPT + (
            " " + HANDWRITTEN_FIELDS if handwritten else ""
        )
        if standard_csv:
            system_prompt += (
                " Ghi CSV bằng csv.writer với newline='' để giữ nguyên ranh giới cột khi trường chứa dấu phẩy, "
                "dấu ngoặc kép hoặc xuống dòng. Đọc lại bằng csv.reader và so số cột từng dòng với tiêu đề."
            )
    return system_prompt
