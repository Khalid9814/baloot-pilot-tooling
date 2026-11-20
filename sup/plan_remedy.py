#!/usr/bin/env python3
"""One deterministic packet remedy from prep's existing chooser diagnostic.

Only khalidWorks runs roadmap remedies: both hosts' claims use its mutex.
The mutex guards reservation, not model execution (children also need claims).
A separate flock lives through execution; inherited by the child, it cannot be
stolen by guessing that an old heartbeat means a process is dead.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

from packet_fields import HEADER, pilot_branches
from plan_scope import effective_expected_files
from agreement_eligibility import eligible

ROOT = Path(__file__).resolve().parents[1]
TASKS = Path('/home/khalid/work/codex-tasks')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
HEARTBEAT_SECONDS = 10
STARVATION_SECONDS = 3600
AGREEMENT_TOOLING = ('agreement-producer.py', 'agreement_producer.py',
                     'packet-position.py', 'isolate.py', 'isolation_audit.py', 'isolation_strace.py',
                     'packet_agreement.py', 'agreement_debate.py')


@dataclass(frozen=True)
class RequestState:
    transition: str | None
    completion_criteria: str
    next_state: str = 'RERUN_CHOOSER'


# The chooser constructs requests through packet_request; the remedy dispatches
# this same algebra. Every transition has an explicit supervisor recovery exit.
REQUEST_STATES = {
    'SCOPE_MEASUREMENT': RequestState('SCOPE_MEASUREMENT', 'Measure only the current verified source-plan open scope with current Owner constraints and independent proofs; retain packet bytes and rerun chooser.'),
    'MATERIALIZE': RequestState(None, 'Retain the exact plan-referenced original candidate and source proof at the bound packet path; rerun chooser, then obtain agreement.'),
    'REMEASURE': RequestState(None, 'Measure scope at current origin/main; obtain reviewed scope resolution and any required owner authority, then renew agreement and dry-run.'),
    'PLAN_FIX': RequestState(None, 'Install an authorized reviewed effective-plan correction for the bound slice; keep adopted plan bytes immutable, then rerun chooser.'),
    'WRITE': RequestState('AGREEMENT', 'Retain the bound invalid existing packet for review; obtain a new revision through source-backed agreement, then rerun chooser. Existing bytes must not be silently overwritten.'),
    'AMEND': RequestState('AGREEMENT', 'Retain the bound original; resolve the amendment against the effective plan and obtain a new agreed revision, then rerun chooser.'),
    'AGREEMENT': RequestState('AGREEMENT', 'Resolve the bound agreement inputs or outstanding owner decision through verified authority; resume agreement, then rerun chooser.'),
    'REWRITE': RequestState('REWRITE', 'Review the bound administrative mismatch; retain the original and obtain a corrected agreed revision or authorized scope resolution, then renew dry-run and rerun chooser.'),
    'DRY_RUN': RequestState('DRY_RUN', 'Inspect the bound dry-run refusal and retained evidence; obtain reviewed scope resolution and any required canonical owner authority for gaps, renew agreement and dry-run, then rerun chooser. Never infer approval from a refusal.'),
}
UNKNOWN_REQUEST = RequestState(None, 'Review the bound unknown request against the chooser/remedy protocol; install a reviewed protocol correction, then rerun chooser.')


def packet_request(request, **fields):
    # Fail at emission if a future chooser state lacks a declared consumer.
    REQUEST_STATES[request]
    return dict(request=request, **fields)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix='.'+path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as out:
            json.dump(value, out, sort_keys=True)
            out.write('\n'); out.flush(); os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def log(root, sid, message):
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    with Path(os.environ.get('BALOOT_LOG', str(root/'baloot-log.txt'))).open('a') as out:
        for line in str(message).splitlines():
            out.write(f'{stamp} [plan-remedy] {sid}: {line}\n')


def report_from_prep(path, selection=None, chooser_rc=None, state=None):
    if selection is not None:
        # publish_action completes before a successful --slice-id call returns.
        # Failed/killed chooser calls cannot authorize an older durable report.
        if chooser_rc not in (0, 1) or not Path(path).is_file():
            return {}
        saved=json.loads(Path(path).read_text())
        result=saved['details']
        if 'result_path' in saved:
            if state is None:state=Path(path).parent
            relative=saved['result_path']
            if not isinstance(relative,str):return {}
            relative_path=Path(relative);target=Path(state)/relative_path
            artifact_root=Path(state)/'plan-next-action-results'
            if (relative_path.is_absolute() or '..' in relative_path.parts or
                    relative_path.parts[:1]!=('plan-next-action-results',) or artifact_root.is_symlink() or
                    target.is_symlink() or not target.is_file()):
                return {}
            raw=target.read_bytes()
            if (len(raw)!=saved.get('result_bytes') or
                    hashlib.sha256(raw).hexdigest()!=saved.get('result_sha256')):
                return {}
            result=json.loads(raw)
        if (chooser_rc == 0 and result.get('result') == 'ADMIT' and
                result.get('slice', {}).get('slice_id') == selection):
            return result
        if chooser_rc == 1 and selection == 'NO_TASK' and result.get('result') == 'PACKET_REQUEST':
            return result
        return {}
    # --slice-id prints NO_TASK on stdout and the full result on stderr.
    # Never act on a durable action file from a different/older chooser call.
    for line in Path(path).read_text().splitlines():
        if line.startswith('plan-next: {'):
            result = json.loads(line[len('plan-next: '):])
            if result.get('result') == 'PACKET_REQUEST':
                return result
    return {}


@contextmanager
def reservation(state, sid):
    """Reserve under the existing central claim lock, fail closed if busy."""
    with (state/'.claimlock.mutex').open('a') as claim:
        try:
            fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
            return
        lock = (state/'plan-remedy.lock').open('a+')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            yield None
            return
        fcntl.flock(claim, fcntl.LOCK_UN)
        stopped = threading.Event()

        def beat(status='running'):
            # Keep the flock inode: do not atomically replace the lock file.
            lock.seek(0); lock.truncate()
            json.dump(dict(pid=os.getpid(), host='khalidWorks', slice_id=sid,
                           heartbeat=time.time(), status=status), lock)
            lock.flush(); os.fsync(lock.fileno())

        def heartbeat():
            while not stopped.wait(HEARTBEAT_SECONDS):
                beat()

        worker = threading.Thread(target=heartbeat, daemon=True)
        try:
            beat(); worker.start()
            yield lock.fileno()
        finally:
            stopped.set()
            if worker.ident is not None:
                worker.join()
            try:
                beat('idle')
            finally:
                lock.close()


def load_allowed(state, remedy, sid):
    from agreement_producer_parts.remedy_pressure import allowed
    return allowed(state, remedy, sid, time.time(), STARVATION_SECONDS, atomic_json)


def clear_deferral(state, sid, remedy):
    path = state/'plan-remedy-deferred.json'
    if path.exists():
        deferred = json.loads(path.read_text())
        deferred.pop(sid+':'+remedy, None)
        atomic_json(path, deferred)


def agreement_tooling(root):
    paths = [p for directory in (root, root/'sup') for p in directory.iterdir()
             if p.is_file() and p.suffix in ('.py', '.sh', '.json')]
    return dict(files={str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)},
                generation=os.environ.get('AP3_LANDED_GENERATION'))


def retry_number(prior, now):
    """Reservation proves no prior child is executing; unknown outcomes reconcile."""
    if not prior: return 1
    if prior.get('status') not in ('failed', 'running'): return None
    count = prior.get('attempt', 1)
    if count >= 3 or now - prior.get('finished', prior.get('started', now)) < 60 * count:
        return None
    return count + 1


def retry_alert(state, sid, remedy, record):
    path=state/('ESCALATE-remedy-'+sid+'-'+remedy+'.json')
    if record.get('status') in ('failed','running') and record.get('attempt',0)>=3:
        atomic_json(path,
                    dict(record,reason='remedy infrastructure retry budget exhausted; supervisor recovery required'))
    elif record.get('status')=='succeeded':path.unlink(missing_ok=True)


def agreement_error(previous):
    """Only errors may be retried for tooling changes, never a real dispute.

    Producer classifies all post-input non-Disagreement errors as failed.
    Escalated pre-input validation errors have no inputs.md in round inventory.
    Unknown legacy escalations remain held rather than guessing their cause.
    """
    if previous.get('status') == 'failed':
        return True
    rounds = previous.get('rounds', [])
    return (previous.get('status') == 'escalated' and bool(rounds)
            and all(row.get('status') == 'failed' and
                    'inputs.md' not in row.get('files', {}) for row in rounds)
            and not previous.get('plan_scope', {}).get('error')
            and previous.get('reason') != 'pilot requires effective expected_files before debate')


def packet_path(state, s, request, *, allow_absent=False):
    source = s.get('packet_source') or 'baloot-state/plan-packets/'+s['slice_id']+'.md'
    if not isinstance(source, str) or not source.startswith('baloot-state/'):
        raise ValueError('packet source outside state')
    relative = Path(source[len('baloot-state/'):])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('unsafe packet source')
    path = state/relative
    absent = allow_absent and not os.path.lexists(path)
    if path.resolve() != path.absolute() or (not path.is_file() and not absent):
        raise ValueError('packet must be a regular non-symlink state file')
    if Path(request.get('packet', path)).absolute() != path.absolute():
        raise ValueError('request packet differs from effective plan')
    return path


def administrative_packet(raw, s, scope):
    """Replace owned sections; retain every other byte, including free prose."""
    from agreement_sources import PLAN_ISSUE
    if scope['error'] or not scope['expected_files']:
        raise ValueError(scope['error'] or 'no effective expected_files')
    values = dict(ISSUE_NUMBER=PLAN_ISSUE, TASK_CODE=s['slice_id'],
                  TASK_TITLE=s['title'], OBJECTIVE=s['objective'],
                  **pilot_branches(s['slice_id']),
                  EXPECTED_FILES=json.dumps(scope['expected_files'], ensure_ascii=False))
    if any(not isinstance(v, str) or not v.strip() or len(v.splitlines()) != 1
           for v in values.values()):
        raise ValueError('plan administrative fields must be nonempty single lines')
    text = raw.decode('utf-8')
    lines = text.splitlines(keepends=True)
    found, result = set(), []
    # Only single-line administrative copies can safely be replaced. Multiline
    # content may be agent prose; leave it for the existing supervisor channel.
    for i, line in enumerate(lines):
        key = line.partition(':')[0]
        if key not in values:
            result.append(line)
            continue
        if i+1 < len(lines) and lines[i+1].strip() and not HEADER.match(lines[i+1]):
            raise ValueError('ambiguous multiline administrative field '+key)
        if key not in found:
            ending = '\r\n' if line.endswith('\r\n') else '\n'
            result.append(key+': '+values[key]+ending)
            found.add(key)
    missing = ''.join(key+': '+value+'\n' for key, value in values.items() if key not in found)
    return (missing+''.join(result)).encode('utf-8')


def run_child(command, env, fd, root, sid, timeout, *, state=None):
    from plan_remedy_parts.child_output import run_child as retained_run
    return retained_run(command,env,fd,root,sid,timeout,state=state,logger=log)


def supervisor_wait(state, s, request, reason=None, *, binding=None):
    """One deduplicated supervisor task bound to exact request/plan/packet inputs."""
    spec = REQUEST_STATES.get(request['request'], UNKNOWN_REQUEST)
    packet_sha256, packet_problem = None, None
    packet = request.get('packet')
    try:
        path = packet_path(state, s, request, allow_absent=True)
        packet = str(path)
        if path.exists():
            packet_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError) as error:
        packet_problem = str(error)
    directory = state/'plan-remedy-waits'; directory.mkdir(exist_ok=True)
    row = dict(version=2, status='WAITING_SUPERVISOR', owner='supervisor',
               slice_id=s['slice_id'], request=request['request'],
               reason=reason or request.get('why', ''), packet=packet,
               request_sha256=digest(request), effective_slice_sha256=digest(s),
               packet_sha256=packet_sha256, packet_binding_problem=packet_problem,
               binding=binding, completion_criteria=spec.completion_criteria,
               next_state=spec.next_state)
    row['wait_id'] = digest(row)
    target = directory/(s['slice_id']+'.json')
    if not target.exists() or json.loads(target.read_text()) != row:
        atomic_json(target, row)
    return row


def attempted_wait(state, s, request, identity, record):
    return supervisor_wait(state, s, request,
                           'Automatic remedy outcome requires supervisor review: '+str(record.get('status')),
                           binding=dict(input_sha256=record.get('input_sha256', digest(identity)),
                                        base=identity['base'], scope_sha256=digest(identity['scope']),
                                        status=record.get('status'), rc=record.get('rc')))


def tick(report, a):
    requests = report.get('packet_requests', [])
    if report.get('result') not in ('PACKET_REQUEST', 'ADMIT') or not requests:
        return 0
    sid = requests[0].get('slice_id', 'unknown')
    if os.environ.get('BALOOT_HOST', 'khalidWorks') != 'khalidWorks':
        log(a.root, sid, 'SKIP authoritative-host remedies only')
        return 0
    for request in requests:  # chooser already supplies plan order
        sid=request.get('slice_id','unknown')
        with reservation(a.state, sid) as fd:
            if fd is None:
                log(a.root, sid, 'SKIP claim/remedy lock busy')
                return 0
            from plan_overlays import load_effective
            from plan_owner import Owner
            from agreement_producer_parts.input_context import options, arguments
            plan = load_effective(a.plan, a.state, a.repo, a.completions, context=options(a))
            owner = Owner(plan, a.ledger.read_text, a.chain.read_text, state=a.state)
            by_id = {s['slice_id']: s for s in plan['slices']}
            attempts = a.state/'plan-remedy-attempts'
            attempts.mkdir(exist_ok=True)
            sid, remedy = request['slice_id'], request['request']
            if not ID.fullmatch(sid) or sid not in by_id:
                raise ValueError('request slice is not in the effective plan')
            s = by_id[sid]
            spec = REQUEST_STATES.get(remedy, UNKNOWN_REQUEST)
            if spec.transition is None:
                supervisor_wait(a.state, s, request)
                log(a.root, sid, remedy+' WAITING_SUPERVISOR plan-remedy-waits/'+sid+'.json')
                continue
            if spec.transition == 'SCOPE_MEASUREMENT':
                from scope_production.requests import dispatch
                result=dispatch(request, s, a, fd, run_child, log, load_allowed, plan=plan)
                if result.acted:return result.rc
                continue
            writing = remedy == 'WRITE'
            if remedy == 'AMEND':
                if not eligible(request, s, a.state):
                    supervisor_wait(a.state, s, request, 'AMEND request differs from effective packet state')
                    log(a.root, sid, 'AMEND WAITING_SUPERVISOR request differs from effective packet state')
                    continue
            # New packets use AGREEMENT's load gate and input/attempt fences.
            remedy = spec.transition
            if s.get('kind') != 'PR' or s.get('status') not in ('TODO', 'QUEUED'):
                supervisor_wait(a.state, s, request, 'slice no longer executable')
                log(a.root, sid, 'WAITING_SUPERVISOR slice no longer executable')
                continue
            if not load_allowed(a.state, remedy, sid):
                from agreement_producer_parts.remedy_pressure import describe
                log(a.root, sid, 'SKIP governor pressure threshold '+remedy+' '+describe(a.state, sid, remedy))
                continue
            from agreement_producer_parts.remedy_pressure import recovery_capacity
            if not recovery_capacity(a.root, a.state, sid, remedy, atomic_json):
                log(a.root, sid, 'SKIP bounded governor recovery awaits fresh capacity '+remedy)
                continue
            path = packet_path(a.state, s, request, allow_absent=writing)
            if writing and (not eligible(request, s, a.state) or os.path.lexists(path)):
                supervisor_wait(a.state, s, request, 'packet exists or slice no longer TO_WRITE')
                log(a.root, sid, 'WRITE SKIP packet exists or slice no longer TO_WRITE; WAITING_SUPERVISOR')
                continue
            raw = None if writing else path.read_bytes()
            scope = effective_expected_files(s, owner)
            if scope['error']:
                supervisor_wait(a.state, s, request, scope['error'])
                log(a.root, sid, 'WAITING_SUPERVISOR '+scope['error'])
                continue
            base = getattr(a, 'base', None) or subprocess.check_output(['git', '-C', str(a.repo), 'rev-parse',
                                            'origin/main^{commit}'], text=True, timeout=30).strip()
            if not re.fullmatch('[0-9a-f]{40}', base):
                raise ValueError('repository base is not a commit SHA')
            env = dict(os.environ, PILOT_ROOT=str(a.root), PILOT_REPO=str(a.repo),
                       BALOOT_STATE=str(a.state), PILOT_ISOLATION_STATE=str(a.state))
            evidence = None
            signature = None
            tooling = None
            questions = []
            if remedy == 'AGREEMENT':
                evidence_path = a.evidence_dir/(sid+'.json')
                if not os.path.lexists(evidence_path):
                    # Bootstrap and consume under this reservation and measured
                    # base, so a second tick cannot change the base between them.
                    command = [sys.executable, str(a.root/'sup/agreement_inputs.py'),
                               '--slice-id', sid, '--base', base, '--repo', str(a.repo),
                               '--tasks', str(a.plan.parent), '--state', str(a.state),
                               '--output-dir', str(a.evidence_dir), '--refresh', *arguments(options(a))]
                    log(a.root, sid, 'AGREEMENT INPUTS EXEC '+json.dumps(command))
                    rc = 1
                    try:
                        rc = run_child(command, env, fd, a.root, sid, 300,state=a.state)
                        if rc == 0 and not evidence_path.is_file():
                            raise ValueError('generator did not create agreement inputs')
                    except (OSError, ValueError, subprocess.SubprocessError, InterruptedError) as error:
                        rc = 1
                        log(a.root, sid, 'AGREEMENT INPUTS ERROR '+str(error))
                    log(a.root, sid, 'AGREEMENT INPUTS RESULT rc='+str(rc))
                    if rc != 0:
                        return rc
                else:
                    from agreement_inputs import generate
                    try:
                        generate(sid, tasks=a.plan.parent, repo=a.repo, base=base,
                                 output_dir=a.evidence_dir, state=a.state, owner=owner, refresh=True, context=options(a))
                    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                        log(a.root, sid, 'AGREEMENT INPUTS ERROR '+str(error))
                        continue  # This slice stays blocked; later requests can progress.
                evidence = json.loads(evidence_path.read_text())
                questions = evidence.get('open_questions', [])
                if not isinstance(questions, list) or not all(isinstance(q, str) for q in questions):
                    raise ValueError('open_questions must be a list of strings')
                if questions:
                    from agreement_inputs import answered_inputs
                    refreshed = answered_inputs(sid, evidence, owner)
                    if refreshed != evidence:
                        atomic_json(evidence_path, refreshed)
                        evidence = refreshed
                        questions = evidence['open_questions']
                signature = digest(dict(slice=s, evidence=evidence, base=base, plan_scope=scope))
                last = a.agreements/'.rounds'/sid/'last.json'
                previous = json.loads(last.read_text()) if last.exists() else {}
                from agreement_producer_parts.scheduling import owner_selection
                try: decision = owner_selection(previous, signature, a.agreements, sid, owner) if not questions else None
                except (OSError, ValueError, KeyError, TypeError) as error:
                    supervisor_wait(a.state, s, request, 'owner selection refused: '+str(error))
                    log(a.root, sid, 'WAITING_OWNER selection refused: '+str(error))
                    continue
                if (not questions and previous.get('signature') == signature and
                        ((previous.get('status') == 'owner-decision' and decision is None) or
                         (previous.get('status') == 'escalated' and not agreement_error(previous)))):
                    log(a.root, sid, 'SKIP unchanged agreement '+previous['status'])
                    continue
                # The producer's semantic signature remains compatible with its
                # saved rounds; the remedy's attempt signature also binds code.
                tooling = agreement_tooling(a.root)
            identity = dict(slice=s, request=remedy,
                            packet=None if raw is None else hashlib.sha256(raw).hexdigest(),
                            scope=scope, base=base, evidence=evidence)
            if remedy == 'AGREEMENT' and decision is not None: identity['owner_selection'] = decision
            guard = attempts/(digest(identity)+'.json')
            semantic = json.loads(guard.read_text()) if guard.exists() else {}
            tooling = agreement_tooling(a.root)
            identity['tooling'] = tooling
            if tooling is not None:
                identity['agreement_signature'] = signature
            key = digest(identity)
            receipt = attempts/(key+'.json')
            prior = json.loads(receipt.read_text()) if receipt.exists() else semantic
            if prior.get('status') == 'failed' and prior.get('tooling') != tooling:
                prior = {}  # a repaired qualified generation gets a fresh bounded budget
            attempt = retry_number(prior, time.time())
            if attempt is None:
                retry_alert(a.state, sid, remedy, prior)
                if prior.get('status') in ('semantic-refusal', 'succeeded') or prior.get('attempt', 0) >= 3:
                    attempted_wait(a.state, s, request, identity, prior)
                log(a.root, sid, remedy+' SKIP input already attempted '+key)
                continue
            replacement = None
            if remedy == 'REWRITE':
                try:
                    replacement = administrative_packet(raw, s, scope)
                except (ValueError, UnicodeError) as error:
                    supervisor_wait(a.state, s, request, str(error), binding=identity)
                    log(a.root, sid, remedy+' WAITING_SUPERVISOR '+str(error))
                    continue
                if replacement == raw:
                    supervisor_wait(a.state, s, request, 'no pilot-derived field changes', binding=identity)
                    log(a.root, sid, remedy+' WAITING_SUPERVISOR no pilot-derived field changes')
                    continue
            record = dict(slice_id=sid, request=remedy, input_sha256=key,
                          status='running', pid=os.getpid(), started=time.time(), attempt=attempt)
            receipts = [guard, receipt]
            if tooling is not None:
                record['tooling'] = tooling
                record['agreement_signature'] = identity['agreement_signature']
            for receipt in receipts:
                atomic_json(receipt, record)  # crash/unknown outcome never silently retries
            clear_deferral(a.state, sid, remedy)
            log(a.root, sid, remedy+' START input='+key)
            rc = 1
            try:
                if questions:
                    # The channel binds this stable key to the exact question
                    # bytes and handles deduplication/uncertain delivery durably.
                    for question in dict.fromkeys(questions):
                        from agreement_inputs import question_key
                        command = ['bash', str(a.root/'sup/owner-ask.sh'), question_key(sid, question), question]
                        log(a.root, sid, 'AGREEMENT OWNER-ASK EXEC '+json.dumps(command, ensure_ascii=False))
                        rc = 1
                        rc = run_child(command, env, fd, a.root, sid, 300,state=a.state)
                        log(a.root, sid, 'AGREEMENT OWNER-ASK RESULT rc='+str(rc))
                        if rc != 0:
                            break
                    return rc  # finally seals the attempt; never start a debate
                if replacement is not None:
                    if path.read_bytes() != raw:
                        raise ValueError('packet changed before administrative rewrite')
                    # Preserve packet mode and atomically install derived fields.
                    temp_fd, temp_name = tempfile.mkstemp(prefix='.plan-remedy-', dir=path.parent)
                    try:
                        with os.fdopen(temp_fd, 'wb') as out:
                            os.fchmod(out.fileno(), path.stat().st_mode & 0o777)
                            out.write(replacement); out.flush(); os.fsync(out.fileno())
                        # Reserve post-rewrite inputs BEFORE installing them too.
                        identity['packet'] = hashlib.sha256(replacement).hexdigest()
                        receipts.append(attempts/(digest(identity)+'.json'))
                        atomic_json(receipts[-1], record)
                        os.replace(temp_name, path)
                    finally:
                        if os.path.exists(temp_name):
                            os.unlink(temp_name)
                    log(a.root, sid, remedy+' regenerated pilot fields; dry-run follows')
                command = ['bash', str(a.root/'sup/packet-dryrun.sh'), str(path)]
                timeout = 2700
                if remedy == 'AGREEMENT':
                    if writing and os.path.lexists(path):
                        supervisor_wait(a.state, s, request, 'packet appeared before debate')
                        log(a.root, sid, 'WRITE SKIP packet appeared before debate; WAITING_SUPERVISOR')
                        rc = 0
                        return 0
                    command = [sys.executable, str(a.root/'sup/agreement-producer.py'),
                               '--slice-id', sid, '--retry']
                    for key in ('plan', 'state', 'repo', 'completions', 'agreements', 'evidence_dir', 'ledger', 'chain'):
                        command += ['--'+key.replace('_', '-'), str(getattr(a, key))]
                    command += ['--base', base]
                    from agreement_producer_parts.scheduling import producer_options
                    command += producer_options(a)
                    timeout = 21600
                log(a.root, sid, 'EXEC '+json.dumps(command))
                rc = run_child(command, env, fd, a.root, sid, timeout,state=a.state)
            except (OSError, ValueError, subprocess.SubprocessError, InterruptedError) as error:
                log(a.root, sid, remedy+' ERROR '+str(error))
            finally:
                record.update(status=('succeeded' if rc == 0 else
                                      'semantic-refusal' if remedy != 'AGREEMENT' and rc == 2 else 'failed'),
                              rc=rc, finished=time.time())
                for receipt in receipts:
                    atomic_json(receipt, record)
                retry_alert(a.state, sid, remedy, record)
                if record['status'] == 'semantic-refusal':
                    attempted_wait(a.state, s, request, identity, record)
                log(a.root, sid, remedy+' RESULT rc='+str(rc)+' input='+record['input_sha256'])
            return rc  # one remedy per prep tick, regardless of result
    return 0


def main(argv=None):
    from scope_production.configuration import remedy_arguments
    a = remedy_arguments(argv, ROOT, TASKS, __doc__)
    report = {}
    def interrupted(signum, frame):
        raise InterruptedError('signal '+str(signum))
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        report = report_from_prep(a.report, a.selection, a.chooser_rc,a.state)
        return tick(report, a)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        log(a.root, report.get('slice_id', 'unknown'), 'ERROR '+str(error))
        return 1


if __name__ == '__main__':
    sys.exit(main())
