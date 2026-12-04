"""Retire only isolation refusals with sealed, currently verifiable proof."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from datetime import datetime, timezone
import fcntl
import io
import os
from pathlib import Path
import re

from isolation_audit import _read_path, load_json, read_artifact, sha, verify
from isolation_policy import digest

RUN = re.compile(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}')
ESCALATION_BYTES = 65536


def escalation_bytes(path):
    directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return read_artifact(directory_fd, path.name, ESCALATION_BYTES)
    finally:
        os.close(directory_fd)


def sealed_config(directory):
    """Failure receipts cannot pass verify(), but their binding must be intact."""
    receipt = load_json(directory/'receipt.json', dict, 'unbound isolation evidence', _read_path)
    config = load_json(directory/'config.json', dict, 'unbound isolation evidence', _read_path)
    if (directory.is_symlink() or receipt['run_id'] != directory.name or
            config.get('run_id') != directory.name or receipt.get('version') != 1 or
            receipt['mode'] not in ('enforce', 'prove') or
            receipt['config_hash'] != digest(config)):
        raise ValueError('unbound isolation evidence')
    files = receipt['files']
    actual = {p.name for p in directory.iterdir() if p.is_file() and p.name != 'receipt.json'}
    if set(files) != actual:
        raise ValueError('isolation evidence inventory differs')
    for name, expected in files.items():
        path = directory/name
        if Path(name).name != name or path.is_symlink() or sha(path) != expected:
            raise ValueError('isolation evidence seal differs')
    return receipt, config


def resolution(state, escalation):
    """No age-based forgiveness. A later position must bind the exact inputs.

    Position inputs include the slice, so their digest plus base, revision and
    agent is a stronger identity than a slice label. Task runs have no such
    durable identity and can only be resolved by re-verifying their own run.
    """
    run = escalation.name.removeprefix('ESCALATE-isolation-')
    if escalation.is_symlink() or not RUN.fullmatch(run):
        return None
    directory = state/'isolation'/run
    old, config = sealed_config(directory)
    note = escalation_bytes(escalation)
    try:
        verify(directory)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    else:
        return 'reverified', directory
    # The failed seal must explain this escalation, not an unrelated refusal.
    reason = old.get('reason')
    if not reason:
        return None
    text = note.decode('utf-8')
    if io.StringIO(text, newline=None).read() != (
            'Isolation failed closed; no unsandboxed retry.\n'+reason+'\n'):
        return None
    position = config.get('position')
    source = config.get('sources', {}).get('isolation_audit.py')
    current = sha(Path(__file__).with_name('isolation_audit.py'))
    if (config.get('profile') != 'position' or config.get('purpose','packet-position') != 'packet-position' or config.get('position_agent') not in ('Codex', 'Claude') or
            not isinstance(position, dict) or not re.fullmatch('[0-9a-f]{40}', position.get('base', '')) or
            not re.fullmatch('[0-9a-f]{64}', position.get('inputs_sha256', '')) or
            not isinstance(source, str) or not re.fullmatch('[0-9a-f]{64}', source) or source == current):
        return None
    for candidate in sorted(directory.parent.iterdir()):
        if (not RUN.fullmatch(candidate.name) or candidate.name[:16] <= run[:16] or
                candidate.is_symlink() or not candidate.is_dir()):
            continue
        try:
            later = load_json(candidate/'config.json', dict, 'unbound isolation evidence', _read_path)
            if (later.get('profile') != config['profile'] or later.get('purpose','packet-position') != 'packet-position' or
                    later.get('position_agent') != config['position_agent'] or
                    later.get('position') != position or
                    later.get('run_id') != candidate.name or
                    later.get('sources', {}).get('isolation_audit.py') != current):
                continue
            receipt = verify(candidate)  # sealed inventory, raw trace and proxy/command proof
            if receipt['run_id'] == candidate.name:
                return 'superseded', candidate
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None


def reconcile(state, now):
    """Called by the health tick; unknown/corrupt evidence always stays open."""
    state = Path(state)
    alerts = {}
    paths = [p for p in sorted(state.glob('ESCALATE-isolation-*'))
             if RUN.fullmatch(p.name.removeprefix('ESCALATE-isolation-'))]
    if not paths:
        return alerts
    with (state/'.isolation-escalations.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return alerts
        for path in paths:
            try:
                proof = resolution(state, path)
                if proof is None:
                    continue
                reason, evidence = proof
                stamp = datetime.fromtimestamp(now, timezone.utc).strftime('%Y%m%dT%H%M%SZ')
                handled = path.with_name(path.name+'.handled-'+reason+'-'+stamp)
                if handled.exists():
                    raise FileExistsError('handled receipt already exists: '+handled.name)
                # Log proof before renaming: an I/O failure must leave the alert open.
                with (state.parent/'baloot-log.txt').open('a') as log:
                    log.write(f'{stamp} [isolation-escalations] {path.name} '
                              f'handled-{reason} evidence={evidence}/receipt.json destination={handled.name}\n')
                path.rename(handled)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                alerts['isolation-escalation-proof'] = ('WARN',
                    f'isolation escalation kept open: {path.name}: {type(error).__name__}: {error}')
    return alerts
