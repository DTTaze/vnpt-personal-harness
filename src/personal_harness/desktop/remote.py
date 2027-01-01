"""Bind a remote desktop tool to the endpoints declared in the instruction."""

import re

from personal_harness.desktop.screen_program.runner import remote_screen_command
from personal_harness.tools.container import exec_in_container

from .interaction.navigation import ORIGIN
from .interaction.remote_batch import prepare_remote_batch
from .interaction.remote_result import decode_remote_observation

SCREEN_ENDPOINT = re.compile(rf"({ORIGIN})/v1/(screenshot|action)(?=[\s`'\")<>.,]|$)")


DESKTOP_ORIGIN = re.compile(
    rf"(?:desktop ảo|virtual desktop)\s*\(\s*`?({ORIGIN})`?(?=\s*[,;)])", re.IGNORECASE
)


TOKEN_PATH = re.compile(r"`(/app/(?:[\w.-]+/)*[\w.-]*token)`", re.IGNORECASE)

_HOST_DESKTOP_FIELDS = frozenset({"viewport", "body_enums", "start_url", "taskbar_top"})


def declared_desktop(instruction):
    pairs = SCREEN_ENDPOINT.findall(instruction)
    screenshots = {origin for origin, kind in pairs if kind == "screenshot"}
    actions = {origin for origin, kind in pairs if kind == "action"}
    tokens = set(TOKEN_PATH.findall(instruction))
    if pairs:
        if screenshots != actions or "bearer" not in instruction.casefold():
            return None
        origins = screenshots
    else:
        origins = set(DESKTOP_ORIGIN.findall(instruction))
    if len(origins) != 1 or len(tokens) != 1:
        return None
    path = next(iter(tokens))
    if {".", ".."}.intersection(path.split("/")):
        return None
    return {"origin": next(iter(origins)), "token_path": path}


async def run_remote_screen(environment, desktop, arguments):
    batch = prepare_remote_batch(desktop, arguments)
    if isinstance(batch, dict):
        return batch

    connection = {key: value for key, value in desktop.items() if key not in _HOST_DESKTOP_FIELDS}
    command = remote_screen_command({**connection, **arguments, "actions": batch.steps})
    try:
        result = await exec_in_container(environment, command, _desktop_timeout(desktop))
    except (TimeoutError, ValueError):
        return _desktop_failure()
    if result.return_code == 0 and (observation := decode_remote_observation(result.stdout, batch)) is not None:
        return observation
    return _desktop_failure()


def _desktop_timeout(desktop: dict) -> int:
    if not desktop.get("prepare_ocr"):
        return 55
    return 185 if desktop.get("compose_fields") else 110


def _desktop_failure() -> dict:
    return {
        "ok": False,
        "error": "desktop_failed",
        "message": "Chụp lại màn hình trước khi gửi lại thao tác.",
    }
