#!/usr/bin/env python3
"""Supervisor question outbox. No approvals, owner ledger or repository writes.

The ruleset operation itself is owner-only. This tool just reserves the merge
pause and records the exact ready question. It runs as part of the watchdog.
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
import json
from pathlib import Path
import subprocess
import sys
import time
from merge_slot import collect, ready, ruleset_execution, SUP
from owner_requests import Requests,publish_question


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--plan',default='/home/khalid/work/codex-tasks/master-plan.json')
    ap.add_argument('--state',default=str(SUP.parent/'baloot-state'))
    ap.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    ap.add_argument('--outbox',default='/home/khalid/work/codex-tasks/owner-morning-requests.md')
    a=ap.parse_args();plan=Path(a.plan);state=Path(a.state);repo=a.repo
    try:
        from enforce_plan import load
        installed=load(plan,state)
        rows=collect(repo,state);q=Requests(state,time.time())
        execution=ruleset_execution(state,repo,plan) if installed is not None else None
        execution=q.current_execution(rows,execution)
        candidates=[]
        for row in rows:
            if installed is not None and row.get('task_code')=='CI-READY-2-P1B3B' and not execution and row.get('ruleset_ready') and ready(row):
                candidates.append((0,row,'OWN-RULESET-PRE'))
            elif row.get('owner_merge') and ready(row):
                candidates.append((1,row,'MERGE-APPROVAL'))
        for _,row,kind in sorted(candidates,key=lambda x:(x[0],x[1]['number'])):
            pr,head=row['number'],row['head']
            question=(f'تدمج #{pr} head={head[:12]}؟' if kind=='MERGE-APPROVAL' else
                      f'OWN-RULESET-PRE: تضيف classifier بجانب game-protocol-contract-index قبل دمج #{pr} head={head[:12]}؟')
            block=f'\n## {kind} ready request — #{pr}\n- Head: {head}\n- Question: «{question}»\n- Pause: 12 hours maximum; only the supervisor records the owner answer.\n'
            try:
                q.reserve(row,kind,rows,execution,
                    recollect=lambda:(collect(repo,state),ruleset_execution(state,repo,plan) if installed is not None else None),
                    revalidate=lambda:collect(repo,state,pr)[0],
                    publish=lambda request:publish_question(a.outbox,block,f'ownerask-{pr}-{head[:12]}',
                        ['systemd-run','--user','--collect','--quiet','/usr/bin/python3','-B',
                         '/home/khalid/work/baloot-autopilot3/sup/run-landed.py','sup/wake-supervisor.sh'],state=state))
            except ValueError as e:
                print('owner ask deferred: '+str(e),file=sys.stderr);continue
            return 0
        return 0  # github-ask is an independent watchdog step
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
        print('owner ask refused: '+str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
