"""Read finished Harbor trials and compare only their collected artifacts."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
import hashlib
import re
from pathlib import Path

import desktop
import documents
import operations
import payments
import spreadsheets
import web
import x11
from inventory import (
    ANSWER, COUNT, DESKTOP, PRICE, SOURCE_FILES, STATE, TASKS, SnapshotError, answer,
    app_state, load_json, validate_reference_state,
)


BAD_DATA = (OSError, ValueError, TypeError, KeyError, AttributeError)
SCORE_LABEL = 'Điểm local theo ground truth'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def job_details(job):
    details = {'job': str(job)}
    try:
        details['n_concurrent_trials'] = load_json(job / 'config.json').get('n_concurrent_trials')
        result = load_json(job / 'result.json')
        details.update(started_at=result.get('started_at'), finished_at=result.get('finished_at'))
    except BAD_DATA:
        pass
    fingerprint = job.parent.parent / 'agent-source.sha256'
    if fingerprint.is_file():
        details['agent_source_sha256'] = fingerprint.read_text(encoding='ascii').strip()
    return details


def trial_paths(job, tasks, *, reference=False):
    trials = {task: [] for task in tasks}
    directories = sorted(job.iterdir()) if job.is_dir() else ()
    for path in directories:
        task, separator, _ = path.name.rpartition('__')
        if not separator or not path.is_dir() or path.is_symlink():
            continue
        if reference or task not in trials:
            try:
                task = load_json(path / 'result.json')['task_name'].removeprefix('btc/')
            except BAD_DATA:
                continue
        if task in trials:
            trials[task].append(path)
    return trials


def artifacts_path(trial, relative):
    root = trial / 'artifacts'
    path = root / relative
    if root.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Đường dẫn artifact nằm ngoài thư mục trial.')
    return path


def manifest_for(trial):
    manifest = load_json(artifacts_path(trial, Path('manifest.json')))
    if not isinstance(manifest, list):
        raise ValueError('Manifest artifact sai cấu trúc.')
    entries = {entry['destination'].replace('\\', '/'): entry for entry in manifest}
    if len(entries) != len(manifest):
        raise ValueError('Manifest có đường dẫn artifact trùng.')
    return entries


def collected(manifest, relative, service=None):
    name = relative.as_posix()
    entry = manifest.get(f'artifacts/{name}', {})
    return entry.get('status') == 'ok' and entry.get('source') == f'/{name}' and entry.get('service') == service


def tree_hashes(trial, relative):
    source = artifacts_path(trial, relative)
    if not source.is_dir():
        raise FileNotFoundError(f'Thiếu thư mục /{relative.as_posix()}.')
    if source.is_symlink():
        raise ValueError('Thư mục artifact là liên kết tượng trưng.')
    files = {}
    for path in source.rglob('*'):
        if path.is_symlink():
            raise ValueError('Thư mục artifact có liên kết tượng trưng.')
        if path.is_file():
            files[path.relative_to(source).as_posix()] = sha256(path)
    return files


@dataclass(frozen=True)
class Reference:
    checksum: str
    changes: dict | None
    answer: dict | None
    sources: dict | None
    workbook: dict | None = None
    attendance_sha256: str | None = None
    document_output: dict | None = None
    document_source_sha256: str | None = None
    operation_answer: dict | None = None
    operation_tree: dict | None = None
    operation_sources: dict | None = None
    source_root: Path = SOURCE_FILES
    web_source_workbook_sha256: str | None = None
    tender_package: dict | None = None


def state_service(task):
    if task in web.TASKS:
        return 'mail' if web.TASKS[task] == web.TENDER else 'shop'
    if task in x11.TASKS:
        return 'gui'
    if task in desktop.TASKS:
        return 'biz'
    if task in payments.TASKS:
        return payments.STATE_SERVICES.get(payments.TASKS[task])
    return 'gui' if TASKS[task] == DESKTOP else 'shop'


def answer_path(task):
    return payments.CSV_OUTPUT if payments.TASKS.get(task) == payments.SUPPLIER_PAYMENT else ANSWER


def read_answer(path, task):
    if task in web.TASKS:
        return web.read_answer(path, web.TASKS[task])
    if task in x11.TASKS:
        return x11.answer(path)
    if task in desktop.TASKS:
        return desktop.desktop_answer(path, desktop.TASKS[task])
    if task in payments.TASKS:
        return payments.payment_answer(path, payments.TASKS[task])
    return answer(path, task)


def read_state(path, task, report=None):
    if task in web.TASKS:
        return web.read_state(path, web.TASKS[task], report)
    if task in x11.TASKS:
        return x11.read_state(path, task)
    if task in desktop.TASKS:
        return desktop.desktop_state(path, desktop.TASKS[task])
    if task in payments.TASKS:
        return payments.payment_state(path, payments.TASKS[task])
    return app_state(path)


def needs_desktop_actions(task):
    return task in desktop.TASKS or payments.TASKS.get(task) == payments.VOUCHER_DESKTOP


def load_reference(root, checksums, task, trial):
    def verify(path):
        relative = path.relative_to(root).as_posix()
        if checksums.get(relative) != sha256(path):
            raise ValueError(f'Checksum tham chiếu không khớp cho {path.name}.')

    def reference_tree(relative):
        prefix = (trial / 'artifacts' / relative).relative_to(root).as_posix() + '/'
        expected = {name.removeprefix(prefix): digest for name, digest in checksums.items()
                    if name.startswith(prefix)}
        if not expected or tree_hashes(trial, relative) != expected:
            raise ValueError(f'Snapshot tham chiếu /{relative.as_posix()} thiếu hoặc có tệp sai checksum.')
        return expected

    result_file = trial / 'result.json'
    verify(result_file)
    result = load_json(result_file)
    if result['task_name'].removeprefix('btc/') != task or not result['finished_at'] or result['exception_info']:
        raise ValueError('Trial tham chiếu không hoàn tất hợp lệ.')
    checksum = result['task_checksum']
    if not isinstance(checksum, str) or len(checksum) != 64:
        raise ValueError('Thiếu checksum task tham chiếu.')

    verify(artifacts_path(trial, Path('manifest.json')))
    manifest = manifest_for(trial)
    if task in operations.TASKS:
        if not collected(manifest, operations.OUTPUT):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
        output_dir = artifacts_path(trial, operations.OUTPUT)
        prefix = output_dir.relative_to(root).as_posix() + '/'
        expected_files = {name.removeprefix(prefix): digest for name, digest in checksums.items()
                          if name.startswith(prefix)}
        if not expected_files or operations.tree_hashes(output_dir) != expected_files:
            raise ValueError('Cây đầu ra tham chiếu thiếu, thừa hoặc sai checksum.')
        answer_file = artifacts_path(trial, operations.ANSWER)
        expected_answer = operations.read_answer(answer_file, task)
        expected_tree = operations.read_output_tree(output_dir, task)
        sources = {}
        for rel_dir in operations.source_trees(task):
            if not collected(manifest, rel_dir):
                raise ValueError(f'Manifest tham chiếu không xác nhận đã thu /{rel_dir.as_posix()}.')
            src_dir = artifacts_path(trial, rel_dir)
            prefix = src_dir.relative_to(root).as_posix() + '/'
            expected_hashes = {name.removeprefix(prefix): digest for name, digest in checksums.items()
                               if name.startswith(prefix)}
            if not expected_hashes or operations.tree_hashes(src_dir) != expected_hashes:
                raise ValueError(f'Snapshot /{rel_dir.as_posix()} tham chiếu thiếu hoặc có tệp sai checksum.')
            sources[rel_dir] = expected_hashes
        return Reference(checksum, None, None, None,
                         operation_answer=expected_answer, operation_tree=expected_tree, operation_sources=sources)
    if task in web.TASKS:
        if not collected(manifest, STATE, state_service(task)) or not collected(manifest, ANSWER.parent):
            raise ValueError('Manifest tham chiếu thiếu xác nhận thu báo cáo hoặc trạng thái ứng dụng web.')
        output, state = (artifacts_path(trial, relative) for relative in (ANSWER, STATE))
        verify(output)
        verify(state)
        report = read_answer(output, task)
        entries, changes = read_state(state, task, report)
        web.validate_reference(task, entries, report)
        family = web.TASKS[task]
        workbook = web.SOURCE_WORKBOOKS.get(family)
        if workbook:
            if not collected(manifest, workbook.parent):
                raise ValueError('Manifest tham chiếu không xác nhận đã thu bảng tính gốc.')
            path = artifacts_path(trial, workbook)
            verify(path)
            return Reference(checksum, changes, report, None, web_source_workbook_sha256=sha256(path))
        if family == web.TENDER:
            if not collected(manifest, web.TENDER_SOURCE):
                raise ValueError('Manifest tham chiếu không xác nhận đã thu hồ sơ gốc.')
            sources = reference_tree(web.TENDER_SOURCE)
            package = reference_tree(web.TENDER_PACKAGE)
            if (len(package) != report['hop_le'].total() or len(set(package.values())) != len(package)
                    or not set(package.values()) <= set(sources.values())):
                raise ValueError('Gói hồ sơ tham chiếu không khớp báo cáo hoặc hồ sơ gốc.')
            return Reference(checksum, changes, report, sources, source_root=web.TENDER_SOURCE,
                             tender_package=package)
        return Reference(checksum, changes, report, None)

    if task in documents.TASKS:
        output = documents.output_path(task)
        if not collected(manifest, output.parent):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
        path = artifacts_path(trial, output)
        verify(path)
        source_digest = None
        source = documents.source_path(task)
        if source:
            if not collected(manifest, source.parent):
                raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/files.')
            path_source = artifacts_path(trial, source)
            verify(path_source)
            source_digest = checksums[path_source.relative_to(root).as_posix()]
        return Reference(checksum, None, None, None,
                         document_output=documents.read_output(path, task), document_source_sha256=source_digest)

    if task in spreadsheets.TASKS:
        output = spreadsheets.output_path(task)
        if not collected(manifest, output.parent):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
        path = artifacts_path(trial, output)
        verify(path)
        attendance_sha256 = None
        if spreadsheets.TASKS[task] == spreadsheets.PAYROLL:
            source = spreadsheets.ATTENDANCE
            if not collected(manifest, source):
                raise ValueError('Manifest tham chiếu không xác nhận đã thu tệp chấm công.')
            path_source = artifacts_path(trial, source)
            verify(path_source)
            attendance_sha256 = checksums[path_source.relative_to(root).as_posix()]
        return Reference(checksum, None, None, None, spreadsheets.read_reference(path, task), attendance_sha256)

    if task in x11.TASKS:
        state = x11.state_path(task)
        if not collected(manifest, state, 'gui'):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu snapshot X11.')
        path = artifacts_path(trial, state)
        verify(path)
        entries, changes = read_state(path, task)
        report = None
        if x11.TASKS[task] == x11.LEAVE:
            if not collected(manifest, ANSWER.parent):
                raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
            path = artifacts_path(trial, ANSWER)
            verify(path)
            report = read_answer(path, task)
        x11.validate_reference(task, entries, report)
        return Reference(checksum, changes, report, None)

    family = TASKS.get(task) or payments.TASKS.get(task) or desktop.TASKS[task]
    entries, changes = [], None
    service = state_service(task)
    if service:
        if not collected(manifest, STATE, service):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu snapshot ứng dụng.')
        path = artifacts_path(trial, STATE)
        verify(path)
        entries, changes = read_state(path, task)
        if task in TASKS:
            validate_reference_state(task, entries, changes)

    expected_answer = sources = None
    if family != DESKTOP:
        output = answer_path(task)
        if not collected(manifest, output.parent):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
        path = artifacts_path(trial, output)
        verify(path)
        expected_answer = read_answer(path, task)
        if task in payments.TASKS:
            payments.validate_reference(entries, family, path)
        elif task in desktop.TASKS:
            desktop.validate_reference(entries, family, expected_answer)
    if needs_desktop_actions(task):
        if not collected(manifest, payments.ACTION_LOG, 'desktop'):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu nhật ký desktop.')
        path = artifacts_path(trial, payments.ACTION_LOG)
        verify(path)
        if not payments.desktop_actions(path):
            raise ValueError('Nhật ký desktop tham chiếu thiếu thao tác thành công.')
    if family in (PRICE, COUNT) or family in payments.PRESERVE_SOURCES:
        if not collected(manifest, SOURCE_FILES):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/files.')
        sources = reference_tree(SOURCE_FILES)
    return Reference(checksum, changes, expected_answer, sources)


def metrics(result, trial):
    execution = result.get('agent_execution') or {}
    started = execution.get('started_at')
    finished = execution.get('finished_at')
    duration = None
    if started and finished:
        duration = round((datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds(), 3)
    metadata = (result.get('agent_result') or {}).get('metadata') or {}
    api_errors = None
    usage_by_model = None
    quota_wait_ms = None
    timeouts_by_model = None
    try:
        trajectory = load_json(trial / 'agent/trajectory.json')
        api_errors = Counter(step['extra']['error_type'] for step in trajectory['steps']
                             if step['source'] == 'system' and step.get('extra', {}).get('error_type'))
        usage = defaultdict(Counter)
        timeouts_by_model = Counter()
        quota_wait_ms = 0
        for step in trajectory['steps']:
            extra = step.get('extra') or {}
            quota_wait_ms += extra.get('quota_wait_ms', 0)
            if extra.get('error_type') == 'APITimeoutError' and extra.get('model'):
                timeouts_by_model[extra['model']] += 1
            if step.get('model_name') and step.get('metrics'):
                usage[step['model_name']].update({key: step['metrics'].get(key, 0) or 0
                                                 for key in ('prompt_tokens', 'completion_tokens', 'cached_tokens')})
        usage_by_model = {model: dict(counts) for model, counts in usage.items()}
    except BAD_DATA:
        pass
    return {
        'agent_seconds': duration,
        'agent': (result.get('agent_info') or {}).get('version'),
        'model_requests': metadata.get('model_requests'),
        'requests_by_model': metadata.get('requests_by_model'),
        'gateway_retries': metadata.get('gateway_retries'),
        'api_errors': dict(api_errors) if api_errors is not None else None,
        'rate_limits': api_errors['RateLimitError'] if api_errors is not None else None,
        'timeouts_by_model': dict(timeouts_by_model) if timeouts_by_model is not None else None,
        'usage_by_model': usage_by_model,
        'quota_wait_seconds': round(quota_wait_ms / 1000, 3) if quota_wait_ms is not None else None,
        'stop_reason': metadata.get('stop_reason'),
    }


def compare_state(path, reference, task):
    _, actual = read_state(path, task, reference.answer)
    differences = {}
    for table in sorted(actual.keys() | reference.changes.keys()):
        expected_rows = reference.changes.get(table)
        actual_rows = actual.get(table)
        if expected_rows != actual_rows:
            expected_rows = expected_rows or Counter()
            actual_rows = actual_rows or Counter()
            differences[table] = {
                'expected_changes': expected_rows.total(),
                'actual_changes': actual_rows.total(),
                'missing_changes': (expected_rows - actual_rows).total(),
                'unexpected_changes': (actual_rows - expected_rows).total(),
            }
    return {'tables': differences} if differences else {}


def compare_answer(path, reference, task):
    actual = read_answer(path, task)
    fields = [field for field in sorted(reference.answer.keys() | actual.keys())
              if field not in reference.answer or field not in actual or reference.answer[field] != actual[field]]
    return {'fields': fields} if fields else {}


def compare_tree(trial, relative, expected):
    actual = tree_hashes(trial, relative)
    files = sorted(name for name in actual.keys() | expected.keys()
                   if actual.get(name) != expected.get(name))
    return {'files': files} if files else {}


def compare_policy_files(path):
    try:
        evidence = load_json(path)
        if not isinstance(evidence, dict) or not all(
            isinstance(evidence.get(key), str) and re.fullmatch('[0-9a-f]{64}', evidence[key])
            for key in ('before', 'after')
        ):
            raise ValueError
    except BAD_DATA as error:
        raise SnapshotError('Thiếu SHA-256 trước hoặc sau của /app/files.') from error
    return {} if evidence['before'] == evidence['after'] else {'changed': '/app/files'}


def compare_operation_sources(trial, sources):
    differences = {}
    for rel_dir, expected_hashes in sources.items():
        actual = operations.tree_hashes(artifacts_path(trial, rel_dir))
        files = sorted(name for name in actual.keys() | expected_hashes.keys()
                       if actual.get(name) != expected_hashes.get(name))
        if files:
            differences[rel_dir.as_posix()] = files
    return {'files': differences} if differences else {}


def compare_actions(path):
    return {} if payments.desktop_actions(path) else {'detail': 'Nhật ký desktop thiếu thao tác thành công.'}


def compare_source_file(trial, source, expected_digest):
    return {'files': [source.name]} if sha256(artifacts_path(trial, source)) != expected_digest else {}


def grade_check(name, available, compare):
    if not available:
        return {'check': name, 'status': 'evidence_missing', 'detail': 'Manifest không xác nhận thu artifact.'}
    try:
        differences = compare()
    except SnapshotError as error:
        return {'check': name, 'status': 'evidence_missing', 'detail': str(error)}
    except FileNotFoundError:
        return {'check': name, 'status': 'missing_output', 'detail': 'Không tìm thấy đầu ra bắt buộc.'}
    except BAD_DATA as error:
        return {'check': name, 'status': 'wrong_output', 'detail': str(error)}
    return {'check': name, 'status': 'wrong_output' if differences else 'pass', **differences}


def grade_trial(task, reference, trial):
    record = {'trial': trial.name, 'trial_dir': str(trial), 'score': None}
    try:
        result = load_json(trial / 'result.json')
        record.update(metrics(result, trial))
        if not result['finished_at']:
            return {**record, 'status': 'run_missing', 'detail': 'Trial chưa kết thúc.'}
        if result['exception_info']:
            error = result['exception_info']
            return {**record, 'status': 'run_error', 'detail': error.get('exception_type', 'Harbor trial error')}
        if result['task_name'].removeprefix('btc/') != task or result['task_checksum'] != reference.checksum:
            return {**record, 'status': 'task_mismatch', 'detail': 'Task hoặc checksum không khớp bản tham chiếu.'}
        manifest = manifest_for(trial)
    except FileNotFoundError as error:
        status = 'run_missing' if not (trial / 'result.json').is_file() else 'evidence_missing'
        return {**record, 'status': status, 'detail': f'Thiếu {Path(error.filename).name}.' if error.filename else str(error)}
    except BAD_DATA as error:
        return {**record, 'status': 'evidence_missing', 'detail': str(error)}

    checks = []
    if reference.changes is not None:
        state = x11.state_path(task) if task in x11.TASKS else STATE
        checks.append(grade_check('application_state', collected(manifest, state, state_service(task)),
                                  lambda: compare_state(artifacts_path(trial, state), reference, task)))
    if reference.answer is not None:
        output = answer_path(task)
        checks.append(grade_check('answer_json' if output == ANSWER else 'answer_csv',
                                  collected(manifest, output.parent),
                                  lambda: compare_answer(artifacts_path(trial, output), reference, task)))
    if reference.sources is not None:
        checks.append(grade_check('unchanged_source_files', collected(manifest, reference.source_root),
                                  lambda: compare_tree(trial, reference.source_root, reference.sources)))
    if reference.web_source_workbook_sha256 is not None:
        source = web.SOURCE_WORKBOOKS[web.TASKS[task]]
        checks.append(grade_check('unchanged_source_workbook', collected(manifest, source.parent),
                                  lambda: compare_source_file(trial, source, reference.web_source_workbook_sha256)))
    if reference.tender_package is not None:
        checks.append(grade_check('tender_package', collected(manifest, ANSWER.parent),
                                  lambda: compare_tree(trial, web.TENDER_PACKAGE, reference.tender_package)))
    if reference.workbook is not None:
        output = spreadsheets.output_path(task)
        checks.append(grade_check('answer_xlsx', collected(manifest, output.parent),
                                  lambda: spreadsheets.compare(artifacts_path(trial, output), task,
                                                               reference.workbook)))
    if reference.attendance_sha256 is not None:
        checks.append(grade_check('unchanged_source_workbook', collected(manifest, spreadsheets.ATTENDANCE),
                                  lambda: compare_source_file(trial, spreadsheets.ATTENDANCE,
                                                              reference.attendance_sha256)))
    if reference.document_output is not None:
        output = documents.output_path(task)
        checks.append(grade_check(f'answer_{output.suffix[1:]}', collected(manifest, output.parent),
                                  lambda: documents.compare(artifacts_path(trial, output), task,
                                                            reference.document_output)))
    if reference.document_source_sha256 is not None:
        source = documents.source_path(task)
        checks.append(grade_check('unchanged_source_pdf', collected(manifest, source.parent),
                                  lambda: compare_source_file(trial, source, reference.document_source_sha256)))
    if reference.operation_answer is not None:
        checks.append(grade_check('answer_json', collected(manifest, operations.OUTPUT),
                                  lambda: operations.compare_answer(artifacts_path(trial, operations.ANSWER), task,
                                                                    reference.operation_answer)))
    if reference.operation_tree is not None:
        checks.append(grade_check('output_tree', collected(manifest, operations.OUTPUT),
                                  lambda: operations.compare_output_tree(artifacts_path(trial, operations.OUTPUT), task,
                                                                         reference.operation_tree)))
    if operations.TASKS.get(task) in (operations.CONFIG_CHANGE, operations.LOG_ANALYSIS):
        evidence = trial / 'agent/local-files.json'
        checks.append(grade_check('unchanged_policy_files', evidence.is_file() and not evidence.is_symlink(),
                                  lambda: compare_policy_files(evidence)))
    if reference.operation_sources is not None:
        checks.append(grade_check('unchanged_source_files',
                                  all(collected(manifest, rel_dir) for rel_dir in reference.operation_sources),
                                  lambda: compare_operation_sources(trial, reference.operation_sources)))
    if needs_desktop_actions(task):
        checks.append(grade_check('desktop_actions', collected(manifest, payments.ACTION_LOG, 'desktop'),
                                  lambda: compare_actions(artifacts_path(trial, payments.ACTION_LOG))))
    statuses = {entry['status'] for entry in checks}
    status = next((item for item in ('wrong_output', 'missing_output', 'evidence_missing') if item in statuses), 'pass')
    return {**record, 'status': status, 'score': {'pass': 1, 'wrong_output': 0, 'missing_output': 0}.get(status),
            'checks': checks}


def score_jobs(jobs, ground_truth, tasks, *, latest_completed=False):
    reference_trials = trial_paths(ground_truth / 'job', tasks, reference=True)
    actual_trials = {task: [] for task in tasks}
    for job in dict.fromkeys(jobs):
        for task, trials in trial_paths(job, tasks).items():
            actual_trials[task].extend(trials)
    try:
        manifest_path = ground_truth / 'manifest.json'
        manifest_hash = sha256(manifest_path)
        manifest = load_json(manifest_path)
        checksums = manifest['files']
        if manifest['manifest_version'] != 1 or not isinstance(checksums, dict):
            raise ValueError('Manifest ground truth không tương thích.')
        reference_error = None
    except BAD_DATA as error:
        manifest_hash, reference_error = None, str(error)

    rows = []
    for task in tasks:
        row = {'task': task, 'score': None}
        try:
            if reference_error:
                raise ValueError(reference_error)
            if len(reference_trials[task]) != 1:
                raise ValueError('Cần đúng một trial tham chiếu cho task.')
            reference = load_reference(ground_truth, checksums, task, reference_trials[task][0])
        except BAD_DATA as error:
            rows.append({**row, 'status': 'reference_insufficient', 'detail': str(error)})
            continue
        attempts = [grade_trial(task, reference, trial) for trial in actual_trials[task]]
        completed = [attempt for attempt in attempts if attempt['status'] not in {'run_error', 'run_missing'}]
        if len(completed) == 1 or completed and latest_completed:
            selected = completed[-1]
        elif not attempts:
            selected = {'status': 'run_missing', 'detail': 'Job chưa có trial cho task.'}
        elif len(completed) > 1:
            selected = {'status': 'ambiguous_run', 'detail': 'Job có nhiều trial hoàn tất cho task.'}
        else:
            selected = {'status': 'run_error' if any(a['status'] == 'run_error' for a in attempts) else 'run_missing',
                        'detail': 'Không có trial hoàn tất hợp lệ.'}
        rows.append({**row, **selected, 'attempts': attempts})

    return {
        'label': SCORE_LABEL,
        'rubric_sha256': sha256(Path(__file__)),
        'inventory_rules_sha256': sha256(Path(__file__).with_name('inventory.py')),
        'payments_rules_sha256': sha256(Path(payments.__file__)),
        'desktop_rules_sha256': sha256(Path(desktop.__file__)),
        'spreadsheet_rules_sha256': sha256(Path(spreadsheets.__file__)),
        'document_rules_sha256': sha256(Path(documents.__file__)),
        'operations_rules_sha256': sha256(Path(operations.__file__)),
        'x11_rules_sha256': sha256(Path(x11.__file__)),
        'web_rules_sha256': sha256(Path(web.__file__)),
        'ground_truth_manifest_sha256': manifest_hash,
        'jobs': [str(job) for job in jobs],
        'job_details': [job_details(job) for job in jobs],
        'use_latest_completed_attempt': latest_completed,
        'passed': sum(row['score'] == 1 for row in rows),
        'scored': sum(row['score'] is not None for row in rows),
        'total': len(rows),
        'tasks': rows,
    }
