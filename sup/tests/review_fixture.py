"""Create real owned complete review evidence for focused offline fixtures."""
import hashlib
import json
from pathlib import Path
import re
import tempfile
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
import review_contract as contract


def record(head,base='b'*40,context='CI / quality'):
    return dict(version=1,base=base,head=head,surface='Claude Code cloud session',coverage=sorted(contract.COVERAGE),
        commands=[dict(command='git diff --check',exit_code=0,result='clean')],limitations=[],findings=[],
        ci_execution=[dict(context=context,steps=['Run focused tests'])],ci_applicability=[],task_required_contexts=[])


def enrich(comment,pr,head,base='b'*40,attempt='fixture-owned-attempt',inputs='c'*64,context='CI / quality'):
    c=comment
    c.setdefault('created_at',c.get('updated_at','2026-11-11T00:00:00Z'));c.setdefault('updated_at',c['created_at'])
    c.setdefault('html_url',f'https://github.com/Khalid9814/baloot-platform/issues/{pr}#issuecomment-{c["id"]}')
    c['issue_url']=f'https://api.github.com/repos/Khalid9814/baloot-platform/issues/{pr}'
    c['user']={'login':'Khalid9814'}
    body=c['body']
    body='\n'.join(line for line in body.splitlines() if not line.startswith(('REVIEW-ATTEMPT:','REVIEW-INPUT:','REVIEW-RECORD:')))
    value=record(head,base,context)
    if 'Claude review CHANGES REQUESTED at head ' in body:value['findings']=[dict(path='sup/example.py',line=12,reason='Concrete failure')]
    c['body']=body+'\nREVIEW-ATTEMPT: '+attempt+'\nREVIEW-INPUT: '+inputs+'\nREVIEW-RECORD: '+json.dumps(value)
    return c


def install(state,comment,pr,head,comments=None,metadata=None,api=None,context='CI / quality'):
    root=Path(state);root.mkdir(exist_ok=True)
    metadata=metadata or dict(title='fixture',body='',head=dict(sha=head),base=dict(sha='b'*40))
    enrich(comment,pr,head,metadata['base']['sha'],context=context)
    comments=comments or [comment]
    if api is None:
        def api(endpoint,pages=False):
            if endpoint==f'pulls/{pr}':return metadata
            if endpoint.startswith(f'issues/{pr}/comments'):return comments
            if endpoint.startswith(f'pulls/{pr}/comments'):return []
            raise ValueError('unexpected fixture API '+endpoint)
    inputs=contract.snapshot(root,pr,comments,api)
    enrich(comment,pr,head,metadata['base']['sha'],inputs=inputs,context=context)
    attempt='fixture-owned-attempt'
    dep=dict(pr=pr,head=head,base=metadata['base']['sha'],attempt=attempt,session='fixture-session',input_sha256=inputs,
             policy_sha256='e'*64,lessons_sha256='f'*64,dispatched_at=1794355200)
    (root/'review-deployments').mkdir(exist_ok=True)
    (root/'review-deployments'/(attempt+'.json')).write_text(json.dumps(dep))
    with patch.object(contract,'snapshot',return_value=inputs),patch.object(contract,'required_contexts',return_value={context.rsplit(' / ',1)[-1]}):
        contract.publish(root,pr,head,comment,dep)
    return api


def prepare_cloud(fixture,env):
    """Bind a fixture's first dispatched result to actual inputs and receipts.

    Later scans retain those original inputs, so mutation/freshness cases still
    exercise production invalidation rather than silently refreshing evidence.
    """
    import os
    import shutil
    import subprocess
    root=fixture.root;source=Path(__file__).resolve().parents[1]
    if env.get('BALOOT2_SHADOW',fixture.env.get('BALOOT2_SHADOW'))!='0' or env.get('DRYRUN'):return
    for file in source.rglob('*.py'):
        relative=file.relative_to(source)
        if 'tests' in relative.parts or '__pycache__' in relative.parts:continue
        target=root/'sup'/relative;target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():shutil.copyfile(file,target)
    statefile=root/'state.json'
    data=fixture.state
    for c in data['comments']:
        attempt=re.search(r'(?m)^REVIEW-ATTEMPT: (.+)$',c.get('body',''))
        inputs=re.search(r'(?m)^REVIEW-INPUT: (.+)$',c.get('body',''))
        if attempt and inputs:
            user=c.get('user')
            enrich(c,7,'a'*40,attempt=attempt[1],inputs=inputs[1])
            if user:c['user']=user
    statefile.write_text(json.dumps(data))
    if env.get('BALOOT2_SHADOW',fixture.env.get('BALOOT2_SHADOW'))!='0' or env.get('DRYRUN'):return
    jobs=[*fixture.c.glob('busy/*'),*fixture.c.glob('deferred/*'),*fixture.c.glob('passpending-*')]
    for job in jobs:
        fields=job.read_text().split()
        if len(fields)!=8:continue
        pr,head,stamp,cursor,phase,attempt,inputs,session=fields
        if not pr.isdigit() or not re.fullmatch('[0-9a-f]{40}',head) or not stamp.isdigit() or len(stamp)>12:continue
        if job.parent.name=='busy' and job.name!=session:continue
        depdir=fixture.s/'review-deployments';depdir.mkdir(exist_ok=True)
        target=depdir/(attempt+'.json')
        if target.exists():continue
        result=subprocess.run([sys.executable,str(root/'sup/review_contract.py'),'snapshot','--state',str(fixture.s),'--pr',pr],
            env=dict(fixture.env,**env),text=True,capture_output=True,timeout=8)
        if result.returncode:continue  # Deliberate unreadable-input fixtures remain safely uncollectable.
        current=result.stdout.strip()
        old=inputs;fields[6]=current;job.write_text(' '.join(fields)+'\n')
        dep=dict(pr=int(pr),head=head,base=data['pr']['base']['sha'],attempt=attempt,input_sha256=current,session=session,
                 policy_sha256=hashlib.sha256((fixture.c/'system.md').read_bytes() if (fixture.c/'system.md').exists() else b'').hexdigest(),
                 lessons_sha256=hashlib.sha256((root/'rules/standing-lessons.md').read_bytes()).hexdigest(),dispatched_at=int(stamp))
        target.write_text(json.dumps(dep));(fixture.c/'deployments').mkdir(exist_ok=True)
        (fixture.c/'deployments'/(attempt+'.json')).write_text(json.dumps(dep))
        for c in data['comments']:
            c['body']=c['body'].replace('REVIEW-INPUT: '+old,'REVIEW-INPUT: '+current)
    statefile.write_text(json.dumps(data))
