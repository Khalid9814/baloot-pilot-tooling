"""Launcher evidence seals actual syscalls, not prompt text or command mentions."""
import hashlib
import json
from pathlib import Path
import re
from isolation_policy import digest, visible


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def trace_complete(path):
    data = Path(path).read_text()
    lines = data.splitlines()
    return bool(data.endswith('\n') and lines and
                re.search(r'\+\+\+ (exited with \d+|killed by SIG[A-Z0-9]+.*?) \+\+\+$', lines[-1]) and
                not any(x in data for x in ('strace: ', 'detached', '???', '<unavailable>')))


def access_events(directory, config, mode):
    paths = sorted(Path(directory).glob('trace.*'))
    complete = bool(paths) and all(trace_complete(p) for p in paths)
    # CLONE_UNTRACED explicitly evades ptrace inheritance; never certify it.
    # strace's pidns decoding is retained raw for reviewer process-tree checks.
    if any('CLONE_UNTRACED' in p.read_text() for p in paths):
        complete = False
    start = 0.0 if mode == 'shadow' else None
    if start is None:
        for p in paths:
            for line in p.read_text().splitlines():
                if '"/run/iso-agent-start"' in line and re.search(r'= \d+', line):
                    timestamp = float(line.split()[0])
                    start = timestamp if start is None else min(start, timestamp)
    if start is None:
        return [], False
    events = []
    for p in paths:
        for line in p.read_text().splitlines():
            if not re.match(r'^\d+\.\d+ ', line) or float(line.split()[0]) < start:
                continue
            call = re.search(r'\b(open|openat|openat2|connect)\(', line)
            if not call:
                continue
            event = dict(pid=p.suffix[1:], time=line.split()[0], syscall=call[1], raw=line)
            if call[1] == 'connect':
                # In enforce, external connections can only be proxy tunnels. In shadow,
                # every direct inet/host Unix connection would be denied by the new namespace.
                local = '127.0.0.1' in line and 'htons(3128)' in line
                relay = 'sun_path="/run/egress.sock"' in line
                event['would_deny'] = not (local or relay)
                event['connected'] = '= 0' in line or 'EINPROGRESS' in line
            else:
                success = re.search(r'= \d+<([^>]+)>', line)
                attempted = re.search(r'"((?:[^"\\]|\\.)*)"', line)
                path = success[1] if success else attempted[1] if attempted else None
                if path and not path.startswith('/'):
                    parent = re.search(r'(?:AT_FDCWD|\d+)<([^>]+)>', line)
                    path = str(Path(parent[1] if parent else config['cwd']) / path)
                if path:
                    # lexical normalization; never resolve paths through the host namespace
                    import posixpath
                    path = posixpath.normpath(path)
                event.update(path=path, would_deny=path is None or not visible(path, config),
                             opened=success is not None)
            events.append(event)
    return sorted(events, key=lambda x: (float(x['time']), x['pid'])), complete


def seal(directory, config, run_id, mode, rc, complete, reason=None):
    directory = Path(directory)
    files = [p for p in directory.iterdir() if p.is_file() and p.name != 'receipt.json']
    receipt = dict(version=1, run_id=run_id, mode=mode, config_hash=digest(config),
                   launcher_complete=bool(complete), exit_code=rc, reason=reason,
                   files={p.name: sha(p) for p in sorted(files)})
    (directory / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def verify_commands(path):
    data = json.loads(Path(path).read_text())
    rows = data['commands']
    if data.get('version') != 1 or type(data.get('agent_failed')) is not bool or not isinstance(rows, list):
        raise ValueError('invalid command evidence')
    if any(not isinstance(r, dict) or type(r.get('exit_code')) is not int or
           r.get('status') not in ('completed', 'failed') for r in rows):
        raise ValueError('invalid command exit evidence')
    if data['agent_failed'] or (rows and not any(r['exit_code'] == 0 and r['status'] == 'completed' for r in rows)):
        raise ValueError('FAILED: Codex error or every shell command failed despite CLI exit 0')
    return data


def verify(directory, require_enforce=True):
    directory = Path(directory)
    receipt = json.loads((directory / 'receipt.json').read_text())
    config = json.loads((directory / 'config.json').read_text())
    if not receipt['launcher_complete'] or receipt['exit_code'] != 0:
        raise ValueError('launcher did not certify a complete successful run')
    if require_enforce and receipt['mode'] not in ('enforce', 'prove'):
        raise ValueError('shadow evidence cannot prove isolation')
    if digest(config) != receipt['config_hash']:
        raise ValueError('sandbox configuration hash differs')
    actual = {p.name for p in directory.iterdir() if p.is_file() and p.name != 'receipt.json'}
    if actual != set(receipt['files']):
        raise ValueError('evidence inventory differs')
    for name, expected in receipt['files'].items():
        if Path(name).name != name or sha(directory / name) != expected:
            raise ValueError('access log missing, truncated or modified: ' + name)
    events, complete = access_events(directory, config, receipt['mode'])
    if not complete:
        raise ValueError('syscall log is incomplete')
    if events != json.loads((directory / 'access.json').read_text()):
        raise ValueError('derived access log differs from raw syscalls')
    if receipt['mode'] != 'shadow':
        verify_commands(directory / 'commands.json')
        if any(e['would_deny'] and (e.get('opened') or e.get('connected')) for e in events):
            raise ValueError('actual access escaped the declared sandbox surface')
        proxy = [json.loads(s) for s in (directory / 'proxy.jsonl').read_text().splitlines()]
        if not proxy or proxy[0]['event'] != 'start' or proxy[-1]['event'] != 'complete' or not proxy[-1]['ok']:
            raise ValueError('proxy log is incomplete')
        for number, row in enumerate(proxy, 1):
            if row['seq'] != number or row['run_id'] != receipt['run_id'] or row['config_hash'] != receipt['config_hash']:
                raise ValueError('proxy log binding/sequence differs')
    return receipt
