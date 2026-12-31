"""Model tool schema for recording image transcriptions."""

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
