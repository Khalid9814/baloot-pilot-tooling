"""Plan-independent observation and current-head merge completion."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import importlib.util
import json
from pathlib import Path
import re
import sys
from merge_enforcement import SUP,git,run,candidate
from pr_lifecycle import save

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
        save(marker,main+'\n',text=True,durable=True)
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
    save(marker,main+'\n',text=True,durable=True)


def identity(pr,provider,plan=None):
    registered=getattr(provider,'queue_tasks',lambda:{})()
    if plan is not None:
        from plan_completion import resolve_identity
        return resolve_identity(pr,plan,registered)
    tokens=[*registered,*re.findall(r'\(([A-Z][A-Z0-9_.-]*)\)',pr['title'])]
    for path in provider.queue_inventory():
        tokens+=re.findall(r'^TASK_CODE: ([A-Z][A-Z0-9_.-]*)$',provider.file(path).decode(),re.M)
    from plan_pr import identifies
    hits={code for code in tokens if identifies(pr,code,True,pr.get('task_marker'))}
    if len(hits)!=1:raise ValueError('missing/ambiguous queue task identity')
    return hits.pop()


def completion_enforced(state,repo=None,pr=None):
    root=Path(state);root.mkdir(parents=True,exist_ok=True)
    from health_parts.merge_mode import effective_enforcement_mode
    policy=effective_enforcement_mode(root,repo=repo,pr=pr)
    if policy['refused']:raise ValueError(policy['reason'])
    if policy['required']:
        # Persist activation before successful independent enforcement, as before.
        (root/'merge-record-activated').touch(exist_ok=True)
        return True
    print('CRIT '+policy['reason'],file=sys.stderr)
    return False


def merge(repo,state,n,require_completion=False):
    # Default completion enforcement is independent of plan installation.
    candidate(repo,state,n)
    if not require_completion and not completion_enforced(state,repo,n):return
    from plan_evidence import Provider
    from plan_completion import Completion
    plan=dict(slices=[],execution_policy={},ext_sources={})
    p=Provider(plan,state,repo,merged=[],open_prs=[]);pr=p.pr(n)
    code=identity(pr,p)
    if code not in p.queue_tasks():plan['ext_sources']={code:'retained queue packet'}
    engine=Completion(plan,[],p)
    if not p.up_to_date(pr['head']['sha']) or not engine.merge_ready(n):
        raise ValueError('current-head queue/EXT merge completion incomplete: '+json.dumps(engine.problems,sort_keys=True))
