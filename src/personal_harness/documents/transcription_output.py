"""Validate and save image transcriptions in the task container."""

import json

from personal_harness.tools.context import ToolRequest
from personal_harness.tools.output.programs.temporary_json import (
    IMAGE_TEXT_PREFIX,
    confirmed_temporary_json_path,
    temporary_json_command,
)
from personal_harness.tools.parameters import first_argument_issue, invalid_arguments
from personal_harness.tools.shell import run_shell

from .tool_schema import IMAGE_TEXT_TOOL

_IMAGE_TEXT_PARAMETERS = IMAGE_TEXT_TOOL["function"]["parameters"]
_TRANSCRIPTION_TIMEOUT_SECONDS = 20


async def record_image_text(request: ToolRequest) -> tuple[dict, dict]:
    arguments = request.arguments
    if first_argument_issue(arguments, _IMAGE_TEXT_PARAMETERS) or any(
        not source["text"].strip() for source in arguments["sources"]
    ):
        return arguments, invalid_arguments("Cần 1–4 ảnh có đường dẫn và nội dung.")

    sources = arguments["sources"]
    text_by_path = {}
    for source in sources:
        path, text = source["path"], source["text"]
        if text_by_path.setdefault(path, text) != text:
            return arguments, invalid_arguments("Chỉ ghi một nội dung cho mỗi đường dẫn ảnh.")

    observed_paths = request.context.visual.observed_images
    if observed_paths is not None:
        unseen = [path for path in text_by_path if path not in observed_paths]
        if unseen:
            return arguments, {
                "ok": False,
                "error": "unobserved_source",
                "paths": unseen,
                "message": "Mở ảnh nguồn này trước khi lưu bản chép.",
            }

    command = temporary_json_command(json.dumps(sources))
    result = await run_shell(
        request.environment, {"command": command, "timeout_sec": _TRANSCRIPTION_TIMEOUT_SECONDS}
    )
    if not result["ok"]:
        return arguments, result
    path = confirmed_temporary_json_path(result.get("stdout"), prefix=IMAGE_TEXT_PREFIX)
    if path is None:
        return arguments, {
            **result,
            "ok": False,
            "error": "write_failed",
            "message": "Không xác nhận được tệp ghi nhận ảnh.",
        }
    return arguments, {**result, "path": path}
