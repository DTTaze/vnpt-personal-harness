"""Materialize a tree from indexed files, archive layers and a report plan."""

from personal_harness.tools.output.programs.tree_publication import (
    TREE_REPORT_PUBLICATION,
)

from .restore_program import SOURCE as RESTORE_SOURCE

COPY_PROGRAM = (
    RESTORE_SOURCE
    + TREE_REPORT_PUBLICATION
    + r"""
import sys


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

    with stage_tree_report(folder, report) as publication:
        staged_tree = publication.staged_tree
        hashes = restore_layers(plan, source_data, staged_tree, required_denials) if has_archive else {}
        hashes.update(_copy_indexed_files(files, source_data, staged_tree, hashes))
        report_bytes = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
        saved = publish_tree_report(publication, hashes, report_bytes)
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
        if publication_file_digest(destination) != expected:
            raise ValueError('Source changed: ' + str(source))
        hashes[key] = expected
    return hashes
"""
)
