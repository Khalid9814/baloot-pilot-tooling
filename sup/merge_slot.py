"""Single merge-slot ordering and owner-request readiness (cases s/u/z).

Read-only collection is separate from the pure scheduler. Readiness is computed
from Git ancestry, current-head CI and the independent exact-head review. A local
approval marker alone is never enough. Only the supervisor records owner answers.
"""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from merge_enforcement import candidate, github_approval, git, owner_merge, run, SUP

REPO='Khalid9814/baloot-platform'


def ready(row):
    return (row.get('up_to_date') is True and row.get('green') is True and
            row.get('review_pass') is True and row.get('state','OPEN') == 'OPEN')


def slot_ready(row):
    # Lesson 325: entry into the merge slot (before Ready). 'no_red' = every completed check is success/neutral/skipped.
    return (row.get('up_to_date') is True and row.get('no_red') is True and
            row.get('review_pass') is True and row.get('state','OPEN') == 'OPEN')


def askable(row, kind='GITHUB-APPROVAL'):
    return (ready(row) and ((kind=='MERGE-APPROVAL' and row.get('owner_merge') is True) or
            (kind=='GITHUB-APPROVAL' and row.get('github') is True and not row.get('owner_merge'))))


def ordered(rows):
    # Lesson 325: required contexts run only after the merge slot marks a draft Ready (AGENTS final-head ordering), so demanding
    # 'green' before the slot deadlocked every .github PR (#1727 approved+PASS, slot idle). Slot entry needs up to date, review
    # PASS, the exact owner approval and NO failed check; the full required-green gate stays in the slot after Ready (mergegate).
    eligible=[r for r in rows if r.get('prepared') and not r.get('held') and not r.get('owner_merge') and
              (not r.get('github') or (r.get('approved') is True and slot_ready(r)))]
    return sorted(eligible,key=lambda r:(not (r.get('github') and r.get('approved') and slot_ready(r)),
                                        not r.get('priority'),not r.get('first'),r['number']))


def required_green(check_text, required):
    rows=list(csv.reader(io.StringIO(check_text),delimiter='\t',strict=True))
    if not rows or not required or any(len(r)<3 for r in rows):
        return False
    if any(r[1]!='completed' or r[2] not in ('success','neutral','skipped') for r in rows):
        return False
    return all(any((r[0]==name or r[0].endswith(' / '+name)) and r[2]=='success' for r in rows) for name in required)


def review_pass(state, pr, head, text, collector_text=None):
    if collector_text is None:
        if not (Path(state)/'sup-reviewed').is_file():return False
        collector_text=(Path(state)/'sup-reviewed').read_text()
    recorded=any(len(r)>=2 and r[:2]==[str(pr),head] for r in collector_text.splitlines()
                 for r in [r.split()])
    verdicts=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',text,re.M)
    return recorded and bool(verdicts) and verdicts[-1]=='PASS'


def collect(repo, state):
    import hashlib
    raw=json.loads(run(['gh','pr','list','-R',REPO,'--state','open','--limit','200','--json',
                        'number,title,headRefOid,headRefName,files,labels']))
    if len(raw)>=200:
        raise ValueError('incomplete open PR list')
    required=json.loads(run(['gh','api',f'repos/{REPO}/rules/branches/main','--jq',
        '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique']))
    if not isinstance(required,list) or not required or not all(isinstance(x,str) for x in required):
        raise ValueError('required contexts unreadable')
    rows=[]
    for p in raw:
        labels={l['name'] for l in p['labels']}; paths=[f['path'] for f in p['files']]
        if len(paths)>=100:
            raise ValueError('incomplete candidate paths')
        row=dict(number=p['number'],head=p['headRefOid'],title=p['title'],branch=p['headRefName'],
                 task_code='CI-READY-2-P1B3B' if '(CI-READY-2-P1B3B)' in p['title'] else '',
                 github=any(f.startswith('.github/') for f in paths),owner_merge=owner_merge(paths),
                 prepared='autopilot:prepared' in labels,held=bool(labels & {'autopilot:hold','autopilot:needs-fix','autopilot:preparing'}),
                 priority='autopilot:priority' in labels,first='autopilot:first' in labels,state='OPEN',
                 up_to_date=False,green=False,review_pass=False,approved=False)
        if row['github'] or row['owner_merge']:
            # No product checkout or worktree modification: fetch objects/refs only.
            git(repo,'fetch','-q','origin','main',f'pull/{p["number"]}/head:refs/remotes/pr/{p["number"]}')
            if git(repo,'rev-parse',f'pr/{p["number"]}').strip()!=row['head']:
                raise ValueError('head changed during owner-readiness collection')
            check=subprocess.run(['git','-C',str(repo),'merge-base','--is-ancestor','origin/main',row['head']],capture_output=True)
            if check.returncode not in (0,1):
                raise ValueError('ancestry unreadable')
            row['up_to_date']=check.returncode==0
            text=run(['bash',os.environ.get('GA_CHECKS_JUDGE',str(SUP/'checks-judge.sh')),row['head']])
            row['green']=required_green(text,required)
            _rows=list(csv.reader(io.StringIO(text),delimiter='\t',strict=True))
            row['no_red']=bool(_rows) and all(len(r)>=3 and not (r[1]=='completed' and r[2] not in ('success','neutral','skipped')) for r in _rows)
            row['ruleset_ready']=required_green(text,['classifier','game-protocol-contract-index'])
            comments=run(['gh','api',f'repos/{REPO}/issues/{p["number"]}/comments?per_page=100','--paginate','--jq','.[].body'])
            row['review_pass']=review_pass(state,p['number'],row['head'],comments)
            if row['github'] and not row['owner_merge']:
                diff=git(repo,'diff','--no-ext-diff','--no-textconv','--full-index','origin/main...'+row['head'],'--','.github')
                row['diff']=hashlib.sha256(diff.encode()).hexdigest()
                row['approved']=github_approval(state,p['number'],row['head'],row['diff'])
        rows.append(row)
    return rows


def ruleset_execution(state,repo):
    plan=Path('/home/khalid/work/codex-tasks/master-plan.json')
    if not plan.exists():return None
    from plan_completion import live_completion
    engine=live_completion(plan,state,repo)
    return engine.ruleset_execution()


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('command',choices=['order','owner-paths','guard','reserve'])
    p.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    p.add_argument('--state',default=str(SUP.parent/'baloot-state'))
    p.add_argument('--head');p.add_argument('--pr',type=int);p.add_argument('--kind',default='GITHUB-APPROVAL')
    a=p.parse_args(argv)
    try:
        if a.command=='owner-paths':
            return 1 if owner_merge(git(a.repo,'diff','--no-ext-diff','--no-textconv','--name-only','origin/main...'+a.head).splitlines()) else 0
        rows=collect(a.repo,a.state)
        # Filled before stdout is published; callers fail closed on non-zero.
        from owner_requests import Requests
        requests=Requests(a.state,time.time())
        if a.command=='reserve':
            row=next((r for r in rows if r['number']==a.pr and r['head']==a.head),None)
            if row is None:raise ValueError('request head changed')
            execution=ruleset_execution(a.state,a.repo)
            if row.get('task_code')=='CI-READY-2-P1B3B' and a.kind=='GITHUB-APPROVAL' and (not execution or execution.get('head')!=row['head']):
                raise ValueError('B3B ruleset execution for this head is required before github approval request')
            requests.reserve(row,a.kind,rows,execution)
            return 0
        execution=ruleset_execution(a.state,a.repo)
        decision=requests.decision(rows,execution)
        if decision['pause']:
            if a.command=='guard':return 13
            print('');return 0
        result=ordered(rows)
        if decision['next']:
            result=sorted(result,key=lambda r:r['number']!=decision['next'])
        priority=next((r for r in result if r.get('github') and r.get('approved') and ready(r)),None)
        if a.command=='guard':
            return 12 if ((decision['next'] and decision['next']!=a.pr) or (not decision['next'] and priority and priority['number']!=a.pr)) else 0
        (Path(a.state)/'owner-merge-priority').write_text(str(priority['number'])+'\n' if priority else '')
        print(' '.join(str(r['number']) for r in result))
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        print('merge-slot refused: '+str(error),file=sys.stderr)
        return 1


if __name__=='__main__': sys.exit(main())
