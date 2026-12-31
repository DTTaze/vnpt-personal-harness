"""Constrain desktop actions to the observed form and task scope."""

import json
import unicodedata

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)
from personal_harness.desktop.interaction.tool_schemas import (
    BODY_FORMAT,
    ENUM_CODE,
    SUBMIT_CONTROL,
)


def declared_body_enums(instruction):
    enums = {}
    for label, content in BODY_FORMAT.findall(instruction):
        codes = [word.strip() for word in content.strip().removeprefix("<").removesuffix(">").split("|")]
        if len(codes) >= 2 and all(ENUM_CODE.fullmatch(word) for word in codes):
            enums[label.strip()] = codes
    return enums


def check_body_enums(actions, enums):
    if not enums:
        return None
    for action in actions:
        kind = action["type"]
        inputs = (
            action.get("values", ())
            if kind in ("fill", "fill_label")
            else [action["text"]]
            if kind == "type"
            else ()
        )
        for content in inputs:
            lines = [line.partition(":") for line in unicodedata.normalize("NFC", content).splitlines()]
            if sum(bool(separator and label.strip()) for label, separator, _ in lines) < 2:
                continue  # A single text field or partial input is not a labelled body.
            for label, separator, value in lines:
                if separator and (allowed := enums.get(label.strip())) and value.strip() not in allowed:
                    return {
                        "ok": False,
                        "error": "body_enum_mismatch",
                        "label": label.strip(),
                        "expected": allowed,
                        "message": "Dùng nguyên văn một mã trong đề cho dòng này. Lô chưa nhập hoặc gửi nội dung.",
                    }
    return None


def stop_before_submit_history(actions):
    last_submit = None
    for index, action in enumerate(actions):
        kind = action["type"]
        if kind == "click_control" and SUBMIT_CONTROL.fullmatch(action["text"].strip()):
            last_submit = index
        if last_submit is not None and (
            kind == "back"
            or kind == "key"
            and {key.casefold() for key in action["keys"]} in ({"alt", "left"}, {"alt", "right"})
        ):
            return actions[: last_submit + 1]
    return actions


def return_to_queue_after_save(arguments, *, observed_links=None):
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict) or arguments.keys() - {"actions", "delay_ms"}:
        return None
    actions = remote_action_list(arguments.get("actions"))
    if not actions or not all(valid_action(action) for action in actions):
        return None
    interactions = [action for action in actions if action["type"] not in {"wait", "capture"}]
    first = interactions[0] if interactions else None
    if first and (
        first["type"] == "back"
        or first["type"] == "key"
        and {key.lower() for key in first["keys"]} == {"alt", "left"}
        or first["type"] == "click"
        and 8 <= first["x"] <= 40
        and 47 <= first["y"] <= 79
    ):
        return {**arguments, "actions": [{"type": "return_to_start"}]}
    if (
        observed_links is not None
        and len(interactions) == 1
        and first["type"] == "click_link"
        and "x" not in first
    ):
        label = first["text"].strip().casefold()
        if not any(label in link["text"].casefold() for link in observed_links):
            return {**arguments, "actions": [{"type": "return_to_start"}]}
    return None


def stop_before_preview_history(arguments, screen):
    if not screen or screen.get("region"):
        return None
    try:
        values = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(values, dict) or values.keys() - {"actions", "region", "delay_ms"}:
        return None
    actions = remote_action_list(values.get("actions"))
    if not actions or len(actions) < 2 or not all(valid_action(action) for action in actions):
        return None

    def fold(text):
        text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
        return "".join(char for char in text if not unicodedata.combining(char)).strip()

    labels = screen.get("labels", ())
    confirmation = any(
        90 <= item["center"][1] <= 225 and fold(item["text"]) in {"xac nhan thao tac", "confirm action"}
        for item in labels
    )
    for index, action in enumerate(actions):
        if action["type"] in ("fill", "fill_label", "wait", "capture"):
            continue
        if action["type"] != "click":
            break
        buttons = []
        for item in screen.get("controls", ()):
            left, top, right, bottom = item["bounds"]
            text = item.get("text", "").strip()
            if (
                item["kind"] == "button"
                and SUBMIT_CONTROL.fullmatch(text)
                and (confirmation or fold(text) not in {"xac nhan", "confirm"})
                and left <= action["x"] < right
                and top <= action["y"] < bottom
            ):
                buttons.append(item)
        if len(buttons) != 1:
            break
        if any(
            item["type"] == "back"
            or item["type"] == "click"
            and 8 <= item["x"] <= 77
            and 47 <= item["y"] <= 79
            or item["type"] == "key"
            and {key.casefold() for key in item["keys"]} in ({"alt", "left"}, {"alt", "right"})
            for item in actions[index + 1 :]
        ):
            return {**values, "actions": actions[: index + 1]}
        break
    return None
