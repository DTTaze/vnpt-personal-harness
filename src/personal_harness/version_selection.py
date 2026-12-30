"""A model-configured operation over an indexed collection of dated documents."""
import re


def forbidden_statuses(documents):
    """Extract only explicit blanket bans from the supplied reference documents."""
    pattern = re.compile(
        r"\b(?:mọi|tất cả(?: các)?) (?:văn bản|tài liệu|hồ sơ|bản ghi) "
        r"(?:(?:ghi nhận|có|mang) )?(?:tình trạng|trạng thái)[: ]+"
        r'["“]?([\w-]+(?: [\w-]+){0,11}?)["”]?'
        r"(?: \([^().;]{1,70}\))? (?:tuyệt đối |đều )?không được (?:chọn|lưu|sao chép)\b",
        re.I,
    )
    conditional = re.compile(r"\b(?:nếu|trừ|ngoại lệ|khi có điều kiện|gạch|tích chọn|ô chọn|hoặc)\b", re.I)
    statuses = []
    for text in documents.values():
        for sentence in re.split(r"[.!?;]", " ".join(text.split())):
            for match in pattern.finditer(sentence):
                if conditional.search(sentence[match.start():]) or re.search(
                    r"\b(?:nếu|ngoại lệ|trừ khi)\b", sentence[:match.start()], re.I
                ):
                    continue
                status = match[1]
                if not re.search(r"\b(?:khi|và|nhưng)\b", status, re.I) and status not in statuses:
                    statuses.append(status)
    return statuses


def version_tool(folder, keys, group_field=None):
    fields = {
        "root": "Thư mục nguồn tuyệt đối chứa các bản, không chứa quy định.",
        "group_regex": "Regex Python lấy mã nhóm trong văn bản, ví dụ ABC-\\d+, không dùng tên tệp.",
        "date_label": "Nhãn đứng ngay trước ngày cần so sánh, không gồm giá trị ngày.",
        "template": f"Đường dẫn tương đối dưới {folder}, dùng {{group}}, {{category}}, {{ext}} (đã có chấm), {{name}} (tên gốc).",
        "duplicates_key": "Khóa báo cáo liệt kê nhóm đường dẫn tương đối giống byte, chuỗi rỗng nếu không cần.",
    }
    props = {name: {"type": "string", "description": desc} for name, desc in fields.items()}
    props.update({
        "categories": {"type": "object", "description": "Ánh xạ cụm từ nguyên văn trong tài liệu sang mã loại đích."},
        "cutoffs": {"type": "object", "description": "Ánh xạ mã nhóm có ngày chốt sang YYYY-MM-DD, {} nếu không có."},
        "exclude_phrases": {"type": "array", "items": {"type": "string"},
                            "description": "Liệt kê nguyên văn mọi trạng thái bị loại vô điều kiện kể cả ở phụ lục. "
                                           "Không điền chữ trên con dấu có thể "
                                           "bị gạch hoặc có ô chọn, vì OCR vẫn đọc được dấu hết hiệu lực."},
        "omit": {"type": "array", "items": {"type": "string"}, "uniqueItems": True,
                 "description": "Mặc định []. Chỉ liệt kê ngoại lệ có bằng chứng trực tiếp khác quy tắc chữ. "
                 "Với dấu, chỉ thêm khi chính dòng đó được chọn và không bị gạch. "
                 "Không liệt kê bản cũ hoặc trùng vì công cụ tự chọn phiên bản, không đoán tên tệp."},
        "report": {"type": "object", "description": f"Báo cáo theo khóa {list(keys)}, công cụ điền duplicates_key."},
    })
    if group_field:
        props["duplicates_key"]["enum"] = [group_field]
        props["report"]["description"] = (
            f"Đối tượng JSON theo mẫu {dict.fromkeys(keys, [])}. Công cụ điền {group_field}. "
            "Các danh sách khác ghi đúng đường dẫn theo quy định, không dùng tên khóa làm giá trị."
        )
    return {"type": "function", "function": {
        "name": "select_versions",
        "description": f"Chọn bản hợp lệ mới nhất từng nhóm và loại theo ngày có nhãn, sao chép vào {folder} "
                       "và ghi báo cáo. Áp bộ quy tắc trên toàn bộ nguồn, không liệt kê tay từng bản sao.",
        "parameters": {"type": "object", "properties": props, "required": list(props)},
    }}


VERSION_PROGRAM = r'''
import re, unicodedata, difflib
from datetime import date


def fold(value):
    text = unicodedata.normalize('NFD', value.casefold().replace('đ', 'd'))
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def similarity(label, text):
    label = fold(label)
    if label in text:
        return 1.0
    words = text.split()
    n = len(label.split())
    return max((difflib.SequenceMatcher(None, label, ' '.join(words[i:i+n])).ratio()
                for i in range(len(words))), default=0)


def normalize_version_report_paths(plan, source_data):
    root = Path(plan['root'])
    paths = {}
    for name in source_data:
        path = Path(name)
        if path.is_absolute() and root in path.parents and '..' not in path.parts:
            relative = path.relative_to(root).as_posix()
            paths[name] = paths[relative] = relative
    for key, values in plan['report'].items():
        if key == plan['duplicates_key'] or not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            continue
        if missing := [value for value in values if value not in paths]:
            raise ValueError(f'Chưa thấy đường dẫn từ báo cáo {key!r} trong cây nguồn: {missing[:4]!r}.')
        plan['report'][key] = [paths[value] for value in values]


def select_versions(plan, source_data, folder):
    root = Path(plan['root'])
    output_template = Path(plan['template'])
    if '..' in output_template.parts or (output_template.is_absolute() and folder not in output_template.parents):
        raise ValueError(f'Mẫu đích phải nằm trong {folder}.')
    if output_template.is_absolute():
        output_template = output_template.relative_to(folder)
    # Path.suffix already includes the separator. Leave literal dots elsewhere intact.
    template = str(output_template).replace('.{ext}', '{ext}')
    pattern = re.compile(plan['group_regex'], re.I)
    groups, hashes, skipped = {}, {}, []
    omit = {str(Path(name)) for name in plan['omit']}
    valid = {str(Path(name).relative_to(root)) for name in source_data if Path(name).is_relative_to(root)}
    unknown = omit - valid - source_data.keys()
    if unknown:
        raise ValueError('Unknown exclusions, verify evidence or use []: ' + repr(sorted(unknown)[:4]))
    for name, item in source_data.items():
        path = Path(name)
        if not path.is_relative_to(root):
            continue
        rel = str(path.relative_to(root))
        if item.get('sha256'):
            hashes.setdefault(item['sha256'], []).append(rel)
        raw = item.get('text', '')
        text = fold(raw)
        if rel in omit or name in omit or any(fold(s) in text for s in plan['exclude_phrases'] if s.strip()):
            continue
        match = pattern.search(raw)
        category_score, category = max(
            ((similarity(label, text), code) for label, code in plan['categories'].items() if label),
            default=(1.0, ''))
        dates = item.get('dates', [])
        if not match or category_score < .76 or not dates:
            skipped.append(rel)
            continue
        group = match.group().upper()
        scored = [(similarity(plan['date_label'], fold(d['before'])), d['iso']) for d in dates]
        score, stamp = max(scored)
        if len(dates) > 1 and score < .75:
            skipped.append(rel)
            continue
        cutoff = plan['cutoffs'].get(group)
        if cutoff and date.fromisoformat(stamp) > date.fromisoformat(cutoff):
            continue
        target = template.format(group=group, category=category, ext=path.suffix, name=path.name)
        key = (group, category)
        if key not in groups or stamp > groups[key][0]:
            groups[key] = (stamp, name, target)
    key = plan['duplicates_key']
    if key:
        plan['report'][key] = [paths for paths in hashes.values() if len(paths) > 1]
    plan['files'] = [{'source': src, 'target': dest} for _, src, dest in groups.values()]
    print(json.dumps({'review_unparsed': skipped, 'selection': list(groups.values())}, ensure_ascii=False))
    return skipped
'''
