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


def file_tool(name, description, properties):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {"path": PATH, **properties},
                "required": ["path"],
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
    file_tool("ocr_image", "Nhận dạng chữ từ PNG, JPEG, TIFF, BMP hoặc WebP. Có thể cắt vùng ảnh trước khi đọc.", {
        **LINES, "language": LANGUAGE,
        "psm": {"type": "integer", "enum": [3, 6, 7, 8, 11, 13],
                "description": "Tự động (3), một khối (6), một dòng (7 hoặc 13), một từ (8), chữ rải rác (11)."},
        "region": REGION,
        "adaptive": ADAPTIVE,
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
SCREEN_TOOL = {
    "type": "function",
    "function": {
        "name": "view_screen",
        "description": "Chụp màn hình X11. Có thể bấm một điểm đã quan sát rồi chụp hoặc phóng to một vùng.",
        "parameters": {
            "type": "object",
            "properties": {
                "display": {"type": "string", "minLength": 2, "maxLength": 8,
                            "description": "Giá trị DISPLAY cục bộ trong đề, ví dụ :99."},
                "region": REGION,
                "click": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 20_000},
                          "minItems": 2, "maxItems": 2, "description": "[x, y] theo pixel gốc cần bấm trước khi chụp."},
                "coordinates": {"type": "boolean", "default": True,
                                "description": "Hiển thị thước tọa độ gốc quanh ảnh toàn màn hình."},
                "labels": {"type": "boolean", "default": True, "description": "Trả nhãn OCR và tọa độ gốc nếu có."},
                "prepare_ocr": {"type": "boolean", "description": "Chuẩn bị OCR nếu chưa có và cần định vị chữ."},
            },
            "required": ["display"],
            "additionalProperties": False,
        },
    },
}
FILE_TOOL_PARAMETERS = {tool["function"]["name"]: tool["function"]["parameters"]
                        for tool in [*FILE_TOOLS, SCREEN_TOOL]}


def valid_field(value, schema):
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
        if not valid_field(value, schema) or ("enum" in schema and value not in schema["enum"]):
            return tool_error("invalid_arguments", f"Giá trị không hợp lệ cho {key}.")
    if "region" in arguments and min(arguments["region"][2:]) == 0:
        return tool_error("invalid_arguments", "Chiều rộng và chiều cao của vùng OCR phải lớn hơn 0.")
    if "region" in arguments and "section" in arguments:
        return tool_error("invalid_arguments", "Chọn region hoặc section cho mỗi lần xem ảnh.")
    if "encoding" in arguments and "encodings" in arguments:
        return tool_error("invalid_arguments", "Chọn encoding để đọc hoặc encodings để so mẫu.")

    command = shlex.join(["python3", "-X", "utf8", "-c", READER_PROGRAM, name, json.dumps(arguments)])
    try:
        result = await exec_in_container(environment, command, 120)
    except TimeoutError:
        return tool_error("timeout", "Công cụ đọc tệp vượt thời gian chờ trong container.")
    if result.return_code == 0 and result.stdout:
        return result.stdout.strip()
    detail = (result.stderr or result.stdout or "").strip()[-500:]
    return tool_error("read_failed", f"Không chạy được công cụ trong container (exit={result.return_code}). {detail}")
