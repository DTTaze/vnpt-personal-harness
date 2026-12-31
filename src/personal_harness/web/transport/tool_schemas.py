"""Tool schemas for observed web reads and writes."""

WEB_URL_MAX_LENGTH = 2000
WEB_OPERATION_KEY_MAX_LENGTH = 160
WEB_PLAN_MAX_CHANGES = 64
WEB_PLAN_MAX_NOTES = 16
WEB_PLAN_NOTE_MAX_LENGTH = 600
WEB_PLAN_KEY_MAX_LENGTH = 160
WEB_PLAN_BASIS_MAX_LENGTH = 1200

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
                "page_url": {"type": "string", "maxLength": WEB_URL_MAX_LENGTH},
                "form_url": {"type": "string", "maxLength": WEB_URL_MAX_LENGTH},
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
                    "maxLength": WEB_OPERATION_KEY_MAX_LENGTH,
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
                "url": {"type": "string", "maxLength": WEB_URL_MAX_LENGTH},
                "body": {"type": "object"},
                "operation_key": {
                    "type": "string",
                    "maxLength": WEB_OPERATION_KEY_MAX_LENGTH,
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
                    "maxItems": WEB_PLAN_MAX_CHANGES,
                    "items": {
                        "type": "object",
                        "properties": {
                            "source_key": {"type": "string", "maxLength": WEB_PLAN_KEY_MAX_LENGTH},
                            "action": {"type": "string", "maxLength": WEB_PLAN_KEY_MAX_LENGTH},
                            "values": {"type": "object"},
                            "basis": {"type": "string", "maxLength": WEB_PLAN_BASIS_MAX_LENGTH},
                        },
                        "required": ["source_key", "action", "values", "basis"],
                        "additionalProperties": False,
                    },
                },
                "checks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": WEB_PLAN_MAX_NOTES,
                    "items": {"type": "string", "maxLength": WEB_PLAN_NOTE_MAX_LENGTH},
                },
                "pending": {
                    "type": "array",
                    "maxItems": WEB_PLAN_MAX_NOTES,
                    "items": {"type": "string", "maxLength": WEB_PLAN_NOTE_MAX_LENGTH},
                },
            },
            "required": ["changes", "checks"],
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
