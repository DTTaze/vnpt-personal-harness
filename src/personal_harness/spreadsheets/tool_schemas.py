"""Tool definitions for workbook edits and their scoped plans."""

from ..tools.outputs.requirements import WORKBOOK_EDIT_RANGES
from ..tools.schemas import SHELL_TOOL

WORKBOOK_COLUMN = {"type": "integer", "minimum": 1, "maximum": 16384}


LEDGER_NOTE_GROUP = {
    "type": "array",
    "minItems": 0,
    "maxItems": 100,
    "items": {"type": "string", "minLength": 1, "maxLength": 1024},
}


PERIOD_LEDGER_FIELDS = {
    "journal_rows": {
        "type": "array",
        "minItems": 2,
        "maxItems": 2,
        "items": {"type": "integer", "minimum": 1, "maximum": 1048576},
        "description": "Dòng dữ liệu đầu và cuối của nhật ký, không gồm tiêu đề.",
    },
    "date_column": {
        **WORKBOOK_COLUMN,
        "description": "Cột ngày của nhật ký, đếm từ 1.",
    },
    "id_column": {**WORKBOOK_COLUMN, "description": "Cột mã chứng từ, đếm từ 1."},
    "note_column": {
        **WORKBOOK_COLUMN,
        "description": "Cột ghi chú của nhật ký, đếm từ 1.",
    },
    "period_end_column": {
        **WORKBOOK_COLUMN,
        "description": "Cột ngày chốt nằm cạnh vùng tổng hợp, đếm từ 1.",
    },
    "amount_columns": {
        "type": "array",
        "minItems": 1,
        "maxItems": 64,
        "items": WORKBOOK_COLUMN,
        "description": "Các cột tiền nguồn theo thứ tự cột đích, đếm từ 1.",
    },
    "first_period_start": {
        "type": "string",
        "minLength": 10,
        "maxLength": 10,
        "description": "Ngày đầu tiên tính vào kỳ đầu, dạng YYYY-MM-DD. Suy từ quy định chốt kỳ.",
    },
    "date_order": {
        "type": "string",
        "enum": ["dmy", "mdy", "ymd"],
        "description": "Thứ tự ngày, tháng, năm ở ô ngày dạng chữ. Dạng ISO năm trước luôn được nhận.",
    },
    "group_separator": {
        "type": "string",
        "enum": ["", ".", ",", " "],
        "description": "Ký tự nhóm hàng nghìn trong ô tiền dạng chữ, rỗng nếu không có.",
    },
    "decimal_separator": {
        "type": "string",
        "enum": ["", ".", ","],
        "description": "Ký tự thập phân trong ô tiền dạng chữ, rỗng nếu không có.",
    },
    "currency_suffixes": {
        "type": "array",
        "minItems": 0,
        "maxItems": 12,
        "items": {"type": "string", "minLength": 1, "maxLength": 16},
    },
    "note_groups": {
        "type": "object",
        "additionalProperties": False,
        "required": ["keep", "exclude", "cancel"],
        "properties": {
            "keep": {
                **LEDGER_NOTE_GROUP,
                "description": "Ghi chú giữ hoặc trung tính, kể cả phủ định loại trừ.",
            },
            "exclude": {
                **LEDGER_NOTE_GROUP,
                "description": "Ghi chú loại giao dịch theo quy định.",
            },
            "cancel": {
                **LEDGER_NOTE_GROUP,
                "description": "Ghi chú tham chiếu chứng từ bị hủy.",
            },
        },
        "description": "Phân loại nguyên văn mọi ghi chú khác rỗng theo quy định, gồm cả ghi chú trung tính.",
    },
}


PERIOD_LEDGER = {
    "type": "object",
    "properties": PERIOD_LEDGER_FIELDS,
    "required": list(PERIOD_LEDGER_FIELDS),
    "additionalProperties": False,
}


NUMERIC_EXPANSION_FIELDS = {
    "source_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "target_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "source_rows": {
        **PERIOD_LEDGER_FIELDS["journal_rows"],
        "description": "Dòng dữ liệu đầu và cuối của sheet nguồn.",
    },
    "group_column": WORKBOOK_COLUMN,
    "item_column": WORKBOOK_COLUMN,
    "headers": {
        "type": "array",
        "minItems": 2,
        "maxItems": 2,
        "items": {"type": "string", "minLength": 1, "maxLength": 150},
    },
    "prefixes": {
        "type": "array",
        "minItems": 0,
        "maxItems": 16,
        "items": {"type": "string", "minLength": 1, "maxLength": 16},
    },
    "keep_notes": {
        **LEDGER_NOTE_GROUP,
        "description": "Ghi chú nguyên văn khi mục được giữ.",
    },
    "exclude_notes": {
        **LEDGER_NOTE_GROUP,
        "description": "Ghi chú nguyên văn khi mục bị loại.",
    },
}


NUMERIC_EXPANSION = {
    "type": "object",
    "properties": NUMERIC_EXPANSION_FIELDS,
    "required": list(NUMERIC_EXPANSION_FIELDS),
    "additionalProperties": False,
}


WORKBOOK_REFERENCE_FIELDS = {
    "sheet": NUMERIC_EXPANSION_FIELDS["source_sheet"],
    "first_row": {"type": "integer", "minimum": 1, "maximum": 1048576},
    "last_row": {"type": "integer", "minimum": 1, "maximum": 1048576},
    "month_column": WORKBOOK_COLUMN,
}


MONTHLY_MAXIMA_FIELDS = {
    "group_column": WORKBOOK_COLUMN,
    "month_column": WORKBOOK_COLUMN,
    "amount_column": WORKBOOK_COLUMN,
    "note_column": WORKBOOK_COLUMN,
    "group_separator": PERIOD_LEDGER_FIELDS["group_separator"],
    "decimal_separator": PERIOD_LEDGER_FIELDS["decimal_separator"],
    "currency_suffixes": PERIOD_LEDGER_FIELDS["currency_suffixes"],
    "note_groups": {
        "type": "object",
        "additionalProperties": False,
        "required": ["base", "adjustment", "skip"],
        "properties": {
            "base": {
                **LEDGER_NOTE_GROUP,
                "description": "Dòng gốc hoặc ghi chú trung tính.",
            },
            "adjustment": {
                **LEDGER_NOTE_GROUP,
                "description": "Cộng vào dòng gốc cùng nhóm và tháng.",
            },
            "skip": {**LEDGER_NOTE_GROUP, "description": "Dòng không tham gia tính."},
        },
    },
    "transfers": {
        "type": "object",
        "additionalProperties": False,
        "required": ["sheet", "first_row", "old_column", "new_column", "month_column"],
        "properties": {
            **WORKBOOK_REFERENCE_FIELDS,
            "old_column": WORKBOOK_COLUMN,
            "new_column": WORKBOOK_COLUMN,
        },
        "description": "Bảng chuyển nhóm theo tháng hiệu lực, nếu đề có.",
    },
    "exchange_rates": {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "sheet",
            "first_row",
            "month_column",
            "rate_column",
            "currency_suffix",
        ],
        "properties": {
            **WORKBOOK_REFERENCE_FIELDS,
            "rate_column": WORKBOOK_COLUMN,
            "currency_suffix": {"type": "string", "minLength": 1, "maxLength": 16},
        },
        "description": "Bảng tỷ giá và hậu tố ngoại tệ cần quy đổi, nếu đề có.",
    },
}


MONTHLY_MAXIMA = {
    "type": "object",
    "properties": MONTHLY_MAXIMA_FIELDS,
    "additionalProperties": False,
    "required": [
        key
        for key in MONTHLY_MAXIMA_FIELDS
        if key not in {"transfers", "exchange_rates"}
    ],
}


REVIEWED_UPDATES_FIELDS = {
    "source_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "target_sheet": {"type": "string", "minLength": 1, "maxLength": 31},
    "source_first_row": {"type": "integer", "minimum": 1, "maximum": 1048576},
    "target_first_row": {"type": "integer", "minimum": 1, "maximum": 1048576},
    "source_id_column": WORKBOOK_COLUMN,
    "source_date_column": WORKBOOK_COLUMN,
    "status_column": WORKBOOK_COLUMN,
    "source_value_column": WORKBOOK_COLUMN,
    "target_id_column": WORKBOOK_COLUMN,
    "target_value_column": WORKBOOK_COLUMN,
    "date_order": PERIOD_LEDGER_FIELDS["date_order"],
    "status_groups": {
        "type": "object",
        "properties": {"apply": LEDGER_NOTE_GROUP, "ignore": LEDGER_NOTE_GROUP},
        "required": ["apply", "ignore"],
        "additionalProperties": False,
        "description": "Xếp mọi trạng thái nguyên văn theo nghĩa của cả câu, gồm cả cụm phủ định hoặc quyết định sau cùng.",
    },
}


REVIEWED_UPDATES = {
    "type": "object",
    "properties": REVIEWED_UPDATES_FIELDS,
    "additionalProperties": False,
    "required": list(REVIEWED_UPDATES_FIELDS),
}


WORKBOOK_PLANS = {
    "period_ledger": (
        PERIOD_LEDGER,
        "Đọc nhật ký, loại chứng từ hủy và trùng, cộng theo kỳ rồi lưu vùng đích.",
    ),
    "numeric_expansion": (
        NUMERIC_EXPANSION,
        "Phân loại nguyên văn ghi chú trong ngoặc. Tách mỗi mục thành một dòng có khóa nhóm và số hiệu.",
    ),
    "monthly_maxima": (
        MONTHLY_MAXIMA,
        "Quy đổi theo tháng, cộng điều chỉnh, áp sáp nhập và ghi cực đại ở dòng gốc.",
    ),
    "reviewed_updates": (
        REVIEWED_UPDATES,
        "Áp dụng phiếu được duyệt có ngày muộn nhất cho từng mã sau các bước trong workbook_script.",
    ),
}


WORKBOOK_SCRIPT_FIELD = {"type": "string", "minLength": 1, "maxLength": 30000}


def output_writer_tool_for(outputs, *, workbook_edits=False, workbook_plan=None):
    parameters = SHELL_TOOL["function"]["parameters"]
    workbook_instructions = ""
    if workbook_edits:
        parameters = {
            **parameters,
            "required": [],
            "properties": {
                **parameters["properties"],
                "workbook_edit_ranges": WORKBOOK_EDIT_RANGES,
                "workbook_script": WORKBOOK_SCRIPT_FIELD,
            },
        }
        workbook_instructions = (
            " Với workbook giữ nguyên sheet, truyền workbook_script thay cho command. "
            "Python có sẵn workbook và source_path. Chỉ sửa workbook trong bộ nhớ. "
            "Công cụ kiểm phạm vi rồi lưu vào đích."
        )
    if workbook_plan:
        plan_schema, description = WORKBOOK_PLANS[workbook_plan]
        if workbook_edits and workbook_plan == "monthly_maxima":
            parameters["properties"][workbook_plan] = plan_schema
            description = f" Có thể truyền {workbook_plan}. {description}"
            workbook_instructions += description
        else:
            properties = {
                workbook_plan: plan_schema,
                "timeout_sec": parameters["properties"]["timeout_sec"],
            }
            required = [workbook_plan]
            if workbook_plan == "reviewed_updates":
                properties.update(
                    workbook_script=WORKBOOK_SCRIPT_FIELD,
                    workbook_edit_ranges=WORKBOOK_EDIT_RANGES,
                )
                required.append("workbook_script")
            parameters = {**parameters, "required": required, "properties": properties}
            workbook_instructions = f" Truyền {workbook_plan}. {description}"
    return {
        "type": "function",
        "function": {
            **SHELL_TOOL["function"],
            "name": "write_outputs",
            "parameters": parameters,
            "description": (
                f"Chạy Bash hoặc Python để ghi các tệp đích {list(outputs)} từ dữ liệu đã kiểm tra. "
                "Triển khai quy tắc còn lại, lưu kết quả thực, sau đó mở lại kiểm tra định dạng và số bản ghi. "
                "Công cụ trả lỗi nếu tệp bắt buộc còn thiếu. Nếu script lỗi, sửa và chạy lại script_path "
                "sau khi xác nhận thao tác nào đã thành công." + workbook_instructions
            ),
        },
    }
