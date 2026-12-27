"""Container adapter for classifying a collection with a model-written function."""

import json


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
    return (isinstance(audit, dict) and audit.get("unclassified") == []
            and audit.get("unmatched_visual_files") == [] and isinstance(audit.get("report"), dict)
            and bool(audit["report"]))


def classification_tool(folder, keys, *, joins=False):
    fields = {
        "root": "Đường dẫn tuyệt đối của thư mục cần phân loại.",
        "selected_key": "Khóa danh sách đối tượng có nhãn trong báo cáo.",
        "excluded_key": "Khóa danh sách đường dẫn tương đối còn lại.",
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
    props = {k: {"type": "string", "description": v} for k, v in fields.items()}
    if joins:
        lookup = {
            "date": "Cột ngày trên dòng dữ liệu", "value": "Cột giá trị không được rỗng",
            "start": "Cột ngày bắt đầu trong bảng tra", "end": "Cột ngày kết thúc",
            "status": "Cột trạng thái", "active": "Giá trị trạng thái có hiệu lực",
            "label": "Cột nhãn trong bảng tra", "ignore": "Nhãn loại trừ, chuỗi rỗng nếu không có",
        }
        props["lookup"] = {
            "type": "object", "description": "Nếu có tra cứu theo ngày ISO, khai báo cột để máy tự tính "
            "mọi CSV có joins theo khoảng đóng, ưu tiên bắt đầu muộn rồi kết thúc sớm. Nếu không dùng, truyền {}.",
            "properties": {k: {"type": "string", "description": v} for k, v in lookup.items()},
        }
    props["visual_labels"] = {
        "type": "object", "description": "Gán trực tiếp cho mọi tệp ngoài các bảng đã có lookup. Ánh xạ tên tệp "
        "duy nhất hoặc đường dẫn tương đối sang list nhãn. Dùng [] cho tệp loại. Ưu tiên hơn classify.",
    }
    return {"type": "function", "function": {
        "name": "classify_tree",
        "description": f"Phân loại toàn bộ cây, tạo báo cáo hai nhóm {list(keys)}, tự sao chép tệp có nhãn "
                       f"giữ nguyên đường dẫn tương đối vào {folder}, kiểm tra hash và trả phân loại để rà soát.",
        "parameters": {"type": "object", "properties": props, "required": [key for key in props if key != "script"]},
    }}


CLASSIFY_PROGRAM = r'''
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


def classify_tree(plan, source_data):
    from collections import Counter
    root = Path(plan['root'])
    rows = {str(Path(name).relative_to(root)): name for name in source_data if Path(name).is_relative_to(root)}
    counts = Counter(Path(rel).name for rel in rows)
    namespace = {'data': source_data}
    exec(plan.get('script') or '', namespace)
    visual = plan['visual_labels']
    selected, excluded, files, used, unclassified = [], [], [], set(), []
    for rel, source in sorted(rows.items()):
        short = Path(rel).name
        if source_data[source].get('joins') and plan.get('lookup'):
            labels = interval_labels(source_data[source]['joins'], plan['lookup'])
            used.update((source, rel, short))
        elif source in visual or rel in visual or (counts[short] == 1 and short in visual):
            key = source if source in visual else rel if rel in visual else short
            labels = visual[key]
            used.add(key)
        elif 'classify' in namespace:
            labels = namespace['classify'](rel, source_data[source], source_data)
        else:
            labels = []
            unclassified.append(rel)
        if not isinstance(labels, (list, tuple, set)) or not all(isinstance(v, str) and v for v in labels):
            raise ValueError('Expected a list of labels for ' + rel)
        if labels:
            selected.append({plan['path_key']: rel, plan['labels_key']: sorted(set(labels))})
            files.append({'source': source, 'target': rel})
        else:
            excluded.append(rel)
    plan['files'] = files
    plan['report'] = {plan['selected_key']: selected, plan['excluded_key']: excluded}
    print(json.dumps({'unclassified': unclassified, 'unmatched_visual_files': sorted(set(visual)-used), 'report': plan['report']},
                     ensure_ascii=False))
    return bool(unclassified or set(visual)-used)
'''
