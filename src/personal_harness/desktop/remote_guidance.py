"""Compose the starting instructions for remote desktop workflows."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import TaskProfile


def remote_desktop_prompt(task: TaskProfile) -> str:
    file_guidance = _JSON_REPORTS if task.remote_json_workflow else _SHELL_OUTPUTS
    return (
        _INTRODUCTION
        + file_guidance
        + _OBSERVING_DESKTOP
        + _REVIEWING_SAVED_DECISIONS
        + _OPENING_SCOPED_RECORDS
        + _REVIEWING_BALANCES_AND_CREDIT
        + _READING_IN_BATCHES
        + _EDITING_AND_SUBMITTING_FORMS
    )


_INTRODUCTION = (
    "Dùng view_remote_screen cho giao diện desktop trong đề. Công cụ đã biết URL và đọc token trong container. "
)


_JSON_REPORTS = (
    "Dùng record_desktop_progress để giữ dữ kiện theo mã, việc cần làm và trạng thái đã đọc lại. "
    "Dùng build_json để tính toán và ghi báo cáo. Với báo cáo quyết định trong lượt, lưu danh sách mã "
    "đang chờ ban đầu thuộc phạm vi. Chỉ tổng hợp quyết định đã lưu cho các mã trong danh sách đó, "
    "kể cả khi màn hình sau cùng hiện thêm các quyết định lịch sử của cùng bộ phận. "
)


_SHELL_OUTPUTS = (
    "Dùng run_shell để tính toán và làm việc với tệp đầu ra. "
)


_OBSERVING_DESKTOP = (
    "Không dò endpoint ứng dụng hoặc đọc token từ shell. "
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
)


_REVIEWING_SAVED_DECISIONS = (
    "Khi đã đọc đủ quy chế, tóm tắt bằng record_rules nếu có công cụ này, rồi quay lại ứng dụng. "
    "Khi trang có vẻ giống ảnh trước, đọc thanh địa chỉ, tiêu đề và mã hàng hiện tại. Nếu có trang xác nhận "
    "riêng, đối chiếu mã bản ghi và giá trị trong bảng xem trước, bấm nút xác nhận và đọc trạng thái đã lưu. "
    "Kết thúc lô ở nút lưu hoặc xác nhận để đọc kết quả trên ảnh mới. Sau khi xác nhận đã lưu, đối chiếu mã "
    "và quyết định trong JSON rồi về danh sách bằng liên kết đang thấy. Với báo cáo theo mã, dùng "
    "build_json ngay khi đã đọc trạng thái sau lưu để giữ kết quả và cập nhật thêm sau mỗi mục. "
    "Tránh dùng Back qua các trang gửi form. "
)


_OPENING_SCOPED_RECORDS = (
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
)


_REVIEWING_BALANCES_AND_CREDIT = (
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
)


_READING_IN_BATCHES = (
    "Gộp thao tác đã biết. Để xem chi tiết rồi quay về danh sách cùng tab, dùng click, capture, back trong "
    "cùng lô. Với 2–3 liên kết đọc chi tiết đã thấy trên cùng danh sách, dùng inspect_visible_links và chỉ rõ nhãn "
    "để kiểm tra đã trở lại danh sách. Nếu ảnh chứng từ kéo dài xuống dưới, dùng inspect_visible_links một "
    "liên kết với scroll_detail=true để đọc cả đầu và cuối trang. Dừng lô khi cần nhìn điều khiển mới. "
)


_EDITING_AND_SUBMITTING_FORMS = (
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
