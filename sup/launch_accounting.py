"""Distinguish launcher failures from task failures in one appended log segment.

Enforce/prove consume CLI stdout: only launcher receipts are authoritative there.
Shadow/off retain Codex's session banner, including when tracing is unavailable.
"""
import json
from pathlib import Path
import re
import sys


def launch_failed(path, offset, code):
    if code == 0:
        return False
    try:
        with Path(path).open('rb') as stream:
            stream.seek(offset)
            text=stream.read().decode(errors='replace')
        runs=re.findall(r'^ISOLATION mode=(shadow|enforce|prove) run=(\S+) evidence=(\S+)$',text,re.M)
        if runs and runs[0][0] in ('enforce','prove'):
            mode,run,directory=runs[0]
            receipt=json.loads((Path(directory)/'receipt.json').read_text())
            return not (receipt.get('mode')==mode and receipt.get('run_id')==run and
                        receipt.get('launcher_complete') is True and receipt.get('exit_code')==code)
        return re.search(r'^session id: \S+',text,re.M) is None
    except (OSError,ValueError,TypeError):
        return True

if __name__=='__main__':
    sys.exit(0 if launch_failed(sys.argv[1],int(sys.argv[2]),int(sys.argv[3])) else 1)
