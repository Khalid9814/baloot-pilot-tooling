"""Read pilot round telemetry without changing pilot state."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
import math

STAMP = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)')
START = re.compile(r'fixing PR #(\d+) \(round (\d+)\b')
EVENT = re.compile(r'\bNOCHANGE class=([\w-]+) pr=(\d+) round=(\d+)(?=\s|$)(?: agent_minutes=([^\s]+))?[ \t]*$')
PREVENTED = re.compile(r'\bNOCHANGE-PREVENTED reason=([\w-]+) pr=(\d+)')
NOT_RUN = re.compile(r'PR #(\d+).*fix agent did not run')
CHANGED = re.compile(r'PR #(\d+) fixed(?: \(push retried after the branch moved\))?; pre-reviewing')
LEGACY = re.compile(r'PR #(\d+) fix round (\d+) produced no change')


def collect(paths, now=None, hours=24):
    now = now or datetime.now(timezone.utc)
    result = {'rounds': 0, 'nochange': 0, 'unclassified': 0, 'preventable': 0, 'prevented': 0,
              'by_pair': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_class': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_pr': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0})}
    # Structured and historical events for the same round must not be counted twice.
    events = {}
    serial = 0
    started, changed, prevented_keys = set(), set(), set()
    start_keys, orphan_keys = {}, {}
    outcome_keys, aliases = {}, {}
    def canonical(key):
        while key in aliases:
            key = aliases[key]
        return key
    def reconcile(line, key):
        # The exact producer event is stable across mirrored partial histories.
        # Link its orphan key to the attempt seen in any other input, regardless
        # of input order, before deriving owner thresholds or incomplete counts.
        previous = outcome_keys.setdefault(line, key)
        left, right = canonical(previous), canonical(key)
        if left != right:
            aliases[max(left,right)] = min(left,right)
        return key
    result.update(starts=0, completed=0, changes=0, incomplete=0, launch_failures=0, corrupt_records=[])
    for path in paths:
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except FileNotFoundError:
            continue
        active = {}
        latest = {}
        for offset, line in enumerate(lines, 1):
            stamp = STAMP.match(line)
            if not stamp:
                if re.search(r'\bNOCHANGE(?:-PREVENTED)?\b', line):
                    result['corrupt_records'].append(dict(path=str(path), line=offset, reason='telemetry timestamp missing/malformed'))
                continue
            try:
                ts = datetime.strptime(stamp[1], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            except ValueError:
                result['corrupt_records'].append(dict(path=str(path), line=offset, reason='invalid UTC timestamp'))
                continue
            if not now - timedelta(hours=hours) <= ts <= now:
                continue
            if (re.search(r'\bNOCHANGE\b(?!-PREVENTED)', line) and not EVENT.search(line) or
                'NOCHANGE-PREVENTED' in line and not PREVENTED.search(line)):
                result['corrupt_records'].append(dict(path=str(path), line=offset, reason='malformed no-change outcome'))
                continue
            start = START.search(line)
            if start:
                if line not in start_keys:
                    serial += 1
                    start_keys[line] = serial
                key = start_keys[line]
                started.add(key)
                active[(start[1], start[2])] = key
                latest[start[1]] = (start[2], key)
            prevented = PREVENTED.search(line)
            if prevented:
                result['prevented'] += 1
                if prevented[2] in latest:
                    prevented_keys.add(latest[prevented[2]][1])
                continue
            not_run = NOT_RUN.search(line)
            if not_run:
                pr = not_run[1]
                rnd, key = latest.get(pr, ('0', None))
                if key is None:
                    serial += 1
                    key = serial
                events[key] = (pr, rnd, 'agent-not-run', None)
                continue
            outcome = CHANGED.search(line)
            if outcome and outcome[1] in latest:
                changed.add(latest[outcome[1]][1])
            match = EVENT.search(line)
            legacy = LEGACY.search(line)
            if match:
                cls, pr, rnd, minutes = match.groups()
                if minutes is not None:
                    try:
                        amount = float(minutes)
                        if not math.isfinite(amount) or amount < 0:
                            raise ValueError('minutes must be finite and nonnegative')
                    except ValueError:
                        result['corrupt_records'].append(dict(path=str(path), line=offset, reason='invalid agent_minutes'))
                        minutes = None
                key = active.get((pr, rnd))
                if key is None:
                    # A mirrored standalone outcome is one event, even when its
                    # start fell outside this log/window. Active rounds still
                    # distinguish reused round numbers by their unique start.
                    host = re.search(r'\[[^]]+\]', line)
                    identity = (stamp[1], host[0] if host else str(path), pr, rnd)
                    if identity not in orphan_keys:
                        serial += 1
                        orphan_keys[identity] = serial
                    key = orphan_keys[identity]
                    active[(pr, rnd)] = key
                reconcile(line,key)
                events[key] = (pr, rnd, cls.lower(), minutes)
            elif legacy:
                pr, rnd = legacy.groups()
                key = active.get((pr, rnd))
                if key is None:
                    # A mirrored standalone outcome is one event, even when its
                    # start fell outside this log/window. Active rounds still
                    # distinguish reused round numbers by their unique start.
                    host = re.search(r'\[[^]]+\]', line)
                    identity = (stamp[1], host[0] if host else str(path), pr, rnd)
                    if identity not in orphan_keys:
                        serial += 1
                        orphan_keys[identity] = serial
                    key = orphan_keys[identity]
                    active[(pr, rnd)] = key
                reconcile(line,key)
                events.setdefault(key, (pr, rnd, 'unclassified', None))
    collapsed = {}
    for key, event in events.items():
        key = canonical(key)
        if key not in collapsed or event[2] != 'unclassified':collapsed[key] = event
    events = collapsed
    started, changed, prevented_keys = ({canonical(k) for k in keys} for keys in (started, changed, prevented_keys))
    completed = set(changed)
    for key, (pr, rnd, cls, minutes) in events.items():
        if cls == 'agent-not-run':
            result['launch_failures'] += 1
            continue
        completed.add(key)
        result['nochange'] += 1
        result['unclassified'] += cls == 'unclassified'
        result['preventable'] += cls in {'main', 'main-defect', 'stale', 'stale-head', 'same-evidence', 'scope'}
        for item in (result['by_class'][cls], result['by_pr'][pr], result['by_pair'][(cls, pr)]):
            item['count'] += 1
            if minutes is None:
                item['missing_minutes'] += 1
            else:
                item['minutes'] += float(minutes)
    result['starts'] = len(started)
    result['changes'] = len(changed)
    result['completed'] = result['rounds'] = len(completed)
    result['incomplete'] = len(started - set(events) - changed - prevented_keys)
    result['nochange_rate'] = result['nochange'] / result['rounds'] if result['rounds'] else None
    result['nochange_unclassified'] = result['unclassified']
    result['nochange_preventable'] = result['preventable']
    return result


def proven_fixed(result):
    return (result.get('completed', 0) == result['rounds'] and result['rounds'] >= 30
            and not result.get('incomplete', 0) and not result.get('corrupt_records')
            and result['nochange'] / result['rounds'] <= .05
            and not result['unclassified'] and not result['preventable'])


def alerts(result):
    out = {}
    if result.get('corrupt_records'):
        first = result['corrupt_records'][0]
        out['nochange-telemetry'] = ('WARN', f"{len(result['corrupt_records'])} corrupt telemetry record(s); first {first['path']}:{first['line']}: {first['reason']}")
    if result.get('incomplete'):
        out['nochange-incomplete'] = ('WARN', f"{result['incomplete']} started rounds have no observed outcome; proof unavailable")
    rounds, nc = result['rounds'], result['nochange']
    if rounds >= 10 and nc / rounds > .10:
        out['nochange-rate'] = ('CRIT', f'{nc}/{rounds} fix rounds produced no change in 24h')
    if result['unclassified']:
        out['nochange-unclassified'] = ('WARN', f"{result['unclassified']} unclassified no-change rounds in 24h")
    if result['preventable']:
        out['nochange-preventable'] = ('WARN', f"{result['preventable']} preventable no-change rounds in 24h")
    prs = sorted(pr for pr, data in result['by_pr'].items() if data['count'] >= 2)
    if prs:
        out['nochange-owner'] = ('WARN', 'OWNER escalation required for PRs: ' + ', '.join(prs))
    return out
