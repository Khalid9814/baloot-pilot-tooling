"""Exact-head Ready execution, bounded reruns and applicability evidence.

The review collector produces execution/disposition contracts for each task.
Checks collection preserves job/step provenance; all merge consumers adjudicate
that same evidence rather than inferring heavy execution from a green wrapper.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from datetime import datetime, timezone
import argparse
import hashlib
import csv
import io
import json
from pathlib import Path
import re
import sys
from agreement_producer import atomic_json
from plan_records import utc


def load(path,read=None):
    raw=read(Path(path)) if read else Path(path).read_bytes()
    return json.loads(raw)


def ready_transition(state,pr,head,stamp,previous_event=None):
    from merge_slot import run,REPO
    utc(stamp)
    p=json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr}']))
    if p.get('state')!='open' or p.get('draft') is not False or p['head']['sha']!=head:
        raise ValueError('Ready transition head/state not confirmed')
    # GitHub's primary schema: ReadyForReviewEvent.id/createdAt, filtered
    # PullRequest.timelineItems; https://docs.github.com/en/graphql/reference/pulls#readyforreviewevent
    query='query($n:Int!){repository(owner:"Khalid9814",name:"baloot-platform"){pullRequest(number:$n){headRefOid isDraft timelineItems(last:1,itemTypes:[READY_FOR_REVIEW_EVENT]){nodes{... on ReadyForReviewEvent{id createdAt}}}}}}'
    response=json.loads(run(['gh','api','graphql','-f','query='+query,'-F','n='+str(pr)]))
    current=response['data']['repository']['pullRequest']
    events=current['timelineItems']['nodes']
    if current.get('headRefOid')!=head or current.get('isDraft') is not False or len(events)!=1:
        raise ValueError('Ready event head/state not confirmed')
    event=events[0]
    if not isinstance(event.get('id'),str) or not event['id'] or event['id']==previous_event or utc(event['createdAt'])<utc(stamp):
        raise ValueError('Ready event predates this exact-head transition request')
    # Finish with another exact head/state read: timeline collection cannot
    # authorize a successor pushed while the transition was being observed.
    fresh=json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr}']))
    if fresh.get('state')!='open' or fresh.get('draft') is not False or fresh['head']['sha']!=head:
        raise ValueError('Ready head/state changed during event collection')
    row=dict(version=1,pr=pr,head=head,ready_at=event['createdAt'],event_id=event['id'],requested_at=stamp)
    atomic_json(Path(state)/f'ready-head-{pr}-{head}.json',row)
    # Retain historical Ready proof by exact head for plan completion.
    (Path(state)/f'ready-at-{pr}').write_text(head+' '+row['ready_at']+'\n')
    return row


def timestamp():return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def recover_ready(state,pr,head,repo):
    return request_ready(state,pr,head,repo,mode='recover')


def request_ready(state,pr,head,repo,mode='normal'):
    if type(pr) is not int or pr<=0 or not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('Ready requires exact PR/head')
    import fcntl
    from pr_lifecycle import save
    from plan_evidence_parts import github_mutations as mutations
    mutations.require_live_mutation()
    with (Path(state)/'.ready-mutation.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        pending=[]
        for purpose in ('normal','recovery','rekick'):
            path=Path(state)/f'ready-{purpose}-{pr}-{head}.json'
            if not path.exists():continue
            data=load(path)
            if data.get('pr')!=pr or data.get('head')!=head:raise ValueError('Ready intent identity differs')
            if (not data.get('complete') or not (Path(state)/f'ready-head-{pr}-{head}.json').exists()) and any(data.get(a+'_requested') for a in ('undo','ready')):pending.append(purpose)
            for action in ('undo','ready'):
                record=data.get(action+'_mutation')
                mutations.deadline(record,lambda:save(path,data,durable=True))
                mutations.escalation(state,record)
        if len(pending)>1 or (pending and mode!='recover' and pending[0]!=mode):
            raise ValueError('pending Ready action belongs to another purpose; reconcile existing journal without resending')
        active=pending[0] if pending else None
        if mode=='recover' and active=='rekick':mode='rekick'
        return _request_ready(state,pr,head,repo,mode,active)


def _request_ready(state,pr,head,repo,mode,active):
    """Shared Ready receipt/budget; normal retains its existing shell review gate."""
    import time
    from pr_lifecycle import save
    from plan_evidence_parts import github_mutations as mutations
    from merge_slot import candidate,git,run,REPO,pages,review_pass,threads_resolved,no_red,SUP
    if mode not in ('normal','recover','rekick'):raise ValueError('unknown Ready purpose')
    root=Path(state);proof=root/f'ready-head-{pr}-{head}.json'
    current=(root/'current').read_text().split()
    if not current or current[0]!=str(pr):raise ValueError('Ready recovery requires this PR current merge turn')
    def observe():
        row=json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr}']))
        if row.get('state')!='open' or row['head']['sha']!=head or type(row.get('draft'))!=bool:
            raise ValueError('Ready target moved during transition')
        return row
    p=observe()
    if proof.exists() and mode!='rekick' and not active:
        row=load(proof)
        if row.get('pr')!=pr or row.get('head')!=head or not row.get('event_id'):raise ValueError('Ready proof identity unreadable')
        if p['draft']:raise ValueError('Ready receipt exists but target is draft; reconcile without resending')
        return 'present'
    if mode=='recover' and active=='normal':
        if p['draft']:return 'normal-draft'  # re-enter the existing shell review gate before retry
        mode='normal'  # reconcile the same normal request, never synthesize an undo
    prefix={'normal':'normal','recover':'recovery','rekick':'rekick'}[mode]
    journal=root/f'ready-{prefix}-{pr}-{head}.json'
    if mode=='recover' and p['draft'] and not journal.exists():return 'normal-draft'
    admitted=candidate(repo,state,pr)
    if admitted['head']['sha']!=head:raise ValueError('Ready admission head changed')
    git(repo,'merge-base','--is-ancestor','origin/main',head)
    if not threads_resolved(pr):raise ValueError('Ready requires resolved threads')
    if mode!='normal' and not review_pass(state,pr,head,pages(f'issues/{pr}/comments?per_page=100')):
        raise ValueError('Ready recovery requires fresh review')
    if journal.exists():
        data=load(journal)
        if data.get('pr')!=pr or data.get('head')!=head or data.get('version')!=1:
            raise ValueError('Ready recovery intent differs')
        if data.get('complete') and proof.exists():
            receipt=load(proof)
            if receipt.get('pr')!=pr or receipt.get('head')!=head or receipt.get('event_id')!=data.get('ready_mutation',{}).get('confirmed',{}).get('event_id'):
                raise ValueError('completed Ready receipt differs')
            return 'present'
    else:
        if mode=='recover':
            checks=run(['bash',str(SUP/'checks-judge.sh'),head])
            rows=list(csv.reader(io.StringIO(checks),delimiter='\t'))
            if rows and not no_red(checks):return 'legacy-failure'
            if any(row[1]!='completed' for row in rows):return 'waiting'
        if mode=='rekick' and not (root/f'rekick-{head}').exists():
            inventory=json.loads(run(['gh','api',f'repos/{REPO}/actions/runs?head_sha={head}&event=pull_request&per_page=1']))
            if type(inventory.get('total_count')) is not int or inventory['total_count']!=0:
                raise ValueError('Ready rekick requires confirmed empty PR workflow inventory')
        data=dict(version=1,pr=pr,head=head,undo_requested=False,ready_requested=False)
        if proof.exists():data['previous_event']=load(proof).get('event_id')
        if mode=='rekick' and (root/f'rekick-{head}').exists():
            data.update(undo_requested=True,ready_requested=True,intent_at=(root/f'rekick-{head}').stat().st_mtime,
                        requested_at=datetime.fromtimestamp((root/f'rekick-{head}').stat().st_mtime,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        save(journal,data,durable=True)
    data.setdefault('intent_at',journal.stat().st_mtime)
    def persist():
        save(journal,data,durable=True)
        for action in ('undo','ready'):mutations.escalation(state,data.get(action+'_mutation'))
    def record(action):
        identity=dict(repo=REPO,pr=pr,head=head,purpose=mode,action=action)
        key=action+'_mutation'
        if key not in data:
            data[key]=mutations.legacy(identity,data['intent_at']) if data[action+'_requested'] else {}
            persist()
        row=data[key]
        if row and row.get('identity')!=identity:raise ValueError('Ready mutation identity differs')
        return row,identity
    if mode!='normal' and not data['ready_requested']:
        row,identity=record('undo')
        if not row.get('confirmed'):
            if not (mutations.requested(row) and observe()['draft']):
                if not mutations.requested(row) and observe()['draft']:raise ValueError('unowned draft transition')
                if row.get('attempts') and row['attempts'][-1]['kind']==mutations.REJECTED:
                    if mode=='recover':
                        checks=run(['bash',str(SUP/'checks-judge.sh'),head])
                        rows=list(csv.reader(io.StringIO(checks),delimiter='\t'))
                        if (rows and not no_red(checks)) or any(r[1]!='completed' for r in rows):return 'waiting'
                    else:
                        runs=json.loads(run(['gh','api',f'repos/{REPO}/actions/runs?head_sha={head}&event=pull_request&per_page=1']))
                        if type(runs.get('total_count')) is not int or runs['total_count']!=0:raise ValueError('Ready rekick inventory changed')
                def send_undo():return run(['gh','pr','ready',str(pr),'-R',REPO,'--undo'])
                def reserve_undo():data['undo_requested']=mutations.requested(row);persist()
                mutations.dispatch(row,identity,send_undo,reserve_undo)
            if not observe()['draft']:mutations.waiting(row,persist,time.time())
            mutations.confirm(row,dict(draft=True),persist)
    row,identity=record('ready')
    if not (mutations.requested(row) and observe()['draft'] is False):
        if not observe()['draft']:raise ValueError('unowned Ready transition; reconcile before mutation')
        if 'requested_at' not in data:data['requested_at']=timestamp();persist()
        def reserve_ready():data['ready_requested']=mutations.requested(row);persist()
        mutations.dispatch(row,identity,lambda:run(['gh','pr','ready',str(pr),'-R',REPO]),reserve_ready)
    if not mutations.requested(row) or row['attempts'][-1]['kind']==mutations.REJECTED:
        raise ValueError('unowned Ready event after definite refusal')
    try:
        # Every path finishes through the same exact-head, server-event verifier.
        receipt=ready_transition(state,pr,head,data['requested_at'],previous_event=data.get('previous_event'))
    except (OSError,ValueError,KeyError,TypeError):
        mutations.waiting(row,persist,time.time())
    mutations.confirm(row,dict(event_id=receipt['event_id'],ready_at=receipt['ready_at']),persist)
    data['complete']=True;persist()
    if mode=='rekick':save(root/f'rekick-{head}',receipt,durable=True)
    return 'recovered'


def publish_contract(state,pr,head,review,reference,input_sha256):
    execution=review.get('ci_execution',[]);dispositions=review.get('ci_applicability',[])
    if not isinstance(execution,list) or not isinstance(dispositions,list):raise ValueError('CI review contracts must be arrays')
    for x in execution:
        if (not isinstance(x,dict) or not isinstance(x.get('context'),str) or not x['context'] or
            not isinstance(x.get('steps'),list) or not x['steps'] or not all(isinstance(s,str) and s.strip() for s in x['steps']) or
            all(re.search(r'^(?:set up|complete job|post |check.?out)',s,re.I) for s in x['steps'])):
            raise ValueError('required execution needs exact context and mandatory step names')
    for x in dispositions:
        if (not isinstance(x,dict) or not isinstance(x.get('context'),str) or not x['context'] or
            x.get('disposition')!='not-applicable' or not isinstance(x.get('reason'),str) or not x['reason'].strip() or
            not isinstance(x.get('evidence'),str) or not x['evidence'].strip()):
            raise ValueError('skipped/neutral context needs explicit reason and checked applicability evidence')
    atomic_json(Path(state)/f'ci-contract-{pr}-{head}.json',dict(version=1,pr=pr,head=head,
        review_reference=reference,input_sha256=input_sha256,execution=execution,applicability=dispositions,task_required_contexts=review['task_required_contexts']))


def project(head,run_id,workflow,attempt,created,history,text,check_runs=None):
    """Losslessly retain each job attempt; only latest outcomes are displayed."""
    groups={}
    for row in csv.reader(io.StringIO(text),delimiter='\t'):
        if not row:continue
        if len(row)<4:raise ValueError('job inventory unreadable')
        meta=json.loads(row[4]) if len(row)>4 else {}
        groups.setdefault(row[0],[]).append((row,meta))
    for name,observations in sorted(groups.items()):
        row,meta=observations[-1]
        meta.update(provider='github-actions',head=head,run_id=run_id,workflow_id=workflow,
                    observed_attempt=attempt,workflow_created_at=created,workflow_history=history)
        if check_runs:
            observations_by_id={r.get('id'):r for page in check_runs for r in page if isinstance(r,dict)}
            check=observations_by_id.get(meta.get('check_id'),{})
            if check.get('head_sha')==head:meta['app_id']=check.get('app',{}).get('id')
        meta['failures']=[dict(run_id=run_id,workflow_id=workflow,job_id=m.get('job_id'),attempt=m.get('attempt'),context=name,conclusion=r[2])
                          for r,m in observations if r[1]=='completed' and r[2] not in ('success','neutral','skipped')]
        print('\t'.join(row[:4]+[json.dumps(meta,separators=(',',':'))]))


def authorization(state,head,failure,replacement,read=None,pr=None):
    try:
        a=load(Path(state)/f'timeout-rerun-{head}',read)
        return (a.get('head')==head and a.get('pr')==pr and a.get('diagnosis') and hashlib.sha256(a['diagnosis'].encode()).hexdigest()==a.get('diagnosis_sha256') and
            any(r.get('id')==failure['run_id']==replacement['run_id'] and r.get('attempt')==failure['attempt'] and
                r.get('confirmed_attempt')==failure['attempt']+1==replacement.get('attempt') and
                failure in r.get('failures',[]) and r.get('requested') is True for r in a.get('runs',[])))
    except (OSError,ValueError,KeyError,TypeError):return False


def adjudicate(text,required,state,head,pr=None,read=None):
    rows=list(csv.reader(io.StringIO(text),delimiter='\t'))
    if not rows or not required or any(len(r)<5 or r[1]!='completed' for r in rows):return False
    if pr is None:
        # Historical consumers know only a head; retained exact-head contract is
        # unambiguous and the same read callback inventories every consumed byte.
        matches=list(Path(state).glob(f'ci-contract-*-{head}.json'))
        if len(matches)!=1:return False
        pr=load(matches[0],read).get('pr')
    try:
        c=load(Path(state)/f'ci-contract-{pr}-{head}.json',read)
        ready=load(Path(state)/f'ready-head-{pr}-{head}.json',read)
        if (c.get('version')!=1 or c.get('head')!=head or c.get('pr')!=pr or
            ready.get('head')!=head or ready.get('pr')!=pr or not isinstance(ready.get('event_id'),str) or not ready['event_id']):return False
        era=utc(ready['ready_at'])
        # The exact independently-reviewed task contract, not arbitrary local
        # skip claims, produces applicability and mandatory execution names.
        cid=c['review_reference'][1]
        publication=load(Path(state)/'review-publications'/f'{cid}.json',read)
        if (publication.get('pr')!=pr or publication.get('head')!=head or publication.get('reference')!=c['review_reference'] or
            publication.get('deployment',{}).get('input_sha256')!=c['input_sha256'] or
            publication.get('record',{}).get('ci_execution',[])!=c['execution'] or
            publication.get('record',{}).get('ci_applicability',[])!=c['applicability'] or
            publication.get('record',{}).get('task_required_contexts')!=c.get('task_required_contexts')):return False
        task_contexts=c.get('task_required_contexts')
        if not isinstance(task_contexts,list) or not all(isinstance(x,str) and x for x in task_contexts):return False
        from required_checks import context,matches as bound_match
        required_by_name={context(r):r for r in required}
        task_required=set(required_by_name)|set(task_contexts)
        if not all(any(bound_match(row,req) and row[2]=='success' for row in rows) for req in required):return False
        def matches(key,context):return key==context or key.endswith(' / '+context)
        def disposition(key):
            return (not any(matches(key,n) for n in task_required) and
                    any(d.get('context')==key and d.get('disposition')=='not-applicable' and d.get('reason') and d.get('evidence') for d in c['applicability']))
        seen=set()
        for row in rows:
            key,status,conclusion,url=row[:4];m=json.loads(row[4])
            if m.get('head')!=head:return False
            if conclusion in ('neutral','skipped'):
                if not disposition(key):return False
                continue
            if conclusion!='success' or m.get('prior_status_failure'):return False
            for failure in m.get('failures',[]):
                if not authorization(state,head,failure,m,read,pr):return False
            # A different successful workflow run cannot erase an older failure
            # on the same head. Controlled authorization names the original run.
            if any(h.get('id')!=m.get('run_id') and h.get('conclusion') in ('failure','cancelled','timed_out','action_required','startup_failure')
                   for h in m.get('workflow_history',[])):return False
            for context in task_required:
                if not matches(key,context):continue
                if context in required_by_name and not any(bound_match(row,req) for req in required if __import__('required_checks').context(req)==context):continue
                if m.get('provider')!='github-actions' or not all(type(m.get(k))==int and m[k]>0 for k in ('run_id','workflow_id','job_id','attempt')):return False
                contract=next((x for x in c['execution'] if x.get('context')==key),None)
                if not contract or not contract.get('steps'):return False
                if utc(m['started_at'])<era:return False
                steps=m.get('steps',[])
                for name in contract['steps']:
                    step=next((s for s in steps if s.get('name')==name),None)
                    if not step or step.get('status')!='completed' or step.get('conclusion')!='success' or utc(step['started_at'])<era:return False
                seen.add(context)
        return task_required<=seen
    except (OSError,ValueError,TypeError,KeyError):return False


def json_pages(text):
    decoder=json.JSONDecoder();result=[];remaining=text.strip()
    while remaining:
        value,end=decoder.raw_decode(remaining)
        if not isinstance(value,list):raise ValueError('check-run page unreadable')
        result.append(value);remaining=remaining[end:].strip()
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['project','check','ready','recover-ready','request-ready','rekick-ready']);p.add_argument('--state');p.add_argument('--pr',type=int);p.add_argument('--head',required=True)
    p.add_argument('--repo');p.add_argument('--required');p.add_argument('--stamp');p.add_argument('--run',type=int);p.add_argument('--workflow',type=int);p.add_argument('--attempt',type=int);p.add_argument('--created');p.add_argument('--history',default='[]')
    checks=p.add_mutually_exclusive_group();checks.add_argument('--check-runs',default='[]');checks.add_argument('--check-runs-file');a=p.parse_args()
    try:
        if a.command=='project':
            check_runs=Path(a.check_runs_file).read_text() if a.check_runs_file else a.check_runs
            project(a.head,a.run,a.workflow,a.attempt,a.created,json.loads(a.history),sys.stdin.read(),json_pages(check_runs))
        elif a.command=='ready':ready_transition(a.state,a.pr,a.head,a.stamp)
        elif a.command in ('recover-ready','request-ready','rekick-ready'):
            outcome=request_ready(a.state,a.pr,a.head,a.repo,mode={'recover-ready':'recover','request-ready':'normal','rekick-ready':'rekick'}[a.command])
            print(outcome)
            return 11 if outcome=='waiting' or (outcome=='recovered' and a.command!='request-ready') else 0
        elif not adjudicate(sys.stdin.read(),json.loads(a.required),a.state,a.head,a.pr):return 1
        return 0
    except (OSError,ValueError,TypeError,KeyError) as error:print('CI contract refused: '+str(error),file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
