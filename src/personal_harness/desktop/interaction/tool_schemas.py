"""Model-facing desktop tools and allowed action parameters."""

import re

from personal_harness.tools.file_schemas import REGION

BODY_FORMAT = re.compile(r"^\s*[-*]\s+`([^:`\r\n]{2,75}):\s*([^`\r\n]+)`\s*$", re.MULTILINE)


ENUM_CODE = re.compile(r"[A-Z][A-Z0-9_]{2,39}")


SUBMIT_CONTROL = re.compile(
    r"(?:lưu|xác nhận|gửi|duyệt|không duyệt|từ chối|save|confirm|submit|approve|reject|accept|decline)"
    r"(?:\s*\(\d{1,4}\))?",
    re.IGNORECASE,
)


MAX_ACTIONS = 12


MAX_CHECKPOINTS = 3


MAX_SCROLL_STEPS = 10


POSITIONED_LABEL_ACTIONS = {"click_label", "click_link", "click_control", "open_detail"}


PIXEL = {"type": "integer", "minimum": 0, "maximum": 20_000}


KEYS = {
    "type": "array",
    "items": {"type": "string", "minLength": 1, "maxLength": 24},
    "minItems": 1,
    "maxItems": 4,
}


WAIT_MS = {"type": "integer", "minimum": 0, "maximum": 2_000}


TAB_INDEX = {"type": "integer", "minimum": 1, "maximum": 8}


ACTION_FIELDS = {
    "click": ("x", "y"),
    "double_click": ("x", "y"),
    "key": ("keys",),
    "type": ("text",),
    "scroll": ("x", "y", "dy"),
    "wait": (),
    "back": (),
    "click_label": ("text",),
    "capture": (),
    "switch_tab": ("index",),
    "find_text": ("text",),
    "fill": ("x", "y", "values"),
    "click_link": ("text",),
    "click_control": ("text",),
    "fill_label": ("text", "values"),
    "restore_browser": (),
    "return_to_start": (),
    "choose_option": ("x", "y"),
    "open_detail": ("text",),
    "visit_links": ("values", "text"),
}


ACTION_PROPERTIES = {
    "type": {"type": "string", "enum": list(ACTION_FIELDS)},
    "x": PIXEL,
    "y": PIXEL,
    "keys": KEYS,
    "center": {"type": "array", "items": PIXEL, "minItems": 2, "maxItems": 2},
    "dy": {"type": "integer", "minimum": -MAX_SCROLL_STEPS, "maximum": MAX_SCROLL_STEPS},
    "text": {"type": "string", "minLength": 1, "maxLength": 600},
    "ms": WAIT_MS,
    "region": REGION,
    "return_region": REGION,
    "index": TAB_INDEX,
    "scroll_detail": {"type": "boolean"},
    "verify_records": {"type": "boolean"},
    "capture": {"type": "boolean"},
    "values": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "string", "maxLength": 600}},
}


REMOTE_SCREEN_TOOL = {
    "type": "function",
    "function": {
        "name": "view_remote_screen",
        "description": f"Thực hiện tối đa {MAX_ACTIONS} thao tác desktop theo thứ tự và chụp lại. Kết quả có "
        "đường dẫn ảnh gốc trong /tmp để xem lại bằng view_image hoặc ocr_image.",
        "parameters": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_ACTIONS,
                    "items": {
                        "type": "object",
                        "properties": ACTION_PROPERTIES,
                        "required": ["type"],
                        "additionalProperties": False,
                        "description": "click/double_click cần cả x và y hoặc center theo pixel gốc. key cần keys, ví dụ "
                        '["alt","left"], ["ctrl","-"], ["enter"]. type cần text UTF-8. '
                        "scroll dùng dy là số nấc, từ -10 đến 10 và khác 0. dy dương cuộn xuống, "
                        "dy âm cuộn lên. Dùng x, y hoặc center đã thấy, hoặc bỏ tọa độ để cuộn giữa màn hình. "
                        "wait nhận ms từ 0 đến 2000, mặc định 450. back quay lại cùng tab. "
                        "restore_browser đưa trình duyệt về trước khi cửa sổ bị thu nhỏ. "
                        "return_to_start mở lại địa chỉ làm việc đã đọc từ thanh trình duyệt, nhận ms tùy chọn. "
                        "switch_tab nhận index của tab đã thấy, tính từ 1. click_label nhận text đang thấy "
                        "và region tùy chọn để chọn đúng vùng. click_link chỉ chọn liên kết gạch chân. "
                        "click_control bấm một nút có nhãn text đã thấy. click_label, click_link và click_control "
                        "nhận x và y hoặc center để phân biệt các vị trí có cùng nhãn. fill_label điền ô bên phải nhãn "
                        "text trên cùng hàng, rồi theo Tab cho các values còn lại. Cả hai nhận region tùy chọn. "
                        "find_text tìm chữ trên trang bằng Chromium. "
                        "fill dùng x, y của ô đầu đã thấy và values theo thứ tự Tab, thay nội dung mà chưa gửi. "
                        "Giá trị rỗng sẽ xóa nội dung của ô tương ứng. "
                        "choose_option mở ô chọn đang đóng tại x, y. Có text thì tìm nhãn trên menu, "
                        "bỏ text thì chụp cận menu để đọc. Có thể thêm region của menu. "
                        "Sau khi sửa các ô, kiểm lại ảnh và dùng click_control với nhãn nút Lưu vừa hiện. "
                        "open_detail bấm liên kết có mã text ở tâm x,y đã thấy hoặc tìm liên kết theo mã, "
                        "xác nhận mã ở tiêu đề chi tiết, "
                        "chụp đầu trang, cuộn End và để nguyên trang ở cuối. region tùy chọn chỉ vùng tiêu đề. "
                        "visit_links đọc theo lô tối đa ba liên kết chi tiết trên cùng danh sách đã thấy. "
                        "values là nhãn các liên kết, text là nhãn cần thấy lại ở danh sách sau mỗi lần quay về, "
                        "index là tab gốc nếu đã biết chi tiết sẽ mở tab mới. Dùng region để giới hạn nơi tìm liên kết. "
                        "scroll_detail=true với đúng một liên kết để chụp cả đầu và cuối trang trước khi quay lại. "
                        "Mỗi lô tối đa 16 thao tác thực sau khi mở rộng fill và find_text. "
                        "capture để chụp trước thao tác tiếp theo, có thể đặt capture=true ngay trên thao tác. "
                        "tối đa ba lần giữa lô. Công cụ luôn chụp sau lô.",
                    },
                },
                "region": REGION,
                "delay_ms": {
                    **WAIT_MS,
                    "description": "Chờ sau thao tác cuối trước khi chụp, mặc định 450 ms.",
                },
            },
            "additionalProperties": False,
        },
    },
}


INSPECT_LINKS_TOOL = {
    "type": "function",
    "function": {
        "name": "inspect_visible_links",
        "description": "Đọc 1–3 trang chi tiết từ các liên kết đang thấy trên cùng danh sách. Chụp từng trang rồi "
        "trở về danh sách, xác nhận nhãn trang trước khi tiếp tục. Chỉ dùng cho liên kết đọc chi tiết.",
        "parameters": {
            "type": "object",
            "properties": {
                "labels": {
                    **ACTION_PROPERTIES["values"],
                    "maxItems": MAX_CHECKPOINTS,
                    "description": "Mã hoặc nhãn nhìn thấy trên từng liên kết chi tiết.",
                },
                "list_label": {
                    **ACTION_PROPERTIES["text"],
                    "description": "Nhãn chứng tỏ đã về đúng danh sách.",
                },
                "region": REGION,
                "tab_index": {
                    **TAB_INDEX,
                    "description": "Tab gốc đã thấy nếu biết chi tiết mở trong tab mới.",
                },
                "scroll_detail": {
                    **ACTION_PROPERTIES["scroll_detail"],
                    "description": "Với một liên kết, chụp cả đầu và cuối trang.",
                },
            },
            "required": ["labels", "list_label"],
            "additionalProperties": False,
        },
    },
}
