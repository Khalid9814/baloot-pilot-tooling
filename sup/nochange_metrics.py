"""Read pilot round telemetry without changing pilot state."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
import math
import os
from functools import lru_cache

MAX_LOG_BYTES = 8 * 1024 * 1024

STAMP = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)')
START = re.compile(r'fixing PR #(\d+) \(round (\d+)\b')
EVENT = re.compile(r'\bNOCHANGE class=([\w-]+) pr=(\d+) round=(\d+)(?=\s|$)(?: agent_minutes=([^\s]+))?[ \t]*$')
PREVENTED = re.compile(r'\bNOCHANGE-PREVENTED reason=([\w-]+) pr=(\d+)')
NOT_RUN = re.compile(r'PR #(\d+).*fix agent did not run')
CHANGED = re.compile(r'PR #(\d+) fixed(?: \(push retried after the branch moved\))?; pre-reviewing')
LEGACY = re.compile(r'PR #(\d+) fix round (\d+) produced no change')


@lru_cache(maxsize=4)
def snapshot(path, identity, limit):
    """One bounded parse per immutable file observation, shared by all windows."""
    with path.open('rb') as stream:
        before=os.fstat(stream.fileno())
        if file_identity(before)!=identity:raise ValueError('telemetry changed before snapshot')
        offset=max(0,before.st_size-limit)
        stream.seek(max(0,offset-1))
        raw=stream.read(min(before.st_size,limit+bool(offset)))
        if file_identity(os.fstat(stream.fileno()))!=identity:raise ValueError('telemetry changed during snapshot')
    if offset:
        raw=raw[1:] if raw[:1]==b'\n' else raw.partition(b'\n')[2]
    rows=[]
    for n,line in enumerate(raw.decode('utf-8',errors='replace').splitlines(),1):
        start,prevented,not_run,outcome,match,legacy=(r.search(re.sub(r' attempt=[0-9a-f]{32}(?=\s|$)','',line)) for r in (START,PREVENTED,NOT_RUN,CHANGED,EVENT,LEGACY))
        telemetry='NOCHANGE' in line
        if not (start or prevented or not_run or outcome or match or legacy or telemetry):continue
        stamp=STAMP.match(line);ts=None;reason=None
        if not stamp:
            if telemetry:reason='telemetry timestamp missing/malformed'
            else:continue
        else:
            try:ts=datetime.strptime(stamp[1],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            except ValueError:reason='invalid UTC timestamp'
        if telemetry and not (match or prevented) and reason is None:reason='malformed no-change outcome'
        rows.append((n,line,stamp,ts,start,prevented,not_run,outcome,match,legacy,reason))
    return tuple(rows),bool(offset)


def file_identity(stat):
    return stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns


def collect(paths, now=None, hours=24):
    now = now or datetime.now(timezone.utc)
    result = {'rounds': 0, 'nochange': 0, 'unclassified': 0, 'preventable': 0, 'prevented': 0,
              'by_pair': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_class': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0}),
              'by_pr': defaultdict(lambda: {'count': 0, 'minutes': 0.0, 'missing_minutes': 0})}
    # Structured and historical events for the same round must not be counted twice.
    events = {}; prevention_events = set()
    serial = 0
    started, changed, prevented_keys = set(), set(), set()
    start_keys, orphan_keys, attempt_keys = {}, {}, {}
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
    result['history_truncated']=[];result['ambiguous_attempts']=[]
    for path in paths:
        try:
            records,truncated=snapshot(path,file_identity(path.stat()),MAX_LOG_BYTES)
        except FileNotFoundError:
            continue
        except ValueError as error:
            result['corrupt_records'].append(dict(path=str(path),line=0,reason=str(error)))
            continue
        if truncated:
            result['history_truncated'].append(str(path))
            result['corrupt_records'].append(dict(path=str(path),line=0,reason='bounded telemetry history is incomplete'))
        active = {}
        latest = {}
        for offset,line,stamp,ts,start,prevented,not_run,outcome,match,legacy,reason in records:
            if reason:
                if ts is None or now-timedelta(hours=hours)<=ts<=now:
                    result['corrupt_records'].append(dict(path=str(path),line=offset,reason=reason))
                continue
            if not now - timedelta(hours=hours) <= ts <= now:continue
            attempt=re.search(r'(?<!\S)attempt=([0-9a-f]{32})(?=\s|$)',line)
            attempt_key=None
            if attempt:
                if attempt[1] not in attempt_keys:
                    serial+=1;attempt_keys[attempt[1]]=serial
                attempt_key=attempt_keys[attempt[1]]
            if start:
                if line not in start_keys:
                    serial += 1
                    start_keys[line] = serial
                key = attempt_key or start_keys[line]
                started.add(key)
                active[(start[1], start[2])] = key
                latest[start[1]] = (start[2], key)
            if prevented:
                prevention_events.add(line)
                if prevented[2] in latest:
                    prevented_keys.add(attempt_key or latest[prevented[2]][1])
                continue
            if not_run:
                pr = not_run[1]
                rnd, key = latest.get(pr, ('0', None))
                key=attempt_key or key
                if key is None:
                    serial += 1
                    key = serial
                events[key] = (pr, rnd, 'agent-not-run', None)
                continue
            if outcome and outcome[1] in latest:
                changed.add(attempt_key or latest[outcome[1]][1])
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
                key = attempt_key or active.get((pr, rnd))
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
                    result['ambiguous_attempts'].append(dict(path=str(path),line=offset,pr=pr,round=rnd))
                reconcile(line,key)
                events[key] = (pr, rnd, cls.lower(), minutes)
            elif legacy:
                pr, rnd = legacy.groups()
                key = attempt_key or active.get((pr, rnd))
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
                    result['ambiguous_attempts'].append(dict(path=str(path),line=offset,pr=pr,round=rnd))
                reconcile(line,key)
                events.setdefault(key, (pr, rnd, 'unclassified', None))
    result['prevented']=len(prevention_events)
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
            and not result.get('incomplete', 0) and not result.get('corrupt_records') and not result.get('ambiguous_attempts')
            and result['nochange'] / result['rounds'] <= .05
            and not result['unclassified'] and not result['preventable'])


def alerts(result):
    out = {}
    if result.get('corrupt_records'):
        first = result['corrupt_records'][0]
        out['nochange-telemetry'] = ('WARN', f"{len(result['corrupt_records'])} corrupt telemetry record(s); first {first['path']}:{first['line']}: {first['reason']}")
    if result.get('ambiguous_attempts'):
        out['nochange-ambiguity']=('WARN',str(len(result['ambiguous_attempts']))+' historical startless outcomes lack immutable attempt identity')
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
