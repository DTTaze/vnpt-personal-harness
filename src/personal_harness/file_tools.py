"""Model-facing file tools. Their implementations only execute in the task container."""

import json
import shlex

from .container_reader import READER_PROGRAM, exec_in_container


PATH = {"type": "string", "minLength": 1, "maxLength": 1024,
        "description": "Đường dẫn tuyệt đối trong /app hoặc /tmp của container."}
LINES = {
    "start_line": {"type": "integer", "minimum": 1, "maximum": 1_000_000},
    "max_lines": {"type": "integer", "minimum": 1, "maximum": 200},
}
ENCODING = {"type": "string", "minLength": 1, "maxLength": 40,
            "description": "Mặc định UTF-8. Có thể chọn cp1258, tcvn3, viscii hoặc encoding văn bản khác."}
LANGUAGE = {"type": "string", "enum": ["vie+eng", "vie", "eng"], "description": "Mặc định vie+eng."}
REGION = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
          "minItems": 4, "maxItems": 4, "description": "Vùng [x, y, chiều rộng, chiều cao] tính bằng pixel."}
ADAPTIVE = {"type": "boolean", "description": "Lọc nền cục bộ khi chữ mờ hoặc nền có độ sáng không đều."}


def file_tool(name, description, properties, *, required=('path',)):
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
    file_tool("read_text", "Đọc văn bản như TXT, JSON, JSONL, Markdown hoặc log theo số dòng. "
              "Tiếp tục bằng next_line hoặc next_column nếu dòng dài. encoding=hex trả byte theo từng dòng. "
              "Dùng encodings để so mẫu theo nhiều bảng mã trong cùng một lượt.", {
                  **LINES, "encoding": ENCODING,
                  "encodings": {"type": "array", "items": ENCODING, "minItems": 2, "maxItems": 6},
                  "start_column": {"type": "integer", "minimum": 1, "maximum": 32_000_000},
              }),
    file_tool("read_table", "Đọc CSV, TSV, XLSX hoặc XLSM theo hàng và cột, bắt đầu từ 1. "
              "Excel trả danh sách sheet. overview=true lấy mẫu các sheet, cột cuối bảng rộng và giá trị văn bản theo cột. "
              "Với overview=true và snapshot=true, workbook nhỏ có snapshot_path chứa đầy đủ các hàng theo tên sheet. "
              "Khi đọc một vùng, tiếp tục bằng next_row hoặc chọn start_column.", {
                  "sheet": {"type": "string", "minLength": 1, "maxLength": 100},
                  "start_row": {"type": "integer", "minimum": 1, "maximum": 1_048_576},
                  "max_rows": {"type": "integer", "minimum": 1, "maximum": 100},
                  "start_column": {"type": "integer", "minimum": 1, "maximum": 16_384},
                  "max_columns": {"type": "integer", "minimum": 1, "maximum": 30},
                  "encoding": ENCODING,
                  "delimiter": {"type": "string", "enum": [",", "\t", ";", "|"]},
                  "formulas": {"type": "boolean", "description": "Trả công thức Excel thay cho giá trị đã lưu."},
                  "overview": {"type": "boolean", "description": "Tóm tắt workbook Excel từ các hàng đầu và cột cuối."},
                  "snapshot": {"type": "boolean", "description": "Lưu các sheet nhỏ thành các dãy hàng JSON khi lấy tổng quan."},
              }),
    file_tool("read_document", "Trích văn bản PDF theo trang hoặc DOCX theo dòng. "
              "Bắt đầu với OCR tắt để đọc lớp chữ của một nhóm trang. Để đọc tiếp, giữ path và truyền từng "
              "trường bên trong next_args như tham số riêng. Chỉ bật ocr khi cần đọc từng trang PDF scan.", {
                  **LINES,
                  "page": {"type": "integer", "minimum": 1, "maximum": 100_000},
                  "max_pages": {"type": "integer", "minimum": 1, "maximum": 8},
                  "ocr": {"type": "boolean", "description": "Nhận dạng trang PDF scan bằng OCR."},
                  "language": LANGUAGE,
              }),
    file_tool("ocr_image", "Nhận dạng chữ từ một trang PDF hoặc ảnh PNG, JPEG, TIFF, BMP và WebP. Có thể cắt vùng trước khi đọc.", {
        **LINES, "language": LANGUAGE,
        "page": {"type": "integer", "minimum": 1, "maximum": 100_000, "description": "Số trang PDF, mặc định 1."},
        "psm": {"type": "integer", "enum": [3, 6, 7, 8, 11, 13],
                "description": "Tự động (3), một khối (6), một dòng (7 hoặc 13), một từ (8), chữ rải rác (11)."},
        "region": REGION,
        "adaptive": ADAPTIVE,
        "visual_check": {"type": "boolean", "description": "Khi đọc toàn ảnh, ghép các dòng với dấu tích hoặc dấu chéo nếu có."},
        "characters": {"type": "string", "minLength": 1, "maxLength": 80,
                       "description": 'Chỉ OCR các ký tự này, ví dụ "0123456789/.-" cho vùng chứa một ngày.'},
    }),
    file_tool("view_image", "Xem trực tiếp ảnh gốc hoặc vùng cần đọc. Ưu tiên công cụ này cho bảng ảnh, "
              "chữ mờ, số nhỏ, cột số lượng và dấu ✓/✗. Có thể xem một trang PDF. "
              "Vùng cắt được phóng to, tọa độ theo ảnh gốc hoặc ảnh render trang PDF.", {
        "page": {"type": "integer", "minimum": 1, "maximum": 100_000, "description": "Số trang PDF, mặc định 1."},
        "region": REGION,
        "enhance": {"type": "boolean", "description": "Tăng tương phản khi ảnh mờ. Mặc định false."},
        "adaptive": ADAPTIVE,
        "coordinates": {"type": "boolean", "description": "Thêm thước tọa độ gốc quanh ảnh toàn cảnh."},
        "section": {"type": "string", "enum": ["upper", "lower"],
                    "description": "Phóng to phần trên hoặc dưới của ảnh, có vùng chồng lấn ở giữa."},
    }),
]
PDF_INDEX_TOOL = file_tool(
    "index_pdfs", "Lập chỉ mục tối đa 32 PDF trực tiếp trong thư mục được chỉ định. Gộp bản trùng byte, đọc lớp chữ "
    "và OCR trang scan, trả trang chứa từ khóa. Toàn văn từng trang ở index_path để lọc và nối dữ liệu bằng Python. "
    "Trong tệp JSON, documents là dict theo tên tệp. Mỗi mục có sample, hits và pages gồm số trang và toàn văn. "
    "Kiểm unread và unindexed_files. Khi trang cần đọc chưa nằm trong chỉ mục, dùng next_max_pages để mở rộng, "
    "công cụ sẽ dùng lại OCR từ các trang đã xử lý. Với dấu chọn, mở đúng trang bằng view_pdf_matches hoặc view_image.", {
        "max_pages": {"type": "integer", "minimum": 1, "maximum": 6},
        "terms": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 80},
                  "minItems": 1, "maxItems": 24},
        "ocr": {"type": "boolean"}, "language": LANGUAGE,
        "visual_check": {"type": "boolean", "description": "Thử nối dòng OCR với dấu trong ô vuông và trả thêm ảnh dải khớp để đối chiếu."},
    },
)
PDF_MATCHES_TOOL = file_tool(
    "view_pdf_matches", "Xem các dải ảnh trải hết chiều ngang tại dòng OCR khớp từ khóa trong tối đa tám PDF. "
    "Dùng path=index_path và từ khóa xuất hiện ở dòng cần kiểm dấu, mã hoặc số. "
    "Khi index_pdfs báo visual_match_files, dùng term='*' để xem các trang đã tìm thấy dấu bằng hình. "
    "Dùng files để chọn tên tệp, "
    "hoặc bỏ files để chụp tám tệp theo chỉ mục từ start=0 và tiếp tục bằng next_start. "
    "Ảnh đánh số dải theo panels, skipped liệt kê tệp thiếu khớp duy nhất theo trang.", {
        "term": {"type": "string", "minLength": 1, "maxLength": 80},
        "files": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 255},
                  "minItems": 1, "maxItems": 8},
        "start": {"type": "integer", "minimum": 0, "maximum": 31},
    }, required=('path', 'term'),
)
SCREEN_TOOL = {
    "type": "function",
    "function": {
        "name": "view_screen",
        "description": "Thao tác trên màn hình X11 rồi chụp lại. Dùng click_label cho nhãn nút hoặc tab đang thấy. "
                       "Để chọn một mục từ menu, bấm ô mở menu rồi dùng option. Có thể bấm theo tọa độ gốc, rồi fill, keys và chụp.",
        "parameters": {
            "type": "object",
            "properties": {
                "display": {"type": "string", "minLength": 2, "maxLength": 8,
                            "description": "Giá trị DISPLAY cục bộ trong đề, ví dụ :99."},
                "region": REGION,
                "click": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
                          "minItems": 2, "maxItems": 2, "description": "[x, y] theo pixel gốc cần bấm trước khi chụp."},
                "click_label": {"type": "string", "minLength": 1, "maxLength": 100,
                                "description": "Tên nút, tab hoặc mục menu đã thấy. region giới hạn vùng tìm và ảnh trả về."},
                "clicks": {"type": "array", "items": {"type": "array", "minItems": 2, "maxItems": 2,
                                                       "items": {"type": "integer", "minimum": 0, "maximum": 20_000}},
                           "minItems": 1, "maxItems": 4,
                           "description": "Các điểm [x, y] đã quan sát cần bấm lần lượt. Dừng lô khi cần xác nhận điều khiển mới."},
                "option": {"type": "string", "minLength": 1, "maxLength": 100,
                           "description": "Chụp và chọn mục có nhãn này trong menu vừa mở. Điểm bấm cuối phải mở menu."},
                "option_region": {**REGION, "description": "Vùng chứa danh sách menu trên màn hình gốc, nếu đã quan sát."},
                "fill": {"type": "array", "items": {"type": "string", "maxLength": 500},
                         "minItems": 1, "maxItems": 10,
                         "description": "Thay giá trị các ô một dòng bằng Unicode nguyên văn, từ ô đang focus, theo thứ tự Tab."},
                "keys": {"type": "array", "minItems": 1, "maxItems": 10,
                         "items": {"type": "string", "enum": ["Tab", "Shift+Tab", "ctrl+Tab", "ctrl+shift+Tab", "Return",
                                                               "Escape", "Up", "Down", "Left", "Right", "Home", "End",
                                                               "Page_Up", "Page_Down", "space"]},
                         "description": "Phím cần bấm sau khi bấm chuột hoặc điền ô. Chỉ dùng Return khi biết hành vi của form."},
                "coordinates": {"type": "boolean", "default": False,
                                "description": "Thêm thước bên ngoài ảnh toàn màn hình. Ảnh mặc định giữ nguyên gốc pixel X11."},
                "labels": {"type": "boolean", "default": True, "description": "Trả nhãn OCR và tọa độ gốc nếu có."},
                "prepare_ocr": {"type": "boolean", "description": "Chuẩn bị OCR nếu chưa có và cần định vị chữ."},
            },
            "required": ["display"],
            "additionalProperties": False,
        },
    },
}
FILE_TOOL_PARAMETERS = {tool["function"]["name"]: tool["function"]["parameters"]
                        for tool in [*FILE_TOOLS, SCREEN_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL]}


def valid_field(value, schema):
    if "enum" in schema and value not in schema["enum"]:
        return False
    value_type = schema["type"]
    if value_type == "integer":
        return type(value) is int and schema.get("minimum", value) <= value <= schema.get("maximum", value)
    if value_type == "string":
        return isinstance(value, str) and "\x00" not in value and schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1024)
    if value_type == "boolean":
        return type(value) is bool
    return (isinstance(value, list) and schema["minItems"] <= len(value) <= schema["maxItems"]
            and all(valid_field(item, schema["items"]) for item in value))


def tool_error(code, message):
    return json.dumps({"ok": False, "error": code, "message": message}, ensure_ascii=False)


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
    if len(arguments.keys() & {"click", "clicks", "click_label"}) > 1:
        return tool_error("invalid_arguments", "Chọn một trong click, clicks hoặc click_label.")
    if "option" in arguments and (not arguments.keys() & {"click", "clicks"}
                                  or arguments.keys() & {"fill", "keys"}):
        return tool_error("invalid_arguments", "option cần điểm bấm mở menu, có thể sau điểm chọn hàng.")
    if "option_region" in arguments and ("option" not in arguments or min(arguments["option_region"][2:]) == 0):
        return tool_error("invalid_arguments", "option_region cần option và một vùng có diện tích dương.")
    if any("\n" in value or "\r" in value for value in arguments.get("fill", ())):
        return tool_error("invalid_arguments", "fill chỉ nhận giá trị của ô một dòng.")
    if "encoding" in arguments and "encodings" in arguments:
        return tool_error("invalid_arguments", "Chọn encoding để đọc hoặc encodings để so mẫu.")
    if name == 'view_pdf_matches' and arguments.keys() >= {'files', 'start'}:
        return tool_error('invalid_arguments', 'Chọn files hoặc start.')

    command = shlex.join(["python3", "-X", "utf8", "-c", READER_PROGRAM, name, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, 120)
    except TimeoutError:
        return tool_error("timeout", "Công cụ đọc tệp vượt thời gian chờ trong container.")
    if result.return_code == 0 and result.stdout:
        return result.stdout.strip()
    detail = (result.stderr or result.stdout or "").strip()[-500:]
    return tool_error("read_failed", f"Không chạy được công cụ trong container (exit={result.return_code}). {detail}")
