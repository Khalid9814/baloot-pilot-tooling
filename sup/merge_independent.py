"""Plan-independent observation and current-head merge completion."""
import importlib.util
import json
from pathlib import Path
import re
import sys
from merge_enforcement import SUP,git,run,candidate

REPO='Khalid9814/baloot-platform'


def observe(repo,state):
    root=Path(state);root.mkdir(parents=True,exist_ok=True)
    git(repo,'fetch','-q','origin','main')
    raw=run(['gh','api',f'repos/{REPO}/pulls?state=open&base=main&per_page=100','--paginate','--slurp'])
    pages=json.loads(raw)
    if not isinstance(pages,list) or any(not isinstance(p,list) for p in pages):raise ValueError('incomplete open PR pages')
    prs=[dict(number=p['number'],headRefOid=p['head']['sha']) for page in pages for p in page]
    for pr in prs:
        git(repo,'fetch','-q','origin',f'pull/{pr["number"]}/head:refs/remotes/pr/{pr["number"]}')
        if git(repo,'rev-parse',f'pr/{pr["number"]}').strip()!=pr['headRefOid']:raise ValueError('observed head changed')
    spec=importlib.util.spec_from_file_location('regate_independent',SUP/'plan-regate-check.py')
    rg=importlib.util.module_from_spec(spec);spec.loader.exec_module(rg)
    rg.all_open(repo,state,prs,state)
    main=git(repo,'rev-parse','origin/main').strip();marker=root/'merge-observed-main'
    landing=root/'enforcement-observe-installed'
    if not landing.exists():
        # First run of this lifecycle is the landing boundary. Legacy observations
        # predate slot journaling and cannot establish an outside-merge alarm.
        landing.write_text(main+'\n')
        marker.write_text(main+'\n')
        (root/'enforcement-outside-merges.json').unlink(missing_ok=True)
    if marker.exists() and marker.read_text().strip()!=main:
        commits=set(git(repo,'rev-list',marker.read_text().strip()+'..'+main).splitlines())
        journal=root/'slot-merged-heads'
        slot={line.split()[0] for line in journal.read_text().splitlines()} if journal.exists() else set()
        outside=sorted(commits-slot)
        if outside:
            alert=root/'enforcement-outside-merges.json'
            prior=json.loads(alert.read_text()).get('commits',[]) if alert.exists() else []
            alert.write_text(json.dumps(dict(main=main,commits=sorted(set(prior+outside))))+'\n')
            print('outside-slot main movement: '+','.join(outside))
    alert=root/'enforcement-outside-merges.json'
    if alert.exists():
        pending=json.loads(alert.read_text())
        if pending['main']!=main:
            pending['main']=main;alert.write_text(json.dumps(pending)+'\n')
    marker.write_text(main+'\n')


def identity(pr,provider):
    tokens=re.findall(r'\(([A-Z][A-Z0-9_.-]*)\)',pr['title'])
    for path in provider.queue_inventory():
        tokens+=re.findall(r'^TASK_CODE: ([A-Z][A-Z0-9_.-]*)$',provider.file(path).decode(),re.M)
    from plan_pr import identifies
    hits={code for code in tokens if identifies(pr,code,True,pr.get('task_marker'))}
    if len(hits)!=1:raise ValueError('missing/ambiguous queue task identity')
    return hits.pop()


def completion_enforced(state):
    root=Path(state);root.mkdir(parents=True,exist_ok=True)
    marker=root/'enforce-merge-record'
    if marker.exists() or marker.is_symlink():
        if marker.is_symlink() or marker.read_text().strip()!='enforce':
            raise ValueError('invalid enforce-merge-record marker; merge refused')
        return True
    reason='WARN UNENFORCED_MERGE_RECORD: completion producer not proven; supervisor activation required; other independent gates remain enforced'
    print(reason,file=sys.stderr)
    return False


def merge(repo,state,n):
    # Candidate head/path and exact .github approval always enforce. The additional
    # completion check activates only after supervisor proof of its producer.
    candidate(repo,state,n)
    if not completion_enforced(state):return
    from plan_evidence import Provider
    from plan_completion import Completion
    plan=dict(slices=[],execution_policy={},ext_sources={})
    p=Provider(plan,state,repo,merged=[],open_prs=[]);pr=p.pr(n)
    code=identity(pr,p);plan['ext_sources']={code:'retained queue packet'}
    engine=Completion(plan,[],p)
    if not p.up_to_date(pr['head']['sha']) or not engine.merge_ready(n):
        raise ValueError('current-head queue/EXT merge completion incomplete')
