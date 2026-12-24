"""Read, search and paginate previously captured shell output."""

import json
import shlex

from .container_scripts import READ_OUTPUT_SCRIPT


READ_OUTPUT_BYTES = 4096
MAX_OUTPUT_SECTIONS = 4
MAX_RANGE_LINES = 40
MAX_READ_POSITION = 2**31 - 1
MAX_SEARCH_KEYWORDS = 4
SEARCH_SCAN_BYTES = 16 * 1024 * 1024


def read_output_command(capture, sections, budget):
    return shlex.join((
        "python3", "-X", "utf8", "-c", READ_OUTPUT_SCRIPT, capture["capture_dir"],
        json.dumps(sections, ensure_ascii=True), str(budget),
    ))


def read_output_sections(arguments, captures):
    output_id = arguments.get("output_id")
    if not isinstance(output_id, str) or output_id not in captures:
        raise ValueError("Dùng output_id được run_shell trả về trong nhiệm vụ này.")
    sections = arguments.get("sections")
    if not isinstance(sections, list) or not 1 <= len(sections) <= MAX_OUTPUT_SECTIONS:
        raise ValueError(f"sections cần chứa từ 1 đến {MAX_OUTPUT_SECTIONS} đoạn.")

    capture = captures[output_id]
    selected = []
    for section in sections:
        if not isinstance(section, dict):
            raise ValueError("Mỗi đoạn phải là một đối tượng JSON.")
        reread = section.get("reread", False)
        if not isinstance(reread, bool):
            raise ValueError("reread phải là boolean.")
        if "resume" in section:
            resume = section["resume"]
            if not isinstance(resume, str) or resume not in capture.get("resumes", {}):
                raise ValueError("Dùng mã resume được trả về cho output_id này.")
            continuation = capture["resumes"][resume]
            if (section.keys() - {"resume", "reread", "stream"}
                    or section.get("stream", continuation["stream"]) != continuation["stream"]):
                raise ValueError("Dùng riêng resume để đọc tiếp, có thể kèm reread=true.")
            if continuation.get("long_line") and not reread:
                raise ValueError("status=search_first. Dùng search_output hoặc lọc tệp đã lưu. "
                                 "Nếu cần đọc liền mạch dòng dài, dùng resume với reread=true.")
            section = continuation
        stream = section.get("stream", "stdout")
        if stream not in ("stdout", "stderr"):
            raise ValueError("stream phải là stdout hoặc stderr.")
        start = section.get("start_line", 1)
        if type(start) is not int or not 1 <= start <= MAX_READ_POSITION:
            raise ValueError("start_line phải là số nguyên dương.")

        spec = {"stream": stream, "start_line": start, "type": capture[f"{stream}_type"]}
        if "keyword" in section:
            keyword, context = section["keyword"], section.get("context", 2)
            if "end_line" in section or "start_column" in section:
                raise ValueError("Để tìm từ khóa, gọi search_output với output_id và keywords.")
            if (not isinstance(keyword, str) or not keyword.strip()
                    or len(keyword) > 128 or any(char in keyword for char in "\r\n\x00")):
                raise ValueError("keyword cần từ 1 đến 128 ký tự trên một dòng, dùng cùng start_line nếu cần.")
            if type(context) is not int or not 0 <= context <= 6:
                raise ValueError("context phải là số nguyên từ 0 đến 6.")
            spec.update(keyword=keyword, context=context)
        else:
            page_end = min(start + MAX_RANGE_LINES - 1, MAX_READ_POSITION)
            end, column = section.get("end_line", page_end), section.get("start_column", 1)
            if type(end) is not int or end < start:
                raise ValueError("end_line phải là số nguyên lớn hơn hoặc bằng start_line.")
            if type(column) is not int or not 1 <= column <= MAX_READ_POSITION:
                raise ValueError("start_column phải là số nguyên dương.")
            spec.update(end_line=min(end, page_end), start_column=column)
        selected.append((spec, reread))
    return capture, selected


def capture_progress(stats):
    capture = {**stats, "pages": {}, "resumes": {}, "seen_ranges": {"stdout": [], "stderr": []}}
    if stats["stdout_type"] == "text":
        end = stats["stdout_position"]
        resume = None
        if stats["stdout_bytes_after"] < stats["stdout_bytes_before"]:
            resume = "stdout"
            capture["resumes"][resume] = {"stream": "stdout", "start_line": end[0], "start_column": end[1]}
        else:
            end = (MAX_READ_POSITION + 1, 1)
        capture["seen_ranges"]["stdout"].append(((1, 1), end, resume))
    if stats["stderr_type"] == "text" and stats["stderr_bytes_after"] < stats["stderr_bytes_before"]:
        capture["resumes"]["stderr"] = {"stream": "stderr", "start_line": 1}
    return capture


def prepare_read(capture, spec, reread):
    key = tuple(sorted(spec.items()))
    if reread:
        return key, spec, None
    if key in capture["pages"]:
        return key, None, capture["pages"][key]
    if "keyword" in spec:
        return key, spec, None

    start = position = (spec["start_line"], spec["start_column"])
    continuation = None
    for first, end, resume in sorted(capture["seen_ranges"][spec["stream"]], key=lambda item: item[:2]):
        if first <= position < end:
            position, continuation = end, resume
    if position >= (spec["end_line"] + 1, 1):
        return key, None, continuation
    if position != start:
        spec = {**spec, "start_line": position[0], "start_column": position[1]}
    return key, spec, None


def render_read(capture, index, stream, key, spec, result, resume):
    label = f"[{index}] {stream}"
    if spec is None:
        status = "already_read"
        hint = f" resume={resume}" if resume else ""
        return f"{label} status={status}{hint}\n", status
    status = result["type"]
    if status == "empty":
        return f"{label} type=empty eof=true\n", status
    if status == "non_text":
        return f"{label} type=non_text path={capture['capture_dir']}/{stream}\n", status
    if status != "text":
        return f"{label} status=unavailable\n", status

    body = result["text"]
    position = result["position"]
    coverage = result["coverage"]
    footer = "eof=true"
    if position is not None:
        line, column = position
        resume = f"r{len(capture['resumes']) + 1}"
        next_section = {"stream": stream, "start_line": line}
        if result["next_mode"] == "keyword":
            next_section.update(keyword=spec["keyword"], context=spec["context"])
        else:
            next_section["start_column"] = column
        capture["resumes"][resume] = next_section
        footer = f"eof=false next_line={line} next_column={column} resume={resume}"
        if coverage and coverage[0] and line == coverage[0][0] and column > 1:
            next_section["long_line"] = True
            footer += " long_line=true use=search_output resume_requires_reread=true"
    capture["pages"][key] = resume
    if coverage and coverage[0] is not None:
        end = tuple(coverage[1]) if position is not None else (MAX_READ_POSITION + 1, 1)
        capture["seen_ranges"][stream].append((tuple(coverage[0]), end, resume))
    if not body and position is None:
        body = "Không có dòng phù hợp.\n"
    return f"{label} type=text\n{body}{footer}\n", status


def format_read_results(capture, reads, sections):
    fresh = iter(sections)
    parts, statuses = [], []
    for index, (stream, key, spec, resume) in enumerate(reads, 1):
        result = next(fresh) if spec is not None else None
        text, status = render_read(capture, index, stream, key, spec, result, resume)
        parts.append(text)
        statuses.append({"stream": stream, "status": status})
    output = "".join(parts)
    return output, {"output_id": capture["output_id"], "sections": statuses,
                    "tool_response_bytes": len(output.encode("utf-8"))}


def search_output_section(arguments, captures):
    output_id = arguments.get("output_id")
    if not isinstance(output_id, str) or output_id not in captures:
        raise ValueError("Dùng output_id được run_shell trả về trong nhiệm vụ này.")
    stream = arguments.get("stream", "stdout")
    if stream not in ("stdout", "stderr"):
        raise ValueError("stream phải là stdout hoặc stderr.")
    keywords = arguments.get("keywords")
    if (not isinstance(keywords, list) or not 1 <= len(keywords) <= MAX_SEARCH_KEYWORDS
            or any(not isinstance(word, str) or not word.strip() or len(word) > 128
                   or any(ord(char) < 32 or ord(char) == 127 for char in word) for word in keywords)):
        raise ValueError(f"keywords cần từ 1 đến {MAX_SEARCH_KEYWORDS} cụm nguyên văn, mỗi cụm tối đa 128 ký tự trên một dòng.")
    capture = captures[output_id]
    return capture, {"stream": stream, "type": capture[f"{stream}_type"], "keywords": keywords,
                     "scan_bytes": SEARCH_SCAN_BYTES}


def format_search_results(capture, stream, result):
    label = f"output_id={capture['output_id']} {stream}"
    status = result["type"]
    rows = [f"{label} type={status}"]
    stats = {"output_id": capture["output_id"], "stream": stream, "status": status}
    if status == "text":
        complete = result["complete"]
        rows.append(f"search_complete={str(complete).lower()}")
        if not complete:
            rows.append(f"scan_limit_bytes={SEARCH_SCAN_BYTES} path={capture['capture_dir']}/{stream}")
        counts = []
        for index, item in enumerate(result["matches"], 1):
            counts.append(item["hits"])
            rows.append(f"[{index}] hits={item['hits']} shown={len(item['rows'])}")
            rows.extend(row.rstrip("\n") for row in item["rows"])
        stats.update({"complete": complete, "hits": counts})
        if complete and not any(counts):
            rows.append("Không tìm thấy. Kiểm tra từ khóa hoặc dùng nguồn tra cứu khác.")
    elif status == "non_text":
        rows.append(f"path={capture['capture_dir']}/{stream}")
    output = "\n".join(rows) + "\n"
    stats["tool_response_bytes"] = len(output.encode("utf-8"))
    return output, stats
