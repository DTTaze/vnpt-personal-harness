"""Construct a JSON artifact or update service state in the task container."""

from personal_harness.tools.output.programs.json_validation import JSON_OUTPUT_CHECK
from personal_harness.tools.output.programs.web_reconciliation import (
    RECONCILIATION_FACTS,
    WEB_SCRIPT_SETUP,
)

BUILD_JSON = (
    JSON_OUTPUT_CHECK
    + WEB_SCRIPT_SETUP
    + RECONCILIATION_FACTS
    + """
requirements = json.loads(sys.argv[5])
if isinstance(requirements, dict) and 'listing_scope' in requirements and 'source_data' in namespace:
    source_data = namespace['source_data']
    if {'invoices', 'purchase_orders', 'settlements', 'stock_totals'} <= source_data.keys():
        try:
            source_data['facts'] = reconciliation_facts(source_data, requirements)
        except (KeyError, TypeError, ValueError) as error:
            source_data['facts_error'] = str(error)
            print(f'Không thể ghép đầy đủ nguồn đối chiếu. {error}')
        else:
            namespace['apply_reconciliation_rules'] = lambda rules: apply_reconciliation_rules(
                source_data['facts'], rules, requirements,
            )
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
if 'result' not in namespace:
    raise ValueError('Script phải gán toàn bộ kết quả vào biến result.')
result = namespace['result']
shape = output_shape(result, requirements)
if shape['status'] != 'ok':
    raise ValueError(f'Kết quả sai cấu trúc JSON của đề: {shape}')
content = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
path.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=path.parent) as directory:
    temporary = Path(directory) / path.name
    temporary.write_text(content + '\\n', encoding='utf-8')
    temporary.replace(path)
print(f'Đã ghi {path}: {content[:2000]}')
"""
)


UPDATE_WEB_STATE = (
    JSON_OUTPUT_CHECK
    + WEB_SCRIPT_SETUP
    + """
original = path.read_text(encoding='utf-8')
report = json.loads(original)
requirements = json.loads(sys.argv[5])
shape = output_shape(report, requirements)
if shape['status'] != 'ok':
    raise ValueError(f'Báo cáo sai cấu trúc JSON của đề: {shape}')
namespace['report'] = report
if sys.argv[2] and len(sys.argv) > 7:
    from task_web import AUTO_CONFIRM_POSTS
    for source_url, source in sources.items():
        for form in source.get('forms', ()):
            if form['method'] == 'POST' and origin(form['url']) == origin(source_url):
                fields = {field['name'] for field in form['fields']
                          if field.get('type', '').lower() not in {'button', 'submit'}}
                if fields:
                    AUTO_CONFIRM_POSTS.setdefault(form['url'], []).append(fields)
exec(compile(sys.argv[3], script_path, 'exec'), namespace)
verified = namespace.get('verified_records')
if isinstance(verified, dict) and isinstance(requirements, dict) and (container := requirements.get('container_key')):
    entries = report[container]
    fields = set(requirements.get('entry_enums', ()))
    fields.update(field for field in requirements['entry_fields'] if field in {'reason_code', 'ma_ly_do'})
    if (entries and fields and verified.keys() == entries.keys() and all(
        isinstance(saved, dict) and saved == {field: entries[key][field] for field in fields}
        for key, saved in verified.items()
    ) and path.read_text(encoding='utf-8') == original):
        print(f'HARNESS_VERIFIED_RECORDS={len(verified)}', flush=True)
"""
)
