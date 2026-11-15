"""Typed durable outcomes; only observed owned server state authorizes receipts."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import time

CONFIRMED = 'confirmed'
REJECTED = 'definitely_rejected'
UNCERTAIN = 'uncertain'
MAX_ATTEMPTS, DEADLINE, BACKOFF = 3, 900, 60


@dataclass(frozen=True)
class Outcome:
    kind: str
    reason: str
    transient: bool = False
    retry_after: int = BACKOFF


def require_live_mutation():
    if os.environ.get('BALOOT2_SHADOW','1')!='0':raise ValueError('shadow mode suppresses GitHub mutation; explicit live opt-in required')


def response(text, *, graphql=False, expected=None):
    """Parse one complete gh --include response; never infer from exit status."""
    head, separator, body = text.replace('\r\n', '\n').partition('\n\n')
    lines = head.splitlines()
    status = re.fullmatch(r'HTTP/\S+ (\d{3})(?: .*)?', lines[0]) if lines else None
    if not separator or not status:
        return Outcome(UNCERTAIN, 'response-unreadable')
    code = int(status[1])
    headers = {}
    for line in lines[1:]:
        key, sep, value = line.partition(':')
        if not sep or key.lower() in headers:
            return Outcome(UNCERTAIN, 'headers-unreadable')
        headers[key.lower()] = value.strip()
    if not headers.get('x-github-request-id'):
        return Outcome(UNCERTAIN, 'server-receipt-missing')
    try:
        data = json.loads(body) if body.strip() else None
    except ValueError:
        return Outcome(UNCERTAIN, 'body-unreadable')
    if code >= 500:
        return Outcome(UNCERTAIN, 'server-error-after-send')
    if graphql and isinstance(data,dict) and data.get('errors'):
        return Outcome(UNCERTAIN, 'graphql-error-may-follow-commit')
    delay = headers.get('retry-after', '')
    delay = max(BACKOFF, min(DEADLINE, int(delay))) if delay.isdigit() else BACKOFF
    if code == 429 and isinstance(data, dict) and isinstance(data.get('message'), str):
        return Outcome(REJECTED, 'http-rate-limit', True, delay)
    if code in (401, 403, 404, 422) and isinstance(data, dict) and isinstance(data.get('message'), str):
        return Outcome(REJECTED, 'http-refusal-' + str(code))
    if graphql and code == 200 and isinstance(data, dict):
        errors = data.get('errors')
        # GraphQL errors may accompany a committed mutation. Only the caller's
        # exact state/event observation can close that ambiguity.
        if errors or not isinstance(data.get('data'), dict) or expected is None:
            return Outcome(UNCERTAIN, 'graphql-result-unconfirmed')
        value=data['data'].get(expected[0])
        pull=value.get('pullRequest') if isinstance(value,dict) else None
        if not isinstance(pull,dict) or pull.get('id')!=expected[1] or pull.get('isDraft') is not expected[2]:
            return Outcome(UNCERTAIN, 'graphql-mutation-identity-differs')
    elif code != 201 or data is not None:
        return Outcome(UNCERTAIN, 'mutation-result-unconfirmed')
    return Outcome(CONFIRMED, 'server-accepted-observation-required')


def transport(argv, read):
    """Preserve the public run(argv) seam while collecting API response bytes."""
    require_live_mutation()
    graphql = argv[:3] == ['gh', 'pr', 'ready']
    if graphql:
        pr = int(argv[3]); repo = argv[argv.index('-R') + 1]
        target = json.loads(read(['gh', 'api', f'repos/{repo}/pulls/{pr}']))
        node = target.get('node_id')
        if not isinstance(node, str) or not node:
            raise ValueError('Ready mutation node id missing')
        method = 'convertPullRequestToDraft' if '--undo' in argv else 'markPullRequestReadyForReview'
        query = 'mutation($id:ID!){' + method + '(input:{pullRequestId:$id}){pullRequest{id isDraft}}}'
        command = ['gh', 'api', 'graphql', '--include', '-f', 'query=' + query, '-f', 'id=' + node]
    else:
        command = [*argv, '--include']
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return Outcome(UNCERTAIN, 'transport-response-lost')
    # stdout contains the HTTP envelope even on gh's nonzero status. Do not
    # persist stderr: it is not a server acceptance/refusal receipt.
    return response(result.stdout, graphql=graphql, expected=(method,node,'--undo' in argv) if graphql else None)


def requested(record):
    return bool(record and record.get('attempts'))


def dispatch(record, identity, send, persist, *, now=None):
    """One effect at most per call. Caller persists this same record in its journal."""
    # Explicit now is a frozen fixture instant; production samples its clock twice.
    clock = time.time if now is None else lambda: now
    now = clock()
    if not record:
        record.update(identity=identity, attempts=[], deadline=now + DEADLINE)
    if record.get('identity') != identity or not isinstance(record.get('attempts'), list):
        raise ValueError('mutation journal identity differs')
    attempts = record['attempts']
    if len(attempts) > MAX_ATTEMPTS:
        raise ValueError('mutation attempt budget invalid')
    if attempts:
        last = attempts[-1]
        if last.get('kind') not in (CONFIRMED, REJECTED, UNCERTAIN):
            raise ValueError('mutation outcome unreadable')
        if last['kind'] != REJECTED or last.get('transient') is not True:
            return waiting(record, persist, now)
        if len(attempts) == MAX_ATTEMPTS or now >= record['deadline']:
            return waiting(record, persist, now, exhausted=True)
        if now < last['retry_at']:
            raise ValueError('mutation definite transient refusal; bounded backoff')
    attempts.append(dict(at=now, kind=UNCERTAIN, reason='reserved-before-transport'))
    persist()  # SIGKILL here, including before send(), must never allow resend.
    try:
        outcome = send()
    except Exception:
        outcome = Outcome(UNCERTAIN, 'transport-exception')
    if not isinstance(outcome, Outcome):
        outcome = Outcome(UNCERTAIN, 'transport-result-without-receipt')
    received_at=max(now,clock())
    attempts[-1].update(asdict(outcome), response_received_at=received_at, retry_at=received_at + outcome.retry_after)
    persist()
    return outcome


def waiting(record, persist, now, exhausted=False):
    if exhausted or now >= record['deadline']:
        record['escalated'] = True
        record['escalation'] = 'mutation-reconciliation-required'
        persist()
        raise ValueError('mutation deadline/budget exhausted; supervisor reconciliation required; no resend')
    last=record['attempts'][-1]
    if last['kind']==REJECTED:
        raise ValueError('mutation definitely rejected; '+('bounded retry after backoff' if last.get('transient') else 'supervisor reconciliation required; no automatic retry'))
    raise ValueError('mutation unconfirmed; observe only, intent retained without resending')


def legacy(identity, at):
    """Existing requested-before-transport journals cannot prove rejection."""
    return dict(identity=identity, deadline=at + DEADLINE, attempts=[
        dict(at=at, kind=UNCERTAIN, reason='legacy-requested-without-response')])


def confirm(record, evidence, persist):
    if not requested(record) or record['attempts'][-1].get('kind') == REJECTED:
        raise ValueError('unowned mutation observed; reconcile before receipt')
    record['confirmed'] = evidence
    record.pop('escalated', None); record.pop('escalation', None)
    persist()


def escalation(state, record):
    """One stable supervisor artifact per exact action; never a resend token."""
    import hashlib
    from pr_lifecycle import save
    if not record:return
    key=hashlib.sha256(json.dumps(record['identity'],sort_keys=True).encode()).hexdigest()
    path=Path(state)/('ESCALATE-mutation-'+key+'.json')
    if record.get('escalated'):
        save(path,dict(identity=record['identity'],deadline=record['deadline'],
                       status='supervisor-reconciliation-required',attempts=record['attempts']),durable=True)
    elif record.get('confirmed') and path.exists():path.unlink()


def deadline(record, persist, now=None):
    now=time.time() if now is None else now
    if record and not record.get('confirmed') and now>=record['deadline']:
        record.update(escalated=True,escalation='mutation-reconciliation-required');persist()


def rerun(state, pr, head, run_ids, diagnosis_file, run, repo):
    """Bound rerun effects; only an observed owned successor consumes the receipt."""
    from agreement_producer import atomic_json
    root=Path(state);intent=root/f'timeout-rerun-intent-{head}.json';receipt=root/f'timeout-rerun-{head}'
    if receipt.exists():
        recorded=json.loads(receipt.read_text())
        if (recorded.get('pr')!=pr or recorded.get('head')!=head or
                [r['id'] for r in recorded['runs']]!=sorted(set(run_ids)) or
                any(r.get('requested') is not True or r.get('confirmed_attempt')!=r['attempt']+1 for r in recorded['runs'])):
            raise ValueError('controlled rerun receipt identity differs')
        return
    if (not re.fullmatch('[0-9a-f]{40}',head) or not run_ids or
        any(type(n)!=int or n<=0 for n in run_ids)):
        raise ValueError('controlled rerun requires exact head and workflow run ids')
    def save(data, path=intent):
        atomic_json(path,data)
        with path.open('rb') as f:os.fsync(f.fileno())
        fd=os.open(root,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        for row in data['runs']:escalation(root,row.get('mutation'))
    def workflow(n):
        r=json.loads(run(['gh','api',f'repos/{repo}/actions/runs/{n}']))
        if (r.get('id')!=n or r.get('head_sha')!=head or r.get('event')!='pull_request' or
            type(r.get('run_attempt'))!=int or r['run_attempt']<1):
            raise ValueError('rerun workflow identity differs')
        return r
    def idle_inventory():
        inventory=json.loads(run(['gh','api',f'repos/{repo}/actions/runs?head_sha={head}&per_page=100','--paginate','--slurp']))
        if (not isinstance(inventory,list) or not inventory or
            any(not isinstance(page,dict) or not isinstance(page.get('workflow_runs'),list) for page in inventory)):
            raise ValueError('active-run inventory unreadable')
        if any(r.get('status')!='completed' for page in inventory for r in page['workflow_runs']):
            raise ValueError('active replacement run; controlled rerun waits')
    if intent.exists():
        data=json.loads(intent.read_text())
        if data.get('pr')!=pr or data.get('head')!=head or [r['id'] for r in data['runs']]!=sorted(set(run_ids)):
            raise ValueError('controlled rerun intent differs; reconciliation required')
    else:
        idle_inventory()
        if diagnosis_file is None:raise ValueError('controlled rerun requires retained failure diagnosis')
        import hashlib
        diagnosis=Path(diagnosis_file).read_text()
        if not diagnosis.strip() or len(diagnosis.encode())>1048576:raise ValueError('failure diagnosis missing or oversized')
        data=dict(pr=pr,head=head,runs=[],diagnosis=diagnosis,diagnosis_sha256=hashlib.sha256(diagnosis.encode()).hexdigest())
        for n in sorted(set(run_ids)):
            r=workflow(n)
            if r.get('status')!='completed':raise ValueError('rerun workflow is busy')
            attempt=r['run_attempt']
            job_pages=json.loads(run(['gh','api',f'repos/{repo}/actions/runs/{n}/attempts/{attempt}/jobs?per_page=100','--paginate','--slurp']))
            if not isinstance(job_pages,list) or any(not isinstance(p,dict) or not isinstance(p.get('jobs'),list) for p in job_pages):
                raise ValueError('rerun failing attempt jobs unreadable')
            failures=[]
            for p in job_pages:
                for j in p['jobs']:
                    if j.get('run_id')!=n or j.get('run_attempt',attempt)!=attempt or type(j.get('id'))!=int or not j.get('name'):
                        raise ValueError('rerun failing job identity differs')
                    if j.get('status')=='completed' and j.get('conclusion') not in ('success','neutral','skipped'):
                        failures.append(dict(run_id=n,workflow_id=r['workflow_id'],job_id=j['id'],attempt=attempt,context=j['name'],conclusion=j['conclusion']))
            if not failures:raise ValueError('controlled rerun has no retained failing attempt')
            data['runs'].append(dict(id=n,attempt=attempt,requested=False,failures=failures))
        save(data)
    data.setdefault('intent_at',intent.stat().st_mtime);save(data)
    for r in data['runs']:
        identity=dict(repo=repo, pr=pr, head=head, run=r['id'], attempt=r['attempt'], action='rerun-failed-jobs')
        if 'mutation' not in r:
            r['mutation']=legacy(identity,data['intent_at']) if r['requested'] else {}
            save(data)
        if r['mutation'] and r['mutation'].get('identity')!=identity:raise ValueError('rerun mutation identity differs')
        deadline(r['mutation'],lambda:save(data))
        current=workflow(r['id'])
        if current['run_attempt']==r['attempt']:
            if current['status']!='completed':raise ValueError('workflow became active before rerun')
            def persist():
                r['requested']=requested(r['mutation'])
                save(data)
            if r['mutation'].get('attempts') and r['mutation']['attempts'][-1]['kind']==REJECTED:idle_inventory()
            dispatch(r['mutation'],identity,
                lambda:run(['gh','api','-X','POST',f"repos/{repo}/actions/runs/{r['id']}/rerun-failed-jobs"]),persist)
            current=workflow(r['id'])
        if current['run_attempt']<=r['attempt']:
            waiting(r['mutation'],lambda:save(data),time.time())
        if current['run_attempt']!=r['attempt']+1:raise ValueError('rerun attempt advanced beyond authorization')
        confirm(r['mutation'],dict(run=r['id'],attempt=current['run_attempt']),lambda:save(data))
        r['confirmed_attempt']=current['run_attempt'];save(data)
    save(data,receipt)
