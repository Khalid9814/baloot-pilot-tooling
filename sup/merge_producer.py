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


def source_pass(c,head,agent,comments=None):
    body=c.get('body','')
    if agent not in ('Claude','Codex'):return False
    if agent=='Claude':
        marks=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',body,re.M)
        return bool(marks and marks[-1]=='PASS')
    if re.search(r'no (?:codex )?review (?:ran|run) here|review skipped|review disabled',body,re.I):return False
    pre=re.search(r'^Codex autopilot pre-review \(APPROVE\) on head `'+re.escape(head)+r'`',body)
    if pre:return first_verdict(body)=='APPROVE'
    if re.search(r'^Codex autopilot author-assessment on head `'+re.escape(head)+r'`:',body):
        return first_verdict(body)=='APPROVE'
    # New slot reviews publish their reviewed head explicitly, like pre-reviews.
    slot=re.search(r'^Codex autopilot review on head `'+re.escape(head)+r'`:',body)
    if slot:return first_verdict(body)=='APPROVE'
    if c.get('user',{}).get('login')!=BOT:return False
    return bot_verdict(comments if comments is not None else [c],head)=='clean'


def bot_verdict(comments,head):
    """F010: latest edited attempt governs; only its completed full-head proof passes."""
    states=[]
    for c in comments:
        if c.get('user',{}).get('login')!=BOT:continue
        for m in re.finditer(r'codex-review-state:v1 (\{.*?\})\s*-->',c.get('body','')):
            try:cr=json.loads(m[1]).get('code_review',{})
            except (ValueError,TypeError,AttributeError):continue
            if cr.get('commit_sha')==head:
                states.append((c,m.end(),cr))
    if not states:return 'none'
    c,end,cr=max(states,key=lambda x:(utc(x[0].get('updated_at',x[0]['created_at'])),x[0]['id'],x[1]))
    unresolved=cr.get('has_unresolved_findings',cr.get('has_any_findings'))
    if unresolved is True:return 'findings'
    if cr.get('status')!='completed':return 'none'
    if unresolved is False:return 'clean'
    stamp=utc(c.get('updated_at',c['created_at']))
    for receipt in comments:
        if receipt.get('user',{}).get('login')!=BOT:continue
        body=receipt.get('body','')
        if receipt is c:body=body[end:]
        elif utc(receipt['created_at'])<stamp:continue
        for block in body.split('codex-review-receipt:v1')[1:]:
            block=block.split('codex-review-state:v1')[0]
            m=re.search(r'Reviewed commit:\*\*\s*`([0-9a-f]{40})`',block)
            if m and m[1]==head and 'find any major issues' in block:return 'clean'
    return 'none'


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
            bound=(re.search(r'^Codex autopilot (?:pre-review \([^\n]+\)|author-assessment|review) on head `'+re.escape(head)+r'`',body) or
                   (c.get('user',{}).get('login')==BOT and
                    'codex-review-state:v1' in body and head in body))
        if bound:
            candidates.append(c)
    return max(candidates,key=lambda c:(utc(c.get('updated_at',c['created_at']) if c.get('user',{}).get('login')==BOT else c['created_at']),c['id'])) if candidates else None


def validate_authored(value,pr):
    a=value.get('author_assessment',{})
    if (a.get('complete') is not True or a.get('head')!=pr['head']['sha'] or
        not a.get('assessment_text') or not pr.get('user',{}).get('login') or
        a.get('authored_by')!=pr['user']['login']):
        raise ValueError('PR needs its author assessment, not a translated code review')


def evidence_context(p,state,repo=None,plan_path=None):
    """Minimal real provider, shared by the producer and writer revalidation."""
    from plan_evidence import TASKS
    from plan_owner import Owner
    tasks=Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))
    path=Path(plan_path or os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    p.plan=dict(slices=[],ext_sources={})
    if path.exists():
        from plan_overlays import load_effective
        from plan_errors import Fatal
        try:p.plan=load_effective(path,state,repo or '/home/khalid/work/baloot-platform',tasks/'plan-completions.tsv')
        except Fatal as exc:raise ValueError('plan identity unresolved: '+str(exc)) from exc
    p.owner=Owner(p.plan,lambda:p.file(tasks/'claude-ledger.md').decode(),
                  lambda:p.file(tasks/'owner-answers.chain.tsv').decode(),state=state,read_file=p.file)
    return p


def produce(state,n,head,pr=None,plan_path=None,repo=None):
    import merge_record as writer
    pr=pr or writer.api(f'pulls/{n}')
    if pr['state']!='open' or pr['head']['sha']!=head or not HEX40.fullmatch(head):
        raise ValueError('producer candidate head changed')
    comments=pages(f'issues/{n}/comments?per_page=100')
    verdict,url=review_verdict(comments,head,n)
    if verdict!='PASS':raise ValueError('producer needs current-head Claude PASS')
    codex=latest_source(comments,head,'Codex')
    if not codex or not source_pass(codex,head,'Codex',comments):
        raise ValueError('producer needs latest current-head Codex PASS (author pre-review)')
    # Existing authored assessments keep their contract. Without one, only the
    # author's posted pre-review can supply the new lifecycle producer.
    try:value=writer.assessment(pr,state)
    except ValueError as e:
        if str(e)!='one current-head author MERGE_ASSESSMENT required':raise
        value=None
    if value is not None:validate_authored(value,pr)
    else:
        from merge_author import author_source
        author_source(pr,comments)
    # Task identity uses the same retained packet/title/branch rules as completion.
    from merge_independent import identity
    plan_path=Path(plan_path or os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    p=evidence_context(writer.provider(state,repo),state,repo,plan_path)
    plan=p.plan if plan_path.exists() else None
    code=identity(pr,p,plan)
    if value is None:
        from merge_author import build
        return build(p,pr,code,comments)
    if value.get('agreement',{}).get('kind')=='owner-admission-head-passes-v1':
        from merge_author import refresh
        value=refresh(p,value,pr,code,comments)
    if value.get('slice_id')!=code or not value.get('objective'):
        raise ValueError('authored assessment task/objective differs')
    if plan is not None:
        item=next((s for s in plan['slices'] if s['slice_id']==code),None)
        if item and value['objective']!=item['objective']:
            raise ValueError('authored assessment task/objective differs')
    # Legacy authored packet agreements remain unchanged.
    return value
