#!/usr/bin/env python3
"""Set the admitted plan token in the body, refuse wrong-task title/body tokens."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import os
from pathlib import Path
import tempfile


def ensure(code,title_path,body_path,ids):
    if code not in ids:raise ValueError('unknown admitted plan code')
    title=Path(title_path).read_text();body=Path(body_path).read_text()
    if '('+code+')' not in title:raise ValueError('title does not identify admitted plan slice')
    if any(s!=code and '('+s+')' in title+'\n'+body for s in ids):raise ValueError('another plan slice token in title/body')
    if '('+code+')' not in body:
        path=Path(body_path);fd,tmp=tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd,'w') as f:f.write('TASK_CODE: ('+code+')\n\n'+body);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)


def main():
    import sys
    if sys.argv[1:2]==['--agreement-dispatch']:
        from plan_next_parts.binding_cli import main as binding_main
        return binding_main(sys.argv[2:])
    p=argparse.ArgumentParser();p.add_argument('code');p.add_argument('title');p.add_argument('body')
    p.add_argument('--plan',default='/home/khalid/work/codex-tasks/master-plan.json')
    p.add_argument('--state',default='/home/khalid/work/baloot-autopilot3/baloot-state')
    p.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    p.add_argument('--completions',default='/home/khalid/work/codex-tasks/plan-completions.tsv');a=p.parse_args()
    from plan_overlays import load_effective
    plan=load_effective(a.plan,a.state,a.repo,a.completions)
    ensure(a.code,a.title,a.body,{s['slice_id'] for s in plan['slices']})


if __name__=='__main__':main()
