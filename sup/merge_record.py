#!/usr/bin/env python3
"""Publish a head-bound author assessment and fetched decisions before final guard.

With --produce, translate collected review comments first. Otherwise input is
one MERGE_ASSESSMENT JSON line in the PR body, or a retained
state/merge-assessments/<pr>-<head>.json from the author. Decisions and the
independent review are exact GitHub comment references, never invented verdicts.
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
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from merge_slot import REPO, review_reference, pages
from merge_enforcement import run, merge_document
from plan_records import sha, independent, HEX40
from plan_evidence import Provider


def api(path,method='GET',value=None):
    if method != 'GET' and os.environ.get('BALOOT2_SHADOW','1') != '0':
        raise ValueError('shadow merge evidence transport refuses remote mutation')
    argv=['gh','api','--method',method,f'repos/{REPO}/{path}']
    if value is None:return json.loads(run(argv))
    result=subprocess.run([*argv,'--input','-'],input=json.dumps(value),capture_output=True,text=True,timeout=120)
    if result.returncode:raise ValueError('merge evidence publication failed: '+result.stderr[:200])
    return json.loads(result.stdout)


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.merge-record-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


REPOSITORY = Path('/home/khalid/work/baloot-platform')


def provider(repo=None,state=None):
    # Minimal read-only provider: pinned blobs need the explicit checkout too.
    p=Provider.__new__(Provider)
    p.repo=Path(repo) if repo is not None else REPOSITORY
    p.inputs={};p.memo={};p.state=Path(state) if state is not None else None
    p.api=lambda path,pages=False: globals()['pages'](path) if pages else api(path)
    return p


def publish(pr,value,comments,p=None):
    raw=json.dumps(value,sort_keys=True)
    # Fetch-first deduplication also recovers a crash after POST, before receipt.
    source=next((c for c in comments if c.get('body')==raw),None)
    if source is None:
        source=api(f'issues/{pr}/comments','POST',dict(body=raw));comments.append(source)
    url,cid,stamp=review_reference(source,pr)
    ref=dict(published_url=url,published_sha256=sha(raw.encode()),comment_id=cid,updated_at=stamp)
    if (p or provider()).published(ref)!=value:raise ValueError('published evidence round-trip differs')
    return ref


def assessment(pr,state):
    head=pr['head']['sha'];n=pr['number']
    path=Path(state)/'merge-assessments'/f'{n}-{head}.json'
    if path.is_symlink():raise ValueError('symlinked merge assessment')
    if path.exists():value=json.loads(path.read_text())
    else:
        lines=re.findall(r'^MERGE_ASSESSMENT: (\{.*\})$',pr.get('body',''),re.M)
        if len(lines)!=1:raise ValueError('one current-head author MERGE_ASSESSMENT required')
        value=json.loads(lines[0])
    if value.get('pr')!=n or value.get('head')!=head or not HEX40.fullmatch(head):
        raise ValueError('author assessment PR/head differs')
    return value


def write_record(state,n,head,repo=None,plan_path=None):
    pr=api(f'pulls/{n}')
    if pr['state']!='open' or pr['head']['sha']!=head:raise ValueError('writer candidate head changed')
    value=assessment(pr,state);p=provider(repo=repo,state=state)
    # Validate everything before any GitHub mutation. Fetches pin IDs and timestamps.
    if value.get('author_assessment',{}).get('complete') is not True:
        raise ValueError('author assessment incomplete')
    if 'freeze_exception_item' in value and (not isinstance(value['freeze_exception_item'],str) or
        not value['freeze_exception_item'].strip() or value['freeze_exception_item']!=value['freeze_exception_item'].strip()):
        raise ValueError('freeze exception item must name one owner policy item')
    code=value['slice_id'];target=value['objective'];agreement=value['agreement']
    if agreement.get('kind')=='owner-admission-head-passes-v1':
        from merge_author import validate_record
        from merge_producer import evidence_context
        evidence_context(p,state,repo,plan_path)
        validate_record(p,value,pr)
    elif sha(p.read(agreement['url']))!=agreement['sha256']:raise ValueError('agreement content differs')
    decisions=value['decisions']
    if len(decisions)!=2 or {ref.get('model') for ref in decisions}!={'Claude','Codex'}:
        raise ValueError('both published agent decisions required')
    documents=[]
    for ref in decisions:
        d=p.published(ref)
        if d.get('head')!=head or d.get('verdict')!='PASS' or d.get('model')!=ref['model']:
            raise ValueError('source decision head/model/verdict differs')
        documents.append(d)
    review=p.published(value['independent_review'])
    if not independent(review,value['author'],code,value['finding_sha256'],head,target):
        raise ValueError('independent source review incomplete or stale')
    comments=pages(f'issues/{n}/comments?per_page=100')
    record={k:value[k] for k in ('head','slice_id','objective','author','author_assessment','agreement','finding_sha256')}
    record['pr']=n
    from historical_checks import contract
    rules=p.api('rules/branches/main')
    required=[x for rule in rules if rule.get('type')=='required_status_checks' for x in rule['parameters']['required_status_checks']]
    ci=json.loads((Path(state)/f'ci-contract-{n}-{head}.json').read_bytes())
    if ci.get('pr')!=n or ci.get('head')!=head:raise ValueError('task CI contract head differs')
    record['required_check_contract']=contract(pr,code,required,ci['task_required_contexts'])
    record['source_decisions']=decisions
    record['source_independent_review']=value['independent_review']
    # Keep the validated authored references; re-posting a normalized copy
    # can change decision precedence and duplicate the author's prose.
    record['decisions']=decisions
    record['independent_review']=value['independent_review']
    for key in ('github_approval','owner_merge_approval','freeze_exception_item'):
        if key in value:record[key]=value[key]
    ref=publish(n,record,comments,p)
    line='MERGE_RECORD: '+ref['published_url']+' '+ref['published_sha256']
    # Re-read immediately before editing: preserve concurrent PR body updates and
    # refuse a head change. The merge PUT remains SHA-bound after the final guard.
    latest=api(f'pulls/{n}')
    if latest['head']['sha']!=head or latest['state']!='open':raise ValueError('head changed before record publication')
    old=latest.get('body') or ''
    body=re.sub(r'^MERGE_RECORD:.*(?:\n|$)','',old,flags=re.M).rstrip()+'\n'+line+'\n'
    if body!=old:
        (Path(state)/f'evidence-wait-{n}-{head}').unlink(missing_ok=True)
        api(f'pulls/{n}','PATCH',dict(body=body))
    published=api(f'pulls/{n}')
    if published['head']['sha']!=head:raise ValueError('head changed after record publication')
    merge_document(published.get('body',''),head,p.read,p.published)
    save(Path(state)/'merge-records'/f'{n}-{head}.json',record)
    save(Path(state)/'merge-records'/f'{n}-{head}.published.json',ref)
    print(line)
    return record


class DryRun:
    """Local publication overlay. The transport is called only for GET requests."""
    def __init__(self,read):
        self.read=read;self.comments={};self.prs={};self.counter=900000000000

    def __call__(self,path,method='GET',value=None):
        if method=='POST' and re.fullmatch(r'issues/[1-9][0-9]*/comments',path):
            n=int(path.split('/')[1]);self.counter+=1
            c=dict(id=self.counter,html_url=f'https://github.com/{REPO}/pull/{n}#issuecomment-{self.counter}',
                issue_url=f'https://api.github.com/repos/{REPO}/issues/{n}',user=dict(login='DRY-RUN'),
                created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',body=value['body'])
            self.comments['issues/comments/'+str(self.counter)]=c
            return c
        if method=='PATCH' and re.fullmatch(r'pulls/[1-9][0-9]*',path):
            pr=dict(self(path));pr.update(value);self.prs[path]=pr;return pr
        if method!='GET':raise ValueError('DRY-RUN refuses external mutation')
        if path in self.comments:return self.comments[path]
        if path in self.prs:return self.prs[path]
        return self.read(path)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--state',required=True)
    ap.add_argument('--pr',type=int,required=True);ap.add_argument('--head')
    ap.add_argument('--produce',action='store_true');ap.add_argument('--dry-run',action='store_true')
    ap.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    ap.add_argument('--plan',default=os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    a=ap.parse_args()
    global api, REPOSITORY
    REPOSITORY=Path(a.repo)
    original=api
    try:
        head=a.head or api(f'pulls/{a.pr}')['head']['sha']
        from merge_probe import preflight
        preflight(a.state,a.pr,head,a.repo,a.plan,a.produce)
        if a.dry_run or os.environ.get('BALOOT2_SHADOW','1') != '0':return 0
        if a.produce:
            from merge_producer import produce
            produce(a.state,a.pr,head,plan_path=a.plan,repo=a.repo)
        write_record(a.state,a.pr,head,a.repo,a.plan)
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        print('merge-record writer refused: '+str(error),file=sys.stderr);return 1
    finally:api=original


if __name__=='__main__':
    sys.modules['merge_record']=sys.modules[__name__]
    sys.exit(main())
