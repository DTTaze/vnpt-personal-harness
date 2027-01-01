"""Compose log indexing and reporting programs for the task container."""

LOG_INDEX_PROGRAM = r"""
import json, re
from datetime import datetime, timezone
from collections import Counter, defaultdict


def is_log_path(path):
    return '.log' in Path(str(path).casefold()).suffixes


def offset_zone(value):
    if value in ('UTC', 'Z', 'GMT'):
        return timezone.utc
    return datetime.strptime(value, '%z').tzinfo


def parse_event(line):
    if line.startswith('{'):
        obj = json.loads(line)
    elif line.startswith('ts='):
        obj = {key: quoted or value for key, quoted, value in
               re.findall(r'(\w+)=(?:"([^"]*)"|(\S+))', line)}
    else:
        m = re.fullmatch(r'(?:\[([^]]+)\]|(\S+))\s+(\w+)\s+(?:svc=)?([^\s\[\]()]+)'
                         r'(?:\s+[\[(]([\w.-]+)[\])])?(?:\s+.*)?', line)
        if not m:
            raise ValueError('Unknown log record')
        bracket, iso, level, service, code = m.groups()
        stamp = (datetime.strptime(bracket, '%d/%m/%Y %H:%M:%S %z') if bracket
                 else datetime.fromisoformat(iso.replace('Z', '+00:00')))
        obj = None
    if obj is not None:
        raw = obj.get('timestamp') or obj['ts']
        if re.match(r'\d\d[/-]\d\d[/-]', raw):
            stamp = datetime.strptime(raw.replace('/', '-'), '%d-%m-%Y %H:%M:%S')
        else:
            stamp = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if not stamp.tzinfo:
            stamp = stamp.replace(tzinfo=offset_zone(obj['tz']))
        level = obj.get('severity') or obj['level']
        service = obj.get('service') or obj['svc']
        code = obj.get('err_code') or obj.get('err')
    if not stamp.tzinfo or not level or not service:
        raise ValueError('Incomplete event')
    return [stamp.isoformat(), level, service, code, line]


def index_events(data):
    counts, failed = Counter(), {}
    for name, entry in data.items():
        if not is_log_path(name):
            continue
        events = []
        for number, line in enumerate(entry.get('text', '').splitlines(), 1):
            if not line.strip() or line[0].isspace() or line.startswith('Caused by:'):
                continue
            try:
                event = parse_event(line)
                counts[event[2]] += 1
                events.append(event)
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                failed.setdefault(name, []).append(number)
        if entry.get('error'):
            failed.setdefault(name, []).append('read error')
        entry['events'] = events
    return {'services': counts, 'unparsed': failed} if counts else {}
"""


LOG_AGGREGATION_PROGRAM = r"""
from datetime import date, time as clock_time, tzinfo
from typing import NamedTuple

LOG_DAY_HOURS = 24


class DailyLogRules(NamedTuple):
    day: date
    zone: tzinfo
    aliases: dict
    handovers: dict
    exempt_hours: dict
    levels: set
    ignored_text: tuple
    minimum_gap_hours: int


class DailyLogObservations(NamedTuple):
    covered_hours: dict
    counts: Counter
    incidents: list
    excluded: Counter


def aggregate(data, plan):
    rules = _daily_log_rules(plan)
    observed = _observe_daily_log(data, rules)
    if not observed.covered_hours:
        raise ValueError('No events on requested day, check date and offset')
    report = _project_log_report(observed, plan, rules)
    audit = {
        'excluded': observed.excluded,
        'hours_without_records': {
            name: sorted(set(range(LOG_DAY_HOURS)) - hours)
            for name, hours in observed.covered_hours.items()
        },
    }
    return report, audit


def _daily_log_rules(plan):
    day = date.fromisoformat(plan['date'])
    if day.isoformat() != plan['date']:
        raise ValueError('Expected a report date in YYYY-MM-DD format')
    gap_hours = plan['gap_hours']
    if type(gap_hours) is not int or gap_hours < 1:
        raise ValueError('Minimum gap must be a positive integer number of hours')
    return DailyLogRules(
        day=day,
        zone=offset_zone(plan['offset']),
        aliases=plan['aliases'],
        handovers=_log_handovers(plan['changes']),
        exempt_hours=_log_exempt_hours(plan['exempt']),
        levels=set(plan['levels']),
        ignored_text=tuple(label for label in plan['ignore'] if label),
        minimum_gap_hours=gap_hours,
    )


def _log_handovers(changes):
    by_alias = defaultdict(dict)
    for change in changes:
        alias, target = change['alias'], change['target']
        from_time = change['from_time']
        if not isinstance(from_time, str) or not re.fullmatch(r'[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?', from_time):
            raise ValueError('Expected a handover time in HH:MM or HH:MM:SS format')
        effective_at = clock_time(*map(int, from_time.split(':')))
        recorded = by_alias[alias].setdefault(effective_at, target)
        if recorded != target:
            raise ValueError('Conflicting targets for one alias and handover time')
    return {alias: sorted(changes.items()) for alias, changes in by_alias.items()}


def _log_exempt_hours(exempt):
    by_service = {}
    for name, values in exempt.items():
        if not isinstance(values, list):
            raise ValueError('Expected a list of exempt hours for each service')
        hours = set()
        for hour in values:
            if isinstance(hour, str) and re.fullmatch(r'[0-9]{1,2}', hour):
                hour = int(hour)
            if type(hour) is not int or not 0 <= hour < LOG_DAY_HOURS:
                raise ValueError('Exempt hours must be integers between 0 and 23')
            hours.add(hour)
        by_service[name] = hours
    return by_service


def _observe_daily_log(data, rules):
    covered_hours = defaultdict(set)
    counts, excluded = Counter(), Counter()
    incidents = []
    for local, level, alias, code, line in _events_on_report_day(data, rules):
        service = _log_service_at(alias, local.time(), rules)
        covered_hours[service].add(local.hour)
        if level not in rules.levels:
            continue
        if any(label in line for label in rules.ignored_text):
            excluded['ignored'] += 1
        elif local.hour in rules.exempt_hours.get(service, ()):
            excluded['exempt'] += 1
        else:
            counts[service] += 1
            incidents.append((local.strftime('%Y-%m-%d %H:%M:%S'), service, code))
    return DailyLogObservations(covered_hours, counts, incidents, excluded)


def _events_on_report_day(data, rules):
    for entry in data.values():
        for stamp, level, alias, code, line in entry.get('events', []):
            local = datetime.fromisoformat(stamp).astimezone(rules.zone)
            if local.date() == rules.day:
                yield local, level, alias, code, line


def _log_service_at(alias, local_time, rules):
    service = rules.aliases.get(alias, alias)
    for effective_at, target in rules.handovers.get(alias, ()):
        if local_time < effective_at:
            break
        service = target
    return service


def _project_log_report(observed, plan, rules):
    day = rules.day.isoformat()
    incidents = [
        dict(zip(plan['event_fields'], [service, code, stamp], strict=True))
        for stamp, service, code in sorted(observed.incidents, key=lambda event: event[0])
    ]
    gaps = [
        dict(zip(plan['gap_fields'], [service, f'{day} {start:02}:00', f'{day} {end:02}:00'], strict=True))
        for service, hours in sorted(observed.covered_hours.items())
        for start, end in _log_gaps(hours | rules.exempt_hours.get(service, set()), rules.minimum_gap_hours)
    ]
    report = dict(plan.get('extra_fields', {}))
    for key, value in zip(plan['fields'], [day, len(incidents), observed.counts, incidents, gaps], strict=True):
        if key:
            if key in report:
                raise ValueError('Duplicate output field')
            report[key] = value
    return report


def _log_gaps(covered_hours, minimum_hours):
    start = 0
    for next_covered in sorted(covered_hours | {LOG_DAY_HOURS}):
        if next_covered - start >= minimum_hours:
            yield start, next_covered - 1
        start = next_covered + 1
"""

LOG_PROGRAM = LOG_INDEX_PROGRAM + LOG_AGGREGATION_PROGRAM


LOG_REPORT_PROGRAM = r"""
import shutil
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path


def save_log_report(index, report, plan):
    data = json.loads(Path(index).read_text(encoding='utf-8'))
    result, audit = aggregate(data, plan)
    dest = Path(report)
    if dest.resolve() != dest:
        raise ValueError('Unexpected output link')
    dest.parent.mkdir(parents=True, exist_ok=True)

    saved = _publish_log_report(dest, result)
    return {'saved': saved, 'audit': audit}


def _publish_log_report(dest, result):
    with ExitStack() as cleanup:
        workspace = Path(tempfile.mkdtemp(prefix='.harness-log-', dir=dest.parent))
        cleanup.callback(shutil.rmtree, workspace, ignore_errors=True)
        draft = workspace / 'report'
        draft.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        _verify_log_report(draft, result, 'Report readback differs')
        previous = workspace / 'previous'
        if dest.is_file():
            shutil.copyfile(dest, previous)
        draft.replace(dest)
        try:
            return _verify_log_report(dest, result, 'Saved report differs')
        except (ValueError, OSError):
            try:
                _restore_log_report(dest, previous)
            except OSError as error:
                if previous.exists():
                    cleanup.pop_all()
                    raise OSError(f'Log report rollback failed. Previous report kept at {previous}') from error
                raise
            raise


def _verify_log_report(path, expected, message):
    readback = json.loads(path.read_text(encoding='utf-8'))
    if readback != expected:
        raise ValueError(message)
    return readback


def _restore_log_report(dest, previous):
    if previous.exists():
        previous.replace(dest)
    else:
        dest.unlink(missing_ok=True)
"""
