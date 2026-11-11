#!/usr/bin/env python3
"""Set the admitted plan token in the body, refuse wrong-task title/body tokens."""
import argparse
import json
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
    p=argparse.ArgumentParser();p.add_argument('code');p.add_argument('title');p.add_argument('body')
    p.add_argument('--plan',default='/home/khalid/work/codex-tasks/master-plan.json');a=p.parse_args()
    plan=json.loads(Path(a.plan).read_text());ensure(a.code,a.title,a.body,{s['slice_id'] for s in plan['slices']})


if __name__=='__main__':main()
