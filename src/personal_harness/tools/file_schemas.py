"""Model-facing schemas for reading task files and document images."""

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
