"""Bounded command line transport for central PR claim leases."""
import fcntl
import json
import os
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from pr_lifecycle import InstallRecoveryRefused, recover_install_set

MAX_REQUEST = 64 * 1024
LOCK_TIMEOUT = 30.0


@contextmanager
def _mutex(state, *, monotonic=None, sleep=None):
    monotonic = monotonic or time.monotonic
    sleep = sleep or time.sleep
    path = Path(state) / '.claimlock.mutex'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('claim mutex busy')
        deadline = monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= deadline:
                    raise ValueError('claim mutex busy')
                sleep(0.05)
        try:
            recover_install_set(Path(state))
        except (InstallRecoveryRefused, ValueError, OSError) as exc:
            raise ValueError('state installation pending recovery') from exc
        yield
    finally:
        os.close(fd)


def _request(raw, operation):
    try:
        if len(raw) > MAX_REQUEST:
            raise ValueError
        obj = json.loads(raw.decode('utf-8'))
        if not isinstance(obj, dict):
            raise ValueError
        if 'time' in obj or '--now' in sys.argv:
            raise RuntimeError('client time refused')
        fields = {'holder'} | ({'token'} if operation != 'acquire' else set())
        if set(obj) != fields or (operation == 'acquire' and 'token' in obj):
            raise ValueError
        holder = obj['holder']
        if not isinstance(holder, dict) or set(holder) != {'host','pid','boot_id','start_time','claim_generation'}:
            raise ValueError
        if operation != 'acquire' and not isinstance(obj['token'], str):
            raise ValueError
        return obj
    except RuntimeError as exc:
        if str(exc) == 'client time refused':
            raise
        raise ValueError('lease request invalid') from exc
    except (ValueError, UnicodeDecodeError, RecursionError, TypeError) as exc:
        raise ValueError('lease request invalid') from exc


def dispatch(argv, module=None):
    if module is None:
        import claim_snapshot as module
    operation = argv[0] if argv else ''
    try:
        if '--now' in argv:
            raise ValueError('client time refused')
        if operation not in {'acquire','renew','validate','release'} or len(argv) != 3:
            raise ValueError('lease request invalid')
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        obj = _request(raw, operation)
        state, pr = argv[1:]
        with _mutex(state):
            fn = getattr(module, operation + '_locked')
            result = fn(state, pr, obj['holder']) if operation == 'acquire' else fn(state, pr, obj['holder'], obj['token'])
        sys.stdout.write(json.dumps(result, separators=(',', ':')) + '\n')
        return 0
    except RuntimeError as exc:
        message = str(exc)
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) and str(exc) in {
            'lease request invalid','client time refused','claim mutex busy','lease corrupt',
            'lease clock rolled back','lease expired','lease superseded','lease digest mismatch',
            'wrong holder','claim process identity is unavailable','decision inventory unavailable',
            'state installation pending recovery',
            'lease input invalid','lease input unreadable','lease recovery file too large',
            'lease recovery tree too large','lease already held'} else 'lease input invalid'
    print(message, file=sys.stderr)
    return 1
