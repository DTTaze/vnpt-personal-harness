"""Read finished Harbor trials and compare only their collected artifacts."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path

from inventory import (
    ANSWER, COUNT, DESKTOP, PRICE, SOURCE_FILES, STATE, TASKS, SnapshotError, answer,
    app_state, load_json, validate_reference_state,
)


BAD_DATA = (OSError, ValueError, TypeError, KeyError, AttributeError)
SCORE_LABEL = 'Điểm local theo ground truth'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def trial_paths(job, tasks):
    directories = list(job.iterdir()) if job.is_dir() else []
    trials = {task: [] for task in tasks}
    for path in sorted(directories):
        task, separator, _ = path.name.partition('__')
        if separator and task in trials and path.is_dir() and not path.is_symlink():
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


def source_hashes(trial):
    source = artifacts_path(trial, SOURCE_FILES)
    if not source.is_dir():
        raise FileNotFoundError('Thiếu snapshot /app/files.')
    files = {}
    for path in source.rglob('*'):
        if path.is_symlink():
            raise ValueError('Snapshot nguồn có liên kết tượng trưng.')
        if path.is_file():
            files[path.relative_to(source).as_posix()] = sha256(path)
    return files


@dataclass(frozen=True)
class Reference:
    checksum: str
    changes: dict
    answer: dict | None
    sources: dict | None


def load_reference(root, checksums, task, trial):
    def verify(path):
        relative = path.relative_to(root).as_posix()
        if checksums.get(relative) != sha256(path):
            raise ValueError(f'Checksum tham chiếu không khớp cho {path.name}.')

    family = TASKS[task]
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
    if not collected(manifest, STATE, 'gui' if family == DESKTOP else 'shop'):
        raise ValueError('Manifest tham chiếu không xác nhận đã thu snapshot ứng dụng.')
    path = artifacts_path(trial, STATE)
    verify(path)
    entries, changes = app_state(path)
    validate_reference_state(task, entries, changes)

    expected_answer = sources = None
    if family != DESKTOP:
        if not collected(manifest, ANSWER.parent):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/output.')
        path = artifacts_path(trial, ANSWER)
        verify(path)
        expected_answer = answer(path, task)
    if family in (PRICE, COUNT):
        if not collected(manifest, SOURCE_FILES):
            raise ValueError('Manifest tham chiếu không xác nhận đã thu /app/files.')
        source = artifacts_path(trial, SOURCE_FILES)
        prefix = source.relative_to(root).as_posix() + '/'
        sources = {name.removeprefix(prefix): digest for name, digest in checksums.items()
                   if name.startswith(prefix)}
        if not sources or source_hashes(trial) != sources:
            raise ValueError('Snapshot /app/files tham chiếu thiếu hoặc có tệp sai checksum.')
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
    try:
        trajectory = load_json(trial / 'agent/trajectory.json')
        api_errors = Counter(step['extra']['error_type'] for step in trajectory['steps']
                             if step['source'] == 'system' and step.get('extra', {}).get('error_type'))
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
        'stop_reason': metadata.get('stop_reason'),
    }


def compare_state(path, reference):
    _, actual = app_state(path)
    differences = {}
    for table in sorted(actual.keys() | reference.changes.keys()):
        expected_rows = reference.changes.get(table)
        actual_rows = actual.get(table)
        if expected_rows != actual_rows:
            differences[table] = {
                'expected_changes': sum((expected_rows or {}).values()),
                'actual_changes': sum((actual_rows or {}).values()),
            }
    return {'tables': differences} if differences else {}


def compare_answer(path, reference, task):
    actual = answer(path, task)
    fields = [field for field in sorted(reference.answer) if reference.answer[field] != actual[field]]
    return {'fields': fields} if fields else {}


def compare_sources(trial, reference):
    actual = source_hashes(trial)
    files = sorted(name for name in actual.keys() | reference.sources.keys()
                   if actual.get(name) != reference.sources.get(name))
    return {'files': files} if files else {}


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

    service = 'gui' if TASKS[task] == DESKTOP else 'shop'
    checks = [grade_check('application_state', collected(manifest, STATE, service),
                          lambda: compare_state(artifacts_path(trial, STATE), reference))]
    if reference.answer is not None:
        checks.append(grade_check('answer_json', collected(manifest, ANSWER.parent),
                                  lambda: compare_answer(artifacts_path(trial, ANSWER), reference, task)))
    if reference.sources is not None:
        checks.append(grade_check('unchanged_source_files', collected(manifest, SOURCE_FILES),
                                  lambda: compare_sources(trial, reference)))
    statuses = {entry['status'] for entry in checks}
    status = next((item for item in ('wrong_output', 'missing_output', 'evidence_missing') if item in statuses), 'pass')
    return {**record, 'status': status, 'score': {'pass': 1, 'wrong_output': 0, 'missing_output': 0}.get(status),
            'checks': checks}


def score_jobs(jobs, ground_truth, tasks, *, latest_completed=False):
    reference_trials = trial_paths(ground_truth / 'job', tasks)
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
        'ground_truth_manifest_sha256': manifest_hash,
        'jobs': [str(job) for job in jobs],
        'use_latest_completed_attempt': latest_completed,
        'passed': sum(row['score'] == 1 for row in rows),
        'scored': sum(row['score'] is not None for row in rows),
        'total': len(rows),
        'tasks': rows,
    }
