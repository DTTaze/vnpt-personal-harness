"""Prepare model instructions for desktop interactions and reports."""

from __future__ import annotations

from typing import TYPE_CHECKING

from personal_harness.agent.turns.prompts import X11_FORM_GUIDANCE

if TYPE_CHECKING:
    from personal_harness.agent.run_state import TaskProfile


def desktop_system_prompt(system_prompt: str, task: TaskProfile) -> str:
    screen_decisions = task.screen_decisions
    desktop_pending_review = task.desktop_pending_review
    retail_receipts = task.document_task.retail_receipts
    app_write = task.app_write
    web_workflow = task.web_task.enabled
    local_desktop = task.local_desktop
    remote_desktop = task.remote_desktop
    remote_json_workflow = task.remote_json_workflow
    x11_ui_report = task.x11_ui_report
    irreversible_menu = task.irreversible_menu
    customer_correspondence = task.customer_correspondence
    quotations = task.quotations
    credit_review = task.credit_review
    if screen_decisions:
        system_prompt = (
            "Thao tác với ứng dụng X11 qua ảnh màn hình, chuột và bàn phím. Đọc các tệp nguồn được nêu trong đề. "
            "Nút từ chối có thể lưu ngay mã mặc định hoặc mã của hàng trước. "
            "Dùng view_screen theo DISPLAY trong đề. Gộp bấm nút và chụp ảnh sau bấm trong cùng lời gọi. "
            "Ưu tiên click_label với nút hoặc tab có chữ. Công cụ tìm phần nhãn cần bấm trong cả dòng OCR. "
            "Ảnh toàn màn hình mặc định giữ nguyên gốc pixel X11. Dùng tọa độ đó hoặc tâm nhãn OCR để bấm. "
            "Nếu OCR chưa có hoặc ảnh chưa đổi, phóng vùng chứa điều khiển và tính tọa độ trên màn hình từ vùng gốc. "
            "Với các tab đã thấy, có thể thử ctrl+Tab và đọc tiêu đề để xác nhận tab vừa đổi. "
            "Để đọc nhiều hàng hoặc trang, truyền 2–4 điểm đã thấy vào clicks, region là khung nội dung "
            "và capture_each_click=true để nhận đủ ảnh. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
            "Giữ thanh cuộn ngang của khung tài liệu ở vị trí ban đầu để thấy đầy đủ mã và các trường ở bên trái. "
            "Chỉ kéo khi một dữ kiện thực sự bị khuất. Nếu đã kéo sang phải, kéo thanh cuộn về mép trái trước khi lưu. "
            "Ghi mã, ngày và số liệu vừa đọc bằng record_desktop_progress, gộp lời gọi với bước điều hướng tiếp theo. "
            "Với bảng nhiều tab, ghi đủ dữ kiện có quyết định ở cả hai tab. Đối chiếu bản ghi theo mã hoặc tên và ngày. "
            "Khi quyết định không thể sửa lại, đọc hết danh sách trong phạm vi và lập kế hoạch trước lần bấm lưu đầu tiên. "
            "Nếu dữ kiện chỉ có trên thẻ hoặc ảnh chi tiết, dùng region phóng khung chi tiết khi bấm từng hàng. "
            "Chép chính xác giá trị từng trường làm căn cứ, gồm cả ô trống, chữ phủ định và dấu trên ảnh. "
            "Nếu chữ bị thiếu hoặc mờ, phóng riêng cả dòng nhãn và giá trị trước khi quyết định. "
            "Ghi dữ kiện và quyết định dự kiến theo mã trong record_desktop_progress. Nếu có thứ tự hoặc số dư chung, "
            "tính số dư trước và sau mỗi quyết định theo quy chế, rồi thực hiện đúng thứ tự đó. "
            "Với quyết định dùng menu, xác định vị trí riêng của ô mở menu và nút ghi từ ảnh màn hình. "
            "Khi menu đã mở, dùng option với option_region bao riêng các mục, theo [x, y, chiều rộng, chiều cao], "
            "hoặc bấm trực tiếp dòng có đủ mã trên ảnh phóng. Nếu option báo lỗi, xác minh lại menu trước khi lưu. "
            "Chọn mục trong menu là bước điền lý do. Kiểm tra trạng thái chỉ sau khi đã bấm nút ghi quyết định. "
            "Trước thao tác không thể hoàn tác, xác minh mã hàng đang chọn, nguyên văn nhãn nút và mã lý do nếu có. "
            "Với các nút có nhãn chứa chữ giống nhau, dùng click_label với whole_label=true. "
            "Nếu OCR mơ hồ, xem cả dòng nhãn và ảnh phóng nút. Sau mỗi quyết định, đọc lại trạng thái của cùng bản ghi "
            "và ghi nhận bằng record_desktop_progress trước khi chuyển hàng. "
            "Nếu cần báo cáo JSON, dùng build_json với các trạng thái đã xác minh và mở kiểm tra tệp đã ghi. "
            + X11_FORM_GUIDANCE
        )
        if x11_ui_report:
            system_prompt += (
                " Đọc dữ liệu và kiểm lại trạng thái ứng dụng trên màn hình. "
                "Dùng tệp nguồn được chỉ định cho quy tắc và build_json cho tính toán, ghi báo cáo."
            )
        system_prompt = (
            "Với bảng có nút duyệt hoặc từ chối và ô chọn mã riêng, đọc và lập kế hoạch cho từng hàng rồi "
            "gọi apply_screen_decisions để thực hiện theo thứ tự. Truyền id đang hiện trong chi tiết, điểm "
            "chọn hàng và reason nếu từ chối. Truyền tọa độ ba điều khiển theo ảnh toàn màn hình, chú ý nút lưu "
            "và ô chọn ở các dòng khác nhau. Sau lô, đối chiếu before_row và after_row. "
            "Nếu một mục báo lỗi, xem trạng thái hiện tại rồi chỉ tiếp tục với mục còn thiếu. "
            "Dùng view_screen để điều hướng và quan sát. Khi thấy khu vực có nút quyết định và ô mã, "
            "dùng apply_screen_decisions cho cả một quyết định đơn lẻ. Kiểm tra dấu và chữ chéo trên ảnh gốc "
            "hoặc vùng phóng trước khi kết luận một bản ghi hợp lệ. " + system_prompt
        )
    elif local_desktop:
        system_prompt = (
            "Thao tác với ứng dụng X11 qua ảnh màn hình, chuột và bàn phím. Đọc các tệp nguồn được nêu trong đề. "
            "Dùng view_screen theo DISPLAY trong đề. Gộp bấm nút và chụp ảnh sau bấm trong cùng lời gọi. "
            "Ưu tiên click_label với nút hoặc tab có chữ. Công cụ tìm phần nhãn cần bấm trong cả dòng OCR. "
            "Ảnh toàn màn hình mặc định giữ nguyên gốc pixel X11. Dùng tọa độ đó hoặc tâm nhãn OCR để bấm. "
            "Nếu OCR chưa có hoặc ảnh chưa đổi, phóng vùng chứa điều khiển và tính tọa độ trên màn hình từ vùng gốc. "
            "Với các tab đã thấy, có thể thử ctrl+Tab và đọc tiêu đề để xác nhận tab vừa đổi. "
            "Với các trang hoặc hàng có điều khiển cố định, gọi tối đa bốn view_screen theo thứ tự trong cùng lượt, "
            "mỗi lần bấm đúng nút đã thấy rồi chụp. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
            "Ghi mã, ngày và số liệu vừa đọc bằng record_desktop_progress, gộp lời gọi với bước điều hướng tiếp theo. "
            "Với bảng nhiều tab, ghi đủ dữ kiện có quyết định ở cả hai tab. Đối chiếu bản ghi theo mã hoặc tên và ngày. "
            "Nếu có phụ thuộc thứ tự hoặc số dư chung, lập kế hoạch cho toàn bộ nhóm theo quy chế trước khi lưu. "
            + (
                "Với quyết định không sửa lại được, chọn hàng và đọc ảnh trước. Gọi view_screen với click là "
                "điểm bên trong ô mở menu và option là mã cần chọn. Để lưu trong cùng lời gọi, truyền riêng "
                "commit_click là điểm nút ghi đã thấy. Công cụ đọc lại mã trước khi bấm nút đó. Khi đã chọn "
                "và đọc đúng mã ở lượt trước, gọi view_screen chỉ với click ở nút ghi để lưu và đọc lại. "
                "Nếu menu đang mở, dùng option_region cho các mục trên ảnh cùng option và commit_click. "
                if irreversible_menu
                else "Với quyết định dùng menu, gộp chọn hàng và mở menu bằng clicks=[điểm_hàng, điểm_ô_menu], "
                "thêm option là nguyên văn mã cần chọn. "
            )
            + "Ảnh trả về cho biết mục được chọn. Nếu menu chưa nhận dạng đúng, "
            "xem ảnh menu đang mở rồi bấm thẳng vào dòng có mã. Tránh dò mã bằng Down tính từ giá trị hiện tại. "
            "Trước thao tác không thể hoàn tác, xác minh hàng hiện tại và mã đang chọn. Khi đọc được mã đúng rồi, "
            "bấm nút quyết định và đọc lại trạng thái trong cùng view_screen. Nếu đổi hàng, kiểm mã trước khi mở lại menu. "
            "Nếu cần báo cáo JSON, dùng build_json để ghi số liệu từ các trạng thái đã xác minh và cập nhật sau khi hoàn tất. "
            + X11_FORM_GUIDANCE
        )
    elif remote_desktop:
        file_work = (
            "Dùng record_desktop_progress để giữ dữ kiện theo mã, việc cần làm và trạng thái đã đọc lại. "
            "Dùng build_json để tính toán và ghi báo cáo. Với báo cáo quyết định trong lượt, lưu danh sách mã "
            "đang chờ ban đầu thuộc phạm vi. Chỉ tổng hợp quyết định đã lưu cho các mã trong danh sách đó, "
            "kể cả khi màn hình sau cùng hiện thêm các quyết định lịch sử của cùng bộ phận. "
            if remote_json_workflow
            else "Dùng run_shell để tính toán và làm việc với tệp đầu ra. "
        )
        system_prompt = (
            "Dùng view_remote_screen cho giao diện desktop trong đề. Công cụ đã biết URL và đọc token trong container. "
            + file_work
            + "Không dò endpoint ứng dụng hoặc đọc token từ shell. "
            "Dùng các trang của ứng dụng trong đề và những liên kết được giao diện hiển thị. "
            "Tương tác ứng dụng qua các điều khiển nhìn thấy trên desktop. Ảnh toàn màn hình giữ nguyên kích thước "
            "gốc, không thêm viền. Tọa độ OCR luôn là pixel gốc, kể cả khi chụp vùng. Kiểm tiêu đề, mã bản ghi và tab sau khi "
            "điều hướng. Dùng Alt+Left để quay lại cùng tab. Chỉ đóng tab khi đã thấy tài liệu mở ở tab riêng. "
            "Nếu ảnh thanh địa chỉ cho thấy PDF hoặc ảnh đã mở ngay trên tab thư hoặc biểu mẫu, dùng thao tác back "
            "sau khi đọc. Nếu mở tab mới, dùng switch_tab với số thứ tự của tab ứng dụng đã thấy, tính từ 1. "
            "Nếu PDF còn trắng sau một lần chờ và chụp lại, kiểm thanh địa chỉ, tên tab và vùng trình xem. "
            "Thử cùng tài liệu qua cách mở hoặc điều khiển trình xem đang thấy, rồi xác minh đúng chứng từ. "
            "Nếu chỉ thấy nền desktop vì trình duyệt bị thu nhỏ, dùng restore_browser. Nếu tab làm việc đã đóng, "
            "dùng return_to_start khi công cụ đọc được địa chỉ làm việc ban đầu. "
            "Dùng click_label với cụm chữ đang thấy. Dùng click_link cho hàng liên kết gạch chân khi chữ trùng nhãn "
            "menu hoặc tiêu đề. link_labels cho nhãn và tọa độ của các liên kết đã nhận diện. "
            "controls cho tâm các nút và ô nhập trên ảnh mới nhất. Dùng click_control với nhãn nút đã thấy hoặc "
            "bấm chính xác tâm trong controls. Dùng fill_label với nhãn bên trái ô, hoặc fill tại tâm ô nhập. "
            "Sau khi cuộn, dùng tọa độ mới. Tránh ước lượng khi đã có tâm điều khiển. "
            "Khi có nhiều tâm khớp, chọn đúng vùng region hoặc tâm được trả về. "
            "Nếu chữ cần chưa thấy vì ở ngoài màn hình, find_text tìm trên trang và cuộn tới chữ. Sau đó kiểm ảnh để bấm. "
            "Dùng Ctrl+- để thu màn hình bảng dài, Ctrl+0 để trở về cỡ gốc, PageDown hoặc End để đọc phần bên dưới. "
            "Nếu lần bấm chưa mở đúng mục, dùng vùng ảnh chứa điều khiển để xác định lại tọa độ trước khi bấm. "
            "Mỗi lần chụp có đường dẫn PNG. Dùng view_image hoặc ocr_image với đường dẫn đó để đọc lại nội dung cũ "
            "mà vẫn đứng ở trang hiện tại. Nếu ảnh đính kèm đã hiển thị trong thư, đọc trực tiếp vùng số liệu, chữ ký "
            "và dấu ở đó. Nếu mép dưới screenshot cắt mất ô cần kiểm tra, cuộn xuống với dy dương hoặc dùng End, "
            "rồi xem lại. Chỉ kết luận thiếu chữ ký hoặc dấu khi đã thấy toàn bộ ô cần xét. Với ô hiện đầy đủ và "
            "để trống phía dưới nhãn, ghi bằng chứng đó rồi tiếp tục xử lý. Một ảnh phóng toàn bộ hàng chữ ký đủ để "
            "so sánh vị trí chữ ký và dấu khi toàn bộ ô đã rõ. "
            "Khi đã đọc đủ quy chế, tóm tắt bằng record_rules nếu có công cụ này, rồi quay lại ứng dụng. "
            "Khi trang có vẻ giống ảnh trước, đọc thanh địa chỉ, tiêu đề và mã hàng hiện tại. Nếu có trang xác nhận "
            "riêng, đối chiếu mã bản ghi và giá trị trong bảng xem trước, bấm nút xác nhận và đọc trạng thái đã lưu. "
            "Kết thúc lô ở nút lưu hoặc xác nhận để đọc kết quả trên ảnh mới. Sau khi xác nhận đã lưu, đối chiếu mã "
            "và quyết định trong JSON rồi về danh sách bằng liên kết đang thấy. Với báo cáo theo mã, dùng "
            "build_json ngay khi đã đọc trạng thái sau lưu để giữ kết quả và cập nhật thêm sau mỗi mục. "
            "Tránh dùng Back qua các trang gửi form. "
            "Trước khi mở chi tiết, dùng liên kết đang thấy dẫn thẳng tới hàng đợi hoặc phạm vi trong đề. Dùng "
            "task_label_matches để tìm nhãn trùng cụm của đề và các ô same_row. Nếu chỉ có bộ lọc đang hiện Tất cả, "
            "mở menu và chọn trạng thái đề yêu cầu trước khi mở hàng. Kiểm số hàng và phạm vi trên ảnh mới vì "
            "tiêu đề trang có thể giữ nguyên. "
            "Nếu bảng có ô tìm và nút lọc, có thể nhập nguyên cụm phạm vi; đọc lại các cột phạm vi và trạng thái "
            "sau khi lọc. Nếu có nút hoặc liên kết mở thẳng hàng đợi theo trạng thái trong đề, bấm mục đó trước khi "
            "thử bộ lọc. Ghi số dòng và mã đang chờ sau khi mở hàng đợi. Nếu bảng có phân trang, kiểm hết các trang "
            "trong phạm vi. "
            "Khi phạm vi đã nằm ngay trong bảng nhìn thấy thì mở liên kết mã của đúng hàng, đừng dò bộ lọc khác. "
            "Nếu trang chi tiết có dữ liệu đầu trang và lịch, giấy tờ hoặc form ở dưới, dùng open_detail với tâm "
            "liên kết và mã đã thấy. Khi click_link mở mã xuống dòng thuộc hàng trong phạm vi, công cụ có thể tự "
            "chụp đầu và cuối. Đọc cả hai ảnh, xử lý bản ghi đang mở và dùng ảnh cũ nếu cần đối chiếu. "
            "Ghi lại quy tắc, mã, số liệu và kết quả đã xác minh theo từng bản ghi, ưu tiên ghi vào /tmp khi có nhiều "
            "trang. Khi so với hạn mức đã tính, đọc đúng dấu so sánh trong quy chế và kiểm riêng trường hợp bằng hạn. "
            "Với bảng số dư, đối chiếu từng số với tiêu đề cột. Nếu có balance_rows, đối chiếu các số OCR với ảnh "
            "và kiểm phép trừ trước khi đưa ra quyết định. Giữ số dư trước khi lưu làm căn cứ kiểm điều kiện. "
            "Số dư sau khi ghi chỉ dùng để xác minh thay đổi. Chỉ ghi mã có trạng thái đã xác nhận vào báo cáo. "
            "Với đối chiếu công nợ theo khách, mở hồ sơ khách và dùng các liên kết hóa đơn, khoản thu đã lọc theo mã "
            "trên chính hồ sơ. Dùng Back để trở lại hồ sơ từ trang tra cứu chỉ đọc. Giữ số liệu theo mã hóa đơn và "
            "mã khoản thu đã phân bổ, tránh tính lại từ tổng dư nợ chốt đầu ngày. Đọc hết trang cuối quy chế để lấy "
            "ngưỡng ngày, thứ tự xử lý, ngoại lệ và mã lý do. Khi đang ở hồ sơ khách và đã thấy cả hai liên kết, "
            "dùng inspect_visible_links với scroll_detail=false cho hóa đơn và khoản thu trong cùng một lô, "
            "dùng mã khách làm list_label. "
            "Nếu nhãn cũng có ở menu, giới hạn region vào hai liên kết trong hồ sơ. Ghi lại số liệu một lần cho "
            "mọi đơn cùng khách. Đối chiếu thanh toán theo từng hóa đơn và dùng ngày xét ghi trong đề. "
            "Nếu các quyết định "
            "phụ thuộc một số dư hoặc thứ tự chung, tính theo quy chế trên toàn nhóm liên quan trước khi lưu. "
            "Với các bản ghi độc lập, lưu và kiểm lại từng bản ghi ngay khi có đủ căn cứ, rồi mới khảo sát mục tiếp theo. "
            "Nếu trang đầu báo quyết định đã lưu, ghi nhận theo mã và đi thẳng qua liên kết danh sách. "
            "Tiếp tục mã còn chờ trong ghi chép, kể cả khi trang danh sách có thay đổi thứ tự. "
            "Gộp thao tác đã biết. Để xem chi tiết rồi quay về danh sách cùng tab, dùng click, capture, back trong "
            "cùng lô. Với 2–3 liên kết đọc chi tiết đã thấy trên cùng danh sách, dùng inspect_visible_links và chỉ rõ nhãn "
            "để kiểm tra đã trở lại danh sách. Nếu ảnh chứng từ kéo dài xuống dưới, dùng inspect_visible_links một "
            "liên kết với scroll_detail=true để đọc cả đầu và cuối trang. Dừng lô khi cần nhìn điều khiển mới. "
            "Với form, dùng choose_option khi menu đang đóng. Bỏ text để mở và chụp cận menu nếu chưa biết "
            "nhãn. Bỏ region nếu chưa thấy vùng menu sau khi mở. Dùng tọa độ ảnh gốc để bấm lựa chọn đang "
            "mở. Nếu OCR chưa tìm được nhãn, đọc ảnh cận menu trước khi thử lại từ ô chọn. Nếu ký tự đầu duy nhất "
            "đã thấy rõ trên menu, có thể gõ ký tự đó rồi Enter. Kiểm giá trị hiển thị và mã "
            "bản ghi trước khi lưu. Bấm đúng nút Lưu, hoặc dùng phím tắt lưu mà giao diện đã ghi rõ. "
            "Nếu form có ô trạng thái và mã lý do riêng, chọn trạng thái từ chối trước, đợi ô mã hiện hoặc mở khóa "
            "rồi điền mã. Nếu form có nút từ chối trực tiếp, điền mã vào ô đã thấy trước khi bấm nút. "
            "Kiểm mã bản ghi, trạng thái và mã lý do trên ảnh, rồi xác nhận một lần. Sau khi xác nhận, đọc lại "
            "chính bản ghi đó và chỉ mở mục còn chờ. Nếu trang xem trước thiếu mã, quay lại sửa trước khi xác nhận. "
            "Với thư trả lời, "
            "xác định thư gốc đúng theo đề. Nếu trang chi tiết không có nút trả lời, về danh sách thư và tìm form soạn, "
            "có thể nằm phía dưới. Khi đã thấy ô đầu và thứ tự các ô, dùng fill với x, y và values theo thứ tự Tab. "
            "Giữ nguyên UTF-8, xuống dòng và nhãn theo yêu cầu. Mã viết hoa trong mẫu thư phải chép nguyên văn, "
            "kể cả khi mã có nghĩa giống một từ tiếng Việt. Kiểm cả phần form ở cuối trang. "
            "Nếu danh sách hoặc trang chi tiết có ô trạng thái sửa trực tiếp, kiểm đúng mã rồi chọn giá trị theo "
            "chú thích. Truyền mã vào text của choose_option để tìm trong menu vừa mở. "
            "Có thể gộp choose_option và fill khi đã biết cả hai tâm điều khiển. Chụp lại để kiểm cả hai giá trị "
            "trước khi lưu. Nếu ô lý do đã trống, "
            "giữ nguyên ô khi duyệt. Nếu đổi trạng thái thất bại, kiểm lại menu và chọn đúng trạng thái trước khi lưu. "
            "Khi ảnh trả về cho thấy "
            "các giá trị đã đúng và giao diện báo có thay đổi chờ lưu, dùng nút hoặc phím tắt Lưu ngay trong lượt "
            "tiếp theo rồi đọc lại. "
            "Nếu trang chi tiết chỉ hiển thị chứng từ, đọc ảnh rồi quay về bảng để sửa đúng hàng. "
            "Kiểm tra người nhận, tiêu đề, mã thư gốc và nội dung trước khi gửi. Xử lý hộp thoại xác nhận nếu có. "
            "Sau thao tác ghi, đọc lại trạng thái hoặc thư đã gửi trước khi thử lại, vì thao tác có thể đã thành công. "
            "Khi đã đối chiếu đủ dữ kiện, gọi build_json trong cùng lượt với thao tác desktop tiếp theo để sớm có báo cáo. "
            "Đọc lại tệp và cập nhật nếu trạng thái đã lưu khác kết quả tính. "
            "Giữ câu hỏi còn thiếu trong ghi chép, không đưa giả định do thiếu dữ liệu vào báo cáo."
        )
    if desktop_pending_review:
        system_prompt += (
            " Chốt tập mã đang chờ duyệt đúng phạm vi từ danh sách trước lần lưu đầu tiên. "
            "Đọc cả bộ lọc, cột trạng thái và chú thích. Nếu trạng thái một hàng chưa rõ, mở chi tiết để kiểm. "
            "Giữ lại mã, trạng thái ban đầu và phạm vi đã đọc trong ghi chép. Chỉ đổi trạng thái và đưa vào JSON "
            "các mã đã xác nhận đang chờ khi bắt đầu; giữ quyết định trong báo cáo dựa trên ảnh đọc lại sau lưu."
        )
    if retail_receipts:
        system_prompt += (
            " Dùng record_image_text cho từng hóa đơn. Dòng đầu chỉ ghi Cửa hàng và tên nguyên văn trên ảnh, "
            "gồm đúng kiểu viết hoa. Ghi địa chỉ trên dòng riêng nếu cần. Dòng Tổng tiền thanh toán ghi số tiền cuối cùng. Nếu trường tiền "
            f"bị mờ và không đọc được, ghi {retail_receipts['unreadable']!r} thay cho số. "
            "Khi bản chép đã đủ nguồn, công cụ sẽ cộng tổng, ghi và đọc lại workbook."
        )
    if app_write and not web_workflow:
        system_prompt += (
            " Nếu đề cần cả sửa trên dịch vụ và nộp tệp, dùng một script để thực hiện các thay đổi đã tính, "
            "đọc lại kết quả và ghi báo cáo tương ứng. Ghi báo cáo trong cùng lượt công cụ với thao tác dịch vụ. "
            "Với quyết định khó hoàn tác, kiểm số liệu và mã lý do trên từng bản ghi trong kế hoạch trước khi gửi. "
            "Dùng cùng giá trị đã kiểm cho trường gửi và báo cáo. Nếu dịch vụ đã cập nhật, đọc lại từng giá trị "
            "đã lưu và ghi tệp ngay trong cùng lệnh kiểm tra."
        )
    if customer_correspondence:
        system_prompt += (
            " Quy trình phiếu và thư: xác định mã phiếu, mã khách và MST từ danh sách hỗ trợ. Nếu MST bị cắt, "
            "đọc tối đa ba chi tiết bằng inspect_visible_links, quay lại danh sách sau mỗi mục. "
            "Nối đúng mã khách với thư trong hộp đến và so cột Nhận lúc để chọn bản mới nhất. "
            "Mở chi tiết thư đã chọn vì ảnh giấy chứng nhận có thể hiện ngay trong thân thư. "
            "Dùng lại ảnh đã có để kiểm dấu và chép địa chỉ đúng dấu tiếng Việt. Khi đã có căn cứ cho từng khách, "
            "ghi JSON rồi dùng khối soạn ở hộp thư để gửi đúng một thư. Nhập đủ bốn trường cùng lúc, "
            "đọc lại thư đã gửi theo mã thư gốc trước khi tiếp tục. Chỉ đóng các phiếu được chấp nhận, "
            "đọc lại trạng thái lưu của đúng mã phiếu. Không mở chứng từ bán hoặc thư cũ để khảo sát thêm."
        )
    if quotations:
        system_prompt += (
            " Kiểm mọi báo giá trong danh sách, giữ mã nguyên văn từ khung tiêu đề chứng từ và xem đủ chữ ký với dấu. "
            "So ngày hết hiệu lực và thời gian giao với quy chế. Lập bảng số kiện, chiết khấu và phí của từng kho "
            "trong build_json để kiểm tổng. Chỉ đưa báo giá vi phạm điều kiện vào bi_loai. "
            "Ghi JSON đã tính trước khi soạn đúng một thư. Khi PDF hoặc ảnh đính kèm mở tab mới, "
            "trở lại tab hộp thư từ ảnh hoặc dùng return_to_start. "
            "Nếu harness đã gửi thành công, xác minh báo cáo và kết thúc, tránh gửi lại."
        )
    if credit_review:
        system_prompt += (
            " Dùng check_credit_ledger cho từng khách sau khi đã đọc hết hóa đơn, các phân bổ khoản thu và đơn chờ. "
            "Lấy ngày xét từ đề. Lấy ngưỡng quá hạn, ngoại lệ hạng khách, điều kiện trả trước và các mã từ quy chế "
            "đã đọc. Chỉ ghi phân bổ hợp lệ tới từng hóa đơn. Kiểm tổng gốc, số còn lại và số lũy kế trước khi lưu "
            "quyết định theo thứ tự giờ đặt. Ghi kết quả đã xác nhận theo từng mã ngay khi đọc lại trạng thái."
        )
    return system_prompt
