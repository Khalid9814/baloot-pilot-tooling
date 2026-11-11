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
    if pre:return first_verdict(body)=='APPROVE'
    # New slot reviews publish their reviewed head explicitly, like pre-reviews.
    slot=re.search(r'^Codex autopilot review on head `'+re.escape(head)+r'`:',body)
    if slot:return first_verdict(body)=='APPROVE'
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


def first_verdict(body):
    match=re.search(r'^VERDICT: ([^\r\n]+)',body,re.M)
    return match[1].strip() if match else None


def latest_source(comments,head,agent):
    """Choose before evaluating PASS so later BLOCK/pending revokes older PASS."""
    candidates=[]
    for c in comments:
        body=c.get('body','')
        if agent=='Claude':
            bound=re.search(r'^Claude review (?:PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',body,re.M)
        else:
            bound=(re.search(r'^Codex autopilot (?:pre-review \([^\n]+\)|review) on head `'+re.escape(head)+r'`',body) or
                   (c.get('user',{}).get('login')==BOT and
                    (head in body or any(head.startswith(h) for h in re.findall(r'Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`',body)))))
        if bound:
            candidates.append(c)
    return max(candidates,key=lambda c:(utc(c['created_at']),c['id'])) if candidates else None


def validate_authored(value,pr):
    a=value.get('author_assessment',{})
    if (a.get('complete') is not True or a.get('head')!=pr['head']['sha'] or
        not a.get('assessment_text') or not pr.get('user',{}).get('login') or
        a.get('authored_by')!=pr['user']['login']):
        raise ValueError('PR needs its author assessment, not a translated code review')


def produce(state,n,head,pr=None,plan_path=None):
    import merge_record as writer
    pr=pr or writer.api(f'pulls/{n}')
    if pr['state']!='open' or pr['head']['sha']!=head or not HEX40.fullmatch(head):
        raise ValueError('producer candidate head changed')
    comments=pages(f'issues/{n}/comments?per_page=100')
    verdict,url=review_verdict(comments,head,n)
    if verdict!='PASS':raise ValueError('producer needs current-head Claude PASS')
    claude=next(c for c in comments if c.get('html_url')==url)
    codex=latest_source(comments,head,'Codex')
    if not codex or not source_pass(codex,head,'Codex'):
        raise ValueError('producer needs latest current-head Codex PASS')
    sources={agent:source_ref(c,n) for agent,c in [('Claude',claude),('Codex',codex)]}
    # Task identity uses the same retained packet/title/branch rules as completion.
    from merge_independent import identity
    from plan_evidence import Provider
    p=Provider.__new__(Provider);p.state=Path(state);p.inputs={}
    code=identity(pr,p);objective=code
    plan_path=Path(plan_path or os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    value=writer.assessment(pr,state)
    validate_authored(value,pr)
    if value.get('slice_id')!=code or not value.get('objective'):
        raise ValueError('authored assessment task/objective differs')
    if plan_path.exists():
        plan=json.loads(plan_path.read_text())
        item=next((s for s in plan['slices'] if s['slice_id']==code),None)
        if item and value['objective']!=item['objective']:
            raise ValueError('authored assessment task/objective differs')
    # Queue/EXT and pre-plan work use the same authored evidence contract.
    # write_record validates the supplied agreement and both published decisions.
    # Review PASS alone never authorizes creating those missing documents.
    return value
