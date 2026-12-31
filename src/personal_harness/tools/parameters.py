"""Validate the schema fields accepted by task tools."""


def first_argument_issue(arguments: dict, parameters: dict) -> str | None:
    properties = parameters["properties"]
    for required in parameters["required"]:
        if required not in arguments:
            return f"Thiếu tham số {required}."
    for key, value in arguments.items():
        if key not in properties:
            return f"Tham số không hỗ trợ: {key}."
        if not valid_field(value, properties[key]):
            return f"Giá trị không hợp lệ cho {key}."
    return None


def invalid_arguments(message: str) -> dict:
    return {"ok": False, "error": "invalid_arguments", "message": message}


def has_positive_area(region: list[int]) -> bool:
    _, _, width, height = region
    return width > 0 and height > 0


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
