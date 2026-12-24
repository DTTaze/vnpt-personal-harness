"""Shell and Python scripts passed to the task container for execution."""


CAPTURE_SHELL = r"""
set -e -o pipefail
capture_dir=$(mktemp -d /tmp/minimal-read.XXXXXXXX)
if [ "${4:-0}" -gt 0 ]; then
    export MINIMAL_OUTPUT_RECEIPTS="$capture_dir/receipts"
    : >"$MINIMAL_OUTPUT_RECEIPTS"
fi
status=0
bash -c "$1" >"$capture_dir/stdout" 2>"$capture_dir/stderr" || status=$?
printf '%s\n' "$capture_dir"

emit_preview() {
    local path="$capture_dir/$1" limit="$2" excerpt="$3" bytes
    bytes=$(wc -c <"$path")
    printf '%s:' "$bytes"
    "$excerpt" -c "$limit" "$path" | base64 | tr -d '\n'
    printf '\n'
}
emit_preview stdout "$2" head
emit_preview stderr "$3" tail
if [ "${4:-0}" -gt 0 ]; then
    if [ -f "$MINIMAL_OUTPUT_RECEIPTS" ] && [ ! -L "$MINIMAL_OUTPUT_RECEIPTS" ]; then
        head -c "$4" -- "$MINIMAL_OUTPUT_RECEIPTS" | base64 | tr -d '\n'
    fi
    printf '\n'
fi
exit "$status"
"""


# Run inside the task container so the capture files never need to leave it.
READ_OUTPUT_SCRIPT = r"""
import codecs
import json
import os
import re
import stat
import sys
from collections import deque
from itertools import islice

path, raw_sections, total_budget = sys.argv[1:]
sections = json.loads(raw_sections)
budget = int(total_budget) // len(sections)

def text_line(raw, complete=True):
    text = codecs.utf_8_decode(raw, "strict", complete)[0].rstrip("\r\n")
    if any(ord(char) < 32 and char not in "\t\r\f" for char in text) or "\x7f" in text:
        raise ValueError("not plain text")
    return text

def find_lines(lines, keyword, start, context):
    pattern = re.compile(re.escape(keyword), re.IGNORECASE)
    previous = deque(maxlen=context)
    selected = {}
    matches = []
    for number, line in lines:
        match = pattern.search(line) if number >= start and len(matches) < 3 else None
        if match:
            matches.append(number)
            for earlier_number, earlier_line in previous:
                selected.setdefault(earlier_number, (earlier_line, None))
            selected[number] = (line, match.start())
        elif matches and number <= matches[-1] + context:
            selected[number] = (line, None)
        if len(matches) == 3 and number >= matches[-1] + context:
            break
        previous.append((number, line))
    next_line = None
    if len(matches) == 3 and (number > matches[-1] or next(lines, None) is not None):
        next_line = matches[-1] + 1
    return [(number, line, column) for number, (line, column) in selected.items()], next_line

def read_range(lines, section, remaining):
    start, end = section["start_line"], section["end_line"]
    parts = []
    first = through = None
    for number, raw in islice(lines, start - 1, end + 1):
        if number > end:
            return parts, (number, 1), (first, through)
        text = text_line(raw)
        column = section["start_column"] if number == start else 1
        if column > len(text) + 1:
            continue
        text = text[column - 1:]
        prefix = f"{number} | " if column == 1 else f"{number}:{column} | "
        available = remaining - len(prefix.encode()) - 1
        if available < 0:
            return parts, (number, column), (first, through)
        excerpt = text[:available].encode()[:available].decode("utf-8", errors="ignore")
        if excerpt or not text:
            row = prefix + excerpt + "\n"
            parts.append(row)
            remaining -= len(row.encode())
            if first is None:
                first = (number, column)
            through = (number + 1, 1) if len(excerpt) == len(text) else (number, column + len(excerpt))
        if len(excerpt) < len(text):
            return parts, (number, column + len(excerpt)), (first, through)
    return parts, None, (first, through)

def read_matches(lines, section, remaining):
    decoded = ((number, text_line(raw)) for number, raw in lines)
    rows, next_match = find_lines(decoded, section["keyword"], section["start_line"], section["context"])
    parts = []
    for number, line, column in rows:
        limit = 160 if column is None else 768
        offset = max(0, (column or 0) - 32)
        excerpt = line[offset:offset + limit].encode()[:limit].decode("utf-8", errors="ignore")
        prefix = "…" if offset else ""
        suffix = "…" if offset + len(excerpt) < len(line) else ""
        row = f"{number} | {prefix}{excerpt}{suffix}\n"
        size = len(row.encode())
        if size > remaining:
            return parts, (number, 1), "range"
        parts.append(row)
        remaining -= size
    return parts, (next_match, 1) if next_match is not None else None, "keyword"

def search_excerpt(line, match):
    start, end = match.span()
    left = line[max(0, start - 40):start].encode()[-40:].decode("utf-8", errors="ignore")
    right = line[end:end + 96].encode()[:96].decode("utf-8", errors="ignore")
    prefix = "…" if len(left) < start else ""
    suffix = "…" if end + len(right) < len(line) else ""
    return f"{prefix}{left}{match.group()}{right}{suffix}"

def find_keywords(file, section, remaining):
    patterns = [re.compile(re.escape(word), re.IGNORECASE) for word in section["keywords"]]
    matches = [{"hits": 0, "rows": []} for _ in patterns]
    per_keyword = (remaining - 64 * len(patterns)) // len(patterns)
    left_by_keyword = [per_keyword] * len(patterns)
    bytes_left = section["scan_bytes"]
    complete = True
    number = 0
    while complete and (raw := file.readline(bytes_left + 1)):
        number += 1
        complete = len(raw) <= bytes_left
        line = text_line(raw[:bytes_left], complete)
        bytes_left -= min(len(raw), bytes_left)
        for index, pattern in enumerate(patterns):
            result = matches[index]
            for match in pattern.finditer(line):
                result["hits"] += 1
                if len(result["rows"]) == 2:
                    continue
                row = f"{number}:{match.start() + 1} | {search_excerpt(line, match)}\n"
                cost = len(row.encode())
                if cost <= left_by_keyword[index]:
                    result["rows"].append(row)
                    left_by_keyword[index] -= cost
    return {"type": "text", "matches": matches, "complete": complete}

def show_section(capture, section):
    stream = section["stream"]
    if section["type"] == "empty":
        return {"type": "empty"}
    if section["type"] == "non_text":
        return {"type": "non_text"}
    remaining = budget - 160
    coverage = None
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(stream, flags, dir_fd=capture), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                return {"type": "unavailable"}
            if "keywords" in section:
                return find_keywords(file, section, remaining)
            if "keyword" in section:
                parts, position, mode = read_matches(enumerate(file, 1), section, remaining)
            else:
                parts, position, coverage = read_range(enumerate(file, 1), section, remaining)
                mode = "range"
    except ValueError:
        return {"type": "non_text"}
    except OSError:
        return {"type": "unavailable"}
    return {"type": "text", "text": "".join(parts), "position": position, "next_mode": mode, "coverage": coverage}

try:
    capture = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
except OSError:
    sys.exit("Không mở được đầu ra đã lưu.")
try:
    json.dump([show_section(capture, section) for section in sections], sys.stdout, ensure_ascii=False)
finally:
    os.close(capture)
"""
