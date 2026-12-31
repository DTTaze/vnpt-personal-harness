"""Save inventory artifacts and return a bounded summary."""

SOURCE = r"""def save_inventory(roots, named, classify):
    os.environ['OMP_THREAD_LIMIT'] = '1'
    data, partial, sheets = inventory(roots, time.monotonic() + 80, classify)
    joins = related_tables(data)
    logs = index_events(data)
    archive_count = sum(n.lower().endswith(('.tar.gz','.tgz','.tar')) for n in data)
    archives = archive_timeline(data) if archive_count else {}
    archive_holds = {}
    for path, entry in data.items():
        for page, names in entry.get('archive_holds', {}).items():
            for name in names:
                archive_holds.setdefault(name, []).append({'path': path, 'page': int(page)})
    if logs:
        # Policies may be referenced by basename inside a named directory.
        named += [name for name in data if name.endswith('.pdf') and name not in named
                  and not data[name].get('events') and len(data[name].get('text', '')) > 900]
    for entry in data.values():
        if 'text' in entry and 'dates' not in entry:
            entry['dates'] = labelled_dates(entry['text'])
    evidence = classification_evidence(data, named) if classify else {}
    with tempfile.NamedTemporaryFile('w', dir=TEMP_DIR, suffix='.json', delete=False, encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False)
    groups = {}
    for name, entry in data.items():
        if 'sha256' in entry:
            groups.setdefault(entry['sha256'], []).append(name)
    duplicates = [names for names in groups.values() if len(names) > 1]
    with tempfile.NamedTemporaryFile('w', dir=TEMP_DIR, suffix='.json', delete=False, encoding='utf-8') as summary:
        json.dump(dict(duplicates=duplicates, sheets=sheets, joins=joins,
                       sha256_mismatch=checksum_discrepancies(data)), summary, ensure_ascii=False)
    print(json.dumps(dict(index=stream.name, summary=summary.name, count=len(data), partial=partial, sheets=sheets,
                          joins=joins, logs=logs, archive_timeline=archives, archives=archive_count,
                          archive_holds=archive_holds,
                          dated_groups=sum(bool(row.get('dates')) for row in data.values()) > 1,
                          text_files=[p for p, row in data.items() if p.endswith(('.env','.ini','.service','.jobs','.json','.conf'))][:80],
                          matrices={k: v['matrix'] for k,v in data.items() if v.get('matrix')},
                          documents=document_context(data, named),
                          visual_identifier_labels={name: row['visual_identifier_labels'] for name, row in data.items()
                                                    if row.get('visual_identifier_labels')},
                          evidence=evidence,
                          sha256_mismatch=checksum_discrepancies(data)[:40],
                          duplicates=duplicates[:12],
                          errors=[name for name, row in data.items() if 'error' in row][:20],
                          scans=sum(len(row.get('ocr_pages', [])) for row in data.values()))))
"""
