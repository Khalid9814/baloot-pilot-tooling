"""Existing claim/queue readers shared by the chooser."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import json
import os
import errno
import stat
import tempfile

from packet_scope import parse_expected

MAX_QUEUE_PACKET_BYTES = 1048576
QUEUE_PACKET_OPEN_ERROR = 'queue packet could not be opened safely'


def packet_text(path):
    return path.read_bytes().decode('utf-8', errors='surrogateescape')


def queue_packet_bytes(path):
    from repair_lifecycle.records import read
    return read(path, MAX_QUEUE_PACKET_BYTES)


def _queue_read_failure_reason(path):
    try:
        info = os.lstat(path)
    except (FileNotFoundError, OSError) as error:
        return None if isinstance(error, FileNotFoundError) else QUEUE_PACKET_OPEN_ERROR
    if stat.S_ISLNK(info.st_mode):
        return 'symlinked queue packet'
    if not stat.S_ISREG(info.st_mode):
        return 'queue packet is not a regular file'
    if info.st_size > MAX_QUEUE_PACKET_BYTES:
        return 'queue packet exceeds 1048576 bytes'
    return 'queue packet changed during read'


def publish_alert(state, alert, row):
    data = json.dumps(row, sort_keys=True, indent=2)+'\n'
    if not alert.is_file() or alert.read_text() != data:
        with tempfile.NamedTemporaryFile(mode='w', dir=state, prefix='.queue-alert-', delete=False) as f:
            try:
                f.write(data); f.flush(); os.fsync(f.fileno()); os.replace(f.name, alert)
            finally:
                from pathlib import Path
                Path(f.name).unlink(missing_ok=True)


def queue_scope(state, path, text):
    """Logical quarantine: preserve the packet, exclude it from runnable scope.

    Every queue admission reader calls this. A malformed reservation cannot
    reserve the entire repository or launch a writer. Diagnostics retain bytes
    and identity until an operator repairs the packet; valid scopes never drop.
    """
    # Runtime state may be reached through the landed alias or its host path.
    # Resolve the parent only, preserving the packet's own custody identity.
    state = state.resolve()
    path = path.parent.resolve()/path.name
    relative = str(path.relative_to(state)) if path.is_relative_to(state) else str(path)
    alert = state/('ALERTS-queue-packet-'+hashlib.sha256(relative.encode()).hexdigest()+'.json')
    packet_hash = hashlib.sha256(text.encode(errors='surrogateescape')).hexdigest()
    paths, bad = parse_expected(text.splitlines())
    if any('\udc80' <= c <= '\udcff' for c in text):
        paths, bad = None, ['packet is not valid UTF-8']
    try:
        if alert.is_symlink(): raise ValueError('symlinked queue quarantine alert')
        if paths and not bad:
            if alert.is_file():
                old = json.loads(alert.read_text())
                publish_alert(state, alert, dict(old, status='RESOLVED', replacement_sha256=packet_hash))
            return paths, None
    except (OSError, ValueError, KeyError, TypeError) as error:
        bad = [str(error)]
    row = dict(status='QUARANTINED', packet=relative,
               packet_sha256=packet_hash, packet_text=text,
               reason='; '.join(bad or ['EXPECTED_FILES empty']),
               remedy='Publish an exact authorized EXPECTED_FILES scope and rerun packet dry-run; this packet cannot run.')
    archive = state/'queue-quarantine'
    evidence = archive/(alert.stem+'-'+packet_hash+'.json')
    try:
        if archive.is_symlink() or evidence.is_symlink(): raise ValueError('symlinked queue quarantine archive')
        archive.mkdir(exist_ok=True)
        row['evidence'] = str(evidence.relative_to(state))
        publish_alert(archive, evidence, row)
        if alert.is_symlink(): raise ValueError('symlinked queue quarantine alert')
        publish_alert(state, alert, row)
    except (OSError, ValueError) as error:
        row['diagnostic_error'] = str(error)
        if not alert.is_symlink():
            try: publish_alert(state, alert, row)
            except (OSError, ValueError): pass  # The chooser report still exposes this packet.
    return None, {key:value for key,value in row.items() if key != 'packet_text'}


def queue_inventory(state):
    valid, quarantined = [], []
    reconcile_alerts(state)
    state = state.resolve()
    roots = (state/'priority-queue', state/'dedicated-queue')
    unsafe_roots = {root for root in roots if root.is_symlink()}
    for root in unsafe_roots:
        problem = _queue_io_alert(state, root, 'symlinked queue root')
        if problem:
            quarantined.append(problem)
    candidates = [p for p in queue_files(state)
                  if not any(p == root or root in p.parents for root in unsafe_roots)]
    for path in candidates:
        try:
            raw = queue_packet_bytes(path)
        except FileNotFoundError:
            continue
        except ValueError:
            reason = _queue_read_failure_reason(path)
            if reason is None:
                continue
            problem = _queue_io_alert(state, path, reason)
            if problem:
                quarantined.append(problem)
            continue
        except OSError as error:
            reason = 'symlinked queue packet' if error.errno in (errno.ELOOP, errno.ENXIO) else QUEUE_PACKET_OPEN_ERROR
            problem = _queue_io_alert(state, path, reason)
            if problem:
                quarantined.append(problem)
            continue
        if raw is None:
            continue
        text = raw.decode('utf-8', errors='surrogateescape')
        paths, problem = queue_scope(state, path, text)
        if problem:
            quarantined.append(problem)
        else:
            valid.append((path, text, paths))
    return valid, quarantined


def _queue_io_alert(state, path, reason):
    relative = str(path.relative_to(state))
    alert = state/('ALERTS-queue-packet-'+hashlib.sha256(relative.encode()).hexdigest()+'.json')
    remedy = ('Replace it with a real directory.' if path.name in ('priority-queue', 'dedicated-queue')
              else 'Replace this entry with a regular queue packet.')
    row = dict(status='QUARANTINED', packet=relative, reason=reason,
               remedy=remedy)
    try:
        if alert.is_symlink(): raise ValueError('symlinked queue quarantine alert')
        publish_alert(state, alert, row)
    except (OSError, ValueError):
        pass
    return row


def alert_packet_present(state, row):
    # Gate callers also admit direct/retry packets outside queue_files(). Keep
    # their diagnostics while those exact locations exist, including quarantine
    # of a symlink. Removal still retires the diagnostic.
    path=state/row['packet']
    return os.path.lexists(path)


def reconcile_alerts(state):
    """Repair/removal/move retires the old queue location's diagnostic."""
    for path in state.glob('ALERTS-queue-packet-*.json'):
        try:
            if path.is_symlink(): continue
            row = json.loads(path.read_text())
            if not isinstance(row, dict): raise ValueError('invalid quarantine record')
            packet = row.get('packet')
            packet_path = state/packet if isinstance(packet, str) else None
            root_repaired = bool(packet in ('priority-queue', 'dedicated-queue') and packet_path and
                                 not packet_path.is_symlink() and
                                 stat.S_ISDIR(packet_path.lstat().st_mode))
            if row['status'] == 'QUARANTINED' and root_repaired:
                publish_alert(state, path, dict(row, status='RESOLVED', resolution='queue root replaced with safe directory'))
            elif row['status'] == 'QUARANTINED' and not alert_packet_present(state, row):
                publish_alert(state, path, dict(row, status='RESOLVED', resolution='packet left queue location'))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # A broken diagnostic cannot stop unrelated selection.


def quarantine_alerts(state):
    alerts = {}
    for path in state.glob('ALERTS-queue-packet-*.json'):
        try:
            if path.is_symlink(): raise ValueError('symlinked quarantine record')
            row = json.loads(path.read_text())
            if row['status'] not in ('QUARANTINED','RESOLVED'): raise ValueError('invalid quarantine status')
            if row['status'] == 'QUARANTINED' and alert_packet_present(state, row):
                alerts[path.stem] = ('WARN', row['packet']+': '+row['reason']+'; '+row['remedy'])
        except (OSError, ValueError, KeyError, TypeError):
            alerts[path.stem] = ('WARN', 'unreadable queue quarantine: '+path.name)
    return alerts


def read_texts(paths):
    out = []
    for p in paths:
        try:
            out.append((p, packet_text(p), p.stat().st_mtime))
        except FileNotFoundError:
            continue  # vanished between listing and reading (claim released)
    return out


def claim_files(state):
    fs = sorted((state / 'claims').glob('*')) if (state / 'claims').is_dir() else []
    return sorted((state/'task-leases').glob('*.md')) + [f for f in fs if f.is_file()] + sorted(state.glob('priority-task.inflight-*.md')) + \
        [f for f in [state / 'priority-task.md'] if f.is_file()]


def queue_files(state):
    fs = []
    for q in ('priority-queue', 'dedicated-queue'):
        if (state / q).is_dir():
            fs += sorted((state / q).glob('*.md'))
    return fs + sorted(state.glob('priority-task.inflight-*.md')) + [f for f in [state / 'priority-task.md'] if f.is_file()]
