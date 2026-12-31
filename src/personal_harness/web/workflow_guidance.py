"""Prepare model instructions for observed web workflows."""

import re

from ..agent.turns.prompts import (
    WEB_RECORD_BATCH_GUIDANCE,
    WEB_RECORD_BATCH_PROMPT,
    WEB_WORKFLOW_PROMPT,
)
from .task_profile import WebTask


def web_system_prompt(system_prompt: str, web_task: WebTask, task_text: str) -> str:
    if web_task.enabled:
        system_prompt = (
            WEB_RECORD_BATCH_PROMPT if web_task.record_batch else WEB_WORKFLOW_PROMPT
        )
        if web_task.service_write and web_task.reconcile_xml:
            system_prompt = (
                "Dùng tệp và giao diện dịch vụ do đề cung cấp. Giữ nguyên tệp nguồn. Không truy cập bộ chấm hoặc lời giải mẫu. "
                "Giữ cookie trong container và chỉ gửi đến origin đã quan sát. Dùng các bảng đã lưu để chọn "
                "riêng hàng trong phạm vi và đang chờ. "
                "Gộp lần đọc chi tiết theo từng bảng, bật download_attachments cho thư. "
                "Dùng load_web_records đọc toàn bộ bảng danh sách và bảng chi tiết trong cùng script. "
                "Khi một trang chi tiết khớp duy nhất với hàng danh sách đã đọc, definitions giữ thêm các trường còn thiếu "
                "từ hàng đó. listing_rows[].fields giữ nguyên các ô gốc, gồm khóa nối và loại chứng từ. "
                "Trong Python, bảng có headers và rows. Mỗi hàng là danh sách ô, dùng dict(zip(headers, row)). "
                "Cộng mọi lần nhập hoặc trả theo khóa đơn gốc và mã hàng. Theo dõi mọi mã chứng từ đã tính. "
                "Nếu có source_data['stock_movements'], dùng các trường order, product, quantity, document và kind "
                "để cộng trừ trong script. Giữ mỗi dòng của mỗi chứng từ và đối chiếu đủ lô nguồn. "
                "source_data['stock_totals'] gộp theo (mã đơn, mã hàng), có total và references. "
                "Đối chiếu các mã chứng từ đã tính với danh sách nguồn trước khi dùng. "
                "Báo lỗi khi mã đơn hay mã hàng của dòng chi tiết bị thiếu sau phép nối. Nếu tất cả tổng kho "
                "bằng 0 dù nguồn có phiếu nhập, mở một trang chi tiết và đối chiếu phép nối trước khi ghi. "
                "Nếu trang đầu tải JavaScript, gộp GET danh sách phiếu, chứng từ kho và thư theo các route đọc "
                "trong script_files. Dùng json_path hoặc fetch_json_pages trong script để nối đủ hàng. "
                "Dùng read_web để lưu danh sách phiếu, danh sách kho, chi tiết hết các chứng từ kho và XML thư. "
                "Công cụ chuẩn hóa dữ liệu JSON từ các lô đã lưu. Gửi thao tác API bằng fetch_json hoặc submit_web_json. "
                "Nếu chứng từ kho trong danh sách chỉ có mã, đọc chi tiết cho mọi mã khớp với đơn cần xử lý "
                "theo route chi tiết đã thấy. Đọc toàn bộ dòng chi tiết cho từng mã, rồi gộp theo khóa đơn. "
                "Khi JSON thư chỉ trả tên XML, đọc các trang thư với download_attachments=true và "
                "attachment_template lấy từ JavaScript, thay biểu thức mã hóa tên tệp bằng {filename}. "
                "build_json nạp sẵn source_data['invoices'] khi đã tải được XML đã nhận dạng. Dùng "
                "i['seller']['mst'], i['header']['khhdon'], i['header']['shdon'], i['header']['sopo'] "
                "và int(i['payment']['tgtttbso']). Mỗi hóa đơn giữ message_url, message_fields và file_path. "
                "Nối qua mã đơn gốc trong XML, số chứng từ và bảng thư. Kiểm đủ từng thành phần khóa ghép "
                "và khóa duy nhất. Nếu toàn lô không khớp dòng sổ, đối chiếu từng cột trên một cặp có thật. "
                "Đọc XML gốc cho tệp chưa có bản ghi nhận dạng, theo đúng nhánh và chữ hoa thường của thẻ. "
                "Chỉ in số dòng, mã ghép được và lỗi cụ thể khi kiểm tra. Giữ toàn văn trong các tệp đã tải. "
                "Trong chỉ mục PDF, dùng các dòng marked_rows có mark=selected riêng cho từng bảng khi có ô đánh dấu. "
                "Có thể dùng selected_pdf_rows(index_path, active_label=nhãn_trong_quy_chế) để lấy dict theo tên PDF, "
                "mỗi giá trị là các dòng chọn bằng dấu hoặc bằng nhãn chữ. "
                "Với trạng thái bằng chữ, dùng row_preview hoặc pages[].text trong index_path để chọn dòng theo quy chế. "
                "build_json nạp source_data['purchase_orders'] theo tên PDF khi có chỉ mục đơn. Dùng sellers[].tax_id và "
                "items[].quantity, unit_price, line_total. items[].codes giữ các cách OCR đọc mã hàng. "
                "Nếu hai lần đọc khác nhau, đối chiếu mã và tên hàng với chứng từ kho và ảnh PDF. "
                "Báo lỗi dữ liệu khi chưa xác định được người bán hoặc dòng được chọn. "
                "Xem ảnh riêng khi chỉ mục thiếu hoặc "
                "có số mâu thuẫn. Đối chiếu số lượng nhân đơn giá với thành tiền khi nguồn có cả ba. "
                "build_json có source_data['ledger_rows'] khi nhận diện được sổ và ngày chốt. Danh sách đã lọc theo ngày, giữ nguyên "
                "cột và kiểu chuỗi từ CSV. Lọc trạng thái rồi tính theo khóa ghép đầy đủ và dấu hạch toán. "
                "Dùng source_data['settlements'] nếu có mã phiếu, với remaining và references đã tính từ khóa "
                "người bán, ký hiệu và số hóa đơn. "
                "signed_totals(rows, key_fields, sign_field=..., value_field=..., signs=..., reference_field=...) "
                "trả dict khóa tuple, mỗi giá trị có total và references. Lọc trạng thái và ngày trước khi gọi. "
                "Tính số dư nguyên và giữ mã mọi dòng đã tính cho mỗi bản ghi, kể cả khi bị từ chối theo điều kiện khác. "
                "Tính toàn bộ kết quả theo thứ tự ưu tiên của quy chế. "
                "Ghi kế hoạch gồm bản ghi, kết quả, địa chỉ và mã thư gốc vào /tmp, rồi gán kết quả đúng cấu trúc "
                "cho result trong build_json để lưu và mở lại báo cáo sớm. Kiểm tập mã trong result bằng đúng "
                "tập mã còn chờ thuộc phạm vi đã chọn từ danh sách. Truyền Python thuần cho build_json. "
                "Lưu và kiểm báo cáo trước khi ghi quyết định hoặc gửi thư. Dùng dữ liệu trong báo cáo đã kiểm "
                "để thực hiện thao tác. Khi form hiện trang xác nhận, "
                "có thể dùng submit_checked_form trong update_web_state với expected_preview là nhãn và giá trị "
                "đã thấy trên trang xác nhận, gồm mã bản ghi và mã lý do nếu có. Khi dùng submit_form và fetch_page "
                "có sẵn trong update_web_state, cookie theo origin được giữ. Form POST đã quan sát có thể "
                "xác nhận tự động khi đủ nhãn, giá trị và cùng đích. Nếu response còn confirmation, đối chiếu "
                "preview rồi gửi form xác nhận với captured_page và các trường trả về. "
                "Đọc lại từng quyết định đã lưu. Nếu phải trả lời thư, dùng form gửi thư đã quan sát, điền người gửi "
                "và mã từ đúng thư gốc, xác nhận đủ bước và kiểm bằng chứng đã gửi một lần. "
                "Với giao diện JavaScript, gửi JSON theo đúng action và payload quan sát trong mã giao diện, "
                "rồi GET trạng thái hoặc hộp thư đã gửi bằng endpoint đọc của giao diện. "
                "Trong update_web_state, sau khi đọc lại toàn bộ quyết định và xác nhận các thư cần gửi, "
                "gán verified_records là dict theo mã bản ghi, giá trị là trạng thái và mã lý do đã đọc lại "
                "với tên trường giống báo cáo. Nếu còn thiếu quyết định hoặc thư, in đúng mã còn thiếu."
            )
        if web_task.record_batch:
            system_prompt += " " + WEB_RECORD_BATCH_GUIDANCE
            if web_task.price_update:
                system_prompt += (
                    " Với báo cáo đổi hay giữ một trường, dùng from task_web import compare_saved_fields. "
                    "Truyền before, planned, read_back dạng dict mã → dict giá trị đã chuẩn hóa, "
                    "và report_field là tên trường báo cáo xét. Lưu before và planned trước lần ghi đầu. "
                    "Sau GET dùng changed và unchanged cho JSON, kèm căn cứ của từng mục giữ nguyên. "
                    "Xử lý các mã trong unverified theo trạng thái thực trước khi chốt."
                )
            if web_task.stock_count:
                system_prompt += (
                    " Khi quy chế yêu cầu quy ngược số dư về cuối ngày kiểm kê, dùng "
                    "from task_web import balances_at_cutoff. snapshot là dict (kho, mã_hàng) → tồn hiện tại. "
                    "movements gồm ((kho, mã_hàng), ngày, biến động có dấu, tham chiếu), đã lọc đúng "
                    "trạng thái theo quy chế và đọc đủ trang. Truyền cutoff và snapshot_date, lấy at_cutoff "
                    "và movements theo từng khóa. So với số kiểm đếm để tính chênh lệch trước khi ghi. "
                    "Kiểm riêng các dòng không rõ dấu hoặc ngày trong danh sách gốc. "
                    "Khi lập phiếu qua submit_form trong script, đặt capture_forms=True ở mọi lần gửi đầu. "
                    "Nếu trả confirmation, kiểm mã hàng, kho và số lượng trên preview. Dùng captured_page "
                    "đã trả về để gửi form xác nhận cùng trường ẩn. URL của phản hồi POST có thể không mở được "
                    "bằng GET. Kiểm phiếu đã lập trên danh sách theo số biên bản rồi mới cập nhật báo cáo. "
                    "Với form bảng có trường riêng theo mã hàng, trước POST đầu tiên dùng "
                    "from task_web import plan_filtered_form_posts. Truyền URL trang tồn, filters theo "
                    "tên trường GET đã thấy, row_fields là tên trường trên form → delta cho mọi mã cần đổi, "
                    "shared_fields gồm các giá trị chung đã thấy, kể cả số biên bản, và page_field là tên tham số "
                    "trang trên liên kết. Hàm đọc các liên kết cùng phạm vi và kiểm đủ trường của cả lô. "
                    "Dùng từng bộ page_url, form_url và fields trả về để gọi submit_form. Chỉ truyền các ô nhập "
                    "và số biên bản. Bỏ trường ẩn khỏi fields để dùng đúng phạm vi do form cung cấp. Nếu đang tiếp tục "
                    "sau lỗi, đối chiếu các phiếu đã lưu rồi lập kế hoạch chỉ cho các dòng còn thiếu."
                )
                if web_task.stock_write_scope:
                    system_prompt += (
                        " Dùng cùng danh sách chênh lệch để ghi báo cáo và lập phiếu. Khi đã lưu báo cáo, "
                        "đối chiếu từng mã và số lượng trước POST. Nếu dữ liệu nguồn làm thay đổi bản tính, lưu "
                        "báo cáo đã đối soát trước khi gửi các phiếu còn thiếu."
                    )
                if web_task.stock_count_window:
                    cutoff, snapshot_date = web_task.stock_count_window
                    system_prompt += (
                        f" Lọc danh sách chứng từ theo kho và khoảng sau {cutoff} đến hết {snapshot_date} "
                        "ngay khi thấy form GET, trước khi đọc trang kế tiếp hoặc tính chênh lệch. Trong script "
                        "dùng from task_web import fetch_filtered_page. Truyền URL trang danh sách và dict "
                        "tên trường lọc đã thấy → kho và cả hai mốc ngày theo định dạng của giao diện. Hàm giữ "
                        "trường ẩn và các bộ lọc đã có trên URL. Nếu trang chỉ ghi tham số trong hướng dẫn, dùng "
                        "urlencode cho các tham số đã thấy. Kiểm ngày nhỏ nhất, lớn nhất, kho và số dòng sau lọc. "
                        "Nếu còn nhiều trang, dùng fetch_numbered_pages(trang_đã_lọc, page_field=...) từ "
                        "task_web để theo liên kết đã quan sát, sau đó kiểm số chứng từ duy nhất. "
                        "Mở chi tiết các chứng từ phù hợp theo link trên dòng, "
                        "rồi dùng stock_ledger_movements(load_web_records(batch_index_path), signs=..., "
                        "expected_documents=...) để bóc dòng và kiểm đủ chứng từ. Với trang JSON riêng, dùng dict "
                        "URL → dữ liệu JSON đã đọc. expected_documents gồm các cặp "
                        "(kho, số chứng từ) trong danh sách đã lọc đúng ngày và loại có tính. Nếu số chứng từ chỉ "
                        "hiện trong tiêu đề trang chi tiết, truyền dict link chi tiết đã đọc trên dòng danh sách "
                        "→ (kho, số chứng từ). Kết quả truyền thẳng "
                        "cho balances_at_cutoff. Nếu giao diện đọc phiếu kho bằng API, dùng stock_api_movements "
                        "từ task_web với URL danh sách, detail_template đã thấy (thay vị trí mã phiếu bằng {id}), "
                        "warehouse, cutoff, snapshot_date, signs theo loại phiếu và cookie_file. Hàm đọc các trang "
                        "và bắt buộc lấy đủ dòng hàng của từng phiếu trong phạm vi. Dùng trực tiếp kết quả này "
                        "cho balances_at_cutoff trong cùng script tính trước khi lập phiếu. "
                        "Trước lần gửi đầu tiên, chạy from task_web import plan_stock_count_adjustments. "
                        "Truyền counted là dict (kho, mã_hàng) → số kiểm đếm của các dòng đủ điều kiện, "
                        "balances là kết quả balances_at_cutoff, loss_rates là dict theo cùng khóa, "
                        "chỉ có mã thuộc đơn vị và nhóm có định mức theo quy chế; chia phần trăm cho 100. "
                        "In bảng kiểm cho từng mã gồm số đếm, tồn ngày chốt, delta và loss_limit. "
                        "Dùng chính delta khác 0 để lập phiếu và within_loss_limit để chọn mã phân loại theo "
                        "quy chế. Giữ bảng này trước lần ghi để đối chiếu số phiếu và báo cáo sau đó."
                    )
            if web_task.delivery_receipts:
                system_prompt += (
                    " Nếu quy trình giới hạn theo số còn phải giao, dùng plan_capped_receipt từ task_web sau "
                    "khi kiểm hợp lệ phiếu giao và đơn mua. Đọc chi tiết mọi đơn trong một lô read_web. "
                    "Dùng receipt_order_rows(page) từ task_web để lấy order_rows trực tiếp từ bảng đơn trước POST. "
                    "Lấy page từ load_web_records(batch_index.path) hoặc tệp JSON data_path của read_web. "
                    "Truyền delivery_rows với counted, damaged từ số đếm trên phiếu giao. Lưu order_rows cùng plan "
                    "của từng cặp trước khi gửi và dùng chính lines[*].to_receive để lập phiếu. "
                    "Nếu read_web trả receipt_plans, đối chiếu mã, ảnh nguồn, trạng thái đơn và kho rồi dùng lại "
                    "từng dòng đã tính ở đó cho cả phiếu nhập và thống kê chênh lệch. "
                    "Chỉ điền các dòng có số thực nhập lớn hơn 0, "
                    "phân biệt captured_page của phiếu đã lưu với confirmation. Chỉ gửi xác nhận khi công cụ có "
                    "confirmation. Khi phản hồi đã lưu, mở chứng từ mới đọc lại thay vì gửi lại form nhập. "
                    "bỏ các trường số lượng tùy chọn bằng 0 và giữ chúng trong kế hoạch đối soát. Sau khi lưu, dùng "
                    "reconcile_delivery_receipts từ task_web. plans là dict khóa (số phiếu giao, số đơn mua) → plan "
                    "đã lưu trước POST. saved_receipts dùng cùng khóa, mỗi giá trị là dict mã hàng → số nhập đọc trên "
                    "các dòng phiếu nhập đã lưu, có thể đọc từ tables của phản hồi form nếu đủ dòng. "
                    "Nếu kiểm bằng cùng đơn mua và chưa có phiếu khác xen vào, dùng receipt_quantities_from_orders "
                    "với order_rows ban đầu và receipt_order_rows của trang vừa đọc lại. Nếu lệch, kiểm số phiếu và các dòng thực lưu "
                    "trước khi quyết định sửa hoặc hủy. discrepancy_codes ánh xạ damaged, excess và shortage đến mã theo "
                    "quy trình. Dùng discrepancies và total_value để ghi báo cáo. Nếu có unverified, kiểm lại đúng "
                    "số phiếu và các dòng thực lưu trước khi kết luận. Sau đó đọc lại tất cả dòng đơn. "
                    "Nếu quy trình chỉ cho đóng khi còn thiếu và nhà cung cấp xác nhận sẽ không giao tiếp, dùng "
                    "check_receipt_close(plan, read_back, final_delivery_note=...). read_back là số đã nhận "
                    "đọc lại theo từng dòng. Chỉ truyền final_delivery_note khi nguyên văn phiếu nói rõ phần "
                    "còn thiếu sẽ không giao. Nếu can_close=true và form cần lý do dạng văn bản, dùng kết quả "
                    "close_reason làm giá trị trường lý do. Giữ nguyên ý phần còn thiếu sẽ không giao tiếp. "
                    "Mã đối soát và mã từ chối chỉ dùng theo các trường quy chế chỉ định. "
                    "Sau khi đóng, đọc lại đúng đơn và đối chiếu trạng thái cùng lý do đã lưu nếu hiển thị."
                )
        if web_task.mail_labels:
            system_prompt += (
                " Mỗi thư được yêu cầu phải có một dòng riêng cho từng nhãn nguyên văn: "
                + ", ".join(web_task.mail_labels)
                + "."
            )
            if re.search(r"<số (?:tiền|nguyên)>\s+đ\b", task_text):
                system_prompt += " Dòng số tiền dùng chữ số liền nhau, theo sau là một dấu cách và đơn vị đ."
        if re.search(
            r"\b(?:tháng dương lịch|tháng [^.\n]{0,35}theo lịch)\b", task_text
        ):
            system_prompt += (
                " Khi tính số tháng theo lịch, dùng from task_web import add_calendar_months, parse_calendar_date. "
                "Hàm nhận ngày dạng chuỗi hoặc date và trả date. Đọc bảng thời hạn và bảng lịch sử nguồn trước khi tính."
                " Khi quy chế quy định thay mốc và hợp nhất các khoảng, dùng calendar_expiry(start, months, "
                "reset_dates=[], extension_periods=[]) từ task_web hoặc trực tiếp trong build_json. "
                "Lọc riêng các sự kiện được phép thay mốc và các khoảng được phép gia hạn theo quy chế. "
                "Đối soát một mục có thay mốc và một mục có khoảng giao nhau nếu nguồn có các tình huống đó."
            )
        if re.search(r"\b(?:phần còn|số lượng còn)\s+giao\b", task_text):
            system_prompt += (
                " Khi chính sách có thay thế rồi hủy lần thay thế gần nhất, dùng from task_web import remaining_quantities. "
                "Hàm nhận initial là dict theo khóa nghiệp vụ gốc, revisions là cặp (khóa, số lượng mới hoặc None khi hủy) "
                "đã lọc và xếp thứ tự theo quy chế, fulfilled là cặp (khóa, số lượng) đã lọc theo đúng chứng từ, "
                "trạng thái và ngày. Dùng khóa ghép mã hàng và kho khi quy chế tính riêng từng kho. "
                "Hàm trả phần còn lại từng khóa. Cộng theo mã hàng sau khi đối trừ từng kho."
            )
    if web_task.verify_plan:
        system_prompt += (
            " Trước lần ghi đầu tiên vào dịch vụ, tính các giá trị sẽ gửi bằng dữ liệu mới nhất, rồi gọi record_web_plan. "
            "Đối chiếu giá trị đã chọn với giá trị nguồn có thể mâu thuẫn và kiểm các điều kiện tính trên cả nhóm bản ghi. "
            "Lưu riêng thao tác, giá trị, mã dòng và căn cứ, kể cả quyết định không gửi. "
            "Đọc lại kế hoạch đã lưu để thực thi trong lượt kế tiếp."
        )
        if web_task.mail_plan_day:
            system_prompt += (
                " Trước khi chốt kế hoạch, duyệt từng người gửi trong latest_by_sender. "
                "Đối chiếu tiêu đề và nguyên văn thân thư, gồm cả thư không có tệp. "
                "Khi tiêu đề xác nhận đặt hàng và thân thư có số lượng cụ thể cùng yêu cầu phản hồi, "
                "đánh giá theo điều kiện lập đơn trong đề. Phân biệt với thư nói rõ chưa đặt hoặc chỉ hỏi giá. "
                "Kiểm riêng phạm vi gửi thư. Khi đề yêu cầu đặt hàng hoặc báo tổng tiền, thư chỉ hỏi đơn giá "
                "không đủ điều kiện gửi nếu không có yêu cầu báo tổng tiền. "
                "Lập phản hồi cho trường hợp cần gửi, và ghi mã thư mới nhất cùng lý do loại trong checks."
            )
    return system_prompt
