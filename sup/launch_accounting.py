"""Distinguish launcher failures from task failures in one appended log segment.

Enforce/prove consume CLI stdout: only launcher receipts are authoritative there.
Shadow/off retain Codex's session banner, including when tracing is unavailable.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
from pathlib import Path
import re
import sys

MAX_LOG_BYTES = 8 * 1024 * 1024


def _read_segment(path, offset):
    """Return a complete bounded log suffix, or None when it is unavailable."""
    with Path(path).open('rb') as stream:
        stream.seek(offset)
        data = stream.read(MAX_LOG_BYTES + 1)
    if len(data) > MAX_LOG_BYTES or (data and not data.endswith(b'\n')):
        return None
    return data.decode(errors='replace')


def session_ran(path, offset, code):
    """Check only this invocation; enforce/prove retain a run-bound receipt."""
    try:
        text = _read_segment(path, offset)
        if text is None:
            return False
        runs = re.findall(r'^ISOLATION mode=(shadow|enforce|prove) run=(\S+) evidence=(\S+)$', text, re.M)
        if runs and runs[0][0] in ('enforce', 'prove'):
            mode, run, directory = runs[0]
            from isolation_audit import _read_path
            data = _read_path(Path(directory) / 'receipt.json')
            receipt = json.loads(data.decode('utf-8'))
            return (receipt.get('mode') == mode and receipt.get('run_id') == run and
                    receipt.get('launcher_complete') is True and receipt.get('exit_code') == code)
        return re.search(r'^session id: \S+', text, re.M) is not None
    except (OSError, ValueError, TypeError):
        return False


def launch_failed(path, offset, code):
    if code == 0:
        return False
    try:
        text = _read_segment(path, offset)
        if text is None:
            return True
        runs = re.findall(r'^ISOLATION mode=(shadow|enforce|prove) run=(\S+) evidence=(\S+)$', text, re.M)
        if runs and runs[0][0] in ('enforce', 'prove'):
            mode, run, directory = runs[0]
            from isolation_audit import _read_path
            data = _read_path(Path(directory) / 'receipt.json')
            receipt = json.loads(data.decode('utf-8'))
            return not (receipt.get('mode') == mode and receipt.get('run_id') == run and
                        receipt.get('launcher_complete') is True and receipt.get('exit_code') == code)
        return re.search(r'^session id: \S+',text,re.M) is None
    except (OSError, ValueError, TypeError):
        return True

if __name__=='__main__':
    if sys.argv[1] == '--session-ran':
        sys.exit(0 if session_ran(sys.argv[2], int(sys.argv[3]), int(sys.argv[4])) else 1)
    sys.exit(0 if launch_failed(sys.argv[1],int(sys.argv[2]),int(sys.argv[3])) else 1)
