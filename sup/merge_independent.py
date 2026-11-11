"""Plan-independent observation and current-head merge completion."""
import importlib.util
import json
from pathlib import Path
import re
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
    if marker.exists() and marker.read_text().strip()!=main:
        commits=set(git(repo,'rev-list',marker.read_text().strip()+'..'+main).splitlines())
        journal=root/'slot-merged-heads'
        slot={line.split()[0] for line in journal.read_text().splitlines()} if journal.exists() else set()
        outside=sorted(commits-slot)
        if outside:
            (root/'enforcement-outside-merges.json').write_text(json.dumps(dict(main=main,commits=outside))+'\n')
            print('outside-slot main movement: '+','.join(outside))
    marker.write_text(main+'\n')


def identity(pr,provider):
    tokens=re.findall(r'\(([A-Z][A-Z0-9_.-]*)\)',pr['title'])
    for path in provider.queue_inventory():
        tokens+=re.findall(r'^TASK_CODE: ([A-Z][A-Z0-9_.-]*)$',provider.file(path).decode(),re.M)
    from plan_pr import identifies
    hits={code for code in tokens if identifies(pr,code,True,pr.get('task_marker'))}
    if len(hits)!=1:raise ValueError('missing/ambiguous queue task identity')
    return hits.pop()


def merge(repo,state,n):
    # Candidate, scope, exact .github approval and full merge-head completion all
    # remain mandatory before installation; no roadmap authority is inferred.
    candidate(repo,state,n)
    from plan_evidence import Provider
    from plan_completion import Completion
    plan=dict(slices=[],execution_policy={},ext_sources={})
    p=Provider(plan,state,repo,merged=[],open_prs=[]);pr=p.pr(n)
    code=identity(pr,p);plan['ext_sources']={code:'retained queue packet'}
    engine=Completion(plan,[],p)
    if not p.up_to_date(pr['head']['sha']) or not engine.merge_ready(n):
        raise ValueError('current-head queue/EXT merge completion incomplete')
