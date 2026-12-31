"""Select an archive chain and apply it to a staged output tree."""

from .archive_manifest import RESTORE_DENIAL_KEYS

SOURCE = (
    f"RESTORE_DENIAL_KEYS = {RESTORE_DENIAL_KEYS!r}\n"
    + r"""
import hashlib
import json
import shutil
import tarfile
from collections import defaultdict
from datetime import date
from pathlib import Path


def resolve_layers(plan, manifest):
    path, rows, mismatches = manifest[:3]
    folder = Path(path).parent
    cutoff = date.fromisoformat(plan['cutoff']).isoformat()
    known = {name for _, name, _ in rows}
    if len(known) != len(rows):
        raise ValueError('Multiple manifest rows refer to the same archive')
    blocked = {Path(name).name for name in plan['blocked']}
    if blocked - known:
        raise ValueError('Unknown blocked archive, check spelling against manifest')
    if len(manifest) > 3:
        blocked.update(known.intersection(manifest[3]))
    corrupt = {Path(name).name for name in mismatches if Path(name).parent == folder}
    dated_layers = [layer for layer in rows if layer[0] <= cutoff]
    chain = _archive_chain(dated_layers, blocked | corrupt)
    report = plan['report']
    if isinstance(report, str):
        report = json.loads(report)
    if not isinstance(report, dict):
        raise ValueError('Check report keys: expected a JSON object')
    if plan['checksum_key']:
        report[plan['checksum_key']] = sorted(name for _, name, _ in dated_layers if name in corrupt)
    plan.update(
        base=str(folder / chain[0]),
        increments=[str(folder / name) for name in chain[1:]],
        report=report,
    )
    print(json.dumps(dict(chain=chain, report=report, directories=plan['directories']), ensure_ascii=False))


def _archive_chain(layers, unavailable):
    layers_by_parent = defaultdict(list)
    for day, name, parent in layers:
        if name not in unavailable:
            layers_by_parent[parent].append((day, name))

    roots = layers_by_parent[None]
    if not roots:
        raise ValueError('No eligible full archive')
    day, base = max(roots)
    if sum(stamp == day for stamp, _ in roots) > 1:
        raise ValueError('Ambiguous full archive, check tie-breaking policy')

    chain = [base]
    while True:
        children = [(stamp, name) for stamp, name in layers_by_parent[chain[-1]] if stamp >= day]
        if not children:
            return chain
        if len(children) > 1:
            raise ValueError('Ambiguous branch, inspect manifest')
        day, name = children[0]
        chain.append(name)


def permitted_directories(plan, required_denials=()):
    allowed = set(plan['directories'])
    denied = set()
    for key, rows in plan.get('report', {}).items():
        if key.casefold() not in RESTORE_DENIAL_KEYS:
            continue
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, str):
                denied.add(row.rstrip('/'))
            elif isinstance(row, dict):
                for field in ('thu_muc', 'directory', 'folder', 'path'):
                    if isinstance(row.get(field), str):
                        denied.add(row[field].rstrip('/'))
    if missing := set(required_denials) - denied:
        raise ValueError('Bổ sung thư mục tạm thu hồi quyền vào danh sách từ chối trong báo cáo: ' + repr(sorted(missing)))
    if denied & allowed:
        print(json.dumps({'excluded_by_report': sorted(denied & allowed)}))
    return allowed - denied


def restore_layers(plan, source_data, new, required_denials=()):
    base = plan['base']
    layers = [base, *plan['increments']]
    if len(layers) != len(set(layers)):
        raise ValueError('Repeated archive')
    allowed = permitted_directories(plan, required_denials)
    skip = tuple(plan['exclude_suffixes'])
    hashes = {}
    for name in layers:
        path = Path(name)
        if path.resolve() != path or name not in source_data:
            raise ValueError('Unknown archive')
        if hashlib.sha256(path.read_bytes()).hexdigest() != source_data[name]['sha256']:
            raise ValueError('Archive changed')
        with tarfile.open(path, 'r:*') as archive:
            for member in archive:
                rel = Path(member.name)
                if rel.is_absolute() or '..' in rel.parts:
                    raise ValueError('Unsafe archive path')
                if not member.isfile() or len(rel.parts) < 2 or rel.parts[0] not in allowed:
                    continue
                if rel.name.startswith('.wh.'):
                    victim = rel.name[4:]
                    if not victim or victim in ('.', '..'):
                        raise ValueError('Invalid whiteout')
                    target = rel.with_name(victim)
                    (new / target).unlink(missing_ok=True)
                    hashes.pop(str(target), None)
                    continue
                if rel.name.endswith(skip):
                    continue
                dest = new / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as stream, dest.open('wb') as out:
                    shutil.copyfileobj(stream, out)
                hashes[str(rel)] = hashlib.sha256(dest.read_bytes()).hexdigest()
    for directory in sorted(new.rglob('*'), reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
    return hashes
"""
)
