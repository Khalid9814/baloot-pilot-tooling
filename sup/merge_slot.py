"""Single merge-slot ordering and owner-request readiness (cases s/u/z).

Read-only collection is separate from the pure scheduler. Readiness is computed
from Git ancestry, current-head CI and the independent exact-head review. A local
approval marker alone is never enough. Only the supervisor records owner answers.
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
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import required_checks
from merge_enforcement import candidate, github_approval, git, owner_merge, run, SUP, BLOCKING_LABELS

REPO='Khalid9814/baloot-platform'


def write_blockers(state, stage, rows, now=None):
    """A complete stage scan replaces only that stage's durable observations."""
    import fcntl
    from pr_lifecycle import save
    now = time.time() if now is None else now
    root = Path(state)
    with (root/'.merge-blockers.mutex').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root/'merge-blockers.json'
        data = json.loads(path.read_text()) if path.exists() else {}
        previous = data.get(stage, [])
        for row in rows:
            identity = {k: row.get(k) for k in ('pr', 'head', 'reason_code', 'dependency')}
            old = next((r for r in previous if all(r.get(k) == v for k, v in identity.items())), {})
            row.update(stage=stage, first_seen=old.get('first_seen', now), last_seen=now)
        data[stage] = rows
        save(path, data, durable=True)


def row_blockers(rows):
    result = []
    for row in rows:
        if row.get('pilot') is False:
            continue
        reason = None
        if row.get('collection_error'):
            reason, dependency, status = 'candidate-observation-failed', 'GitHub/readiness', 'unknown'
        elif row.get('held'):
            reason, dependency, status = 'policy-held', 'owner/policy', 'inhibited'
        elif not row.get('prepared'):
            reason, dependency, status = 'not-prepared', 'prep', 'inhibited'
        elif row.get('owner_merge'):
            reason, dependency, status = 'owner-merge-required', 'owner', 'inhibited'
        elif row.get('github') and not (row.get('approved') and slot_ready(row)):
            reason, dependency, status = 'owner-readiness-wait', 'approval/CI/review', 'retry'
        if reason:
            result.append(dict(pr=row['number'], head=row.get('head', ''), reason_code=reason,
                               dependency=dependency, status=status, detail=row.get('collection_error', '')))
    return result


def observe_order(state, rows):
    write_blockers(state, 'order', row_blockers(rows))
    # A full fresh inventory positively retires waits for closed, superseded or
    # returned-to-prep candidates. A failed candidate observation retires none.
    path = Path(state)/'merge-blockers.json'
    recorded = json.loads(path.read_text())
    current = {r['number']: r for r in rows}
    for stage, blockers in recorded.items():
        if not stage.startswith(('admission-', 'gate-', 'checkout-')) or not blockers:
            continue
        old = blockers[0]; row = current.get(old.get('pr'))
        if row and row.get('collection_error'):
            continue
        if (row is None or not row.get('prepared') or row.get('held') or
                (old.get('head') and old['head'] != row.get('head'))):
            write_blockers(state, stage, [])


def classify_scheduled(state, health):
    """main_health already proved schedule-only suite provenance; retain that proof."""
    from pr_lifecycle import save
    head = health.get('head', '')
    rows = health.get('scheduled', [])
    if not re.fullmatch('[0-9a-f]{40}', head) or not isinstance(rows, list):
        raise ValueError('scheduled health provenance missing')
    known = [r for r in rows if isinstance(r, str) and re.fullmatch(r'(?i).*\bCodeQL\b.* \[check [0-9]+\]', r)]
    unknown = [r for r in rows if r not in known]
    if known:
        path = Path(state)/('nightly-classification-'+head+'.json')
        save(path, dict(head=head, classification='codeql-nonfreezing', dependency='main_health/schedule-only',
                        checks=known), durable=True)
        alert = Path(state)/('ESCALATE-nightly-'+head[:8])
        # Only retire a legacy alert whose complete recorded inventory is covered.
        expected = f"scheduled run red on main {head}: {', '.join(rows)} (detection only, lesson 136)\n"
        if not unknown and alert.is_file() and not alert.is_symlink() and alert.read_text() == expected:
            alert.rename(alert.with_name(alert.name+'.handled-codeql-nonfreezing'))
    return unknown


def ready(row):
    return (row.get('up_to_date') is True and row.get('green') is True and
            row.get('review_pass') is True and row.get('state','OPEN') == 'OPEN')


def slot_ready(row):
    # Lesson 325: draft required checks run only after slot entry marks Ready.
    return (row.get('up_to_date') is True and row.get('no_red') is True and
            row.get('review_pass') is True and row.get('state','OPEN')=='OPEN')


def no_red(text):
    rows=list(csv.reader(io.StringIO(text),delimiter='\t',strict=True))
    return bool(rows) and all(len(r)>=3 and r[1] in ('queued','in_progress','completed','waiting','pending','requested') and
        (r[1]!='completed' or r[2] in ('success','neutral','skipped')) for r in rows)


def askable(row, kind='GITHUB-APPROVAL'):
    if kind=='GITHUB-APPROVAL':
        # GITHUB-EARLY-DIFF-ASK: reviewed drafts ask before Ready-only CI.
        return (row.get('state','OPEN')=='OPEN' and row.get('up_to_date') is True and
                row.get('review_pass') is True and row.get('github') is True and not row.get('owner_merge'))
    return ready(row) and kind=='MERGE-APPROVAL' and row.get('owner_merge') is True


def ordered(rows):
    eligible=[r for r in rows if r.get('prepared') and not r.get('held') and not r.get('owner_merge') and
              (not r.get('github') or (r.get('approved') is True and slot_ready(r)))]
    return sorted(eligible,key=lambda r:(not (r.get('github') and r.get('approved') and slot_ready(r)),
                                        not r.get('priority'),not r.get('first'),r['number']))


def required_green(check_text, required, state=None, head=None, pr=None, read=None):
    if not required_checks.valid(required):return False
    if state is not None:
        from ci_contract import adjudicate
        return adjudicate(check_text,required,state,head,pr,read)
    rows=list(csv.reader(io.StringIO(check_text),delimiter='\t',strict=True))
    if not rows or not required or any(len(r)<3 for r in rows):
        return False
    if any(r[1]!='completed' or r[2] not in ('success','neutral','skipped') for r in rows):
        return False
    return all(any(required_checks.matches(r,name) and r[2]=='success' for r in rows) for name in required)


def inventory_summary(text, required, **binding):
    """The active shell slot and final authorization share schema/adjudication."""
    rows=list(csv.reader(io.StringIO(text),delimiter='\t',strict=True))
    if (not required_checks.valid(required) or not rows or
        any(len(r)<4 or r[1] not in ('queued','in_progress','completed','waiting','pending','requested') for r in rows)):
        raise ValueError('invalid CI inventory')
    bad=[r for r in rows if r[1]=='completed' and r[2] not in ('success','skipped','neutral')]
    return len(bad),sum(r[2]!='cancelled' for r in bad),required_green(text,required,**binding)


def review_reference(comment,pr):
    from plan_records import utc
    cid=comment.get('id');url=comment.get('html_url');stamp=comment.get('updated_at')
    if (type(cid)!=int or cid<=0 or url not in {f'https://github.com/{REPO}/{kind}/{pr}#issuecomment-{cid}' for kind in ('issues','pull')} or
        comment.get('issue_url')!=f'https://api.github.com/repos/{REPO}/issues/{pr}' or not comment.get('user',{}).get('login')):
        raise ValueError('review comment metadata missing or mismatched')
    if not isinstance(stamp,str):raise ValueError('review update time missing')
    utc(stamp)
    return url,cid,stamp


def review_verdict(comments,head,pr,read=None):
    if not isinstance(comments,list):return ('none','')
    found=[]
    from review_contract import eligible
    for c in comments:
        if not eligible(c,read):continue
        # Only fetched GitHub metadata and a full exact-head verdict count. The
        # account can still impersonate a reviewer: signing is owner-deferred.
        verdicts=re.findall(r'^Claude review (PASS|CHANGES REQUESTED) at head '+re.escape(head)+r'\b',c.get('body',''),re.M)
        if not verdicts:continue
        url,cid,stamp=review_reference(c,pr)
        from plan_records import utc
        created=c.get('created_at')
        if not isinstance(created,str):raise ValueError('review creation time missing')
        utc(created)
        if utc(stamp)<utc(created):raise ValueError('review update predates creation')
        found.append((utc(created),cid,'PASS' if verdicts[-1]=='PASS' else 'CHANGES',url))
    if not found:return ('none','')
    last=max(found)
    return last[2],last[3]


def review_pass(state, pr, head, comments, collector_text=None, api=None, read=None, packet_inventory=None):
    if collector_text is None:
        if not (Path(state)/'sup-reviewed').is_file():return False
        collector_text=(Path(state)/'sup-reviewed').read_text()
    verdict,url=review_verdict(comments,head,pr,read)
    if verdict!='PASS':return False
    c=next(c for c in comments if c.get('html_url')==url)
    from review_contract import accepted
    if not accepted(state,pr,head,c,comments,api,read,packet_inventory):return False
    reference=[str(x) for x in review_reference(c,pr)]
    # Legacy three-column rows expire: they cannot detect edits since marking.
    return any(len(r)==6 and r[:2]==[str(pr),head] and r[3:]==reference
               for line in collector_text.splitlines() for r in [line.split()])


def threads_resolved(pr):
    # Same conservative page-boundary rule as threads.sh: unreadable or truncated
    # thread inventories never establish a fully resolved review.
    query='query($n:Int!){repository(owner:"Khalid9814",name:"baloot-platform"){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}'
    result=json.loads(run(['gh','api','graphql','-f','query='+query,'-F','n='+str(pr)]))
    threads=result['data']['repository']['pullRequest']['reviewThreads']
    return threads['pageInfo']['hasNextPage'] is False and all(t['isResolved'] is True for t in threads['nodes'])


def validate_target(row,pr,head=None,branch=None,base=None):
    """Canonical task target, shared by ordering and the final transaction."""
    if not isinstance(row,dict):raise ValueError('candidate target is not an object')
    h=row.get('head',{});b=row.get('base',{})
    if not isinstance(h,dict) or not isinstance(b,dict):raise ValueError('candidate head/base unreadable')
    if not all(isinstance(x.get('repo'),dict) for x in (h,b)):raise ValueError('candidate repositories unreadable')
    if (row.get('number')!=pr or b.get('ref')!='main' or
        (b.get('repo') or {}).get('full_name')!=REPO or (h.get('repo') or {}).get('full_name')!=REPO or
        not isinstance(h.get('ref'),str) or not h['ref'] or h['ref']=='main' or
        not re.fullmatch('[0-9a-f]{40}',h.get('sha') or '') or not re.fullmatch('[0-9a-f]{40}',b.get('sha') or '') or
        (head is not None and h['sha']!=head) or (branch is not None and h['ref']!=branch) or
        (base is not None and b['sha']!=base)):
        raise ValueError('candidate repository/base/branch/head differs from the judged target')


def controlled_rerun(state, pr, head, run_ids, diagnosis_file=None):
    """One requested rerun per workflow, consumed only by an observed new attempt.

    A lost POST response is uncertain. Reconciliation reads it again, never
    blindly re-sends it; the supervisor can reconcile failed initiation.
    """
    from agreement_producer import atomic_json
    root=Path(state);intent=root/f'timeout-rerun-intent-{head}.json';receipt=root/f'timeout-rerun-{head}'
    if receipt.exists():return
    if (not re.fullmatch('[0-9a-f]{40}',head) or not run_ids or
        any(type(n)!=int or n<=0 for n in run_ids)):
        raise ValueError('controlled rerun requires exact head and workflow run ids')
    def save(data, path=intent):
        atomic_json(path,data)
        with path.open('rb') as f:os.fsync(f.fileno())
        fd=os.open(root,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def workflow(n):
        r=json.loads(run(['gh','api',f'repos/{REPO}/actions/runs/{n}']))
        if (r.get('id')!=n or r.get('head_sha')!=head or r.get('event')!='pull_request' or
            type(r.get('run_attempt'))!=int or r['run_attempt']<1):
            raise ValueError('rerun workflow identity differs')
        return r
    if intent.exists():
        data=json.loads(intent.read_text())
        if data.get('pr')!=pr or data.get('head')!=head or [r['id'] for r in data['runs']]!=sorted(set(run_ids)):
            raise ValueError('controlled rerun intent differs; reconciliation required')
    else:
        inventory=json.loads(run(['gh','api',f'repos/{REPO}/actions/runs?head_sha={head}&per_page=100','--paginate','--slurp']))
        if (not isinstance(inventory,list) or not inventory or
            any(not isinstance(page,dict) or not isinstance(page.get('workflow_runs'),list) for page in inventory)):
            raise ValueError('active-run inventory unreadable')
        if any(r.get('status')!='completed' for page in inventory for r in page['workflow_runs']):
            raise ValueError('active replacement run; controlled rerun waits')
        if diagnosis_file is None:raise ValueError('controlled rerun requires retained failure diagnosis')
        import hashlib
        diagnosis=Path(diagnosis_file).read_text()
        if not diagnosis.strip() or len(diagnosis.encode())>1048576:raise ValueError('failure diagnosis missing or oversized')
        data=dict(pr=pr,head=head,runs=[],diagnosis=diagnosis,diagnosis_sha256=hashlib.sha256(diagnosis.encode()).hexdigest())
        for n in sorted(set(run_ids)):
            r=workflow(n)
            if r.get('status')!='completed':raise ValueError('rerun workflow is busy')
            attempt=r['run_attempt']
            job_pages=json.loads(run(['gh','api',f'repos/{REPO}/actions/runs/{n}/attempts/{attempt}/jobs?per_page=100','--paginate','--slurp']))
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
    for r in data['runs']:
        current=workflow(r['id'])
        if current['run_attempt']>r['attempt']:
            if current['run_attempt']!=r['attempt']+1:raise ValueError('rerun exceeded one authorized attempt')
            if not r['requested']:raise ValueError('unowned rerun attempt; reconciliation required')
            r['confirmed_attempt']=current['run_attempt'];save(data);continue
        if not r['requested']:
            if current.get('status')!='completed':raise ValueError('rerun workflow is busy')
            r['requested']=True;save(data)  # durable before the potentially ambiguous POST
            run(['gh','api','-X','POST',f"repos/{REPO}/actions/runs/{r['id']}/rerun-failed-jobs"])
        current=workflow(r['id'])
        if current['run_attempt']<=r['attempt']:
            raise ValueError('rerun initiation unconfirmed; intent retained, no code repair')
        if current['run_attempt']!=r['attempt']+1:raise ValueError('rerun exceeded one authorized attempt')
        r['confirmed_attempt']=current['run_attempt'];save(data)
    save(data,receipt)


def checkout_candidate(repo, pr):
    """Admit only a successfully checked-out, freshly verified canonical PR."""
    row=json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr}']))
    validate_target(row,pr)
    if row.get('state')!='open':raise ValueError('checkout candidate is not open')
    branch=row['head']['ref'];head=row['head']['sha']
    git(repo,'fetch','-q','origin',branch)
    git(repo,'checkout','-q','-B',branch,'origin/'+branch)
    if (git(repo,'rev-parse','HEAD').strip()!=head or
        git(repo,'rev-parse','origin/'+branch).strip()!=head or
        git(repo,'rev-parse','--abbrev-ref','HEAD').strip()!=branch):
        raise ValueError('candidate checkout branch/head differs')
    fresh=json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr}']))
    validate_target(fresh,pr,head,branch)
    if fresh.get('state')!='open':raise ValueError('candidate closed during checkout')
    return branch,head


def completion_command(state, pr, repo):
    """Bounded completion check used by the final merge guard."""
    return ['timeout','--kill-after=5','110',sys.executable,str(SUP/'merge_enforcement.py'),
            'merge','--pr',str(pr),'--repo',str(repo),'--state',str(state)]


def final_authorization(state, pr, head, repo=None, base=None):
    """Refresh mutable owner/PR authorization immediately before the head-bound PUT.

    This runs after ordering under the existing merge/request lock. API failures
    refuse this candidate; they do not turn observation into a global gate.
    """
    state = Path(state)
    if not re.fullmatch(r'[0-9a-f]{40}', head or ''):
        raise ValueError('final merge head is unreadable')
    # Finish potentially long CI/thread reads before refreshing mutable owner
    # authorization. A hold arriving during that work must still prevent PUT.
    from main_health import observe, permitted
    health = observe()
    if not threads_resolved(pr):
        raise ValueError('final candidate has unresolved or unreadable review threads')
    # Global ordering/health work has finished. Re-read all mutable candidate
    # evidence in this process; never reuse the earlier merge-gate snapshot.
    required=json.loads(run(['gh','api','--jq',
        '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[]] | unique_by([.context,.integration_id])',
        f'repos/{REPO}/rules/branches/main']))
    if not required_checks.valid(required):
        raise ValueError('final required contexts unreadable')
    checks=run(['bash',os.environ.get('GA_CHECKS_JUDGE',str(SUP/'checks-judge.sh')),head])
    if not required_green(checks,required,state=state,head=head,pr=pr):raise ValueError('final candidate checks changed or incomplete')
    comments=pages(f'issues/{pr}/comments?per_page=100')
    from merge_producer import bot_verdict
    if not review_pass(state,pr,head,comments) or bot_verdict(comments,head) not in ('clean','findings'):
        raise ValueError('final candidate reviews changed or incomplete')
    if repo is not None:
        # Reuse the installed policy, including its staged merge-record switch.
        # This refreshes consumed source versions and owner decisions after the
        # long global scans, in a fresh enforcement process with no provider cache.
        run(completion_command(state, pr, repo))
    pauses = json.loads(run(['gh', 'api', f'repos/{REPO}/issues?state=open&labels=autopilot:pause&per_page=100']))
    if not isinstance(pauses, list) or pauses:
        raise ValueError('owner pause or unreadable pause state')
    row = json.loads(run(['gh', 'api', f'repos/{REPO}/pulls/{pr}']))
    if row['state'] != 'open' or row['head']['sha'] != head:
        raise ValueError('final candidate is closed or its head changed')
    if repo is not None:
        # The checkout still names the branch and base used by the gate. A
        # retarget or a moved main invalidates that evidence even on the same head.
        if git(repo,'rev-parse','HEAD').strip()!=head:raise ValueError('judged checkout head changed')
        validate_target(row,pr,head,git(repo,'rev-parse','--abbrev-ref','HEAD').strip(),
                        base if base is not None else git(repo,'rev-parse','origin/main').strip())
    labels = row['labels']
    if not isinstance(labels, list) or any(not isinstance(l, dict) or not isinstance(l.get('name'), str) for l in labels):
        raise ValueError('final candidate labels unreadable')
    if {l['name'] for l in labels} & BLOCKING_LABELS:
        raise ValueError('final candidate is held, escalated or awaiting repair')
    if not permitted(health, {l['name'] for l in labels}):
        raise ValueError('main CI red or unreadable; only priority repairs may merge')
    # Read local stops last, after the network reads, so a stop during collection
    # is observed as well. The existing lock serializes owner-request changes.
    from pr_lifecycle import transact
    transact(state,pr,'check')
    if (state / 'STOP').exists() or not (state / 'MERGE_APPROVED').is_file():
        raise ValueError('owner stopped or revoked automatic merging')


def pages(endpoint):
    data=json.loads(run(['gh','api',f'repos/{REPO}/'+endpoint,'--paginate','--slurp']))
    if not isinstance(data,list) or any(not isinstance(p,list) for p in data):raise ValueError('incomplete API pages')
    return [r for page in data for r in page]


def api_candidate(p):
    return dict(number=p['number'],title=p['title'],headRefOid=p['head']['sha'],headRefName=p['head']['ref'],
                labels=p['labels'],files=None,state=p['state'].upper(),target=p)


def collect(repo,state,pr_number=None,early_ask=False):
    if pr_number is None:
        raw=json.loads(run(['gh','pr','list','-R',REPO,'--state','open','--limit','200','--json',
                            'number,title,headRefOid,headRefName,files,labels']))
        if len(raw)>=200:raw=[api_candidate(p) for p in pages('pulls?state=open&base=main&per_page=100')]
    else:
        raw=[api_candidate(json.loads(run(['gh','api',f'repos/{REPO}/pulls/{pr_number}'])))]
    required=None
    if not early_ask:
        required=json.loads(run(['gh','api','--jq',
            '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[]] | unique_by([.context,.integration_id])',
            f'repos/{REPO}/rules/branches/main']))
        if not required_checks.valid(required):
            raise ValueError('required contexts unreadable')
    rows=[]
    for p in raw:
        try:
            target=p.get('target') or json.loads(run(['gh','api',f'repos/{REPO}/pulls/{p["number"]}']))
            validate_target(target,p['number'],p['headRefOid'],p['headRefName'])
            row=collect_row(repo,state,p,required)
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
            print(f"WARN owner-readiness #{p['number']} refused: {error}",file=sys.stderr)
            row=dict(number=p['number'],head=p['headRefOid'],pilot='autopilot' in {l['name'] for l in p['labels']},prepared=False,held=True,
                     up_to_date=False,green=False,review_pass=False,collection_error=str(error))
        rows.append(row)
    return rows


def collect_row(repo,state,p,required):
    import hashlib
    if required is not None and not required_checks.valid(required):
        raise ValueError('required contexts unreadable')
    labels={l['name'] for l in p['labels']}
    files=p.get('files')
    paths=([f['filename'] for f in pages(f"pulls/{p['number']}/files?per_page=100")]
           if files is None or len(files)>=100 else [f['path'] for f in files])
    if not paths:raise ValueError('candidate paths unavailable')
    row=dict(number=p['number'],head=p['headRefOid'],title=p['title'],branch=p['headRefName'],pilot='autopilot' in labels,
             task_code='CI-READY-2-P1B3B' if '(CI-READY-2-P1B3B)' in p['title'] else '',
             github=any(f.startswith('.github/') for f in paths),owner_merge=owner_merge(paths),
             prepared='autopilot:prepared' in labels,held=bool(labels & BLOCKING_LABELS),
             priority='autopilot:priority' in labels,first='autopilot:first' in labels,state=p.get('state','OPEN'),
             up_to_date=False,green=False,review_pass=False,approved=False)
    if row['github'] or row['owner_merge']:
        early_github_ask=required is None and row['github'] and not row['owner_merge']
        if required is None and not early_github_ask:
            required=json.loads(run(['gh','api','--jq','[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[]] | unique_by([.context,.integration_id])',f'repos/{REPO}/rules/branches/main']))
            if not required_checks.valid(required):raise ValueError('required contexts unreadable')
        git(repo,'fetch','-q','origin','main',f'pull/{p["number"]}/head:refs/remotes/pr/{p["number"]}')
        if git(repo,'rev-parse',f'pr/{p["number"]}').strip()!=row['head']:
            raise ValueError('head changed during owner-readiness collection')
        check=subprocess.run(['git','-C',str(repo),'merge-base','--is-ancestor','origin/main',row['head']],capture_output=True)
        if check.returncode not in (0,1):raise ValueError('ancestry unreadable')
        row['up_to_date']=check.returncode==0
        if early_github_ask:
            row.update(green=False,no_red=False,ruleset_ready=False)
        else:
            # CI observation may be pending or unreadable on drafts. It controls
            # merge eligibility, never the owner's early exact-diff question.
            try:
                text=run(['bash',os.environ.get('GA_CHECKS_JUDGE',str(SUP/'checks-judge.sh')),row['head']])
                row['green']=required_green(text,required,state=state,head=row['head'],pr=p['number'])
                row['no_red']=no_red(text)
                ruleset_required=[]
                for name in ('classifier','game-protocol-contract-index'):
                    ruleset_required.extend([r for r in required if required_checks.context(r)==name] or [name])
                row['ruleset_ready']=required_green(text,ruleset_required,state=state,head=row['head'],pr=p['number'])
            except (OSError,ValueError,subprocess.SubprocessError):
                row.update(green=False,no_red=False,ruleset_ready=False)
        comments=pages(f"issues/{p['number']}/comments?per_page=100")
        row['review_pass']=review_pass(state,p['number'],row['head'],comments)
        if row['github'] and not row['owner_merge']:
            diff=git(repo,'diff','--no-ext-diff','--no-textconv','--full-index','origin/main...'+row['head'],'--','.github')
            row['diff']=hashlib.sha256(diff.encode()).hexdigest()
            row['approved']=github_approval(state,p['number'],row['head'],row['diff'])
    return row


def request_rows(repo,state,number,requests):
    """Target plus recorded pause/approval holders; no open-PR readiness scan."""
    data=requests.load();heads={number:None}
    for r in (data['active'],data['ruleset_next']):
        if r is not None:heads[r['pr']]=r['head']
    for p in Path(state).glob('owner-approved-github-*'):
        match=re.fullmatch(r'owner-approved-github-([0-9]+)',p.name)
        if match:heads.setdefault(int(match[1]),None)
    rows=[]
    for n,head in sorted(heads.items()):
        try:rows.extend(collect(repo,state,n,early_ask=n==number))
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
            if n==number:raise
            rows.append(dict(number=n,head=head,collection_error=str(e),prepared=False,held=True))
    return rows


def ruleset_execution(state,repo,plan=None):
    plan=Path(plan or os.environ.get('PILOT_PLAN','/home/khalid/work/codex-tasks/master-plan.json'))
    from enforce_plan import load
    if load(plan,state) is None:return None
    from plan_completion import live_completion
    engine=live_completion(plan,state,repo)
    from owner_requests import Requests
    return Requests(state,time.time()).valid_execution(engine.ruleset_execution())


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('command',choices=['order','owner-paths','guard','reserve','checkout','rerun','blocker','scheduled'])
    p.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    p.add_argument('--state',default=str(SUP.parent/'baloot-state'))
    p.add_argument('--outbox');p.add_argument('--question-file');p.add_argument('--asked-marker');p.add_argument('--wake')
    p.add_argument('--diff');p.add_argument('--base');p.add_argument('--runs',type=int,nargs='+')
    p.add_argument('--diagnosis-file');p.add_argument('--head');p.add_argument('--pr',type=int);p.add_argument('--kind',default='GITHUB-APPROVAL')
    p.add_argument('--stage');p.add_argument('--reason');p.add_argument('--dependency',default='');p.add_argument('--detail',default='')
    p.add_argument('--status',choices=['retry','unknown','inhibited','healthy'],default='retry')
    p.add_argument('--health-json')
    a=p.parse_args(argv)
    try:
        if a.command=='scheduled':
            print(', '.join(classify_scheduled(a.state,json.loads(a.health_json))))
            return 0
        if a.command=='blocker':
            if not a.stage:raise ValueError('blocker stage required')
            rows=[] if a.status=='healthy' else [dict(pr=a.pr,head=a.head or '',reason_code=a.reason,
                dependency=a.dependency,status=a.status,detail=a.detail)]
            write_blockers(a.state,a.stage,rows)
            return 0
        if a.command=='rerun':
            controlled_rerun(a.state,a.pr,a.head,a.runs,a.diagnosis_file);return 0
        if a.command=='checkout':
            print(' '.join(checkout_candidate(a.repo,a.pr)));return 0
        if a.command=='owner-paths':
            return 1 if owner_merge(git(a.repo,'diff','--no-ext-diff','--no-textconv','--name-only','origin/main...'+a.head).splitlines()) else 0
        # Filled before stdout is published; callers fail closed on non-zero.
        from owner_requests import Requests
        requests=Requests(a.state,time.time())
        # The slot holds .baloot.lock across entry and final authorization. No
        # earlier readiness rows are reused: refresh the candidate and all current
        # request/approval holders, including grants recorded since the entry scan.
        targeted=a.command=='reserve' or (a.command=='guard' and a.head)
        rows=request_rows(a.repo,a.state,a.pr,requests) if targeted else collect(a.repo,a.state)
        if a.command=='reserve':
            row=next((r for r in rows if r['number']==a.pr and r['head']==a.head),None)
            if row is None:raise ValueError('request head changed')
            if a.kind=='GITHUB-APPROVAL' and (row.get('diff')!=a.diff or not re.fullmatch('[0-9a-f]{40}',a.base or '')):
                raise ValueError('question diff/base missing or changed before reservation')
            execution=requests.current_execution(rows,ruleset_execution(a.state,a.repo))
            if not all((a.outbox,a.question_file,a.asked_marker,a.wake)):
                raise ValueError('reserve requires an outbox, question, marker and wake command')
            from owner_requests import publish_question
            import shlex
            block=Path(a.question_file).read_text()
            def fresh():
                r=collect(a.repo,a.state,a.pr,early_ask=a.kind=='GITHUB-APPROVAL')[0]
                if r.get('diff')!=a.diff:raise ValueError('question diff changed')
                if git(a.repo,'rev-parse','origin/main').strip()!=a.base:raise ValueError('question main changed')
                return r
            requests.reserve(row,a.kind,rows,execution,
                recollect=lambda:(request_rows(a.repo,a.state,a.pr,requests),ruleset_execution(a.state,a.repo)),revalidate=fresh,
                publish=lambda request:publish_question(a.outbox,block,f'ghask-{a.pr}-{a.head[:12]}',shlex.split(a.wake),a.asked_marker,state=a.state))
            return 0
        execution=requests.current_execution(rows,ruleset_execution(a.state,a.repo))
        decision=requests.decision(rows,execution)
        if a.command=='order':
            observe_order(a.state,rows)
        if decision['pause']:
            if a.command=='order':
                write_blockers(a.state,'order',[dict(pr=decision.get('next'),head='',reason_code='owner-request-pause',dependency='owner',status='inhibited')])
            if a.command=='guard':return 13
            print('');return 0
        result=ordered(rows)
        if decision['next']:
            result=sorted(result,key=lambda r:r['number']!=decision['next'])
        priority=next((r for r in result if r.get('github') and r.get('approved') and slot_ready(r)),None)
        if a.command=='guard':
            if a.head:
                if not re.fullmatch('[0-9a-f]{40}',a.base or ''):raise ValueError('final guard requires the judged base SHA')
                final_authorization(a.state,a.pr,a.head,repo=a.repo,base=a.base)
            return 12 if ((decision['next'] and decision['next']!=a.pr) or (not decision['next'] and priority and priority['number']!=a.pr)) else 0
        (Path(a.state)/'owner-merge-priority').write_text(str(decision['next'] or (priority['number'] if priority else ''))+'\n')
        print(' '.join(str(r['number']) for r in result))
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        if a.command=='order':
            write_blockers(a.state,'order',[dict(pr=None,head='',reason_code='ordering-observation-failed',dependency='GitHub/ruleset/readiness',status='unknown',detail=str(error))])
        print('merge-slot refused: '+str(error),file=sys.stderr)
        return 1


if __name__=='__main__': sys.exit(main())
