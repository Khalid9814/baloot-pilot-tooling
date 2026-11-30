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
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from merge_slot import REPO, review_reference, pages as merge_pages
from merge_enforcement import merge_document
from plan_records import sha, independent, HEX40
from plan_evidence import Provider
from repair_lifecycle.records import read


ATTEMPT_MAX_BYTES = 65536


def read_attempt(path, *, prior=False):
    try:
        raw = read(path, ATTEMPT_MAX_BYTES)
    except OSError as error:
        if error.errno == errno.ELOOP:
            message = 'symlink prior merge-record attempt' if prior else 'symlink merge-record attempt state'
            raise ValueError(message) from error
        raise
    if raw is None:
        return None
    try:
        value = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ValueError('merge-record attempt record malformed') from None
    if not isinstance(value, dict):
        raise ValueError('merge-record attempt record malformed')
    return value


class APIError(ValueError):
    def __init__(self,status,body):
        super().__init__(f'GitHub API HTTP {status}: {body[:240]}')
        self.status=status;self.body=body or ''

    @property
    def rate_limited(self):
        # GitHub reports secondary rate limits as 429 or as 403 with this text.
        return self.status==429 or (self.status==403 and 'rate limit' in self.body.lower())


class NotDispatched(ValueError):
    """The request was refused or could not start: nothing reached GitHub."""


def exchange(path,method='GET',value=None,headers=None):
    if method != 'GET' and os.environ.get('BALOOT2_SHADOW','1') != '0':
        raise NotDispatched('shadow merge evidence transport refuses remote mutation')
    argv=['gh','api','--include','--method',method]
    for name,content in (headers or {}).items():argv.extend(['-H',f'{name}: {content}'])
    argv.append(f'repos/{REPO}/{path}')
    if value is not None:argv.extend(['--input','-'])
    # Pass stdin only with a body: closed transports (the merge probe broker)
    # admit GET calls solely in the plain captured-output shape.
    stdin={} if value is None else dict(input=json.dumps(value))
    try:result=subprocess.run(argv,**stdin,
        capture_output=True,text=True,timeout=120,env=dict(os.environ,GH_NOCACHE='1'))
    except subprocess.TimeoutExpired as error:
        raise ValueError('GitHub API transport timed out') from error
    except OSError as error:
        # The client could not start, so no request was sent.
        raise NotDispatched('GitHub API transport could not start') from error
    except subprocess.SubprocessError as error:
        raise ValueError('GitHub API transport outcome unavailable') from error
    raw=result.stdout
    match=re.match(r'HTTP/\S+\s+(\d+)[^\r\n]*\r?\n',raw)
    if not match:
        if result.returncode:raise ValueError('GitHub API response unavailable: '+result.stderr[:160])
        raise ValueError('GitHub API response headers missing')
    status=int(match.group(1));separator=re.search(r'\r?\n\r?\n',raw[match.end():])
    if not separator:raise ValueError('GitHub API response body separator missing')
    header_end=match.end()+separator.start();body_start=match.end()+separator.end()
    response_headers={}
    for line in raw[match.end():header_end].splitlines():
        if ':' in line:
            key,content=line.split(':',1);response_headers[key.lower().strip()]=content.strip()
    body=raw[body_start:]
    if status<200 or status>=300:raise APIError(status,body or result.stderr)
    try:payload=json.loads(body)
    except ValueError:raise ValueError('GitHub API response JSON invalid') from None
    return payload,response_headers


def api(path,method='GET',value=None,headers=None):
    attempts=3 if method=='GET' else 1
    for attempt in range(attempts):
        try:return exchange(path,method,value,headers)[0]
        except APIError as error:
            if method!='GET' or error.status not in (429,500,502,503,504) or attempt+1==attempts:raise
        except ValueError as error:
            if method!='GET' or attempt+1==attempts or not re.search(
                    r'(?:timed out|temporarily unavailable|connection reset|HTTP 5\d\d)',str(error),re.I):raise
        time.sleep(.25*(2**attempt))


def pull_snapshot(pr):
    if isinstance(api,DryRun):
        # Probe and preflight overlays replace `api`; reads must not bypass them.
        return api(f'pulls/{pr}'),'"dry-run"'
    for attempt in range(3):
        try:
            value,headers=exchange(f'pulls/{pr}')
            etag=headers.get('etag')
            if not isinstance(etag,str) or not etag:raise ValueError('PR body ETag unavailable')
            return value,etag
        except APIError as error:
            if error.status not in (429,500,502,503,504) or attempt==2:raise
        except ValueError as error:
            if attempt==2 or not re.search(r'(?:timed out|temporarily unavailable|connection reset|HTTP 5\d\d)',str(error),re.I):raise
        time.sleep(.25*(2**attempt))


def comments_for(pr,*,page_limit=20):
    rows=[]
    for page in range(1,page_limit+1):
        part=api(f'issues/{pr}/comments?per_page=100&page={page}')
        if not isinstance(part,list) or len(part)>100:raise ValueError('merge-record comment inventory malformed')
        rows.extend(part)
        if len(part)<100:return rows
    raise ValueError('merge-record comment inventory exceeded bounded page limit')


def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if path.parent.is_symlink():raise ValueError('symlink merge-record state directory')
    fd,tmp=tempfile.mkstemp(prefix='.merge-record-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        dfd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


REPOSITORY = Path('/home/khalid/work/baloot-platform')


def provider(repo=None,state=None):
    # Minimal read-only provider: pinned blobs need the explicit checkout too.
    p=Provider.__new__(Provider)
    p.repo=Path(repo) if repo is not None else REPOSITORY
    p.inputs={};p.memo={};p.state=Path(state) if state is not None else None
    p.api=lambda path,pages=False: merge_pages(path) if pages else api(path)
    return p


def publish(pr,value,comments,p=None):
    raw=json.dumps(value,sort_keys=True)
    p=p or provider();state=Path(p.state) if getattr(p,'state',None) is not None else None
    if state is None:raise ValueError('durable merge-record publication state required')
    head=value.get('head');raw_sha=sha(raw.encode())
    if not isinstance(head,str) or not HEX40.fullmatch(head):raise ValueError('merge record head required')
    directory=state/'merge-record-attempts'
    if directory.is_symlink():raise ValueError('symlink merge-record attempt directory')
    directory.mkdir(parents=True,exist_ok=True)
    attempt_path=directory/f'{pr}-{head}-{raw_sha}.json';lock_path=directory/f'{pr}-{head}.lock'
    if lock_path.is_symlink():
        raise ValueError('symlink merge-record attempt state')
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        source=next((c for c in comments if c.get('body')==raw),None)
        matches=[c for c in comments if c.get('body')==raw]
        if len(matches)>1:raise ValueError('duplicate exact merge-record comments require reconciliation')
        for previous_path in sorted(directory.glob(f'{pr}-{head}-*.json')):
            if previous_path==attempt_path:continue
            previous=read_attempt(previous_path,prior=True)
            if previous.get('pr')!=pr or previous.get('head')!=head or not re.fullmatch(
                    r'[0-9a-f]{64}',str(previous.get('body_sha256',''))):
                raise ValueError('prior merge-record attempt identity malformed')
            if previous.get('phase') in ('posting','uncertain'):
                observed=[c for c in comments if isinstance(c.get('body'),str) and
                          sha(c['body'].encode())==previous['body_sha256']]
                if not observed:
                    fresh=comments_for(pr)
                    observed=[c for c in fresh if isinstance(c.get('body'),str) and
                              sha(c['body'].encode())==previous['body_sha256']]
                    if observed:comments[:]=fresh
                if len(observed)>1:raise ValueError('duplicate prior merge-record comments require reconciliation')
                if not observed:
                    raise ValueError('prior merge-record POST remains uncertain; new generation held')
                previous.update(phase='observed',comment_id=observed[0].get('id'),observed_at=time.time())
                save(previous_path,previous)
            elif previous.get('phase') not in ('observed','rejected','deferred'):
                raise ValueError('prior merge-record attempt phase malformed')
        attempt=read_attempt(attempt_path)
        expected=dict(pr=pr,head=head,body_sha256=raw_sha,deadline=0)
        if attempt is not None:
            if any(attempt.get(k)!=v for k,v in expected.items() if k!='deadline'):
                raise ValueError('durable merge-record attempt identity differs')
            if attempt.get('phase') in ('posting','uncertain','observed') and source is None:
                if attempt.get('phase')=='posting':
                    attempt['phase']='uncertain';save(attempt_path,attempt)
                expired=time.time()>attempt.get('deadline',0)
                for retry in range(1 if expired else 3):
                    latest=comments_for(pr)
                    found=[c for c in latest if c.get('body')==raw]
                    if len(found)>1:raise ValueError('duplicate exact merge-record comments require reconciliation')
                    if found:
                        source=found[0];comments[:]=latest
                        attempt.update(phase='observed',comment_id=source.get('id'),observed_at=time.time())
                        save(attempt_path,attempt);break
                    if not expired and retry<2:time.sleep(.5*(2**retry))
                if source is None and expired:
                    raise ValueError('merge-record POST remains uncertain past its reconciliation deadline')
                if source is None:raise ValueError('merge-record POST outcome uncertain; publication held for later reconciliation')
            elif attempt.get('phase')=='rejected' and source is None:
                raise ValueError('previous merge-record POST was definitively rejected')
        if source is None:
            attempt=dict(pr=pr,head=head,body_sha256=raw_sha,phase='posting',
                         started_at=time.time(),deadline=time.time()+600)
            save(attempt_path,attempt)
            try:
                source=api(f'issues/{pr}/comments','POST',dict(body=raw));comments.append(source)
                if source.get('body')!=raw:raise ValueError('merge-record POST returned different comment bytes')
                attempt.update(phase='observed',comment_id=source.get('id'),observed_at=time.time())
                save(attempt_path,attempt)
            except APIError as error:
                # A rate-limited 429/403 definitely created no comment, so a later
                # invocation may POST again; other 4xx are permanent.
                attempt['phase']='uncertain' if error.status>=500 else 'deferred' if error.rate_limited else 'rejected'
                attempt.update(last_error=str(error)[:300],updated_at=time.time());save(attempt_path,attempt)
                if attempt['phase'] in ('rejected','deferred'):raise
                for retry in range(3):
                    latest=comments_for(pr)
                    found=[c for c in latest if c.get('body')==raw]
                    if len(found)>1:raise ValueError('duplicate exact merge-record comments require reconciliation')
                    if found:
                        source=found[0];comments[:]=latest
                        attempt.update(phase='observed',comment_id=source.get('id'),observed_at=time.time())
                        save(attempt_path,attempt);break
                    if retry<2:time.sleep(.5*(2**retry))
                if source is None:raise ValueError('merge-record POST outcome uncertain; publication held for later reconciliation')
            except NotDispatched as error:
                # Nothing was sent: a later invocation may POST this exact record.
                attempt['phase']='deferred';attempt.update(last_error=str(error)[:300],updated_at=time.time())
                save(attempt_path,attempt)
                raise
            except (OSError,ValueError,subprocess.SubprocessError) as error:
                attempt['phase']='uncertain';attempt.update(last_error=str(error)[:300],updated_at=time.time())
                save(attempt_path,attempt)
                for retry in range(3):
                    latest=comments_for(pr)
                    found=[c for c in latest if c.get('body')==raw]
                    if len(found)>1:raise ValueError('duplicate exact merge-record comments require reconciliation')
                    if found:
                        source=found[0];comments[:]=latest
                        attempt.update(phase='observed',comment_id=source.get('id'),observed_at=time.time())
                        save(attempt_path,attempt);break
                    if retry<2:time.sleep(.5*(2**retry))
                if source is None:raise ValueError('merge-record POST outcome uncertain; publication held for later reconciliation') from error
    url,cid,stamp=review_reference(source,pr)
    ref=dict(published_url=url,published_sha256=sha(raw.encode()),comment_id=cid,updated_at=stamp)
    if p.published(ref)!=value:raise ValueError('published evidence round-trip differs')
    return ref


def publish_body(pr,head,line,state):
    """Conditionally update the PR body, retrying only after a fresh ETag read."""
    for attempt in range(3):
        latest,etag=pull_snapshot(pr)
        if latest['head']['sha']!=head or latest['state']!='open':
            raise ValueError('head changed before record publication')
        old=latest.get('body') or ''
        body=re.sub(r'^MERGE_RECORD:.*(?:\n|$)','',old,flags=re.M).rstrip()+'\n'+line+'\n'
        if body==old:return
        (Path(state)/f'evidence-wait-{pr}-{head}').unlink(missing_ok=True)
        try:api(f'pulls/{pr}','PATCH',dict(body=body),headers={'If-Match':etag})
        except APIError as error:
            if error.status==412 and attempt<2:continue
            if error.status==412:raise ValueError('PR body kept changing during merge-record publication') from error
            reconciled=api(f'pulls/{pr}')
            if reconciled.get('head',{}).get('sha')==head and line in (reconciled.get('body') or ''):return
            raise
        except (OSError,ValueError,subprocess.SubprocessError) as error:
            reconciled=api(f'pulls/{pr}')
            if reconciled.get('head',{}).get('sha')==head and line in (reconciled.get('body') or ''):return
            raise ValueError('conditional PR body update outcome uncertain') from error
        # If-Match is sent, but GitHub does not guarantee it on PATCH. Read the
        # stored body back: the record line must be present on the same head.
        # A concurrent edit inside the read-to-write window cannot be detected
        # by the API; the window is the time between the two calls above.
        after,_=pull_snapshot(pr)
        if after['head']['sha']!=head:raise ValueError('head changed during record publication')
        stored=after.get('body') or ''
        if stored==body or line in stored.splitlines():return
        if attempt<2:continue
        raise ValueError('PR body lost the merge record after publication')
    raise ValueError('PR body changed on every conditional publication attempt')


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
    comments=comments_for(n)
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
    publish_body(n,head,line,state)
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

    def __call__(self,path,method='GET',value=None,headers=None):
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
