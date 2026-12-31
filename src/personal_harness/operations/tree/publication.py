"""Stage, publish and verify a tree and its report inside the task container."""

from .restore_program import SOURCE as RESTORE_SOURCE

COPY_PROGRAM = (
    RESTORE_SOURCE
    + r"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple


class TreePublication(NamedTuple):
    folder: Path
    report: Path
    tree_work: Path
    report_work: Path


class TreeRollbackFailed(OSError):
    def __init__(self, publication):
        super().__init__(
            f'Không thể khôi phục đầy đủ. Các tệp tạm còn ở {publication.tree_work} và {publication.report_work}.'
        )


def materialize(index, folder, report, plan, keys, operation=None, manifest=None, protected=False, required_denials=()):
    folder, report = Path(folder), Path(report)
    source_data = json.loads(Path(index).read_text(encoding='utf-8'))
    _prepare_tree_operation(plan, source_data, folder, keys, operation, manifest, protected)
    has_archive = 'base' in plan
    files, data = plan.get('files', []), plan['report']
    if required_denials and not has_archive:
        raise ValueError('Cần gói sao lưu gốc để kiểm phạm vi khôi phục.')
    if not isinstance(data, dict) or (keys and set(data) != set(keys)):
        raise ValueError('Check report keys: ' + repr(keys))
    if not isinstance(files, list) or (not files and not has_archive):
        raise ValueError('For an empty tree, verify the rules and use run_shell.')

    _prepare_tree_destinations(folder, report)
    with ExitStack() as cleanup:
        tree_work = Path(tempfile.mkdtemp(prefix='.harness-tree-', dir=folder.parent))
        cleanup.callback(shutil.rmtree, tree_work)
        report_work = Path(tempfile.mkdtemp(prefix='.harness-report-', dir=report.parent))
        cleanup.callback(shutil.rmtree, report_work)
        publication = TreePublication(folder, report, tree_work, report_work)
        staged_tree = tree_work / 'tree'
        staged_tree.mkdir()
        hashes = restore_layers(plan, source_data, staged_tree, required_denials) if has_archive else {}
        hashes.update(_copy_indexed_files(files, source_data, staged_tree, hashes))
        try:
            saved = _publish_tree(publication, hashes, data)
        except TreeRollbackFailed:
            cleanup.pop_all()
            raise
    print(json.dumps({'verified': sorted(saved), 'keys': sorted(data)}))


def _prepare_tree_operation(plan, source_data, folder, keys, operation, manifest, protected):
    if operation == 'select_versions':
        skipped = select_versions(plan, source_data, folder)
        if protected and skipped:
            raise ValueError('Revision left unresolved versions')
    elif operation == 'classify_tree':
        missing = classify_tree(plan, source_data, keys)
        if protected and missing:
            raise ValueError('Revision left unresolved labels')
    elif operation == 'restore_layers' and manifest:
        resolve_layers(plan, manifest)


def _prepare_tree_destinations(folder, report):
    for destination in (folder, report):
        if destination.resolve() != destination or destination == Path('/app/output'):
            raise ValueError('Invalid output path')
    if folder in report.parents or report in folder.parents or report == folder:
        raise ValueError('Overlapping destinations')
    for parent in (folder.parent, report.parent):
        parent.mkdir(parents=True, exist_ok=True)


def _copy_indexed_files(files, source_data, staged, archive_hashes):
    hashes = {}
    for row in files:
        source = Path(row['source'])
        relative = Path(row['target'])
        key = str(relative)
        if relative.is_absolute() or '..' in relative.parts or not relative.parts or key in hashes or key in archive_hashes:
            raise ValueError('Invalid or duplicate target: ' + key)
        if str(source) not in source_data or source.resolve() != source:
            raise ValueError('Unknown source: ' + str(source))
        expected = source_data[str(source)]['sha256']
        destination = staged / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        if hashlib.sha256(destination.read_bytes()).hexdigest() != expected:
            raise ValueError('Source changed: ' + str(source))
        hashes[key] = expected
    return hashes


def _publish_tree(publication, hashes, data):
    folder, report, tree_work, report_work = publication
    staged_tree = tree_work / 'tree'
    draft_report = report_work / 'report'
    previous_tree = tree_work / 'previous-tree'
    previous_report = report_work / 'previous-report'
    draft_report.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    if report.is_file():
        shutil.copyfile(report, previous_report)
    if folder.exists():
        try:
            # OverlayFS can require a copy followed by removal for a lower-layer directory.
            shutil.move(str(folder), str(previous_tree))
        except OSError as error:
            if previous_tree.exists():
                raise TreeRollbackFailed(publication) from error
            raise

    tree_published = report_published = False
    try:
        staged_tree.rename(folder)
        tree_published = True
        os.replace(draft_report, report)
        report_published = True
        saved = _tree_hashes(folder)
        if saved != hashes or json.loads(report.read_text(encoding='utf-8')) != data:
            raise ValueError('Verification failed')
    except (OSError, ValueError):
        _restore_tree_publication(publication, tree_published=tree_published, report_published=report_published)
        raise
    return saved


def _restore_tree_publication(publication, *, tree_published, report_published):
    folder, report, tree_work, report_work = publication
    previous_tree = tree_work / 'previous-tree'
    previous_report = report_work / 'previous-report'
    try:
        try:
            if report_published:
                if previous_report.exists():
                    os.replace(previous_report, report)
                else:
                    report.unlink(missing_ok=True)
        finally:
            if tree_published:
                folder.rename(tree_work / 'tree')
            if previous_tree.exists():
                shutil.move(str(previous_tree), str(folder))
    except OSError as error:
        raise TreeRollbackFailed(publication) from error


def _tree_hashes(folder):
    return {
        str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in folder.rglob('*') if path.is_file()
    }
"""
)
