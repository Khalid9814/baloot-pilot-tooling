"""Read pilot round telemetry without changing pilot state."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re

STAMP = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)')
START = re.compile(r'fixing PR #(\d+) \(round (\d+)\b')
EVENT = re.compile(r'\bNOCHANGE class=([\w-]+) pr=(\d+) round=(\d+)(?: agent_minutes=([\d.]+))?')
LEGACY = re.compile(r'PR #(\d+) fix round (\d+) produced no change')


def collect(paths, now=None, hours=24):
    now = now or datetime.now(timezone.utc)
    result = {'rounds': 0, 'nochange': 0, 'unclassified': 0, 'preventable': 0,
              'by_pair': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_class': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_pr': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0})}
    # Structured and historical events for the same round must not be counted twice.
    events = {}
    started = set()
    serial = 0
    for path in paths:
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except FileNotFoundError:
            continue
        active = {}
        for line in lines:
            stamp = STAMP.match(line)
            if not stamp:
                continue
            ts = datetime.strptime(stamp[1], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            if not now - timedelta(hours=hours) <= ts <= now:
                continue
            start = START.search(line)
            if start:
                result['rounds'] += 1
                serial += 1
                active[(start[1], start[2])] = serial
                started.add(serial)
            match = EVENT.search(line)
            legacy = LEGACY.search(line)
            if match:
                cls, pr, rnd, minutes = match.groups()
                key = active.get((pr, rnd))
                if key is None:
                    serial += 1
                    key = serial
                    active[(pr, rnd)] = key
                events[key] = (pr, rnd, cls.lower(), minutes)
            elif legacy:
                pr, rnd = legacy.groups()
                key = active.get((pr, rnd))
                if key is None:
                    serial += 1
                    key = serial
                    active[(pr, rnd)] = key
                events.setdefault(key, (pr, rnd, 'unclassified', None))
    for key, (pr, rnd, cls, minutes) in events.items():
        result['nochange'] += 1
        result['unclassified'] += cls == 'unclassified'
        result['preventable'] += cls in {'main', 'stale', 'agent-not-run'} and key in started
        for item in (result['by_class'][cls], result['by_pr'][pr], result['by_pair'][(cls, pr)]):
            item['count'] += 1
            if minutes is None:
                item['missing_minutes'] += 1
            else:
                item['minutes'] += float(minutes)
    result['nochange_rate'] = result['nochange'] / result['rounds'] if result['rounds'] else None
    result['nochange_unclassified'] = result['unclassified']
    result['nochange_preventable'] = result['preventable']
    return result


def proven_fixed(result):
    return (result['rounds'] >= 30 and result['nochange'] / result['rounds'] <= .05
            and not result['unclassified'] and not result['preventable'])


def alerts(result):
    out = {}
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
