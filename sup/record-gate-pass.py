#!/usr/bin/env python3
"""Archive one successful local-gate log and append its six-column record."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import csv
from datetime import datetime,timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import stat

MAX_GATE_LOG_BYTES = 16 * 1024 * 1024
MAX_GATE_MANIFEST_BYTES = 1024 * 1024


def _capture_regular_file(path,limit,refusal,missing=None):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError as e:
        raise ValueError(missing or refusal) from e
    except OSError as e:
        raise ValueError(refusal) from e
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(refusal)
        chunks=[];total=0
        while total <= limit:
            chunk=os.read(fd,min(65536,limit+1-total))
            if not chunk:break
            chunks.append(chunk);total+=len(chunk)
            if total>limit:
                raise ValueError(refusal+': limit exceeded')
        return b''.join(chunks)
    finally:
        os.close(fd)


def record(state,head,branch,log,mode,attempt_pr=None,exit_code=0,manifest=None):
    import re
    if not re.fullmatch('[0-9a-f]{40}',head) or not branch or mode not in ('heavy','light','post-merge-main'):
        raise ValueError('invalid gate record identity/mode')
    if mode=='post-merge-main' and branch!='main':raise ValueError('post-merge record must be on main')
    data=_capture_regular_file(log,MAX_GATE_LOG_BYTES,'bounded gate log capture refused')
    if not data:raise ValueError('empty gate log')
    evidence=None
    if exit_code==0:
        if manifest is None:manifest=Path(str(log)+'.manifest.json')
        raw=_capture_regular_file(manifest,MAX_GATE_MANIFEST_BYTES,
            'bounded gate manifest capture refused','executing gate manifest required')
        from gate_manifest import validate
        try:
            evidence=json.loads(raw)
            validate(evidence,head=head,mode=mode,log=data)
        except RecursionError as e:
            raise ValueError('invalid executing gate manifest nesting') from e
    digest=hashlib.sha256(data).hexdigest();root=Path(state);archives=root/'gate-logs';archives.mkdir(parents=True,exist_ok=True)
    archive=archives/(digest+'.log')
    with (root/'.gate-record.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if archive.exists():
            if archive.is_symlink() or archive.read_bytes()!=data:raise ValueError('existing archive differs')
        else:
            fd,tmp=tempfile.mkstemp(dir=archives,prefix='.gate-')
            try:
                with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
                os.link(tmp,archive)
            finally:os.unlink(tmp)
        if attempt_pr is not None:
            if mode!='post-merge-main' or branch!='main' or attempt_pr<1:raise ValueError('invalid postmerge attempt')
            path=root/f'postmerge-heavy-{attempt_pr}.attempt.json'
            fd,tmp=tempfile.mkstemp(dir=root,prefix='.attempt-')
            try:
                with os.fdopen(fd,'w') as f:
                    json.dump(dict(pr=attempt_pr,head=head,ran=True,exit_code=exit_code,archive=str(archive),sha256=digest),f)
                    f.flush();os.fsync(f.fileno())
                os.replace(tmp,path)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        if exit_code!=0:return digest
        receipt=archive.with_suffix('.manifest.json')
        encoded=json.dumps(evidence,sort_keys=True)+'\n'
        if receipt.exists() and (receipt.is_symlink() or receipt.read_text()!=encoded):raise ValueError('existing gate manifest differs')
        if not receipt.exists():
            with receipt.open('x') as stream:stream.write(encoded);stream.flush();os.fsync(stream.fileno())
        out=io.StringIO();csv.writer(out,delimiter='\t',lineterminator='\n').writerow([
            datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),head,branch,digest,mode,str(archive)])
        with (root/'heavy-gate-pass.tsv').open('a') as f:f.write(out.getvalue());f.flush();os.fsync(f.fileno())
    return digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--state',required=True)
    p.add_argument('--head',required=True);p.add_argument('--branch',required=True);p.add_argument('--log',required=True)
    p.add_argument('--mode',choices=['heavy','light','post-merge-main'],required=True)
    p.add_argument('--manifest');p.add_argument('--attempt-pr',type=int);p.add_argument('--exit-code',type=int,default=0);a=p.parse_args()
    try:print(record(a.state,a.head,a.branch,a.log,a.mode,a.attempt_pr,a.exit_code,a.manifest));return 0
    except (OSError,ValueError) as e:print(str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
