"""Local slot, result and legacy-watchdog observations; no GitHub writes."""
from __future__ import annotations

import importlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from common import ClosedError, action, stamp
from dispositions import delivered, dispositioned, read_dispositions, recorded, starts, task_evidence


def tail(path, count=131072):
    with path.open('rb') as file:
        file.seek(max(0, path.stat().st_size - count))
        return file.read().decode(errors='replace')


def queue_names(path):
    if not path.exists():
        return []
    names = [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if any(not re.fullmatch('[a-z0-9-]+', name) for name in names):
        raise ClosedError(f'invalid queue entry: {path.name}')
    return list(dict.fromkeys(names))


def _is_codex_exec(argv):
    return any(Path(token).name in ('codex', 'codex.exe') and index + 1 < len(argv)
               and argv[index + 1] == 'exec' for index, token in enumerate(argv))


def _task_process_name(argv):
    if _is_codex_exec(argv):
        output_paths = [argv[index + 1] for index, arg in enumerate(argv[:-1]) if arg == '-o']
        for output_path in output_paths:
            match = re.search(r'codex-tasks/([a-z0-9-]+)-last\.md$', output_path)
            if match:
                return match.group(1)
            match = re.search(r'baloot-autopilot/runs/([^ /]+)', output_path)
            if match:
                return 'autopilot-' + match.group(1)
    for index, token in enumerate(argv):
        if index <= 1 and Path(token).name == 'run.sh' and index + 1 < len(argv):
            task = argv[index + 1]
            if re.fullmatch('[a-z0-9-]+', task):
                return task
    return None


def _process_owner(candidate, processes, psutil):
    current = candidate
    seen = set()
    while current is not None and current['pid'] not in seen:
        seen.add(current['pid'])
        try:
            if psutil.Process(current['pid']).create_time() != current['started']:
                return None, False, True
        except (psutil.Error, OSError):
            return None, False, True
        if any('aqar' in arg.lower() for arg in current['argv']):
            return None, True, False
        name = _task_process_name(current['argv'])
        if name:
            return current, False, False
        try:
            parent = current['process'].parent()
            if parent is None:
                break
            parent_record = processes.get(parent.pid)
            if parent_record is None or psutil.Process(parent.pid).create_time() != parent_record['started']:
                return None, False, True
        except (psutil.Error, OSError):
            break
        current = parent_record
    return None, False, False


def slots(config, now):
    root = Path(config['paths']['tasks'])
    try:
        psutil = importlib.import_module('psutil')
    except ImportError as exc:
        raise ClosedError('local process inventory failed') from exc
    try:
        processes = {}
        for process in psutil.process_iter():
            try:
                record = dict(pid=process.pid, process=process,
                              started=process.create_time(), argv=process.cmdline())
            except psutil.NoSuchProcess:
                continue
            except (psutil.AccessDenied, OSError) as exc:
                raise ClosedError('local process inventory incomplete') from exc
            processes[record['pid']] = record
    except (psutil.Error, OSError, TimeoutError) as exc:
        raise ClosedError('local process inventory failed') from exc
    running = {}
    for candidate in processes.values():
        if not _is_codex_exec(candidate['argv']):
            continue
        owner, excluded, identity_uncertain = _process_owner(candidate, processes, psutil)
        if excluded:
            continue
        owner = owner or candidate
        name = f"pid-{candidate['pid']}" if identity_uncertain else (_task_process_name(owner['argv']) or f"pid-{candidate['pid']}")
        minutes = max(0, int((stamp(now).timestamp() - owner['started']) // 60))
        running[name] = dict(pid=owner['pid'], minutes=minutes)
    heartbeat = root / 'sknana.heartbeat'
    fresh = heartbeat.exists() and (stamp(now).timestamp() - heartbeat.stat().st_mtime) <= config['detection']['heartbeat_stale_minutes'] * 60
    remote = []
    if fresh:
        text = heartbeat.read_text(errors='replace')
        runline = next((line[len('RUNNING:'):].strip() for line in text.splitlines() if line.startswith('RUNNING:')), None)
        if runline is None:
            fresh = False
        elif runline.lower() != 'none':
            remote = sorted(set(re.findall(r'codex-tasks/([a-z0-9-]+)-last', runline)))
            if not remote:
                # Unknown format is capacity-unknown; never assume zero.
                fresh = False
    queues = {machine: queue_names(root / name) for machine, name in config['queues'].items()}
    active = {'khalidWorks': list(running), 'sknana': remote}
    free = {machine: max(0, limit - len(set(active[machine]) | set(queues[machine]))) for machine, limit in config['slots'].items()}
    if not fresh:
        free['sknana'] = 0
    return dict(running=running, active=active, queues=queues, free=free, remote_fresh=fresh)


def legacy_signals(config, directory, dry=False):
    """Reuse watchdog.check(), which imports idlecheck.check(); isolate dry state."""
    root = Path(config['paths']['tasks'])
    sys.path.insert(0, str(root))
    watchdog, idlecheck = importlib.import_module('watchdog'), importlib.import_module('idlecheck')
    detect = config['detection']
    for module, settings in ((watchdog, {'STALL_MIN': detect['stalled_minutes'], 'LONG_MIN': detect['long_minutes'],
                                       'REPEAT_MIN': detect['signal_repeat_minutes'], 'TOKEN_LIMIT': detect['token_limit']}),
                             (idlecheck, {'IDLE_MIN': detect['idle_minutes'], 'STALE_MIN': detect['heartbeat_stale_minutes'],
                                          'REPEAT_MIN': detect['signal_repeat_minutes']})):
        for name, value in settings.items():
            setattr(module, name, value)
    with tempfile.TemporaryDirectory(prefix='conductor-signals-') as tmp:
        for module, name in ((watchdog, 'watchdog'), (idlecheck, 'idlecheck')):
            target = directory / f'{name}.state.json'
            if dry:
                temporary = Path(tmp) / target.name
                if target.exists():
                    shutil.copyfile(target, temporary)
                target = temporary
            module.STATE = str(target)
        try:
            alerts = watchdog.check()
        except Exception as exc:
            raise ClosedError(f'legacy watchdog unavailable: {type(exc).__name__}') from exc
    result = []
    executions = starts(root)
    records = read_dispositions(directory)
    for line in alerts:
        # LOOP includes tool-call arguments, which may contain credentials.
        line = re.sub(r'repeating:.*', 'repeated tool calls; inspect the local session', line)
        parts = line.split(':', 1)[0].split()
        ident = '-'.join(parts[:3]).lower()
        if len(parts) >= 3 and parts[1] == 'SILENT-EXIT':
            ident = 'silent-' + parts[2]
            started = executions.get(parts[2], (stamp(0), None))[0]
            if (parts[2] in executions and delivered(config, parts[2], started)) or recorded(records, ident, started):
                continue
        elif len(parts) >= 3 and parts[1] == 'IDLE':
            ident = 'idle-' + parts[2]
        elif len(parts) >= 2 and parts[1] == 'SKNANA-LINK':
            ident = 'sknana-heartbeat'
        result.append(action(ident, line, 'watchdog/idlecheck signal',
                             'Claude: inspect the named task/result locally; stop only its verified explicit PID if intervention is needed', 1))
    return result


def result_signals(config, inventory, snapshot, now, dispositions=None):
    root, detect = Path(config['paths']['tasks']), config['detection']
    result = []
    open_heads = {pr['number']: pr['head']['sha'] for pr in snapshot['open_prs']}
    records = dispositions if dispositions is not None else read_dispositions(root / 'conductor')
    evidence, continuations = task_evidence(root)
    for path in sorted(root.glob('*-result.md'), key=lambda p: p.stat().st_mtime, reverse=True):
        if stamp(now).timestamp() - path.stat().st_mtime > detect['result_lookback_hours'] * 3600:
            continue
        with path.open(errors='replace') as file:
            header = ''.join(next(file, '') for _ in range(10))
        if not header.startswith('NEEDS-CLAUDE:'):
            continue
        fields = dict(re.findall(r'(?m)^([A-Z_-]+):\s*(.*)$', header))
        # Older narrative reports are still surfaced as deltas by supervise;
        # only compact headers are authoritative state/decision instructions.
        if 'STATE' not in fields or 'HEAD' not in fields:
            continue
        task = path.name[:-10]
        if dispositioned(task, path, records, evidence, continuations,
                         snapshot.get('supervisor_comments', []), config['repo'].split('/')[0]):
            continue
        pr_match = re.search(r'\bPR:\s*#(\d+)', header) or re.search(r'/pull/(\d+)', fields.get('NEEDS-CLAUDE', ''))
        head_match = re.search(r'(?m)^HEAD:\s*([0-9a-f]{40})', header)
        if pr_match and (int(pr_match[1]) not in open_heads or (head_match and head_match[1] != open_heads[int(pr_match[1])])):
            continue
        decision = fields.get('DECISION_NEEDED', '').strip()
        scope = fields.get('SCOPE', '').strip()
        state = fields.get('STATE', '').strip()
        needs = fields.get('NEEDS-CLAUDE', '').strip()
        if decision and not re.match(r'(?i)^(none|no(?:ne)? (?:for|needed)|-|n/a)(?:\b|$)', decision):
            owner = any(re.search(pattern, decision + ' ' + scope) for pattern in config['owner_decision_patterns'])
            result.append(action('decision-' + task, ('قرار مطلوب: ' if owner else 'Claude decision: ') + task, str(path),
                                 decision, 0 if owner else 1, 'decision' if owner else 'claude'))
        elif state == 'SCOPE_REQUEST' or scope.lower().startswith('requested:'):
            result.append(action('scope-' + task, f'Scope request {task}', scope,
                                 f'Claude: record agreement or reject the exact requested scope in {path}', 1))
        elif state in ('BLOCKED', 'FAILED') or (needs and needs.lower() not in ('none', '-', 'n/a') and not pr_match):
            result.append(action('result-' + task, f'NEEDS-CLAUDE {task}', needs,
                                 f'Claude: read {path} and record the disposition; relaunch only after agreement', 1))
    for task, (started, pid) in starts(root).items():
        age = (stamp(now) - started).total_seconds()
        if task in inventory['running'] or not (detect['silent_exit_grace_minutes'] * 60 < age < detect['silent_exit_lookback_hours'] * 3600):
            continue
        if not delivered(config, task, started) and not recorded(records, task, started):
            result.append(action('silent-' + task, f'SILENT-EXIT {task}', f'PID {pid} exited after {started.isoformat()} without a fresh result header',
                                 f'Claude: inspect {root / (task + "-last.md")} and {root / (task + "-run.log")}; record result before any relaunch', 1))
    for task in inventory['running']:
        log = root / f'{task}-run.log'
        if log.exists() and re.search(detect['quota_error_pattern'], tail(log)):
            result.append(action('quota-' + task, 'نفاد الحصة: ' + task, 'task log reports exhausted usage quota',
                                 f'المالك: راجع حصة الحساب للمهمة {task} وحدد استئنافها بعد التجديد أو إيقافها.', 0, 'quota_exhaustion'))
    return result
