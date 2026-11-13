#!/usr/bin/env python3
"""Install a doubly reviewed scope resolution without rewriting the pinned plan.

The input JSON holds proposal and reviews artifact references as consumed by
plan_scope_resolution. Replacement requires the exact previous record digest.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from plan_evidence import Provider
from plan_scope_resolution import apply_scopes


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--record',type=Path,required=True)
    ap.add_argument('--plan',type=Path,required=True)
    ap.add_argument('--state',type=Path,required=True)
    ap.add_argument('--repo',type=Path,required=True)
    ap.add_argument('--replace-digest')
    a=ap.parse_args()
    spec=importlib.util.spec_from_file_location('scope_plan_loader',Path(__file__).with_name('plan-next.py'))
    pn=importlib.util.module_from_spec(spec);spec.loader.exec_module(pn)
    plan=pn.load_plan(a.plan)
    problems=pn.executable_problems(plan,pn.DEF['receipt'])
    if problems:raise ValueError('; '.join(problems))
    raw=a.record.read_bytes();record=json.loads(raw)
    provider=Provider(plan,a.state,a.repo,merged=[],open_prs=[])
    provider.scope_proposals=lambda:[record]
    effective=apply_scopes(plan,provider)
    if effective.get('scope_resolution_problems'):raise ValueError(str(effective['scope_resolution_problems']))
    changed=[s for s in effective['slices'] if s.get('scope_resolution')]
    if len(changed)!=1:raise ValueError('one scope resolution required')
    directory=a.state/'plan-scopes';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(changed[0]['slice_id']+'.json')
    with (directory/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if path.is_symlink():raise ValueError('symlinked scope record')
        if path.exists():
            previous=path.read_bytes()
            if previous==raw:return 0
            if hashlib.sha256(previous).hexdigest()!=a.replace_digest:
                raise ValueError('replacement requires exact prior record digest')
        fd,tmp=tempfile.mkstemp(prefix='.scope-',dir=directory)
        try:
            with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
            os.replace(tmp,path)
            fd=os.open(directory,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    return 0


if __name__=='__main__':raise SystemExit(main())
