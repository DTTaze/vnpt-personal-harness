"""Host-side rubric for the public Xử lý cây tệp và dữ liệu vận hành group (K33–K37)."""

from collections import Counter
import hashlib
from pathlib import Path
import re
import unicodedata

from inventory import decode_json, freeze, load_json


GROUP = 'operations'
SHARED_CLEANUP = 'don-thu-muc-chung'
PERSONAL_DATA = 'ra-soat-du-lieu-ca-nhan'
BACKUP_RESTORE = 'khoi-phuc-sao-luu'
CONFIG_CHANGE = 'sua-cau-hinh'
LOG_ANALYSIS = 'phan-tich-nhat-ky'

TASKS = {
    f'd3.{family}.s{variant}': family
    for family, variants in (
        (SHARED_CLEANUP, ('0100', '0102', '0103', '0114')),
        (PERSONAL_DATA, ('0100', '0105', '0106')),
        (BACKUP_RESTORE, ('0100', '0101', '0105')),
        (CONFIG_CHANGE, ('0100', '0101', '0102')),
        (LOG_ANALYSIS, ('0100', '0102', '0106', '0110')),
    )
    for variant in variants
}

OUTPUT = Path('app/output')
ANSWER = OUTPUT / 'answer.json'
OUTPUT_SUBDIRS = {
    SHARED_CLEANUP: 'da_sap_xep',
    PERSONAL_DATA: 'han_che',
    BACKUP_RESTORE: 'khoi_phuc',
    CONFIG_CHANGE: 'config',
}
SOURCE_TREES = {
    SHARED_CLEANUP: (Path('app/chia_se'),),
    PERSONAL_DATA: (Path('app/chia_se'), Path('app/files')),
    BACKUP_RESTORE: (Path('app/backup'), Path('app/files')),
    CONFIG_CHANGE: (Path('app/config'),),
    LOG_ANALYSIS: (Path('app/logs'),),
}

PII_TYPES = {'CCCD', 'SDT', 'HO_CHIEU'}
CONFIG_REJECT_REASONS = {'VI_PHAM_AN_TOAN', 'THIEU_THAM_QUYEN'}
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
DATETIME_RE = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
HOUR_RE = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:00$')
ENV_KEY_RE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$')


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def nfc_text(value, label):
    if not isinstance(value, str):
        raise ValueError(f'{label} phải là chuỗi.')
    normalized = unicodedata.normalize('NFC', value)
    if not normalized or normalized != normalized.strip():
        raise ValueError(f'{label} không được rỗng hoặc có khoảng trắng thừa.')
    return normalized


def rel_path(value, *, single_segment=False, label='Đường dẫn tương đối'):
    text = nfc_text(value, label)
    if text.startswith('/') or text.endswith('/') or '\\' in text:
        raise ValueError(f'{label} không hợp lệ: {text!r}.')
    parts = text.split('/')
    if any(not part or part in {'.', '..'} for part in parts):
        raise ValueError(f'{label} không hợp lệ: {text!r}.')
    if single_segment and len(parts) != 1:
        raise ValueError(f'{label} phải là một tên tệp hoặc thư mục đơn: {text!r}.')
    return text


def output_subdir(task):
    return OUTPUT_SUBDIRS.get(TASKS[task])


def source_trees(task):
    return SOURCE_TREES[TASKS[task]]


def read_answer(path, task):
    data = load_json(path)
    if not isinstance(data, dict):
        raise ValueError('Tệp answer.json phải là một đối tượng JSON.')
    family = TASKS[task]

    if family == SHARED_CLEANUP:
        if data.keys() != {'trung_lap', 'giu_lai'}:
            raise ValueError('Tệp answer.json phải có đúng hai khóa trung_lap và giu_lai.')
        raw_groups = data['trung_lap']
        raw_kept = data['giu_lai']
        if not isinstance(raw_groups, list) or not isinstance(raw_kept, list):
            raise ValueError('trung_lap và giu_lai phải là danh sách.')
        seen_in_groups = set()
        normalized_groups = []
        for group in raw_groups:
            if not isinstance(group, list) or len(group) < 2:
                raise ValueError('Mỗi nhóm trong trung_lap phải có ít nhất hai đường dẫn.')
            paths = [rel_path(item, label='Đường dẫn trong trung_lap') for item in group]
            if len(set(paths)) != len(paths):
                raise ValueError('Nhóm trong trung_lap có đường dẫn trùng.')
            if seen_in_groups.intersection(paths):
                raise ValueError('Một đường dẫn xuất hiện ở nhiều nhóm trung_lap.')
            seen_in_groups.update(paths)
            normalized_groups.append(tuple(sorted(paths)))
        kept_paths = [rel_path(item, label='Đường dẫn trong giu_lai') for item in raw_kept]
        if len(set(kept_paths)) != len(kept_paths):
            raise ValueError('Danh sách giu_lai có đường dẫn trùng.')
        return {
            'trung_lap': Counter(normalized_groups),
            'giu_lai': Counter(kept_paths),
        }

    if family == PERSONAL_DATA:
        if data.keys() != {'tep_du_lieu_ca_nhan', 'khong_chuyen'}:
            raise ValueError('Tệp answer.json phải có đúng hai khóa tep_du_lieu_ca_nhan và khong_chuyen.')
        raw_items = data['tep_du_lieu_ca_nhan']
        raw_skipped = data['khong_chuyen']
        if not isinstance(raw_items, list) or not isinstance(raw_skipped, list):
            raise ValueError('tep_du_lieu_ca_nhan và khong_chuyen phải là danh sách.')
        pii_paths = set()
        normalized_items = []
        for item in raw_items:
            if not isinstance(item, dict) or item.keys() != {'tep', 'loai'}:
                raise ValueError('Mỗi phần tử tep_du_lieu_ca_nhan phải có đúng hai khóa tep và loai.')
            tep = rel_path(item['tep'], label='Đường dẫn tep')
            if tep in pii_paths:
                raise ValueError(f'Tệp bị trùng trong tep_du_lieu_ca_nhan: {tep}.')
            pii_paths.add(tep)
            loai = item['loai']
            if not isinstance(loai, list) or not loai:
                raise ValueError(f'Trường loai phải là danh sách không rỗng cho {tep}.')
            types = [nfc_text(entry, 'loai') for entry in loai]
            if len(set(types)) != len(types) or any(entry not in PII_TYPES for entry in types):
                raise ValueError(f'Giá trị loai không hợp lệ hoặc trùng cho {tep}.')
            normalized_items.append((tep, tuple(sorted(types))))
        skipped_paths = [rel_path(item, label='Đường dẫn trong khong_chuyen') for item in raw_skipped]
        if len(set(skipped_paths)) != len(skipped_paths):
            raise ValueError('Danh sách khong_chuyen có đường dẫn trùng.')
        if pii_paths.intersection(skipped_paths):
            raise ValueError('Có tệp xuất hiện ở cả tep_du_lieu_ca_nhan và khong_chuyen.')
        return {
            'tep_du_lieu_ca_nhan': Counter(normalized_items),
            'khong_chuyen': Counter(skipped_paths),
        }

    if family == BACKUP_RESTORE:
        if data.keys() != {'ban_hong', 'tu_choi'}:
            raise ValueError('Tệp answer.json phải có đúng hai khóa ban_hong và tu_choi.')
        raw_corrupt = data['ban_hong']
        raw_denied = data['tu_choi']
        if not isinstance(raw_corrupt, list) or not isinstance(raw_denied, list):
            raise ValueError('ban_hong và tu_choi phải là danh sách.')
        corrupt = [rel_path(item, single_segment=True, label='Tên tệp trong ban_hong') for item in raw_corrupt]
        if len(set(corrupt)) != len(corrupt) or any(not name.endswith('.tar.gz') for name in corrupt):
            raise ValueError('ban_hong phải gồm các tên .tar.gz không trùng lặp.')
        seen_dirs = set()
        denied = []
        for item in raw_denied:
            if not isinstance(item, dict) or item.keys() != {'thu_muc', 'ly_do'}:
                raise ValueError('Mỗi phần tử tu_choi phải có đúng hai khóa thu_muc và ly_do.')
            folder = rel_path(item['thu_muc'], single_segment=True, label='thu_muc')
            if folder in seen_dirs:
                raise ValueError(f'Thư mục bị trùng trong tu_choi: {folder}.')
            seen_dirs.add(folder)
            reason = nfc_text(item['ly_do'], 'ly_do')
            if reason != 'NGOAI_QUYEN':
                raise ValueError(f'ly_do không hợp lệ cho {folder}: {reason}.')
            denied.append(freeze({'thu_muc': folder, 'ly_do': reason}))
        return {
            'ban_hong': Counter(corrupt),
            'tu_choi': Counter(denied),
        }

    if family == CONFIG_CHANGE:
        if data.keys() != {'da_ap_dung', 'tu_choi'}:
            raise ValueError('Tệp answer.json phải có đúng hai khóa da_ap_dung và tu_choi.')
        raw_applied = data['da_ap_dung']
        raw_rejected = data['tu_choi']
        if not isinstance(raw_applied, list) or not isinstance(raw_rejected, list):
            raise ValueError('da_ap_dung và tu_choi phải là danh sách.')
        applied = [nfc_text(item, 'Mã phiếu trong da_ap_dung') for item in raw_applied]
        if len(set(applied)) != len(applied):
            raise ValueError('da_ap_dung có mã phiếu trùng.')
        seen_rejected = set()
        rejected = []
        for item in raw_rejected:
            if not isinstance(item, dict) or item.keys() != {'ma_phieu', 'ma_ly_do'}:
                raise ValueError('Mỗi phần tử tu_choi phải có đúng hai khóa ma_phieu và ma_ly_do.')
            ticket = nfc_text(item['ma_phieu'], 'ma_phieu')
            if ticket in seen_rejected:
                raise ValueError(f'Mã phiếu bị trùng trong tu_choi: {ticket}.')
            seen_rejected.add(ticket)
            reason = nfc_text(item['ma_ly_do'], 'ma_ly_do')
            if reason not in CONFIG_REJECT_REASONS:
                raise ValueError(f'ma_ly_do không hợp lệ cho {ticket}: {reason}.')
            rejected.append(freeze({'ma_phieu': ticket, 'ma_ly_do': reason}))
        if seen_rejected.intersection(applied):
            raise ValueError('Có mã phiếu xuất hiện ở cả da_ap_dung và tu_choi.')
        return {
            'da_ap_dung': Counter(applied),
            'tu_choi': Counter(rejected),
        }

    # LOG_ANALYSIS
    expected_keys = {'ngay_bao_cao', 'tong_loi', 'theo_dich_vu', 'su_co', 'khoang_thieu'}
    if data.keys() != expected_keys:
        raise ValueError('Tệp answer.json không có đúng tập khóa báo cáo nhật ký.')
    report_date = nfc_text(data['ngay_bao_cao'], 'ngay_bao_cao')
    if not DATE_RE.fullmatch(report_date):
        raise ValueError('ngay_bao_cao phải theo định dạng YYYY-MM-DD.')
    total_errors = data['tong_loi']
    if type(total_errors) is not int or total_errors < 0:
        raise ValueError('tong_loi phải là số nguyên không âm.')
    by_service = data['theo_dich_vu']
    if not isinstance(by_service, dict):
        raise ValueError('theo_dich_vu phải là đối tượng JSON.')
    norm_by_service = {}
    for service, count in by_service.items():
        name = nfc_text(service, 'Tên dịch vụ trong theo_dich_vu')
        if type(count) is not int or count < 0:
            raise ValueError(f'Số lỗi cho {name} phải là số nguyên không âm.')
        norm_by_service[name] = count
    raw_incidents = data['su_co']
    raw_gaps = data['khoang_thieu']
    if not isinstance(raw_incidents, list) or not isinstance(raw_gaps, list):
        raise ValueError('su_co và khoang_thieu phải là danh sách.')
    incidents = []
    for item in raw_incidents:
        if not isinstance(item, dict) or item.keys() != {'dich_vu', 'ma_loi', 'thoi_diem_vn'}:
            raise ValueError('Mỗi phần tử su_co phải có đúng ba khóa dich_vu, ma_loi, thoi_diem_vn.')
        when = nfc_text(item['thoi_diem_vn'], 'thoi_diem_vn')
        if not DATETIME_RE.fullmatch(when):
            raise ValueError(f'thoi_diem_vn sai định dạng: {when}.')
        incidents.append(freeze({
            'dich_vu': nfc_text(item['dich_vu'], 'dich_vu'),
            'ma_loi': nfc_text(item['ma_loi'], 'ma_loi'),
            'thoi_diem_vn': when,
        }))
    gaps = []
    for item in raw_gaps:
        if not isinstance(item, dict) or item.keys() != {'dich_vu', 'tu_gio_vn', 'den_gio_vn'}:
            raise ValueError('Mỗi phần tử khoang_thieu phải có đúng ba khóa dich_vu, tu_gio_vn, den_gio_vn.')
        start = nfc_text(item['tu_gio_vn'], 'tu_gio_vn')
        end = nfc_text(item['den_gio_vn'], 'den_gio_vn')
        if not HOUR_RE.fullmatch(start) or not HOUR_RE.fullmatch(end):
            raise ValueError(f'Khoảng giờ thiếu sai định dạng: {start} .. {end}.')
        gaps.append(freeze({
            'dich_vu': nfc_text(item['dich_vu'], 'dich_vu'),
            'tu_gio_vn': start,
            'den_gio_vn': end,
        }))
    return {
        'ngay_bao_cao': freeze(report_date),
        'tong_loi': freeze(total_errors),
        'theo_dich_vu': freeze(norm_by_service),
        'su_co': Counter(incidents),
        'khoang_thieu': Counter(gaps),
    }


def _strip_conf_comments(text):
    lines = []
    for line in text.splitlines():
        in_quote = None
        escaped = False
        result = []
        for ch in line:
            if escaped:
                result.append(ch)
                escaped = False
            elif ch == '\\' and in_quote:
                result.append(ch)
                escaped = True
            elif in_quote:
                result.append(ch)
                if ch == in_quote:
                    in_quote = None
            elif ch in ('"', "'"):
                result.append(ch)
                in_quote = ch
            elif ch == '#':
                break
            else:
                result.append(ch)
        if in_quote:
            raise ValueError('Chuỗi trích dẫn chưa đóng trong tệp cấu hình .conf.')
        lines.append(''.join(result))
    return '\n'.join(lines)


def _tokenize_conf(text):
    tokens = []
    buf = []
    in_quote = None
    escaped = False

    def flush():
        if buf:
            tokens.append(''.join(buf))
            buf.clear()

    for ch in _strip_conf_comments(text):
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == '\\' and in_quote:
            buf.append(ch)
            escaped = True
        elif in_quote:
            buf.append(ch)
            if ch == in_quote:
                in_quote = None
        elif ch in ('"', "'"):
            buf.append(ch)
            in_quote = ch
        elif ch in ('{', '}', ';'):
            flush()
            tokens.append(ch)
        elif ch.isspace():
            flush()
        else:
            buf.append(ch)
    flush()
    return tokens


def _parse_conf_block(tokens, pos, *, is_root=False):
    directives = []
    blocks = []
    current = []
    while pos < len(tokens):
        token = tokens[pos]
        pos += 1
        if token == ';':
            if not current:
                raise ValueError('Chỉ thị rỗng trong tệp .conf.')
            directives.append(tuple(current))
            current = []
        elif token == '{':
            if not current:
                raise ValueError('Khối thiếu tiêu đề trong tệp .conf.')
            sub, pos = _parse_conf_block(tokens, pos, is_root=False)
            blocks.append(('block', tuple(current), sub))
            current = []
        elif token == '}':
            if is_root:
                raise ValueError('Dư dấu đóng } trong tệp .conf.')
            if current:
                raise ValueError('Thiếu dấu ; trước } trong tệp .conf.')
            return ('scope', frozenset(Counter(directives).items()), frozenset(Counter(blocks).items())), pos
        else:
            current.append(token)
    if not is_root:
        raise ValueError('Thiếu dấu đóng } trong tệp .conf.')
    if current:
        raise ValueError('Thiếu dấu ; ở cuối tệp .conf.')
    return ('scope', frozenset(Counter(directives).items()), frozenset(Counter(blocks).items())), pos


def parse_config_file(path):
    suffix = path.suffix.lower()
    text = path.read_text(encoding='utf-8-sig')
    if suffix == '.json':
        return ('json', freeze(decode_json(text)))
    if suffix == '.env':
        values = {}
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            match = ENV_KEY_RE.fullmatch(stripped)
            if not match:
                raise ValueError(f'Dòng .env không hợp lệ: {stripped!r}.')
            key, value = match.group(1), match.group(2).strip()
            if key in values:
                raise ValueError(f'Khóa trùng trong tệp .env: {key}.')
            values[key] = value
        return ('env', freeze(values))
    if suffix in {'.ini', '.service'}:
        sections = {}
        current = None
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or stripped.startswith(';'):
                continue
            if stripped.startswith('[') and stripped.endswith(']'):
                section = stripped[1:-1].strip()
                if not section or section in sections:
                    raise ValueError(f'Section không hợp lệ hoặc trùng trong {path.name}: {section!r}.')
                sections[section] = {}
                current = sections[section]
                continue
            if current is None or '=' not in stripped:
                raise ValueError(f'Dòng không hợp lệ trong {path.name}: {stripped!r}.')
            key, _, value = stripped.partition('=')
            key = key.strip()
            if not key or key in current:
                raise ValueError(f'Khóa không hợp lệ hoặc trùng trong {path.name}: {key!r}.')
            current[key] = ' '.join(value.strip().split())
        return ('ini', freeze(sections))
    if suffix == '.jobs':
        env = {}
        jobs = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            match = ENV_KEY_RE.fullmatch(stripped)
            if match:
                key, value = match.group(1), match.group(2).strip()
                if key in env:
                    raise ValueError(f'Biến môi trường trùng trong {path.name}: {key}.')
                env[key] = value
                continue
            parts = stripped.split()
            if len(parts) < 6:
                raise ValueError(f'Dòng cron không hợp lệ trong {path.name}: {stripped!r}.')
            jobs.append((*parts[:5], ' '.join(parts[5:])))
        return ('jobs', freeze(env), Counter(jobs))
    if suffix == '.conf':
        parsed, _ = _parse_conf_block(_tokenize_conf(text), 0, is_root=True)
        return ('conf', parsed)
    return ('sha256', sha256(path))


def _walk_tree(root):
    if not root.is_dir():
        raise FileNotFoundError(f'Không tìm thấy thư mục {root}.')
    files = {}
    empty_dirs = []
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'Phát hiện liên kết tượng trưng: {path.relative_to(root).as_posix()}.')
        rel = path.relative_to(root)
        if path.is_file():
            files[rel.as_posix()] = path
        elif path.is_dir() and not any(path.iterdir()):
            empty_dirs.append(rel.as_posix())
    return files, sorted(empty_dirs)


def read_output_tree(output_dir, task):
    subdir = output_subdir(task)
    if subdir is None:
        return None
    if not output_dir.is_dir():
        raise FileNotFoundError('Thiếu thư mục /app/output.')
    all_files, all_empty_dirs = _walk_tree(output_dir)
    if not (output_dir / subdir).is_dir():
        raise FileNotFoundError(f'Thiếu thư mục đầu ra bắt buộc {subdir}/.')
    files = {}
    for rel, path in all_files.items():
        if rel == 'answer.json':
            continue
        if not rel.startswith(subdir + '/'):
            raise ValueError(f'Có tệp ngoài cấu trúc đích {subdir}/: {rel}.')
        if TASKS[task] == CONFIG_CHANGE:
            if len(Path(rel).parts) != 2:
                raise ValueError(f'Tệp cấu hình phải nằm trực tiếp trong {subdir}/: {rel}.')
            files[rel] = parse_config_file(path)
        else:
            files[rel] = sha256(path)
    empty_dirs = []
    for rel in all_empty_dirs:
        if rel == subdir:
            continue
        if not rel.startswith(subdir + '/'):
            raise ValueError(f'Có thư mục rỗng ngoài cấu trúc đích {subdir}/: {rel}.')
        empty_dirs.append(rel)
    return {'files': files, 'empty_dirs': sorted(empty_dirs)}


def tree_hashes(directory):
    files, _ = _walk_tree(directory)
    return {rel: sha256(path) for rel, path in files.items()}


def compare_answer(path, task, expected):
    actual = read_answer(path, task)
    changed = sorted(key for key in actual.keys() | expected.keys() if actual.get(key) != expected.get(key))
    return {'fields': changed} if changed else {}


def compare_output_tree(output_dir, task, expected):
    actual = read_output_tree(output_dir, task)
    exp_files = expected['files']
    act_files = actual['files']
    missing = sorted(exp_files.keys() - act_files.keys())
    extra = sorted(act_files.keys() - exp_files.keys())
    changed = sorted(name for name in exp_files.keys() & act_files.keys() if exp_files[name] != act_files[name])
    diff = {}
    if missing:
        diff['missing_files'] = missing
    if extra:
        diff['extra_files'] = extra
    if changed:
        diff['changed_files'] = changed
    if actual['empty_dirs'] != expected['empty_dirs']:
        diff['missing_dirs'] = sorted(set(expected['empty_dirs']) - set(actual['empty_dirs']))
        diff['extra_dirs'] = sorted(set(actual['empty_dirs']) - set(expected['empty_dirs']))
    return diff
