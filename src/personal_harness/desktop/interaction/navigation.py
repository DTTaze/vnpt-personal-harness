"""Resolve task navigation using observable controls and page identity."""

import json
import re
import unicodedata
from urllib.parse import parse_qsl, urlsplit

from personal_harness.desktop.interaction.actions import (
    remote_action_list,
    valid_action,
)

ORIGIN = r"https?://[\w.-]+\.local(?::[0-9]{1,5})?"
QUOTED_TEXT = re.compile(r'["“]([^"”\r\n]{5,72})["”]')
BOLD_TEXT = re.compile(r"\*\*([^*\r\n]{5,72})\*\*")


def visible_start_url(value):
    hash_route = r"(?:#/[A-Za-z0-9_/-]{1,160})?"
    if not isinstance(value, str) or not re.fullmatch(
        rf"{ORIGIN}(?:/[A-Za-z0-9/?=&_.%+-]{{0,300}})?{hash_route}", value
    ):
        return None
    try:
        location = urlsplit(value)
        port = location.port
    except ValueError:
        return None
    if port == 0 or location.path.lower().endswith((".pdf", ".png", ".jpg", ".jpeg", ".webp")):
        return None
    for key, item in parse_qsl(location.query, keep_blank_values=True):
        if not re.fullmatch(r"[a-zA-Z_-]{1,12}", key) or re.search(
            r"token|secret|session|auth|key|pass", key, re.IGNORECASE
        ):
            return None
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,24}", item):
            return None
    return value


def same_screen(previous, current):
    if not previous or not current.get("frame_sha256"):
        return False
    if previous.get("frame_sha256") == current["frame_sha256"]:
        return True
    # Window chrome can repaint while the page itself still shows the same text and controls.
    labels = current.get("labels", [])
    return (
        len(labels) >= 8
        and previous.get("region") == current.get("region")
        and previous.get("labels") == labels
    )


def same_page_controls(previous, current):
    if not previous or previous.get("region") is not None or current.get("region") is not None:
        return False
    before = {(link["text"].casefold(), *link["center"]) for link in previous.get("link_labels", ())}
    after = {(link["text"].casefold(), *link["center"]) for link in current.get("link_labels", ())}
    # A cursor or hover tooltip can affect OCR in one place on an otherwise unchanged list.
    common = len(before & after)
    return common >= 3 and common * 4 >= max(len(before), len(after)) * 3


def matching_task_labels(instruction, labels, link_labels=()):
    def fold(text):
        return "".join(
            char for char in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(char)
        ).replace("đ", "d")

    phrases = sorted(set(QUOTED_TEXT.findall(instruction)) | set(BOLD_TEXT.findall(instruction)))
    queries = [(phrase, fold(phrase)) for phrase in phrases]
    links = {(link["text"], tuple(link["center"])) for link in link_labels}
    matches = []
    seen = set()
    for label in [*link_labels, *labels]:
        key = (label["text"], tuple(label["center"]))
        if key in seen:
            continue
        seen.add(key)
        normalized = fold(label["text"])
        phrase = next((phrase for phrase, query in queries if query in normalized), None)
        if phrase:
            y = label["center"][1]
            wrapped = [link for link in link_labels if "row_y" in link and abs(link["row_y"] - y) <= 7]
            cells = sorted(
                [*wrapped, *(cell for cell in labels if abs(cell["center"][1] - y) <= 7)],
                key=lambda cell: cell["center"][0],
            )
            match = {"phrase": phrase, **label}
            if key in links:
                match["link"] = True
            if len(cells) >= 4 and cells[-1]["center"][0] - cells[0]["center"][0] >= 200:
                match["same_row"] = cells
            matches.append(match)
    return matches[:6]


def pending_queue_action(instruction, screen):
    """Find a visible queue shortcut for an explicitly quoted pending status."""

    def normalize(text):
        text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
        return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))

    states = {
        folded: text
        for text in QUOTED_TEXT.findall(instruction)
        if re.match(r"(?:cho|pending|awaiting) ", folded := normalize(text))
    }
    if len(states) != 1:
        return None
    (state,) = states
    labels, links = screen.get("labels", ()), screen.get("link_labels", ())
    if any(
        state in normalize(item["text"])
        and normalize(item["text"]).startswith(("tinh trang ", "trang thai ", "status "))
        for item in labels
    ):
        return None
    for match in matching_task_labels(instruction, labels, links):
        if normalize(match["phrase"]) == state and match.get("same_row"):
            return None
    records = [item for item in links if re.fullmatch(r"[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}", item["text"])]
    if not records:
        return None
    limit = min(item["center"][1] for item in records) - 35
    names = [
        states[state],
        *(f"{prefix} {states[state]}" for prefix in ("Đơn", "Hồ sơ", "Danh sách", "Orders", "Records")),
    ]
    normalized_names = {normalize(name): name for name in names}
    shortcuts = [item for item in links if 92 <= item["center"][1] < limit]
    candidates = [item for item in shortcuts if normalize(item["text"]) in normalized_names]
    if not candidates:
        for label in labels:
            x, y = label["center"]
            if not 92 <= y < limit or normalize(label["text"]) not in normalized_names:
                continue
            neighbors = [item for item in labels if abs(item["center"][1] - y) <= 6]
            if any(normalize(item["text"]) in {"trang thai", "tinh trang", "status"} for item in neighbors):
                continue
            for control in screen.get("controls", ()):
                left, top, right, bottom = control["bounds"]
                if left < x < right and top < y < bottom:
                    candidates.append(label)
                    break
    points = {tuple(item["center"]) for item in candidates}
    if len(points) == 1:
        x, y = points.pop()
        return {"type": "click", "x": x, "y": y}
    if points or not screen.get("size"):
        return None

    # Two underlined fragments on one row can identify the same queue link.
    fragments = [
        (text, *item["center"]) for item in shortcuts if len((text := normalize(item["text"])).split()) >= 2
    ]
    split_matches = set()
    for head, x, y in fragments:
        for tail, next_x, next_y in fragments:
            if not 15 <= next_x - x <= 180 or abs(next_y - y) > 5:
                continue
            for normalized, name in normalized_names.items():
                missing_chars = len(normalized) - len(head) - len(tail)
                if 0 <= missing_chars <= 4 and normalized.startswith(head) and normalized.endswith(tail):
                    split_matches.add((name, x, y, next_x, next_y))
    if len(split_matches) != 1:
        return None
    _, x, y, _, _ = split_matches.pop()
    return {"type": "click", "x": x, "y": y}


def wrapped_record_open(arguments, screen, instruction):
    if not screen or screen.get("region") is not None:
        return None
    try:
        requested = json.loads(arguments)
    except (TypeError, ValueError):
        return None
    if not isinstance(requested, dict) or requested.keys() - {"actions", "delay_ms"}:
        return None
    actions = remote_action_list(requested.get("actions"))
    if not actions or len(actions) != 1:
        return None
    (action,) = actions
    if not valid_action(action) or action["type"] not in ("click", "click_link") or "region" in action:
        return None
    links = screen.get("link_labels", ())
    if action["type"] == "click_link":
        matches = [link for link in links if link["text"].casefold() == action["text"].casefold()]
    else:
        x, y = action["x"], action["y"]
        matches = [
            link
            for link in links
            if "row_y" in link
            and abs(link["center"][0] - x) <= 10
            and min(abs(link["center"][1] - y), abs(2 * link["row_y"] - link["center"][1] - y)) <= 4
        ]
    if len(matches) != 1 or "row_y" not in matches[0]:
        return None
    (link,) = matches
    if action["type"] == "click_link" and "x" in action:
        x, y = action["x"], action["y"]
        link_x, link_y = link["center"]
        if abs(link_x - x) > 10 or min(abs(link_y - y), abs(2 * link["row_y"] - link_y - y)) > 4:
            return None
    scope = matching_task_labels(instruction, screen.get("labels", ()), links)
    if any(link in row.get("same_row", ()) for row in scope):
        return {**requested, "actions": [{"type": "open_detail", "text": link["text"]}]}
    return None
