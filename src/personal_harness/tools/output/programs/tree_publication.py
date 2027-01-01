"""Stage, publish and verify a directory tree and its report in the task container."""

TREE_REPORT_PUBLICATION = r"""
import hashlib
import os
import shutil
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple


class TreePublication(NamedTuple):
    folder: Path
    report: Path
    tree_work: Path
    report_work: Path

    @property
    def staged_tree(self):
        return self.tree_work / 'tree'

    @property
    def staged_report(self):
        return self.report_work / 'report'

    @property
    def previous_tree(self):
        return self.tree_work / 'previous-tree'

    @property
    def previous_report(self):
        return self.report_work / 'previous-report'


class TreeRollbackFailed(OSError):
    def __init__(self, publication):
        super().__init__(
            f'Không thể khôi phục đầy đủ. Các tệp tạm còn ở {publication.tree_work} và {publication.report_work}.'
        )


@contextmanager
def stage_tree_report(folder, report):
    _prepare_tree_destinations(folder, report)
    with ExitStack() as cleanup:
        tree_work = Path(tempfile.mkdtemp(prefix='.harness-tree-', dir=folder.parent))
        cleanup.callback(shutil.rmtree, tree_work)
        report_work = Path(tempfile.mkdtemp(prefix='.harness-report-', dir=report.parent))
        cleanup.callback(shutil.rmtree, report_work)
        publication = TreePublication(folder, report, tree_work, report_work)
        publication.staged_tree.mkdir()
        try:
            yield publication
        except TreeRollbackFailed:
            cleanup.pop_all()
            raise


def _prepare_tree_destinations(folder, report):
    for destination in (folder, report):
        if destination.resolve() != destination or destination == Path('/app/output'):
            raise ValueError('Invalid output path')
    if folder in report.parents or report in folder.parents or report == folder:
        raise ValueError('Overlapping destinations')
    if (folder.exists() and not folder.is_dir()) or (report.exists() and not report.is_file()):
        raise ValueError('Expected a directory and a report file')
    for parent in (folder.parent, report.parent):
        parent.mkdir(parents=True, exist_ok=True)


def publish_tree_report(publication, hashes, report_bytes):
    folder, report = publication.folder, publication.report
    publication.staged_report.write_bytes(report_bytes)
    _verify_report_bytes(publication.staged_report, report_bytes)
    if report.is_file():
        shutil.copyfile(report, publication.previous_report)
    if folder.exists():
        try:
            # OverlayFS can require a copy followed by removal for a lower-layer directory.
            shutil.move(str(folder), str(publication.previous_tree))
        except OSError as error:
            if publication.previous_tree.exists():
                raise TreeRollbackFailed(publication) from error
            raise

    tree_published = report_published = False
    try:
        publication.staged_tree.rename(folder)
        tree_published = True
        os.replace(publication.staged_report, report)
        report_published = True
        directories = {parent for name in hashes for parent in Path(name).parents if parent != Path('.')}
        saved = _publication_tree_hashes(folder, directories)
        if saved != hashes:
            raise ValueError('Verification failed for published tree')
        _verify_report_bytes(report, report_bytes)
    except (OSError, ValueError):
        _restore_tree_report(publication, tree_published=tree_published, report_published=report_published)
        raise
    return saved


def _verify_report_bytes(path, expected):
    if path.read_bytes() != expected:
        raise ValueError('Verification failed for report bytes')


def _restore_tree_report(publication, *, tree_published, report_published):
    folder, report = publication.folder, publication.report
    try:
        try:
            if report_published:
                if publication.previous_report.exists():
                    os.replace(publication.previous_report, report)
                else:
                    report.unlink(missing_ok=True)
        finally:
            if tree_published:
                folder.rename(publication.staged_tree)
            if publication.previous_tree.exists():
                shutil.move(str(publication.previous_tree), str(folder))
    except OSError as error:
        raise TreeRollbackFailed(publication) from error


def _publication_tree_hashes(folder, expected_directories):
    hashes = {}
    for path in folder.rglob('*'):
        relative = path.relative_to(folder)
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('Unexpected entry in published tree: ' + str(path))
        if path.is_dir():
            if relative not in expected_directories:
                raise ValueError('Unexpected directory in published tree: ' + str(relative))
        else:
            hashes[str(relative)] = publication_file_digest(path)
    return hashes


def publication_file_digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()
"""
