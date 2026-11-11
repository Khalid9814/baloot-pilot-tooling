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


def askable(row, kind='GITHUB-APPROVAL'):
    return (ready(row) and ((kind=='MERGE-APPROVAL' and row.get('owner_merge') is True) or
            (kind=='GITHUB-APPROVAL' and row.get('github') is True and not row.get('owner_merge'))))


def ordered(rows):
    eligible=[r for r in rows if r.get('prepared') and not r.get('held') and not r.get('owner_merge') and
              (not r.get('github') or (r.get('approved') is True and ready(r)))]
    return sorted(eligible,key=lambda r:(not (r.get('github') and r.get('approved') and ready(r)),
                                        not r.get('priority'),not r.get('first'),r['number']))


def required_green(check_text, required):
    rows=list(csv.reader(io.StringIO(check_text),delimiter='\t',strict=True))
    if not rows or not required or any(len(r)<3 for r in rows):
        return False
    if any(r[1]!='completed' or r[2] not in ('success','neutral','skipped') for r in rows):
        return False
    return all(any((r[0]==name or r[0].endswith(' / '+name)) and r[2]=='success' for r in rows) for name in required)


def review_reference(comment,pr):
    from plan_records import utc
    cid=comment.get('id');url=comment.get('html_url');stamp=comment.get('updated_at')
    if (type(cid)!=int or cid<=0 or url!=f'https://github.com/{REPO}/issues/{pr}#issuecomment-{cid}' or
        comment.get('issue_url')!=f'https://api.github.com/repos/{REPO}/issues/{pr}' or not comment.get('user',{}).get('login')):
        raise ValueError('review comment metadata missing or mismatched')
    utc(stamp)
    return url,cid,stamp


def review_verdict(comments,head,pr):
    if not isinstance(comments,list):return ('none','')
    found=[]
    for c in comments:
        # Only fetched GitHub metadata and a full exact-head verdict count. The
        # account can still impersonate a reviewer: signing is owner-deferred.
        verdicts=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',c.get('body',''),re.M)
        if not verdicts:continue
        url,cid,stamp=review_reference(c,pr)
        found.append((stamp,cid,'PASS' if verdicts[-1]=='PASS' else 'CHANGES',url))
    if not found:return ('none','')
    last=max(found)
    return last[2],last[3]


def review_pass(state, pr, head, comments, collector_text=None):
    if collector_text is None:
        if not (Path(state)/'sup-reviewed').is_file():return False
        collector_text=(Path(state)/'sup-reviewed').read_text()
    verdict,url=review_verdict(comments,head,pr)
    if verdict!='PASS':return False
    c=next(c for c in comments if c.get('html_url')==url)
    reference=[str(x) for x in review_reference(c,pr)]
    # Legacy exact-head collector rows remain usable with fresh GitHub metadata;
    # newly marked rows pin all three source fields and edits require re-marking.
    return any(len(r)>=3 and r[:2]==[str(pr),head] and (len(r)==3 or r[3:]==reference)
               for line in collector_text.splitlines() for r in [line.split()])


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
            row['ruleset_ready']=required_green(text,['classifier','game-protocol-contract-index'])
            comments=[c for page in json.loads(run(['gh','api',f'repos/{REPO}/issues/{p["number"]}/comments?per_page=100','--paginate','--slurp'])) for c in page]
            row['review_pass']=review_pass(state,p['number'],row['head'],comments)
            if row['github'] and not row['owner_merge']:
                diff=git(repo,'diff','--no-ext-diff','--no-textconv','--full-index','origin/main...'+row['head'],'--','.github')
                row['diff']=hashlib.sha256(diff.encode()).hexdigest()
                row['approved']=github_approval(state,p['number'],row['head'],row['diff'])
        rows.append(row)
    return rows


def ruleset_execution(state,repo,plan=None):
    plan=Path(plan or os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    from enforce_plan import load
    if load(plan,state) is None:return None
    from plan_completion import live_completion
    engine=live_completion(plan,state,repo)
    from owner_requests import Requests
    return Requests(state,time.time()).valid_execution(engine.ruleset_execution())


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
            execution=requests.current_execution(rows,ruleset_execution(a.state,a.repo))
            if row.get('task_code')=='CI-READY-2-P1B3B' and a.kind=='GITHUB-APPROVAL' and (not execution or execution.get('head')!=row['head']):
                raise ValueError('B3B ruleset execution for this head is required before github approval request')
            requests.reserve(row,a.kind,rows,execution,recollect=lambda:(collect(a.repo,a.state),ruleset_execution(a.state,a.repo)))
            return 0
        execution=requests.current_execution(rows,ruleset_execution(a.state,a.repo))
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
        (Path(a.state)/'owner-merge-priority').write_text(str(decision['next'] or (priority['number'] if priority else ''))+'\n')
        print(' '.join(str(r['number']) for r in result))
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        print('merge-slot refused: '+str(error),file=sys.stderr)
        return 1


if __name__=='__main__': sys.exit(main())
