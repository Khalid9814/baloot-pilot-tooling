"""Translate collected, exact-head reviews into the merge writer's inputs.

These are attributed translations of fetched comments, not new agent reviews.
No placeholder, local APPROVE marker alone, or absent verdict establishes PASS.
"""
import json
import os
from pathlib import Path
import re
from merge_slot import pages, review_reference, review_verdict
from plan_records import sha, HEX40, utc

BOT='chatgpt-codex-connector[bot]'


def source_ref(c,n):
    url,cid,stamp=review_reference(c,n)
    return dict(published_url=url,published_sha256=sha(c['body'].encode()),comment_id=cid,updated_at=stamp)


def source_pass(c,head,agent):
    body=c.get('body','')
    if agent not in ('Claude','Codex'):return False
    if agent=='Claude':
        marks=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',body,re.M)
        return bool(marks and marks[-1]=='PASS')
    if re.search(r'no (?:codex )?review (?:ran|run) here|review skipped|review disabled',body,re.I):return False
    pre=re.search(r'^Codex autopilot pre-review \(APPROVE\) on head `'+re.escape(head)+r'`',body)
    if pre:return re.search(r'^VERDICT: APPROVE\r?$',body,re.M) is not None
    # New slot reviews publish their reviewed head explicitly, like pre-reviews.
    slot=re.search(r'^Codex autopilot review on head `'+re.escape(head)+r'`:',body)
    if slot:return re.search(r'^VERDICT: APPROVE\r?$',body,re.M) is not None
    if c.get('user',{}).get('login')!=BOT:return False
    states=[]
    for m in re.finditer(r'codex-review-state:v1 (\{.*?\})\s*-->',body):
        cr=json.loads(m[1]).get('code_review',{})
        if cr.get('commit_sha')==head:states.append(cr)
    if states:
        cr=states[-1];unresolved=cr.get('has_unresolved_findings',cr.get('has_any_findings'))
        if unresolved is True:return False
        if cr.get('status')=='completed' and unresolved is False:return True
    # Existing bot receipt fallback when its completed summary leaves findings null.
    for block in body.split('codex-review-receipt:v1')[1:]:
        m=re.search(r'Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`',block)
        if m and head.startswith(m[1]) and 'find any major issues' in block.split('codex-review-state:v1')[0]:return True
    return False


def produce(state,n,head,pr=None):
    import merge_record as writer
    pr=pr or writer.api(f'pulls/{n}')
    if pr['state']!='open' or pr['head']['sha']!=head or not HEX40.fullmatch(head):
        raise ValueError('producer candidate head changed')
    comments=pages(f'issues/{n}/comments?per_page=100')
    verdict,url=review_verdict(comments,head,n)
    if verdict!='PASS':raise ValueError('producer needs current-head Claude PASS')
    claude=next(c for c in comments if c.get('html_url')==url)
    codex=[c for c in comments if source_pass(c,head,'Codex')]
    if not codex:raise ValueError('producer needs actual current-head Codex pre-review or bot PASS')
    codex=max(codex,key=lambda c:(utc(c['created_at']),c['id']))
    sources={agent:source_ref(c,n) for agent,c in [('Claude',claude),('Codex',codex)]}
    # Task identity uses the same retained packet/title/branch rules as completion.
    from merge_independent import identity
    from plan_evidence import Provider
    p=Provider.__new__(Provider);p.state=Path(state);p.inputs={}
    code=identity(pr,p);objective=code
    plan_path=Path(os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    if plan_path.exists():
        plan=json.loads(plan_path.read_text())
        item=next((s for s in plan['slices'] if s['slice_id']==code),None)
        if item and not (pr.get('created_at') and pr['created_at']<'2026-11-11T08:05:41Z'):
            objective=item['objective']
    files=sorted(f['filename'] for f in pages(f'pulls/{n}/files?per_page=100'))
    if not files:raise ValueError('producer scope empty')
    # Ignore generated body lines so retries retain identical evidence bytes.
    body=re.sub(r'<!-- final-state:begin -->.*?<!-- final-state:end -->\s*','',pr.get('body') or '',flags=re.S)
    body=re.sub(r'^(?:MERGE_RECORD|MERGE_ASSESSMENT):.*(?:\n|$)','',body,flags=re.M).strip()
    author=dict(agent='Codex',model='pilot-merge-slot',instance=f'merge-slot:{n}:{head}')
    value=dict(pr=n,head=head,slice_id=code,objective=objective,author=author,
        finding_sha256=sources['Claude']['published_sha256'],
        author_assessment=dict(complete=True,head=head,scope=files,pr_body_sha256=sha(body.encode()),
            basis='Merge-slot assessment: both collected exact-head reviews PASS; final CI and owner gates follow.',
            review_sources=sources,assessment_text=codex['body']),decisions=[])
    # Validate ALL source metadata, task and scope before the first POST.
    for agent in ('Claude','Codex'):
        document=dict(kind='pilot-review-decision',pr=n,head=head,model=agent,verdict='PASS',source=sources[agent])
        value['decisions'].append(dict(writer.publish(n,document,comments),model=agent))
    agreement=dict(kind='pilot-merge-agreement',pr=n,head=head,slice_id=code,objective=objective,
        scope=files,decisions=value['decisions'],basis='Collected Claude and Codex PASS decisions for this exact scope/head')
    ref=writer.publish(n,agreement,comments)
    value['agreement']=dict(url=ref['published_url'],sha256=ref['published_sha256'])
    review=dict(kind='pilot-review-decision',pr=n,head=head,model='Claude',verdict='PASS',source=sources['Claude'],
        slice_id=code,objective=objective,sha256=value['finding_sha256'],outcome='PASS',
        reviewer=dict(agent='Claude',model='Claude-cloud',instance='github-comment:'+str(claude['id'])))
    value['independent_review']=writer.publish(n,review,comments)
    approval=Path(state)/f'owner-approved-github-{n}'
    if approval.exists():
        fields=approval.read_text().split()
        if len(fields)==3 and fields[2]==head:value['github_approval']=fields[1]
    writer.save(Path(state)/'merge-assessments'/f'{n}-{head}.json',value)
    return value
