"""Model tool schemas for constructing task outputs."""

JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "build_json",
        "description": (
            "Nộp tệp JSON theo đề. Truyền Python thuần, không thêm lệnh Bash, dấu hàng rào mã hay dòng EOF. "
            "Gán đối tượng JSON hoàn chỉnh vào biến result để công cụ ghi và kiểm tra tệp đích. "
            "Dùng run_shell nếu chỉ đang thăm dò hoặc chưa có giá trị để gán cho result. "
            "Sau read_web, có thể gọi load_page(url) để dùng bảng đã tải hoặc lấy trang chi tiết với cookie "
            "cùng origin. Kết quả có definitions cho các cặp nhãn–giá trị và tables có headers, rows, row_links. Với API JSON dùng "
            "load_json(url) cho dữ liệu đã tải và fetch_json(url) cho trạng thái hiện tại. "
            "load_web_records(batch_index.path hoặc data_path) trả dict theo URL với nhãn HTML và toàn bộ tables. "
            "Dùng một script cho toàn bộ kết quả, gồm lọc, nối và kiểm tra số liệu."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "maxLength": 30000},
                "path": {
                    "type": "string",
                    "description": "Tệp JSON đích được ghi rõ trong đề.",
                },
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 90},
            },
            "required": ["script", "path"],
            "additionalProperties": False,
        },
    },
}


def json_tool_for(outputs, requirements=None):
    if len(outputs) != 1:
        return JSON_TOOL
    function = JSON_TOOL["function"]
    parameters = function["parameters"]
    shape = (requirements or {}).get(outputs[0], ())
    contract = ""
    if isinstance(shape, dict):
        mapping = f"result[{shape['container_key']!r}]" if "container_key" in shape else "result"
        contract = (
            f" {mapping} lấy mã thực tế với tiền tố {shape['key_prefix']!r} làm khóa, "
            f"mỗi giá trị có các trường {shape['entry_fields']}."
        )
        if integers := shape.get("entry_integers"):
            contract += f" Điền số nguyên cho từng trường {integers} ở mọi bản ghi."
        if shape.get("root_keys"):
            contract += f" Các trường cấp gốc là {shape['root_keys']}."
            if values := shape.get("entry_enums"):
                contract += f" Giá trị bắt buộc theo từng trường: {values}."
    elif shape:
        contract = f" result là đối tượng có các khóa {list(shape)}."
    return {
        "type": "function",
        "function": {
            **function,
            "description": f"Ghi tệp đích {outputs[0]}. " + function["description"] + contract,
            "parameters": {
                **parameters,
                "properties": {
                    name: schema for name, schema in parameters["properties"].items() if name != "path"
                },
                "required": ["script"],
            },
        },
    }


def rules_tool_for(keys):
    return {
        "type": "function",
        "function": {
            "name": "record_rules",
            "description": (
                "Lập đặc tả thực thi ngắn từ đề và tài liệu đã đọc. Với từng khóa đích, liệt kê nguồn, "
                "công thức và những trường hợp biên cần áp dụng. Ghi riêng các bộ lọc của từng khóa; "
                "với quy tắc có nhiều nhánh, mô tả hành vi ở từng nhánh."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    key: {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 8,
                    }
                    for key in keys
                },
                "required": list(keys),
                "additionalProperties": False,
            },
        },
    }
