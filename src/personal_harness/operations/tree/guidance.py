"""Prepare model instructions for indexed filesystem workflows."""

import json
from collections.abc import Sequence


def tree_system_prompt(expected_outputs: Sequence[str]) -> str:
    return (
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


def summary_index_guidance(inventory: dict) -> str:
    if not (summary := inventory.get("summary")):
        return ""
    guidance = (
        f" Dùng import json; meta=json.load(open({summary!r})). "
        "meta['duplicates'] là các nhóm đường dẫn tuyệt đối giống byte, "
        "không có khóa này trong data. Chuyển sang đường dẫn tương đối nếu đề yêu cầu. "
    )
    if inventory.get("duplicates"):
        guidance += "Đã phát hiện nhóm trùng, đối chiếu báo cáo với meta['duplicates']. "
    return guidance


def indexed_sources_text(inventory: dict, documents: dict[str, str]) -> str:
    document_text = (
        "\n\nTài liệu dẫn chiếu trong đề (có thể lỗi OCR):\n"
        + "\n".join(f"{name}\n{text}" for name, text in documents.items())
        if documents
        else ""
    )
    return document_text + (
        "\n\nĐÃ đọc hàng loạt trong container. Nếu cần kiểm tra thêm và có run_shell, dùng "
        f"import json; data=json.load(open({inventory['index']!r})). "
        "data là dict đường dẫn tuyệt đối → dict sha256, text (các trang ngăn bằng \\f, "
        "tệp tar chỉ liệt kê tên thành viên), ocr_pages và error nếu có. "
        "Mỗi dict có text còn chứa dates=[{before,iso},...] với ngữ cảnh ngay trước "
        "từng ngày và ngày ISO đã chuẩn hóa. Dùng dates để chọn mốc theo nhãn, soát "
        "các tệp thiếu mốc bằng ảnh gốc trước khi loại. "
        "sha256_mismatch là tệp có SHA-256 thực khác bảng CSV/TSV cùng thư mục, "
        "cần kiểm tra phạm vi báo cáo theo đề. Tách lỗi checksum khỏi lỗi quyền, trạng thái. "
        "Đọc các phụ lục còn lại. Ưu tiên công cụ chuyên biệt nếu có. "
        "Không đọc lại từng tệp. OCR có thể mất dấu "
        "gạch, tích hoặc cột, dùng view_image để xác minh riêng phần này. "
        "Nếu có sheets, gọi view_image cho các ảnh ghép bảng liên quan thay vì mở từng "
        "trang. top_to_bottom liệt kê [nguồn, số trang thực] từ trên xuống. Bảng ghép "
        "chỉ là gợi ý, vẫn đối chiếu quy định và các tệp khác từ data. "
        "Tổng quan: " + json.dumps(inventory, ensure_ascii=False)
    )


def classification_sources_text(evidence: dict, hints: dict | None) -> str:
    text = (
        "\nNội dung tệp chữ và hàng tra cứu ứng viên theo từng đường dẫn. "
        "Với bảng ảnh đã nhận diện cột dấu: tick là dòng đánh dấu chọn, cross là "
        "dòng gạch chéo, plain là hàng không có cột dấu rõ. Đối chiếu ảnh nếu OCR thiếu chữ. "
        "Lọc giá trị trống, ngày và hiệu lực theo quy chế.\n" + json.dumps(evidence, ensure_ascii=False)
    )
    if hints:
        text += (
            "\nNhãn ứng viên có cả tên trường và định dạng khớp trong OCR của từng ảnh. "
            "Kiểm ảnh gốc để giữ đúng loại và hiệu lực của mỗi giá trị: "
            + json.dumps(hints, ensure_ascii=False)
        )
    return text


JOIN_GUIDANCE = (
    " Đã tìm thấy CSV liên kết. Với mỗi tệp có joins trong chỉ mục, dùng Python "
    "duyệt data[path]['joins'][đường_dẫn_bảng_tra] gồm {row, matches}. Đây là "
    "ứng viên khớp cột chung. Kiểm lại khóa, điều kiện giá trị trống, trạng thái, "
    "ngày hiệu lực và ưu tiên theo quy chế trước khi tổng hợp. Xử lý riêng mã thay "
    "thế theo bảng tra dù không khớp regex. Kiểm cả dòng không khớp và bảng gốc."
)

LOG_GUIDANCE = (
    " Các tệp log đã được parse cả bản nén. Dùng summarize_logs ngay sau khi đọc ảnh. "
    "Đọc bảng gốc và phụ lục, chỉ dùng dòng được duyệt. Phân biệt ánh xạ đầu ngày "
    "với bàn giao theo giờ trong changes. Khi chép bảng ánh xạ, giữ tiêu đề cột và dấu "
    "tích hoặc chéo của từng dòng trong record_image_text để kiểm lại kế hoạch. "
    "Hủy lịch thì bỏ giờ cũ, gia hạn thì cộng "
    "giờ mới. Kiểm audit và báo cáo đã ghi, nếu cần sửa quy tắc thì gọi lại công cụ. "
    "Không tự viết lại parser. events trong chỉ mục gồm [ISO,level,service,code,line]."
)

MATRIX_GUIDANCE = (
    " matrices ghi dấu từng hàng từ hình học bảng, mỗi chuỗi tương ứng một hàng "
    "từ trên xuống, + là tích và - là chéo, chỉ gồm các cột ô chọn từ trái sang phải. "
    "Dùng để đối chiếu tất cả cột liên đới theo đúng hàng, ngày, trạng thái và phụ lục. "
    "Đối chiếu tên đầy đủ theo từng hàng trên ảnh gốc. Nếu tên trong phiếu không "
    "khớp bản chép, kiểm lại ảnh trước khi từ chối vì có thể chép nhầm tên."
)

CONFIGURATION_GUIDANCE = (
    " Xác nhận danh sách tệp hiện có bằng text_files và ls -a. Nếu đồng bộ chỉ khi "
    "tệp tồn tại thì không yêu cầu quyền trên tệp vắng mặt. Không tạo tệp đó. "
    "Lập bảng phiếu → tệp bị tác động thực tế → quyền theo ngày. Đọc hết phụ lục, "
    "kể cả các yêu cầu bổ sung độc lập. Khi có bảng nhiều dòng phải đọc cả những "
    "dòng được tích, đừng dừng ở đề xuất bị gạch. Soát giờ và phút cron đã ghi."
)

COPY_CHOICE_GUIDANCE = (
    " Đối chiếu tài liệu trước khi chọn công cụ. Chọn phiên bản theo ngày dùng "
    "select_versions, phân nhóm theo nhãn dùng classify_tree, sao chép theo "
    "danh sách dùng save_copies. Nếu cấu trúc khác, dùng run_shell."
)

CLASSIFICATION_GUIDANCE = (
    " Dùng classify_tree ngay để gán visual_labels cho mọi đường dẫn từ ảnh ghép "
    "và bảng chữ, cả [] khi loại. Gán cả tệp TXT, DOCX, XLSX và CSV không có "
    "joins. Với bảng có joins, công cụ tự tính từ lookup. Chú ý từng hàng, nhãn, "
    "dấu gạch, dấu chọn và ngoại lệ. Đối với tệp ảnh có cả ảnh gốc và ảnh ghép, "
    "dùng ảnh gốc kiểm từng dòng được tích trước khi gán danh sách rỗng. "
    "Kiểm tra lại unclassified và ảnh còn lại."
    " Chú thích digits ghi độ dài toàn bộ sau chuẩn hóa. Nhãn có dấu ? là "
    "ứng viên đúng độ dài và tiền tố, vẫn cần kiểm ngoại lệ. Kiểm "
    "cả độ dài lẫn tiền tố và nhãn nghiệp vụ, không khớp một phần dãy dài. "
    "Phân biệt số của tổ chức (thuế, tổng đài) với số cá nhân theo quy định. "
    "Ghi chú ngoài mẫu số đã nêu đối chiếu độ dài và cả tiền tố trong quy chế. "
    "Nếu một tệp có số ngoài mẫu, chỉ gán nhãn tương ứng khi có dòng khác khớp "
    "hoặc ảnh gốc xác nhận OCR đọc sai. "
    "So mã đã chuẩn hóa với danh sách miễn trừ trước khi quyết định. "
    "Đọc đủ mọi cột trên một dòng, một tệp có thể có nhiều nhãn. Dùng compact_text "
    "nếu có để đối soát số đã nối dấu chấm, dấu cách, gạch ngang. Chỉ xét cả dãy, "
    "kể cả dạng quốc tế hoặc tách bởi dấu chấm. Không thay kết quả bằng regex "
    "mới trên văn bản thô sau khi đã xác minh. Sửa qua classify_tree."
    " Với ngoại lệ có điều kiện theo tiền tố hoặc độ dài, tên nhãn một mình "
    "không đủ để loại. Kiểm từng giá trị trên dòng tick theo đúng khoảng đầu số "
    "và bảng miễn trừ. Không loại cả dòng chỉ vì "
    "tên trường giống ví dụ của ngoại lệ."
    " Với dòng OCR đánh dấu tick/cross, đối chiếu mỗi loại với chính dòng tick "
    "chứa dữ liệu. Nếu tệp đã đọc được hộ chiếu từ một chữ cái và nhóm chữ số, "
    "kiểm đúng loại theo nhãn trường; chỉ thêm định danh số khi có một giá trị "
    "riêng, đầy đủ và còn hiệu lực."
)

VERSION_GUIDANCE = (
    " Dùng select_versions để trích từng nhóm, loại và ngày có nhãn, loại bản "
    "không hợp lệ và ghi cả cây đích cùng báo cáo. Lấy categories và template "
    "từ quy định, cutoffs từ bảng mốc, kiểm tra các ngoại lệ bằng ảnh. "
    "Kiểm review_unparsed và sửa quy tắc khi cần. Dấu bị gạch hoặc đánh chéo "
    "không có hiệu lực dù OCR đọc được chữ. Không đưa vào omit hay danh sách "
    "giữ lại chỉ vì có dòng bị gạch. Soát dấu được chọn từng ảnh theo đường dẫn."
    " Phân biệt bản được sao chép và ngoại lệ chỉ giữ ở nguồn. Xác định ý nghĩa "
    "mỗi khóa JSON từ quy định trước khi lập danh sách, không suy từ tên khóa."
)

RESTORE_GUIDANCE = (
    " Dùng restore_layers để dựng cây từ đúng một bản toàn phần và chuỗi tăng dần. "
    "Xem các ảnh ghép trong sheets để đối chiếu tình trạng từng gói trước khi chọn."
)

COPY_GUIDANCE = (
    " Khi đã phân loại xong, dùng save_copies để ghi ngay báo cáo và mọi bản sao "
    "bằng danh sách source, target. Không cần viết lệnh sao chép từng tệp."
)

ARCHIVE_GUIDANCE = (
    " archive_timeline sắp GIẢM dần [ngày ISO,tệp,cha] từ bảng kê. null là "
    "không có cha, ? là cha không có trong bảng. Xác định mốc yêu cầu, "
    "chọn bản toàn phần mới nhất hợp lệ không sau mốc. Đình chỉ hoặc lỗi "
    "ở một bản gia tăng chỉ chặn chính nó và hậu duệ, KHÔNG làm mất hiệu "
    "lực bản cha. Bản toàn phần đứng một mình vẫn khôi phục được với "
    "không có bản gia tăng. Xét sha256_mismatch độc lập trên mọi chuỗi thuộc phạm vi "
    "kiểm, kể cả chuỗi cũ. Tách danh sách thư mục bị từ chối khỏi directories. "
    "Dùng restore_layers với cutoff và blocked theo ảnh. Công cụ tự chọn "
    "chuỗi, tính tên tệp sai checksum tới mốc và xác minh cây. Không giải nén tay."
)
