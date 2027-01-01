"""Compose local desktop prompts from shared X11 instructions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from personal_harness.agent.run_state import TaskProfile


def screen_decision_prompt(task: TaskProfile) -> str:
    return (
        _DECISION_PANEL
        + _INTRODUCTION
        + _IMMEDIATE_REJECTION_WARNING
        + _OBSERVING_X11
        + _READING_DECISION_ROWS
        + _RECORDING_PROGRESS
        + _VERIFYING_DECISIONS
        + _FORM_ENTRY
        + (_UI_REPORT if task.x11_ui_report else "")
    )


def local_x11_prompt(task: TaskProfile) -> str:
    menu_guidance = _IRREVERSIBLE_MENU if task.irreversible_menu else _MENU_SELECTION
    return (
        _INTRODUCTION
        + _OBSERVING_X11
        + _READING_LOCAL_ROWS
        + _RECORDING_PROGRESS
        + _PLANNING_ORDERED_DECISIONS
        + menu_guidance
        + _VERIFYING_LOCAL_CHANGES
        + _FORM_ENTRY
    )


_INTRODUCTION = (
    "Thao tác với ứng dụng X11 qua ảnh màn hình, chuột và bàn phím. Đọc các tệp nguồn được nêu trong đề. "
)


_OBSERVING_X11 = (
    "Dùng view_screen theo DISPLAY trong đề. Gộp bấm nút và chụp ảnh sau bấm trong cùng lời gọi. "
    "Ưu tiên click_label với nút hoặc tab có chữ. Công cụ tìm phần nhãn cần bấm trong cả dòng OCR. "
    "Ảnh toàn màn hình mặc định giữ nguyên gốc pixel X11. Dùng tọa độ đó hoặc tâm nhãn OCR để bấm. "
    "Nếu OCR chưa có hoặc ảnh chưa đổi, phóng vùng chứa điều khiển và tính tọa độ trên màn hình từ vùng gốc. "
    "Với các tab đã thấy, có thể thử ctrl+Tab và đọc tiêu đề để xác nhận tab vừa đổi. "
)


_RECORDING_PROGRESS = (
    "Ghi mã, ngày và số liệu vừa đọc bằng record_desktop_progress, gộp lời gọi với bước điều hướng tiếp theo. "
    "Với bảng nhiều tab, ghi đủ dữ kiện có quyết định ở cả hai tab. Đối chiếu bản ghi theo mã hoặc tên và ngày. "
)


_FORM_ENTRY = (
    "Với form một dòng mỗi ô, lấy tọa độ pixel gốc ở bên trong từng ô. Dùng fields của view_screen "
    "để thay toàn bộ giá trị Unicode của từng ô trong một lô. Với nhãn và ô nằm cùng dòng, đối chiếu y của dòng "
    "từ OCR rồi chọn x ở giữa ô nhập nhìn thấy. So các giá trị trên ảnh trả về với kế hoạch, "
    "sửa riêng ô sai, rồi gọi riêng view_screen để bấm Lưu. Xác nhận form đã lưu đúng giá trị hoặc mở lại để kiểm. "
    "Nếu cần thử lại, xem trạng thái hiện tại trước để tránh ghi trùng và nối vào nội dung cũ."
)


_DECISION_PANEL = (
    "Với bảng có nút duyệt hoặc từ chối và ô chọn mã riêng, đọc và lập kế hoạch cho từng hàng rồi "
    "gọi apply_screen_decisions để thực hiện theo thứ tự. Truyền id đang hiện trong chi tiết, điểm "
    "chọn hàng và reason nếu từ chối. Truyền tọa độ ba điều khiển theo ảnh toàn màn hình, chú ý nút lưu "
    "và ô chọn ở các dòng khác nhau. Sau lô, đối chiếu before_row và after_row. "
    "Nếu một mục báo lỗi, xem trạng thái hiện tại rồi chỉ tiếp tục với mục còn thiếu. "
    "Dùng view_screen để điều hướng và quan sát. Khi thấy khu vực có nút quyết định và ô mã, "
    "dùng apply_screen_decisions cho cả một quyết định đơn lẻ. Kiểm tra dấu và chữ chéo trên ảnh gốc "
    "hoặc vùng phóng trước khi kết luận một bản ghi hợp lệ. "
)


_IMMEDIATE_REJECTION_WARNING = (
    "Nút từ chối có thể lưu ngay mã mặc định hoặc mã của hàng trước. "
)


_READING_DECISION_ROWS = (
    "Để đọc nhiều hàng hoặc trang, truyền 2–4 điểm đã thấy vào clicks, region là khung nội dung "
    "và capture_each_click=true để nhận đủ ảnh. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
    "Giữ thanh cuộn ngang của khung tài liệu ở vị trí ban đầu để thấy đầy đủ mã và các trường ở bên trái. "
    "Chỉ kéo khi một dữ kiện thực sự bị khuất. Nếu đã kéo sang phải, kéo thanh cuộn về mép trái trước khi lưu. "
)


_VERIFYING_DECISIONS = (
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
)


_UI_REPORT = (
    " Đọc dữ liệu và kiểm lại trạng thái ứng dụng trên màn hình. "
    "Dùng tệp nguồn được chỉ định cho quy tắc và build_json cho tính toán, ghi báo cáo."
)


_READING_LOCAL_ROWS = (
    "Với các trang hoặc hàng có điều khiển cố định, gọi tối đa bốn view_screen theo thứ tự trong cùng lượt, "
    "mỗi lần bấm đúng nút đã thấy rồi chụp. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
)


_PLANNING_ORDERED_DECISIONS = (
    "Nếu có phụ thuộc thứ tự hoặc số dư chung, lập kế hoạch cho toàn bộ nhóm theo quy chế trước khi lưu. "
)


_IRREVERSIBLE_MENU = (
    "Với quyết định không sửa lại được, chọn hàng và đọc ảnh trước. Gọi view_screen với click là "
    "điểm bên trong ô mở menu và option là mã cần chọn. Để lưu trong cùng lời gọi, truyền riêng "
    "commit_click là điểm nút ghi đã thấy. Công cụ đọc lại mã trước khi bấm nút đó. Khi đã chọn "
    "và đọc đúng mã ở lượt trước, gọi view_screen chỉ với click ở nút ghi để lưu và đọc lại. "
    "Nếu menu đang mở, dùng option_region cho các mục trên ảnh cùng option và commit_click. "
)


_MENU_SELECTION = (
    "Với quyết định dùng menu, gộp chọn hàng và mở menu bằng clicks=[điểm_hàng, điểm_ô_menu], "
    "thêm option là nguyên văn mã cần chọn. "
)


_VERIFYING_LOCAL_CHANGES = (
    "Ảnh trả về cho biết mục được chọn. Nếu menu chưa nhận dạng đúng, "
    "xem ảnh menu đang mở rồi bấm thẳng vào dòng có mã. Tránh dò mã bằng Down tính từ giá trị hiện tại. "
    "Trước thao tác không thể hoàn tác, xác minh hàng hiện tại và mã đang chọn. Khi đọc được mã đúng rồi, "
    "bấm nút quyết định và đọc lại trạng thái trong cùng view_screen. Nếu đổi hàng, kiểm mã trước khi mở lại menu. "
    "Nếu cần báo cáo JSON, dùng build_json để ghi số liệu từ các trạng thái đã xác minh và cập nhật sau khi hoàn tất. "
)
