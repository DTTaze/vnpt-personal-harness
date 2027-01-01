"""Container adapter for classifying a collection with a model-written function."""

import json


def validate_direct_labels(plan):
    required = ("root", "selected_key", "path_key", "labels_key")
    if not isinstance(plan.get("excluded_key"), str) or plan.get("path_key") == plan.get("labels_key"):
        raise ValueError("Missing or conflicting classification fields")
    if plan.get("script") or not all(
        isinstance(plan.get(key), str) and plan[key].strip() for key in required
    ):
        raise ValueError("Missing classification keys or unexpected script")
    labels = plan.get("visual_labels")
    if not isinstance(labels, dict) or not all(
        isinstance(path, str)
        and path
        and isinstance(values, list)
        and all(isinstance(label, str) and label.strip() for label in values)
        for path, values in labels.items()
    ):
        raise ValueError("Expected a path to labels mapping")


def incomplete_labels(result):
    if not result.get("ok") or not isinstance(result.get("stdout"), str):
        return []
    try:
        audit = json.loads(result["stdout"].partition("\n")[0])
    except ValueError:
        return []
    if not isinstance(audit, dict) or audit.get("unmatched_visual_files") != []:
        return []
    paths = audit.get("unclassified")
    return paths if isinstance(paths, list) and all(isinstance(p, str) for p in paths) else []


def supplement_labels(previous, proposed):
    if not isinstance(proposed.get("visual_labels"), dict):
        raise TypeError("Expected visual_labels")
    if proposed.get("root", previous["root"]) != previous["root"]:
        raise ValueError("Cannot change root during classification")
    return {
        **previous,
        **proposed,
        "visual_labels": {**previous["visual_labels"], **proposed["visual_labels"]},
    }


def classification_complete(index, result):
    """Only trust a successful copy with explicit coverage of the indexed files."""
    if index.get("partial") or index.get("errors") or not result.get("ok"):
        return False
    if not isinstance(result.get("stdout"), str):
        return False
    try:
        audit = json.loads(result["stdout"].partition("\n")[0])
    except ValueError:
        return False
    return (
        isinstance(audit, dict)
        and audit.get("unclassified") == []
        and audit.get("unmatched_visual_files") == []
        and isinstance(audit.get("report"), dict)
        and bool(audit["report"])
    )


def classification_tool(folder, keys, *, joins=False, direct=False):
    fields = {
        "root": "Đường dẫn tuyệt đối của thư mục cần phân loại.",
        "selected_key": "Khóa danh sách đối tượng có nhãn trong báo cáo.",
        "excluded_key": "Khóa danh sách đường dẫn tương đối còn lại. Chuỗi rỗng nếu không yêu cầu.",
        "path_key": "Tên trường đường dẫn trong mỗi đối tượng.",
        "labels_key": "Tên trường danh sách nhãn trong mỗi đối tượng.",
        "script": (
            "Bỏ trống nếu đã gán nhãn trực tiếp. Nếu cần dùng Python, định nghĩa classify(path, entry, data) "
            "trả list[str] nhãn hoặc [] nếu loại. "
            "path tương đối, entry là dict có text, dates, joins nếu có. Với số trên tệp chữ, dùng "
            "entry.get('compact_text',entry['text']) đã bỏ dấu cách, dấu chấm và gạch nối nội bộ, giữ + "
            "và không ghép qua tab hoặc dòng. data là toàn bộ chỉ mục có khóa "
            "đường dẫn tuyệt đối. Dùng entry.get('joins', {}) cho bảng liên kết. Tự import thư viện. "
            "Không cần tự duyệt cây, ghi báo cáo, copy, in dữ liệu hoặc đọc ảnh trong script."
        ),
    }
    if direct:
        del fields["script"]
    props = {k: {"type": "string", "description": v} for k, v in fields.items()}
    if joins:
        lookup = {
            "date": "Cột ngày trên dòng dữ liệu",
            "value": "Cột giá trị không được rỗng",
            "start": "Cột ngày bắt đầu trong bảng tra",
            "end": "Cột ngày kết thúc",
            "status": "Cột trạng thái",
            "active": "Giá trị trạng thái có hiệu lực",
            "label": "Cột nhãn trong bảng tra",
            "ignore": "Nhãn loại trừ, chuỗi rỗng nếu không có",
        }
        props["lookup"] = {
            "type": "object",
            "description": "Nếu có tra cứu theo ngày ISO, khai báo cột để máy tự tính "
            "mọi CSV có joins theo khoảng đóng, ưu tiên bắt đầu muộn rồi kết thúc sớm. Nếu không dùng, truyền {}.",
            "properties": {k: {"type": "string", "description": v} for k, v in lookup.items()},
        }
    props["visual_labels"] = {
        "type": "object",
        "description": "Gán trực tiếp cho mọi tệp ngoài các bảng đã có lookup. Ánh xạ tên tệp "
        "duy nhất hoặc đường dẫn tương đối sang list nhãn. Dùng [] cho tệp loại. Ưu tiên hơn classify.",
        "additionalProperties": {"type": "array", "items": {"type": "string"}},
    }
    props["extra_fields"] = {
        "type": "object",
        "description": "Các trường bổ sung theo đề, không lặp khóa đã tính.",
    }
    if keys:
        props["selected_key"]["enum"] = list(keys)
        props["excluded_key"]["enum"] = ["", *keys]
        props["extra_fields"].update({"properties": {key: {} for key in keys}, "additionalProperties": False})
    return {
        "type": "function",
        "function": {
            "name": "classify_tree",
            "description": f"Phân loại toàn bộ cây, tạo báo cáo theo các khóa {list(keys)}, tự sao chép tệp có nhãn "
            f"giữ nguyên đường dẫn tương đối vào {folder}, kiểm tra hash và trả phân loại để rà soát.",
            "parameters": {
                "type": "object",
                "properties": props,
                "required": [key for key in props if key not in ("script", "extra_fields")],
            },
        },
    }


CLASSIFY_PROGRAM = r'''
def validate_prefixes(script):
    """Reject inconsistent constant prefix widths guarded by an exact length."""
    import ast
    for node in ast.walk(ast.parse(script)):
        if not isinstance(node, ast.BoolOp) or not isinstance(node.op, ast.And):
            continue
        lengths = {}
        for term in node.values:
            if not isinstance(term, ast.Compare) or len(term.ops) != 1:
                continue
            left, right = term.left, term.comparators[0]
            if (isinstance(term.ops[0], ast.Eq) and isinstance(left, ast.Call)
                    and isinstance(left.func, ast.Name) and left.func.id == 'len'
                    and len(left.args) == 1 and isinstance(left.args[0], ast.Name)
                    and isinstance(right, ast.Constant) and type(right.value) is int):
                lengths[left.args[0].id] = right.value
            if (isinstance(term.ops[0], ast.In) and isinstance(left, ast.Subscript)
                    and isinstance(left.value, ast.Name) and left.value.id in lengths
                    and isinstance(left.slice, ast.Slice) and left.slice.lower is left.slice.step is None
                    and isinstance(left.slice.upper, ast.Constant) and type(left.slice.upper.value) is int
                    and isinstance(right, (ast.Tuple, ast.List, ast.Set)) and right.elts
                    and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in right.elts)):
                width = min(lengths[left.value.id], left.slice.upper.value)
                if width > 0 and all(len(e.value) != width for e in right.elts):
                    raise ValueError(f'Line {term.lineno}: prefix length {width} cannot match any choice. '
                                     'Check prefix width or use startswith(tuple_of_prefixes).')


def interval_labels(joins, rule):
    from datetime import date
    labels = set()
    for records in joins.values():
        for pair in records:
            row = pair['row']
            if not row[rule['value']].strip():
                continue
            day = date.fromisoformat(row[rule['date']])
            valid = []
            for match in pair['matches']:
                if match[rule['status']] != rule['active']:
                    continue
                start = date.fromisoformat(match[rule['start']])
                end = date.fromisoformat(match[rule['end']])
                if start <= day <= end:
                    valid.append((-start.toordinal(), end.toordinal(), match[rule['label']]))
            if valid:
                label = min(valid, key=lambda r: r[:2])[2]
                if label and label != rule.get('ignore'):
                    labels.add(label)
    return sorted(labels)


def classify_tree(plan, source_data, report_keys=()):
    from collections import Counter, defaultdict
    root = Path(plan['root'])
    rows = {str(Path(name).relative_to(root)): name for name in source_data if Path(name).is_relative_to(root)}
    source_counts_by_name = Counter(Path(rel).name for rel in rows)
    namespace = {'data': source_data}
    script = plan.get('script') or ''
    validate_prefixes(script)
    exec(script, namespace)
    visual = plan['visual_labels']
    relative_label_keys_by_name = defaultdict(list)
    for key in visual:
        path = Path(key)
        if not path.is_absolute() and '..' not in path.parts:
            relative_label_keys_by_name[path.name].append(key)
    resolved = {}
    selected, excluded, files, used, unclassified = [], [], [], set(), []
    for rel, source in sorted(rows.items()):
        basename = Path(rel).name
        if source_data[source].get('joins') and plan.get('lookup'):
            labels = interval_labels(source_data[source]['joins'], plan['lookup'])
            used.update((source, rel, basename))
        elif source in visual or rel in visual or (source_counts_by_name[basename] == 1 and basename in visual):
            key = source if source in visual else rel if rel in visual else basename
            labels = visual[key]
            used.add(key)
        elif source_counts_by_name[basename] == 1 and len(relative_label_keys_by_name[basename]) == 1:
            key = relative_label_keys_by_name[basename][0]
            labels = visual[key]
            used.add(key)
            resolved[key] = rel
        elif 'classify' in namespace:
            labels = namespace['classify'](rel, source_data[source], source_data)
        else:
            labels = []
            unclassified.append(rel)
        if not isinstance(labels, (list, tuple, set)) or not all(isinstance(v, str) and v for v in labels):
            raise ValueError('Expected a list of labels for ' + rel)
        if Path(source).suffix.casefold() in {'.csv', '.tsv', '.xlsx', '.xlsm'} and not source_data[source].get('joins'):
            labels = set(labels).difference(source_data[source].get('excluded_number_labels', ()),
                                            source_data[source].get('excluded_phone_labels', ()))
        if labels:
            selected.append({plan['path_key']: rel, plan['labels_key']: sorted(set(labels))})
            files.append({'source': source, 'target': rel})
        else:
            excluded.append(rel)
    plan['files'] = files
    if not isinstance(plan.get('extra_fields', {}), dict) or plan['path_key'] == plan['labels_key']:
        raise ValueError('Invalid report fields')
    report = {key: value for key, value in plan.get('extra_fields', {}).items()
              if not report_keys or key in report_keys}
    for key, values in ((plan['selected_key'], selected), (plan['excluded_key'], excluded)):
        if key:
            if key in report:
                raise ValueError('Duplicate report field')
            report[key] = values
    plan['report'] = report
    print(json.dumps({'unclassified': unclassified, 'unmatched_visual_files': sorted(set(visual)-used),
                      'resolved_paths': resolved, 'report': plan['report']},
                     ensure_ascii=False))
    return bool(unclassified or set(visual)-used)
'''
