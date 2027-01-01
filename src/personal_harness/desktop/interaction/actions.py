"""Normalize, validate and translate desktop action requests."""

import json
import re

from personal_harness.desktop.interaction.tool_schemas import (
    ACTION_FIELDS,
    ACTION_PROPERTIES,
    MAX_CHECKPOINTS,
    MAX_SCROLL_STEPS,
    POSITIONED_LABEL_ACTIONS,
    WAIT_MS,
)
from personal_harness.tools.parameters import valid_field


def normalize_action(action):
    if not isinstance(action, dict):
        return action
    if action.keys() == {"keys"}:
        action = {**action, "type": "key"}
    if not isinstance(action.get("type"), str):
        return action
    point = action.get("x")
    if (
        action.get("type") in ("click", "double_click")
        and "y" not in action
        and isinstance(point, list)
        and len(point) == 2
    ):
        action = {**action, "x": point[0], "y": point[1]}
    if (
        action.get("type")
        in POSITIONED_LABEL_ACTIONS | {"click", "double_click", "scroll", "choose_option", "fill"}
        and not {"x", "y"} & action.keys()
    ):
        center = action.get("center")
        if isinstance(center, list) and len(center) == 2:
            action = {**action, "x": center[0], "y": center[1]}
            action.pop("center")
    if action.get("type") == "key" and isinstance(action.get("keys"), str):
        try:
            keys = json.loads(action["keys"])
        except ValueError:
            keys = None
        if isinstance(keys, list):
            action = {**action, "keys": keys}
    if action.get("type") == "choose_option" and "text" not in action:
        values = action.get("values")
        if isinstance(values, list) and len(values) == 1:
            action = {**action, "text": values[0]}
            action.pop("values")
    if action.get("type") == "fill" and "values" not in action and isinstance(action.get("text"), str):
        action = {**action, "values": [action["text"]]}
        action.pop("text")
    if (
        action.get("type") == "visit_links"
        and "labels" in action
        and action.get("values", action["labels"]) == action["labels"]
    ):
        action = {**action, "values": action["labels"]}
        action.pop("labels")
    if (
        action.get("type") == "fill_label"
        and "values" not in action
        and isinstance(action.get("label"), str)
        and len(action.keys() & {"text", "value"}) == 1
    ):
        value = action.get("value", action.get("text"))
        if isinstance(value, str):
            action = {**action, "text": action["label"], "values": [value]}
            action.pop("label")
            action.pop("value", None)
    if (
        action.get("type") in ("click_label", "click_link", "click_control", "fill_label")
        and "text" not in action
    ):
        if isinstance(action.get("label"), str):
            action = {**action, "text": action["label"]}
            action.pop("label")
        elif action.keys() == {"type", "x", "y"} and action["type"] == "click_link":
            action = {**action, "type": "click"}
    normalized = {
        key: int(value)
        if key in ("x", "y", "dy", "ms", "index")
        and isinstance(value, str)
        and re.fullmatch(r"-?[0-9]{1,6}", value)
        else value
        for key, value in action.items()
    }
    if normalized.get("type") == "scroll" and type(normalized.get("dy")) is int:
        normalized["dy"] = max(-MAX_SCROLL_STEPS, min(MAX_SCROLL_STEPS, normalized["dy"]))
    if normalized.get("type") == "wait" and type(normalized.get("ms")) is int:
        normalized["ms"] = min(WAIT_MS["maximum"], normalized["ms"])
    return normalized


def remote_action_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list):
        return None
    actions = []
    for index, action in enumerate(value):
        inline_capture = isinstance(action, dict) and type(action.get("capture")) is bool
        if not inline_capture:
            actions.append(normalize_action(action))
            continue
        capture = action["capture"]
        actions.append(normalize_action({key: item for key, item in action.items() if key != "capture"}))
        if capture and index + 1 < len(value) and value[index + 1] != {"type": "capture"}:
            actions.append({"type": "capture"})
    return actions


def desktop_action_arguments(name, arguments):
    if name == "key_press":
        name = "key"
    if name not in ACTION_FIELDS and name != "inspect_visible_links":
        return None
    try:
        value = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, dict) or "type" in value:
        return None
    if name == "inspect_visible_links":
        fields = {
            "labels": "values",
            "list_label": "text",
            "region": "region",
            "tab_index": "index",
            "scroll_detail": "scroll_detail",
        }
        if value.keys() - fields.keys():
            return None
        value = {fields[key]: item for key, item in value.items()}
        name = "visit_links"
    actions = remote_action_list([{"type": name, **value}])
    return {"actions": actions} if all(valid_action(action) for action in actions) else None


def valid_action(action):
    if not isinstance(action, dict) or not isinstance(action.get("type"), str):
        return False
    kind = action["type"]
    fields = ACTION_FIELDS.get(kind)
    if fields is None:
        return False
    required = {"type", *fields}
    allowed = required | {
        "wait": {"ms"},
        "return_to_start": {"ms"},
        "capture": {"region"},
        "fill_label": {"region"},
        "choose_option": {"region", "text"},
        "visit_links": {"region", "index", "scroll_detail", "verify_records", "return_region"},
    }.get(kind, set())
    if kind in POSITIONED_LABEL_ACTIONS:
        allowed |= {"region", "x", "y"}
    return (
        required <= action.keys() <= allowed
        and all(valid_field(action[field], ACTION_PROPERTIES[field]) for field in action.keys() - {"type"})
        and action.get("dy", 1) != 0
        and ("region" not in action or min(action["region"][2:]) > 0)
        and (kind not in POSITIONED_LABEL_ACTIONS or ("x" in action) == ("y" in action))
        and (
            kind != "visit_links"
            or all(value.strip() for value in action["values"])
            and len(action["values"]) <= (1 if action.get("scroll_detail") else MAX_CHECKPOINTS)
        )
    )


def physical_actions(action, *, start_url=None):
    kind = action["type"]
    if kind == "return_to_start" and start_url:
        actions = [
            {"type": "focus_address"},
            {"type": "key", "keys": ["ctrl", "l"]},
            {"type": "type", "text": start_url},
            {"type": "key", "keys": ["enter"]},
        ]
        if action.get("ms"):
            actions.append({"type": "wait", "ms": action["ms"]})
        return actions
    if kind == "find_text":
        return [
            {"type": "key", "keys": ["ctrl", "f"]},
            {"type": "key", "keys": ["ctrl", "a"]},
            {"type": "type", "text": action["text"]},
            {"type": "wait", "ms": 250},
            {"type": "key", "keys": ["escape"]},
        ]
    if kind == "choose_option":
        x, y = action["x"], action["y"]
        left, top = max(0, x - 260), max(0, y - 100)
        region = action.get("region", [left, top, x - left + 260, y - top + 105])
        target = (
            {"type": "select_label", "text": action["text"], "region": region}
            if "text" in action
            else {"type": "capture", "region": region}
        )
        return [{"type": "focus_select", "x": x, "y": y}, {"type": "wait", "ms": 250}, target]
    if kind == "open_detail":
        opening = (
            {"type": "click", "x": action["x"], "y": action["y"]}
            if "x" in action
            else {"type": "click_link", "text": action["text"]}
        )
        return [
            opening,
            {
                "type": "require_record",
                "text": action["text"],
                "region": action.get("region", [0, 87, 1280, 130]),
            },
            {"type": "capture", "label": action["text"]},
            {"type": "key", "keys": ["end"]},
        ]
    if kind in ("fill", "fill_label"):
        if kind == "fill_label":
            focus = {**action, "type": "focus_label"}
            focus.pop("values")
        else:
            focus = {"type": "focus_field", "x": action["x"], "y": action["y"]}
        actions = [focus]
        for index, value in enumerate(action["values"]):
            if index:
                actions.append({"type": "key", "keys": ["tab"]})
            actions.append({"type": "key", "keys": ["ctrl", "a"]})
            actions.append(
                {"type": "type", "text": value} if value else {"type": "key", "keys": ["backspace"]}
            )
        return actions
    if kind == "visit_links":
        scope = {"region": action["region"]} if "region" in action else {}
        go_back = {"type": "switch_tab", "index": action["index"]} if "index" in action else {"type": "back"}
        actions = []
        for value in action["values"]:
            actions.append(
                {
                    "type": "click_link" if action.get("verify_records") else "click_label",
                    "text": value,
                    "list_link": True,
                    **scope,
                }
            )
            if action.get("verify_records"):
                actions.append({"type": "require_record", "text": value, "region": [0, 120, 600, 115]})
            actions.append({"type": "capture", "label": value})
            if action.get("scroll_detail"):
                actions.extend(
                    ({"type": "key", "keys": ["end"]}, {"type": "capture", "label": value + " (cuối trang)"})
                )
            returned = {"type": "require_label", "text": action["text"]}
            if action.get("return_region"):
                returned["region"] = action["return_region"]
            actions.extend((go_back, returned))
        return actions
    return [action]
