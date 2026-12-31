"""Model-facing tools for the local X11 desktop."""

from personal_harness.tools.file_schemas import REGION, file_tool

SCREEN_POINT = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
    "minItems": 2,
    "maxItems": 2,
}
MONEY = {"type": "integer", "minimum": 0, "maximum": 10**15}
REJECT_MARKS = {
    "type": "array",
    "minItems": 1,
    "maxItems": 4,
    "items": {
        "type": "object",
        "required": ["text"],
        "additionalProperties": False,
        "properties": {
            "text": {"type": "string", "minLength": 5, "maxLength": 100},
            "reason": {"type": "string", "minLength": 1, "maxLength": 100},
        },
    },
}
REQUIRED_DOCUMENT_FIELD = {
    "type": "object",
    "additionalProperties": False,
    "required": ["field", "threshold", "inclusive", "reason", "lower_priority"],
    "properties": {
        "field": {"type": "string", "minLength": 5, "maxLength": 100},
        "threshold": MONEY,
        "inclusive": {"type": "boolean"},
        "reason": REJECT_MARKS["items"]["properties"]["reason"],
        "lower_priority": {
            "type": "array",
            "minItems": 0,
            "maxItems": 20,
            "items": REJECT_MARKS["items"]["properties"]["reason"],
        },
    },
}
SCREEN_TOOL = {
    "type": "function",
    "function": {
        "name": "view_screen",
        "description": "Thao tác trên màn hình X11 rồi chụp lại. Đọc lô hàng bằng clicks, region và capture_each_click. "
        "Để chọn và lưu mã trong một lần gọi, truyền click tại ô menu, option là mã và commit_click "
        "tại nút quyết định. Với menu đang mở, dùng option_region thay cho click. Công cụ đọc lại mã "
        "trước khi bấm commit_click. Nếu đã chọn mã và kiểm ở "
        "lượt trước, dùng click tại nút quyết định trong lời gọi riêng. "
        "Để điền form, dùng fields với tọa độ bên trong từng ô, xem ảnh sau khi điền, "
        "rồi gọi riêng để bấm Lưu. Dùng click_label cho nhãn nút hoặc tab đang thấy.",
        "parameters": {
            "type": "object",
            "properties": {
                "display": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 8,
                    "description": "Giá trị DISPLAY cục bộ trong đề, ví dụ :99.",
                },
                "region": REGION,
                "click": {**SCREEN_POINT, "description": "[x, y] theo pixel gốc cần bấm trước khi chụp."},
                "drag": {
                    "type": "array",
                    "items": SCREEN_POINT,
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "Kéo từ điểm đầu tới điểm cuối trên thanh cuộn đã thấy. Cả hai dùng pixel gốc.",
                },
                "click_label": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 100,
                    "description": "Tên nút, tab hoặc mục menu đã thấy. region giới hạn vùng tìm và ảnh trả về.",
                },
                "whole_label": {
                    "type": "boolean",
                    "description": "Khớp cả dòng nhãn khi dùng click_label. Dùng cho nút quyết định có nhãn đối nghĩa.",
                },
                "clicks": {
                    "type": "array",
                    "items": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 2,
                        "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
                    },
                    "minItems": 1,
                    "maxItems": 4,
                    "description": "Các điểm [x, y] đã quan sát. Mặc định chỉ chụp sau lần bấm cuối.",
                },
                "capture_each_click": {
                    "type": "boolean",
                    "description": "Chụp cùng region ngay sau mỗi điểm trong clicks dùng để xem hàng hoặc trang.",
                },
                "option": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 100,
                    "description": "Chọn mục có nhãn này. Điểm bấm cuối mở menu, hoặc truyền option_region cho menu đang mở.",
                },
                "option_region": {
                    **REGION,
                    "description": "Vùng danh sách mục trên màn hình gốc. Bắt buộc khi menu đang mở và không có điểm bấm.",
                },
                "commit_click": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
                    "minItems": 2,
                    "maxItems": 2,
                    "description": "Điểm nút lưu quyết định. Dùng với option và click mở menu hoặc option_region của menu đang mở.",
                },
                "fill": {
                    "type": "array",
                    "items": {"type": "string", "maxLength": 500},
                    "minItems": 1,
                    "maxItems": 10,
                    "description": "Thay giá trị các ô một dòng bằng Unicode nguyên văn, từ ô đang focus, theo thứ tự Tab.",
                },
                "fields": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 10,
                    "description": "Thay từng ô một dòng bằng giá trị Unicode. point là tọa độ bên trong ô nhập "
                    "trên ảnh gốc, value là toàn bộ giá trị cần lưu. region bao các ô để đọc lại.",
                    "items": {
                        "type": "object",
                        "required": ["point", "value"],
                        "additionalProperties": False,
                        "properties": {"point": SCREEN_POINT, "value": {"type": "string", "maxLength": 500}},
                    },
                },
                "keys": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 10,
                    "items": {
                        "type": "string",
                        "enum": [
                            "Tab",
                            "Shift+Tab",
                            "ctrl+Tab",
                            "ctrl+shift+Tab",
                            "Return",
                            "Escape",
                            "Up",
                            "Down",
                            "Left",
                            "Right",
                            "Home",
                            "End",
                            "Page_Up",
                            "Page_Down",
                            "space",
                        ],
                    },
                    "description": "Phím cần bấm sau khi bấm chuột hoặc điền ô. Chỉ dùng Return khi biết hành vi của form.",
                },
                "coordinates": {
                    "type": "boolean",
                    "default": False,
                    "description": "Thêm thước bên ngoài ảnh toàn màn hình. Ảnh mặc định giữ nguyên gốc pixel X11.",
                },
                "labels": {
                    "type": "boolean",
                    "default": True,
                    "description": "Trả nhãn OCR và tọa độ gốc nếu có.",
                },
                "prepare_ocr": {
                    "type": "boolean",
                    "description": "Chuẩn bị OCR nếu chưa có và cần định vị chữ.",
                },
                "reject_marks": REJECT_MARKS,
            },
            "required": ["display"],
            "additionalProperties": False,
        },
    },
}
SCREEN_DECISIONS_TOOL = file_tool(
    "apply_screen_decisions",
    "Lưu một lô quyết định X11 theo kế hoạch đã đối chiếu. Mỗi mục chọn hàng, đọc lại mã trong "
    "region chi tiết, chọn và kiểm mã lý do nếu có, bấm nút quyết định, rồi đọc hàng vừa lưu. "
    "Trả trạng thái theo thứ tự và dừng khi có lỗi. Chỉ gửi hàng thuộc phạm vi đã đọc.",
    {
        "display": SCREEN_TOOL["function"]["parameters"]["properties"]["display"],
        "region": {**REGION, "description": "Vùng chi tiết chứa mã hàng đang chọn, nằm ngoài danh sách."},
        "list_region": {**REGION, "description": "Vùng danh sách chứa mã và trạng thái các hàng."},
        "approve": {**SCREEN_POINT, "description": "Tọa độ nút chấp thuận đã quan sát."},
        "reason_control": {**SCREEN_POINT, "description": "Tọa độ ô mở menu lý do đã quan sát."},
        "reject": {**SCREEN_POINT, "description": "Tọa độ nút từ chối đã quan sát."},
        "reject_marks": REJECT_MARKS,
        "required_document_field": REQUIRED_DOCUMENT_FIELD,
        "balance": {
            "type": "object",
            "required": ["remaining", "insufficient_reason"],
            "additionalProperties": False,
            "properties": {
                "remaining": {**MONEY, "description": "Số dư thực tế trước lô, dạng số nguyên."},
                "insufficient_reason": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 100,
                    "description": "Mã lý do quy chế dùng khi số dư không đủ.",
                },
            },
        },
        "items": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": {
                "type": "object",
                "required": ["id", "row"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "minLength": 1, "maxLength": 100},
                    "row": SCREEN_POINT,
                    "amount": {**MONEY, "description": "Số tiền đọc trên hàng, bắt buộc khi truyền balance."},
                    "reason": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 100,
                        "description": "Mã lý do đúng theo đề. Bỏ trường này khi chấp thuận.",
                    },
                },
            },
        },
    },
    required=("display", "region", "list_region", "items"),
)
