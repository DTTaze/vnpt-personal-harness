"""Tool definitions sent to the model for container operations."""

from ..file_tools import FILE_TOOLS

SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": (
            "Chạy Bash hoặc script nhiều dòng (ví dụ Python qua heredoc) trong container. "
            "Với HTML, JSON hoặc bảng lớn, lưu dữ liệu thô ở /tmp hoặc parse ngay trong script. "
            "Chỉ in tên cột, số bản ghi, vài mẫu ngắn hoặc kết quả đối soát. "
            "Có thể lọc, tổng hợp, ghi tệp đích và mở lại kiểm tra trong một lần gọi."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 120},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}


WEB_PAGINATION = {
    "type": "object",
    "description": "Đọc đủ một danh sách JSON theo con trỏ đã quan sát và lưu vào records.path, một mảng các bản ghi.",
    "properties": {
        "rows_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "next_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "cursor_key": {"type": "string", "minLength": 1, "maxLength": 80},
        "max_pages": {"type": "integer", "minimum": 1, "maximum": 150},
        "allow_array": {
            "type": "boolean",
            "description": "Chấp nhận mảng JSON trực tiếp khi giao diện dùng cả hai dạng danh sách.",
        },
    },
    "required": ["rows_key", "next_key", "cursor_key"],
    "additionalProperties": False,
}


WEB_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web",
        "description": (
            "GET tối đa 32 URL của nhiệm vụ; trả văn bản, link, form (URL, phương thức, tên trường) và mẫu bảng. "
            "Với hơn 8 trang cùng origin, dùng batch_index.path để lấy toàn bộ ánh xạ URL và tệp dữ liệu. "
            "Nếu URL trả JSON, đọc mẫu và dùng json_path để xử lý toàn bộ dữ liệu trong container. "
            "Truyền cookie_file của đề. Dùng download=true để lưu tối đa 8 URL tệp rồi đọc từng file_path. "
            "Dùng download_attachments=true để mở tối đa 32 trang có tệp đính kèm cùng origin. "
            "Nếu API JSON chỉ trả tên tệp, thêm attachment_template là URL tải đã thấy trong mã giao diện, "
            "dùng {filename} cho phần tên tệp. "
            "Các tệp tải vào cùng helper_dir và giữ ánh xạ với từng trang. "
            "Toàn bộ trang đã parse lưu tại data_path; mỗi bảng có headers, rows và row_links thẳng hàng. "
            "Nếu trang chia bảng theo tiêu đề, heading giữ tiêu đề đứng trước bảng để lọc đúng phạm vi. "
            "HTML gốc để đọc action và giá trị form nằm tại html_path trong container. "
            "Cột bảng có ô nhập liệu trả giá trị đang hiển thị. Nếu ứng dụng tải dữ liệu qua JavaScript, "
            "scripts liệt kê tài nguyên cùng origin được trang sử dụng. inspect_scripts=true đọc tối đa hai script "
            "trong trang động, trả dòng chứa đường dẫn yêu cầu và actions với nhãn hộp thoại, route, trường nhập."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 32,
                },
                "cookie_file": {
                    "type": "string",
                    "description": "Đường dẫn tệp chứa Cookie nếu đề cung cấp.",
                },
                "pagination": WEB_PAGINATION,
                "download": {
                    "type": "boolean",
                    "description": "Lưu tệp đính kèm vào /tmp và trả file_path.",
                },
                "download_attachments": {
                    "type": "boolean",
                    "description": "Tải liên kết tệp từ HTML hoặc JSON đã đọc.",
                },
                "attachment_template": {
                    "type": "string",
                    "maxLength": 2000,
                    "description": "Mẫu URL tải cùng origin, chứa đúng một {filename}.",
                },
                "inspect_scripts": {
                    "type": "boolean",
                    "description": "Tóm tắt các đường dẫn trong JavaScript cùng origin của trang động.",
                },
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
}


WEB_ROWS_TOOL = {
    "type": "function",
    "function": {
        "name": "read_web_rows",
        "description": (
            "Mở liên kết chi tiết của tối đa 32 hàng trong bảng do read_web đã lưu. Chỉ số bắt đầu từ 0. "
            "Dùng data_path và table_index từ trang danh sách. Bỏ row_indices khi toàn bảng thuộc phạm vi. "
            "Dùng cell_prefix thay row_indices để lọc theo tiền tố cột đã thấy, ví dụ ngày nhận có kèm giờ. "
            "Nếu cần, chọn link_index từ row_links. Tải tệp đính kèm vào cùng helper_dir khi download_attachments=true."
            " Trang đã tải giữ các cột của hàng nguồn trong listing_rows[].fields."
            " Với batch_index.path của hộp thư đã nạp, đặt table_index=0 và chọn các vị trí trong lô bằng row_indices. "
            "Công cụ đọc lại dữ liệu đã lưu trong trường hợp này."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "data_path": {"type": "string", "maxLength": 1024},
                "table_index": {"type": "integer", "minimum": 0},
                "row_indices": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 0},
                    "minItems": 1,
                    "maxItems": 32,
                },
                "cell_prefix": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "integer", "minimum": 0},
                        "value": {"type": "string", "minLength": 1, "maxLength": 100},
                    },
                    "required": ["column", "value"],
                    "additionalProperties": False,
                },
                "link_index": {"type": "integer", "minimum": 0},
                "download_attachments": {"type": "boolean"},
            },
            "required": ["data_path", "table_index"],
            "additionalProperties": False,
        },
    },
}


RECONCILIATION_RULES_TOOL = {
    "type": "function",
    "function": {
        "name": "build_reconciliation_report",
        "description": "Lưu báo cáo từ nguồn đã ghép. Truyền bốn điều kiện theo thứ tự quy chế cùng mã từ chối nguyên văn.",
        "parameters": {
            "type": "object",
            "properties": {
                "rules": {
                    "type": "array",
                    "minItems": 4,
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "properties": {
                            "condition": {
                                "type": "string",
                                "enum": [
                                    "seller_mismatch",
                                    "zero_remaining",
                                    "quantity_mismatch",
                                    "amount_mismatch",
                                ],
                            },
                            "code": {"type": "string"},
                        },
                        "required": ["condition", "code"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["rules"],
            "additionalProperties": False,
        },
    },
}


def reconciliation_rules_tool(visual_order_files):
    if not visual_order_files:
        return RECONCILIATION_RULES_TOOL
    function = RECONCILIATION_RULES_TOOL["function"]
    parameters = function["parameters"]
    rows = {
        "type": "array",
        "minItems": 1,
        "maxItems": 32,
        "items": {"type": "string", "minLength": 1, "maxLength": 240},
    }
    visual = {
        "type": "object",
        "description": (
            "Chỉ chép các dòng dấu ✓ trong PDF được liệt kê. "
            "Dòng người bán ghi MST và mã số thuế. Dòng hàng gồm mã, số lượng, đơn giá và thành tiền."
        ),
        "properties": {name: rows for name in visual_order_files},
        "required": list(visual_order_files),
        "additionalProperties": False,
    }
    return {
        "type": "function",
        "function": {
            **function,
            "parameters": {
                **parameters,
                "properties": {**parameters["properties"], "visual_order_rows": visual},
                "required": [*parameters["required"], "visual_order_rows"],
            },
        },
    }


WEB_FORM_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_form",
        "description": (
            "Gửi một form POST đã thấy qua read_web hoặc phản hồi POST, giữ cookie phiên và các trường ẩn của form. "
            "Chọn form_url theo action và giá trị trường chọn theo options của chính bản ghi. "
            "Kiểm tra báo cáo và phạm vi thao tác trước khi gửi. "
            "Nếu phản hồi có confirmation, kiểm tra preview rồi dùng page_url, form_url, captured_page và fields "
            "của confirmation để gửi tiếp, với operation_key riêng. Giữ fields={} khi form chỉ có trường ẩn. "
            "Đối chiếu bảng trong phản hồi với dữ liệu đã gửi. Dùng read_web nếu cần xác minh thêm. "
            "http_write_replays là lượt trả phản hồi cũ. Đọc lại trạng thái hiện tại trước khi tiếp tục."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "page_url": {"type": "string", "maxLength": 2000},
                "form_url": {"type": "string", "maxLength": 2000},
                "fields": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                },
                "captured_page": {
                    "type": "string",
                    "maxLength": 1024,
                    "description": "Đường dẫn phản hồi xác nhận nếu có. Bỏ trường này ở bước đầu.",
                },
                "operation_key": {
                    "type": "string",
                    "maxLength": 160,
                    "description": "Mã nghiệp vụ ổn định gồm bản ghi và bước. Bước xác nhận dùng mã riêng.",
                },
            },
            "required": ["page_url", "form_url", "fields", "operation_key"],
            "additionalProperties": False,
        },
    },
}


WEB_JSON_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_web_json",
        "description": (
            "Gửi đúng một POST JSON đến URL cùng origin của dịch vụ đã đọc. Dùng URL và lược đồ body "
            "đã xác nhận từ lời gọi trong mã JavaScript của giao diện. Trả JSON phản hồi để lấy mã bản ghi "
            "và làm bước liên quan. Dùng GET đọc lại trạng thái, và chỉ gửi lần nữa khi đã kiểm kết quả lần trước."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "maxLength": 2000},
                "body": {"type": "object"},
                "operation_key": {
                    "type": "string",
                    "maxLength": 160,
                    "description": "Mã nghiệp vụ ổn định của thao tác, giữ nguyên khi chạy lại.",
                },
            },
            "required": ["url", "body", "operation_key"],
            "additionalProperties": False,
        },
    },
}


WEB_PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "record_web_plan",
        "description": (
            "Lưu kế hoạch đã tính trước khi ghi vào ứng dụng. Mỗi mục cần khóa bản ghi hoặc dòng nguồn, thao tác, "
            "giá trị sẽ gửi và căn cứ đối chiếu. Có thể dùng một mục cho nhiều dòng của cùng chứng từ. "
            "checks lưu các ràng buộc đã kiểm, kể cả các mục bị loại. Dùng pending để ghi căn cứ còn thiếu. "
            "Công cụ chỉ cho phép dùng kế hoạch để ghi khi pending trống."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "changes": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 64,
                    "items": {
                        "type": "object",
                        "properties": {
                            "source_key": {"type": "string", "maxLength": 160},
                            "action": {"type": "string", "maxLength": 160},
                            "values": {"type": "object"},
                            "basis": {"type": "string", "maxLength": 1200},
                        },
                        "required": ["source_key", "action", "values", "basis"],
                        "additionalProperties": False,
                    },
                },
                "checks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 16,
                    "items": {"type": "string", "maxLength": 600},
                },
                "pending": {
                    "type": "array",
                    "maxItems": 16,
                    "items": {"type": "string", "maxLength": 600},
                },
            },
            "required": ["changes", "checks"],
            "additionalProperties": False,
        },
    },
}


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


STOCK_REPORT_ROWS = {
    "type": "array",
    "minItems": 1,
    "maxItems": 160,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["line", "sku", "count", "held_for_customer"],
        "properties": {
            "line": {"type": "integer", "minimum": 1},
            "sku": {"type": "string", "minLength": 1, "maxLength": 80},
            "count": {"type": "integer", "minimum": 0},
            "held_for_customer": {"type": "boolean"},
        },
    },
}


STOCK_REPORT_TOOL = {
    "type": "function",
    "function": {
        "name": "build_json",
        "description": "Chép toàn bộ biên bản kiểm kê theo từng dòng, gồm cả hàng giữ hộ và mã cần loại. "
        "Công cụ tính báo cáo từ số đếm và tồn ngày chốt giữ trước khi ghi.",
        "parameters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["rows"],
            "properties": {"rows": STOCK_REPORT_ROWS},
        },
    },
}


WEB_STATE_TOOL = {
    "type": "function",
    "function": {
        "name": "update_web_state",
        "description": (
            "Dùng báo cáo JSON đã lưu để hoàn tất các thay đổi đã kiểm. Truyền Python thuần với report là báo cáo "
            "đã đọc. Dùng load_web_records, load_page hoặc load_json cho dữ liệu nguồn, submit_form hoặc "
            'fetch_json(method="POST", body=...) cho thao tác đã quan sát. Dùng GET kiểm giá trị đã lưu theo từng '
            "bản ghi và in số lượng đã lưu. Nếu cần xác minh dữ liệu trước khi thao tác, dùng GET và in mục còn thiếu. "
            "timeout_sec tối đa 90."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string", "maxLength": 30000},
                "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 90},
            },
            "required": ["script"],
            "additionalProperties": False,
        },
    },
}


IMAGE_TEXT_TOOL = {
    "type": "function",
    "function": {
        "name": "record_image_text",
        "description": (
            "Lưu dữ liệu vừa đọc từ ảnh thành tệp JSON tạm trong container. Ghi riêng mỗi ảnh, các cột và các dòng "
            "theo thứ tự, kể cả ô rỗng và ghi chú cần kiểm tra. Đánh dấu chỗ chưa đọc rõ."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sources": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 1024,
                            },
                            "text": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 6000,
                            },
                        },
                        "required": ["path", "text"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["sources"],
            "additionalProperties": False,
        },
    },
}


TOOLS = [SHELL_TOOL, WEB_TOOL, *FILE_TOOLS]


def json_tool_for(outputs, requirements=None):
    if len(outputs) != 1:
        return JSON_TOOL
    function = JSON_TOOL["function"]
    parameters = function["parameters"]
    shape = (requirements or {}).get(outputs[0], ())
    contract = ""
    if isinstance(shape, dict):
        mapping = (
            f"result[{shape['container_key']!r}]"
            if "container_key" in shape
            else "result"
        )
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
            "description": f"Ghi tệp đích {outputs[0]}. "
            + function["description"]
            + contract,
            "parameters": {
                **parameters,
                "properties": {
                    name: schema
                    for name, schema in parameters["properties"].items()
                    if name != "path"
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
