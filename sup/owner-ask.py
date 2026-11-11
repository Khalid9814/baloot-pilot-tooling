#!/usr/bin/env python3
"""Supervisor question outbox. No approvals, owner ledger or repository writes.

The ruleset operation itself is owner-only. This tool just reserves the merge
pause and records the exact ready question. It runs as part of the watchdog.
"""
import json
from pathlib import Path
import subprocess
import sys
import time
from merge_slot import collect, ready, ruleset_execution, SUP
from owner_requests import Requests


def main():
    plan=Path('/home/khalid/work/codex-tasks/master-plan.json')
    if not plan.exists():
        return subprocess.call(['bash',str(SUP/'github-ask.sh')])
    state=SUP.parent/'baloot-state';repo='/home/khalid/work/baloot-platform'
    try:
        rows=collect(repo,state);q=Requests(state,time.time());execution=ruleset_execution(state,repo)
        q.decision(rows,execution)
        candidates=[]
        for row in rows:
            if row.get('task_code')=='CI-READY-2-P1B3B' and not execution and row.get('ruleset_ready') and ready(row):
                candidates.append((0,row,'OWN-RULESET-PRE'))
            elif row.get('owner_merge') and ready(row):
                candidates.append((1,row,'MERGE-APPROVAL'))
        for _,row,kind in sorted(candidates,key=lambda x:(x[0],x[1]['number'])):
            try:q.reserve(row,kind,rows,execution)
            except ValueError:continue
            pr,head=row['number'],row['head']
            question=(f'تدمج #{pr} head={head[:12]} بنفسك؟' if kind=='MERGE-APPROVAL' else
                      f'OWN-RULESET-PRE: تضيف classifier بجانب game-protocol-contract-index قبل دمج #{pr} head={head[:12]}؟')
            block=f'\n## {kind} ready request — #{pr}\n- Head: {head}\n- Question: «{question}»\n- Pause: 12 hours maximum; only the supervisor records the owner answer.\n'
            with (plan.parent/'owner-morning-requests.md').open('a') as f:f.write(block)
            # This existing local supervisor wake is part of the pilot workflow.
            subprocess.run(['systemd-run','--user','--collect','--quiet','bash',str(SUP/'wake-supervisor.sh'),
                            f'ownerask-{pr}-{head[:12]}',block],check=False,capture_output=True)
            return 0
        return subprocess.call(['bash',str(SUP/'github-ask.sh')])
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
        print('owner ask refused: '+str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
