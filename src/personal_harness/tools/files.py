"""Model-facing file tools. Their implementations only execute in the task container."""

import json
import re
import shlex

from personal_harness.tools.container import exec_in_container
from personal_harness.tools.reader_program.runner import READER_PROGRAM

PATH = {
    "type": "string",
    "minLength": 1,
    "maxLength": 1024,
    "description": "Đường dẫn tuyệt đối trong /app hoặc /tmp của container.",
}
LINES = {
    "start_line": {"type": "integer", "minimum": 1, "maximum": 1_000_000},
    "max_lines": {"type": "integer", "minimum": 1, "maximum": 200},
}
ENCODING = {
    "type": "string",
    "minLength": 1,
    "maxLength": 40,
    "description": "Mặc định UTF-8. Có thể chọn cp1258, tcvn3, viscii hoặc encoding văn bản khác.",
}
LANGUAGE = {"type": "string", "enum": ["vie+eng", "vie", "eng"], "description": "Mặc định vie+eng."}
REGION = {
    "type": "array",
    "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
    "minItems": 4,
    "maxItems": 4,
    "description": "Vùng [x, y, chiều rộng, chiều cao] tính bằng pixel.",
}
ADAPTIVE = {"type": "boolean", "description": "Lọc nền cục bộ khi chữ mờ hoặc nền có độ sáng không đều."}


def file_tool(name, description, properties, *, required=("path",)):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {"path": PATH, **properties},
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


FILE_TOOLS = [
    file_tool(
        "read_text",
        "Đọc văn bản như TXT, JSON, JSONL, Markdown hoặc log theo số dòng. "
        "Tiếp tục bằng next_line hoặc next_column nếu dòng dài. encoding=hex trả byte theo từng dòng. "
        "Dùng encodings để so mẫu theo nhiều bảng mã trong cùng một lượt.",
        {
            **LINES,
            "encoding": ENCODING,
            "encodings": {"type": "array", "items": ENCODING, "minItems": 2, "maxItems": 6},
            "start_column": {"type": "integer", "minimum": 1, "maximum": 32_000_000},
        },
    ),
    file_tool(
        "read_table",
        "Đọc CSV, TSV, XLSX hoặc XLSM theo hàng và cột, bắt đầu từ 1. "
        "Excel trả danh sách sheet. overview=true lấy mẫu các sheet, cột cuối bảng rộng và giá trị văn bản theo cột. "
        "Với overview=true và snapshot=true, workbook nhỏ có snapshot_path chứa đầy đủ các hàng theo tên sheet. "
        "Khi đọc một vùng, tiếp tục bằng next_row hoặc chọn start_column.",
        {
            "sheet": {"type": "string", "minLength": 1, "maxLength": 100},
            "start_row": {"type": "integer", "minimum": 1, "maximum": 1_048_576},
            "max_rows": {"type": "integer", "minimum": 1, "maximum": 100},
            "start_column": {"type": "integer", "minimum": 1, "maximum": 16_384},
            "max_columns": {"type": "integer", "minimum": 1, "maximum": 30},
            "encoding": ENCODING,
            "delimiter": {"type": "string", "enum": [",", "\t", ";", "|"]},
            "formulas": {"type": "boolean", "description": "Trả công thức Excel thay cho giá trị đã lưu."},
            "overview": {
                "type": "boolean",
                "description": "Tóm tắt workbook Excel từ các hàng đầu và cột cuối.",
            },
            "snapshot": {
                "type": "boolean",
                "description": "Lưu các sheet nhỏ thành các dãy hàng JSON khi lấy tổng quan.",
            },
            "embedded_notes": {
                "type": "boolean",
                "description": "Kèm cụm ghi chú trong ngoặc và vị trí mẫu khi overview=true.",
            },
        },
    ),
    file_tool(
        "read_document",
        "Trích văn bản PDF theo trang hoặc DOCX theo dòng. "
        "Bắt đầu với OCR tắt để đọc lớp chữ của một nhóm trang. Để đọc tiếp, giữ path và truyền từng "
        "trường bên trong next_args như tham số riêng. Chỉ bật ocr khi cần đọc từng trang PDF scan.",
        {
            **LINES,
            "page": {"type": "integer", "minimum": 1, "maximum": 100_000},
            "max_pages": {"type": "integer", "minimum": 1, "maximum": 8},
            "ocr": {"type": "boolean", "description": "Nhận dạng trang PDF scan bằng OCR."},
            "language": LANGUAGE,
        },
    ),
    file_tool(
        "ocr_image",
        "Nhận dạng chữ từ một trang PDF hoặc ảnh PNG, JPEG, TIFF, BMP và WebP. Có thể cắt vùng trước khi đọc.",
        {
            **LINES,
            "language": LANGUAGE,
            "page": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100_000,
                "description": "Số trang PDF, mặc định 1.",
            },
            "psm": {
                "type": "integer",
                "enum": [3, 6, 7, 8, 11, 13],
                "description": "Tự động (3), một khối (6), một dòng (7 hoặc 13), một từ (8), chữ rải rác (11).",
            },
            "region": REGION,
            "adaptive": ADAPTIVE,
            "visual_check": {
                "type": "boolean",
                "description": "Khi đọc toàn ảnh, ghép các dòng với dấu tích hoặc dấu chéo nếu có.",
            },
            "characters": {
                "type": "string",
                "minLength": 1,
                "maxLength": 80,
                "description": 'Chỉ OCR các ký tự này, ví dụ "0123456789/.-" cho vùng chứa một ngày.',
            },
        },
    ),
    file_tool(
        "view_image",
        "Xem trực tiếp ảnh gốc hoặc vùng cần đọc. Ưu tiên công cụ này cho bảng ảnh, "
        "chữ mờ, số nhỏ, cột số lượng và dấu ✓/✗. Có thể xem một trang PDF. "
        "Vùng cắt được phóng to, tọa độ theo ảnh gốc hoặc ảnh render trang PDF.",
        {
            "page": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100_000,
                "description": "Số trang PDF, mặc định 1.",
            },
            "region": REGION,
            "enhance": {"type": "boolean", "description": "Tăng tương phản khi ảnh mờ. Mặc định false."},
            "adaptive": ADAPTIVE,
            "coordinates": {"type": "boolean", "description": "Thêm thước tọa độ gốc quanh ảnh toàn cảnh."},
            "section": {
                "type": "string",
                "enum": ["upper", "lower", "content_end"],
                "description": "Phóng phần trên, dưới hoặc phần cuối có chữ trên trang.",
            },
        },
    ),
]
PDF_INDEX_TOOL = file_tool(
    "index_pdfs",
    "Lập chỉ mục tối đa 32 PDF trực tiếp trong thư mục được chỉ định. Gộp bản trùng byte, đọc lớp chữ "
    "và OCR trang scan, trả trang chứa từ khóa. Toàn văn từng trang ở index_path để lọc và nối dữ liệu bằng Python. "
    "Trong tệp JSON, documents là dict theo tên tệp. Mỗi mục có sample, hits và pages gồm số trang và toàn văn. "
    "Kiểm unread và unindexed_files. Khi trang cần đọc chưa nằm trong chỉ mục, dùng next_max_pages để mở rộng, "
    "công cụ sẽ dùng lại OCR từ các trang đã xử lý. Với dấu chọn, mở đúng trang bằng view_pdf_matches hoặc view_image.",
    {
        "max_pages": {"type": "integer", "minimum": 1, "maximum": 6},
        "file_pattern": {
            "type": "string",
            "minLength": 1,
            "maxLength": 255,
            "description": "Mẫu tên PDF trong thư mục, ví dụ bill-*.pdf.",
        },
        "row_layout": {"type": "boolean", "description": "Ưu tiên OCR theo hàng cho bảng trên trang scan."},
        "terms": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 80},
            "minItems": 1,
            "maxItems": 24,
        },
        "ocr": {"type": "boolean"},
        "language": LANGUAGE,
        "visual_check": {
            "type": "boolean",
            "description": "Thử nối dòng OCR với dấu trong ô vuông và trả thêm ảnh dải khớp để đối chiếu.",
        },
    },
)
PDF_MATCHES_TOOL = file_tool(
    "view_pdf_matches",
    "Xem các dải ảnh trải hết chiều ngang tại dòng OCR khớp từ khóa trong tối đa tám PDF. "
    "Dùng path=index_path và từ khóa xuất hiện ở dòng cần kiểm dấu, mã hoặc số. "
    "Khi index_pdfs báo visual_match_files, dùng term='*' để xem các trang đã tìm thấy dấu bằng hình. "
    "Dùng files để chọn tên tệp, "
    "hoặc bỏ files để chụp tám tệp theo chỉ mục từ start=0 và tiếp tục bằng next_start. "
    "Ảnh đánh số dải theo panels, skipped liệt kê tệp thiếu khớp duy nhất theo trang.",
    {
        "term": {"type": "string", "minLength": 1, "maxLength": 80},
        "files": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 255},
            "minItems": 1,
            "maxItems": 8,
        },
        "start": {"type": "integer", "minimum": 0, "maximum": 31},
    },
    required=("path", "term"),
)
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
FILE_TOOL_PARAMETERS = {
    tool["function"]["name"]: tool["function"]["parameters"]
    for tool in [*FILE_TOOLS, SCREEN_TOOL, SCREEN_DECISIONS_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL]
}


def valid_field(value, schema):
    if "enum" in schema and value not in schema["enum"]:
        return False
    value_type = schema["type"]
    if value_type == "integer":
        return type(value) is int and schema.get("minimum", value) <= value <= schema.get("maximum", value)
    if value_type == "string":
        return (
            isinstance(value, str)
            and "\x00" not in value
            and schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1024)
        )
    if value_type == "boolean":
        return type(value) is bool
    if value_type == "object":
        properties = schema["properties"]
        return (
            isinstance(value, dict)
            and set(schema["required"]) <= value.keys() <= properties.keys()
            and all(valid_field(item, properties[key]) for key, item in value.items())
        )
    return (
        isinstance(value, list)
        and schema["minItems"] <= len(value) <= schema["maxItems"]
        and all(valid_field(item, schema["items"]) for item in value)
    )


def tool_error(code, message):
    return json.dumps({"ok": False, "error": code, "message": message}, ensure_ascii=False)


def check_decision_balance(items, balance):
    remaining = balance["remaining"]
    for item in items:
        amount = item["amount"]
        reason = item.get("reason")
        if (
            reason is None
            and amount > remaining
            or reason == balance["insufficient_reason"]
            and amount <= remaining
        ):
            return {
                "ok": False,
                "error": "decision_balance_conflict",
                "record": item["id"],
                "amount": amount,
                "remaining_before": remaining,
                "message": "Mâu thuẫn với số dư tính lần lượt. Kiểm quy chế, sửa kế hoạch rồi gửi lại cả lô.",
            }
        if reason is None:
            remaining -= amount
    return None


async def run_file_tool(environment, name, arguments):
    parameters = FILE_TOOL_PARAMETERS[name]
    properties = parameters["properties"]
    for required in parameters["required"]:
        if required not in arguments:
            return tool_error("invalid_arguments", f"Thiếu tham số {required}.")
    for key, value in arguments.items():
        if key not in properties:
            return tool_error("invalid_arguments", f"Tham số không hỗ trợ: {key}.")
        schema = properties[key]
        if not valid_field(value, schema):
            return tool_error("invalid_arguments", f"Giá trị không hợp lệ cho {key}.")
    if "region" in arguments and min(arguments["region"][2:]) == 0:
        return tool_error("invalid_arguments", "Chiều rộng và chiều cao của vùng OCR phải lớn hơn 0.")
    if "region" in arguments and "section" in arguments:
        return tool_error("invalid_arguments", "Chọn region hoặc section cho mỗi lần xem ảnh.")
    if len(arguments.keys() & {"click", "clicks", "click_label", "drag"}) > 1:
        return tool_error(
            "invalid_arguments", "Chọn một thao tác con trỏ trong click, clicks, click_label hoặc drag."
        )
    if "whole_label" in arguments and "click_label" not in arguments:
        return tool_error("invalid_arguments", "whole_label cần click_label.")
    if arguments.get("capture_each_click") and (
        len(arguments.get("clicks", ())) < 2
        or "region" not in arguments
        or arguments.keys() & {"option", "fill", "keys"}
    ):
        return tool_error("invalid_arguments", "capture_each_click cần 2–4 điểm đọc và một region cố định.")
    if "option" in arguments and (
        not arguments.keys() & {"click", "clicks", "option_region"}
        or arguments.keys() & {"click_label", "drag", "fill", "keys"}
    ):
        return tool_error(
            "invalid_arguments", "option cần điểm bấm mở menu hoặc option_region của danh sách đang mở."
        )
    if "option_region" in arguments and (
        "option" not in arguments or min(arguments["option_region"][2:]) == 0
    ):
        return tool_error("invalid_arguments", "option_region cần option và một vùng có diện tích dương.")
    if "commit_click" in arguments and "option" not in arguments:
        return tool_error(
            "invalid_arguments", "commit_click cần option. Khi đã kiểm mã trên ảnh, dùng click ở nút ghi."
        )
    if fields := arguments.get("fields"):
        if arguments.keys() & {"click", "clicks", "click_label", "drag", "fill", "keys", "option"}:
            return tool_error(
                "invalid_arguments", "Gọi fields riêng để điền và xem lại trước khi bấm nút lưu."
            )
        if len({tuple(field["point"]) for field in fields}) != len(fields):
            return tool_error("invalid_arguments", "Mỗi ô trong fields cần một tọa độ riêng.")
        if region := arguments.get("region"):
            left, top, width, height = region
            if any(
                not (left <= x < left + width and top <= y < top + height)
                for x, y in (field["point"] for field in fields)
            ):
                return tool_error(
                    "invalid_arguments", "region cần bao toàn bộ các ô trong fields để đọc lại."
                )
    if any(
        "\n" in value or "\r" in value
        for value in (*arguments.get("fill", ()), *(field["value"] for field in fields or ()))
    ):
        return tool_error("invalid_arguments", "Công cụ điền chỉ nhận giá trị của ô một dòng.")
    if arguments.get("fill") and re.match(
        r"^\s*(?:lưu|luu|save|submit|gửi|gui)(?:\s|$)", arguments.get("click_label", ""), re.IGNORECASE
    ):
        return tool_error(
            "invalid_arguments", "click_label bấm trước khi nhập. Điền vào ô, đọc lại rồi gọi riêng nút lưu."
        )
    if "encoding" in arguments and "encodings" in arguments:
        return tool_error("invalid_arguments", "Chọn encoding để đọc hoặc encodings để so mẫu.")
    if name == "apply_screen_decisions":
        items = arguments["items"]
        left, top, width, height = arguments["list_region"]
        detail_left = arguments["region"][0]
        if left < detail_left < left + width and all(item["row"][0] < detail_left for item in items):
            width = detail_left - left
            arguments = {**arguments, "list_region": [left, top, width, height]}
        if not all(
            left <= x < left + width and top <= y < top + height for x, y in (item["row"] for item in items)
        ):
            return tool_error("invalid_arguments", "Mọi điểm chọn hàng phải thuộc list_region.")
        if not all(
            ({"reason_control", "reject"} if "reason" in item else {"approve"}) <= arguments.keys()
            for item in items
        ):
            return tool_error("invalid_arguments", "Thiếu tọa độ nút hoặc ô mở menu cho một quyết định.")
        controls = [
            tuple(arguments[key]) for key in ("approve", "reason_control", "reject") if key in arguments
        ]
        if len(set(controls)) != len(controls) or len({item["id"].casefold() for item in items}) != len(
            items
        ):
            return tool_error("invalid_arguments", "Các nút và mã hàng trong lô phải phân biệt được.")
        if balance := arguments.get("balance"):
            if any("amount" not in item for item in items):
                return tool_error(
                    "invalid_arguments", "Khi dùng balance, truyền amount dạng số nguyên cho mỗi mục."
                )
            if conflict := check_decision_balance(items, balance):
                return json.dumps(conflict, ensure_ascii=False)
            arguments = {key: value for key, value in arguments.items() if key != "balance"}
    if name == "view_pdf_matches" and arguments.keys() >= {"files", "start"}:
        return tool_error("invalid_arguments", "Chọn files hoặc start.")

    command = shlex.join(["python3", "-X", "utf8", "-c", READER_PROGRAM, name, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, 120)
    except TimeoutError:
        return tool_error("timeout", "Công cụ đọc tệp vượt thời gian chờ trong container.")
    if result.return_code == 0 and result.stdout:
        return result.stdout.strip()
    detail = (result.stderr or result.stdout or "").strip()[-500:]
    return tool_error(
        "read_failed", f"Không chạy được công cụ trong container (exit={result.return_code}). {detail}"
    )
