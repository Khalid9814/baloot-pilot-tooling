#!/usr/bin/env python3
"""Owner 2026-11-11 DAILY-POLISH F1/F5 (claude-ledger "OWNER chat DAILY-POLISH"): pilot health invariants (no-change owner escalation writes state).
check() returns {key: (severity, message)} for watchdog.py. Each invariant fails CLOSED: an error while evaluating it is itself an alert.
  F1(a) cloud review dispatch failures: stays in watchdog.py (lesson 282 block), unchanged.
  F1(b) host dependency parity: the required tool set on khalidWorks (sup/host-deps.sh run here) must equal sknana's, which sknana
        writes to baloot-state/host-deps-sknana.txt during every ap3-sync (sknana-tools/cmdlink.sh). Differ -> CRIT; missing/stale -> WARN.
  F1(c) rules/standing-lessons.md: a lesson whose text is only its own number, or shorter than 40 characters -> CRIT.
  F1(d) python3 sup/owner-ledger-chain.py verify must exit 0 -> else CRIT.
  F5    a /home/khalid/work/codex-tasks/*-result.md newer than baloot-state/sup-results-seen -> WARN (the supervisor touches the marker
        after reading the results)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import glob, os, re, subprocess, sys, time
import json
import hashlib
import uuid
import shlex
import tempfile
import importlib.util
import signal
import math
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

A = str(Path(__file__).resolve().parent.parent)
S = os.environ.get('BALOOT_STATE', A + "/baloot-state")
TASKS = "/home/khalid/work/codex-tasks"
SKNANA_STALE_S = 45 * 60   # ap3-sync runs every ~5 min; 45 min without a refresh means the sync itself is not running

# fix4/B timings-before-2.jsonl at load 17.86: local readers <= .031 s,
# host-deps .315 s, ledger .110 s, nochange .381 s (network failed).
# These are hang guards, not successful-network latency claims: retain the
# 20/60/60 s subprocess limits plus 5 s cleanup; local readers get >= 96x.
HEALTH_GUARDS = {'host-deps':25, 'lessons-text':3, 'ledger-chain':65,
                 'enforcement-health':3, 'agreement-health':3,
                 'unread-results':3, 'nochange-telemetry':65}  # total 167 s
BREACH_CRIT_COUNT = 3  # tolerate two transient stalls; persistent blindness escalates on tick three
RECOVERY_STARTUP_GRACE_S = 300


def recovery_start_marker(state):
    """Use the pinned install receipt; unlanded callers retain first submission."""
    generation = os.environ.get('AP3_LANDED_GENERATION')
    deployment = os.environ.get('AP3_DEPLOYMENT')
    if generation or deployment:
        if not deployment or not re.fullmatch('[0-9a-f]{64}', generation or ''):
            raise ValueError('invalid recovery install marker identity')
        return Path(deployment)/'receipts'/(generation+'.json'), 'landed_at'
    return Path(state)/'health-recovery-submitted.json', 'submitted_at'


def recovery_submitted(state):
    # watchdog.sh holds its exclusive lock and calls this BEFORE systemd-run.
    # An installed receipt is already durable. Never renew grace on retries or
    # replace corrupt evidence; the reader reports that observation as unknown.
    path, field = recovery_start_marker(state)
    if field == 'submitted_at' and not path.exists() and not path.is_symlink():
        from pr_lifecycle import save
        save(path, {field: time.time()}, durable=True)


def recovery_unobserved(state, now):
    try:
        path, field = recovery_start_marker(state)
        if path.is_symlink():
            raise ValueError('symlinked recovery startup marker')
        started = json.loads(path.read_text())[field]
        if (type(started) not in (int, float) or not 0 < started <= now or
                not math.isfinite(started)):
            raise ValueError('invalid recovery startup timestamp')
        severity = 'WARN' if now-started < RECOVERY_STARTUP_GRACE_S else 'CRIT'
        return severity, 'recovery not yet observed; local enforcement checks continue'
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return 'CRIT', 'recovery not yet observed; startup marker missing or unreadable; local enforcement checks continue'


class ObservationDeadline(BaseException):
    """Bypass semantic-error catches inside readers; handled at their boundary."""


@contextmanager
def observation_deadline(seconds):
    handler = signal.getsignal(signal.SIGALRM)
    prior = signal.setitimer(signal.ITIMER_REAL, 0)
    started = time.monotonic()
    def expired(*_):
        raise ObservationDeadline('individual observation deadline exceeded')
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, min(seconds, prior[0]) if prior[0] else seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)
        if prior[0]:
            signal.setitimer(signal.ITIMER_REAL, max(.001, prior[0]-(time.monotonic()-started)), prior[1])


class DeadlineHistory:
    """Durable per-source streaks, separate from alert-delivery cooldowns."""
    def __init__(self, path):
        self.path = Path(path)
        self.corrupt = False
        try:
            self.counts = json.loads(self.path.read_text()) if self.path.exists() else {}
            if (not isinstance(self.counts, dict) or
                    any(not isinstance(k, str) or type(v) is not int or not 1 <= v <= BREACH_CRIT_COUNT
                        for k, v in self.counts.items())):
                raise ValueError('invalid deadline streaks')
        except (OSError, ValueError):
            self.counts = {}
            self.corrupt = True

    def finish(self, key, breached):
        if not breached and key not in self.counts and not self.corrupt:
            return 0
        count = min(BREACH_CRIT_COUNT, self.counts.get(key, 0)+1) if breached else 0
        if count:
            self.counts[key] = count
        else:
            self.counts.pop(key, None)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as out:
            json.dump(self.counts, out)
            out.flush(); os.fsync(out.fileno())
        os.replace(tmp, self.path)
        self.corrupt = False
        return count


def deadline_alert(history, key, error, elapsed, guard):
    count = history.finish(key, True)
    return ('CRIT' if count >= BREACH_CRIT_COUNT else 'WARN',
            f'infrastructure observation deadline breach: {key}; duration={elapsed:.3f}s; '
            f'guard={guard:g}s; consecutive={count}/{BREACH_CRIT_COUNT}; '
            f'{type(error).__name__}: {str(error)[:160]}')


def selftest_record(state):
    path = Path(state)/'selftest-receipts.json'
    row = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(row, dict):
        raise ValueError('malformed selftest receipts')
    for key in ('attempt', 'completion', 'last_pass', 'submit_failure', 'failure'):
        if key not in row:
            continue
        item = row[key]
        if (not isinstance(item, dict) or type(item.get('at')) not in (int, float) or
                not 0 <= item['at'] <= time.time()+60 or
                not re.fullmatch('[0-9a-f]{64}', item.get('generation', ''))):
            raise ValueError('malformed selftest '+key)
        if key in ('attempt', 'completion', 'last_pass'):
            if not all(isinstance(item.get(k), str) and item[k] for k in ('id', 'log')):
                raise ValueError('malformed selftest '+key)
    return row


def selftest_due(state, generation, now):
    row = selftest_record(state)
    attempt, done, passed = (row.get(k, {}) for k in ('attempt', 'completion', 'last_pass'))
    if attempt and attempt.get('id') != done.get('id'):
        return now-attempt['at'] >= 1900  # beyond both child and service guards
    if passed and not selftest_alerts(state, now, generation, scheduling=True):
        return False
    latest = max((r['at'] for r in (done, row.get('submit_failure', {}))
                  if r and r['generation'] == generation), default=0)
    return not latest or now-latest >= 1800


def selftest_transition(state, action, rc=None, now=None):
    from primary_evidence import tooling_generation
    from pr_lifecycle import save
    state = Path(state); now = now if now is not None else time.time()
    generation = tooling_generation()
    if action in ('finish', 'submit-failed') and (type(rc) is not int or not 0 <= rc <= 255):
        raise ValueError('selftest return code required')
    row = selftest_record(state)
    if action == 'due':
        return 0 if selftest_due(state, generation, now) else 1
    if action == 'begin':
        old = row.get('attempt')
        if old and old.get('id') != row.get('completion', {}).get('id'):
            row['failure'] = dict(old, reason='abandoned attempt; log='+old['log'])
        ident = uuid.uuid4().hex
        logs = state/'selftest-runs'; logs.mkdir(exist_ok=True)
        row['attempt'] = dict(id=ident, at=now, generation=generation,
                              log='selftest-runs/'+ident+'.log')
        row.pop('submit_failure', None)
        save(logs/(ident+'.json'), row['attempt'], durable=True)
        save(state/'selftest-receipts.json', row, durable=True)
        print(state/row['attempt']['log'])
        return 0
    if action == 'submit-failed':
        if not selftest_due(state, generation, now):
            return 3
        row['submit_failure'] = dict(at=now, generation=generation, rc=rc)
        row['failure'] = dict(row['submit_failure'], reason='submission failed; retry within 30 min')
    elif action == 'finish':
        attempt = row['attempt']
        log = state/attempt['log']
        if log.is_symlink() or not log.is_file():
            raise ValueError('selftest log missing')
        if generation != attempt['generation']:
            rc = 125
        done = dict(attempt, at=now, rc=rc, log_sha256=hashlib.sha256(log.read_bytes()).hexdigest())
        row['completion'] = done
        save(state/'selftest-runs'/(attempt['id']+'.json'), done, durable=True)
        if rc == 0:
            row['last_pass'] = done
            row.pop('failure', None)
        else:
            row['failure'] = dict(done, reason=f'FAILED rc={rc}; log='+attempt['log'])
    else:
        raise ValueError('unknown selftest transition')
    save(state/'selftest-receipts.json', row, durable=True)
    return rc if action == 'finish' else 0


def selftest_alerts(state, now, generation=None, *, scheduling=False):
    try:
        if generation is None:
            from primary_evidence import tooling_generation
            generation = tooling_generation()
        row = selftest_record(state)
        attempt, done, passed = (row.get(k, {}) for k in ('attempt', 'completion', 'last_pass'))
        problem = ''
        if row.get('failure'):
            problem = row['failure']['reason']
        elif row.get('submit_failure'):
            problem = 'submission failed; retry within 30 min'
        elif attempt and attempt.get('id') != done.get('id'):
            problem = ('abandoned' if now-attempt['at'] >= 1900 else 'running; PASS pending')
        elif done and done.get('rc') != 0:
            problem = f"FAILED rc={done.get('rc')}; log={done.get('log')}"
        elif not passed:
            problem = 'no verified PASS or launch receipt'
        elif passed['generation'] != generation:
            problem = 'source generation changed since last PASS'
        elif now-passed['at'] >= 6*3600:
            problem = 'last PASS stale (over 6 hours)'
        else:
            log = Path(state)/passed['log']
            if (log.is_symlink() or hashlib.sha256(log.read_bytes()).hexdigest() != passed['log_sha256']):
                problem = 'PASS log changed or missing'
        # A new run never clears the preceding failed/unknown-generation result.
        if problem:
            severity = 'WARN' if problem == 'running; PASS pending' and not done else 'CRIT'
            return {'selftest': (severity, 'pilot self-test '+problem+'; same-generation PASS required')}
        return {}
    except (OSError, ValueError, KeyError, TypeError) as error:
        if scheduling:
            raise
        return {'selftest': ('CRIT', 'pilot self-test observation unknown: '+str(error)[:200])}


def blocker_alerts(state, now):
    path = Path(state)/'merge-blockers.json'
    if not path.exists():
        return {}
    try:
        stages = json.loads(path.read_text())
        alerts = {}
        for stage, rows in stages.items():
            for row in rows:
                age = now-row['first_seen']
                stale = now-row['last_seen'] > 1200
                if age < 300 and not stale:
                    continue
                status = 'unknown (observation stale)' if stale else row['status']
                severity = 'CRIT' if age >= 900 and row['status'] != 'inhibited' else 'WARN'
                key = f"merge-blocker-{stage}-{row.get('pr') or 'queue'}"
                alerts[key] = (severity, f"merge {stage} pr={row.get('pr')} head={row.get('head')}: "
                    f"{row['reason_code']}; dependency={row['dependency']}; {status}; "
                    f"first_seen={row['first_seen']}; last_seen={row['last_seen']}; {row.get('detail','')[:300]}")
        return alerts
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {'merge-blockers': ('CRIT', 'merge blocker observation unreadable: '+str(error)[:160])}


def recovery_alerts(state, now):
    """Separate service budget: recovery may read GitHub and mutate custody."""
    from isolation_escalations import reconcile
    from primary_evidence import reconcile as primary_reconcile
    alerts = reconcile(Path(state), now)
    alerts.update(primary_reconcile(Path(state), now))
    return alerts


class ObservationResult(dict):
    def __init__(self):
        super().__init__()
        self.outcomes = {}


def cached_observation(state, source, reader, now):
    """Only a complete positive observation replaces this source's incidents."""
    from pr_lifecycle import save
    root = Path(state)/'health-observations'; root.mkdir(exist_ok=True)
    path = root/(source+'.json')
    rows = reader()
    save(path, dict(outcome='healthy' if not rows else 'alert', observed=now, alerts=rows), durable=True)
    return rows


def previous_observation(state, source):
    path = Path(state)/'health-observations'/(source+'.json')
    if not path.exists():
        return {}
    try:
        row = json.loads(path.read_text())
        rows = row['alerts']
        if not isinstance(rows, dict) or any(not isinstance(v, (tuple, list)) or len(v) != 2 or
                v[0] not in ('WARN', 'CRIT') or not isinstance(v[1], str) for v in rows.values()):
            raise ValueError('malformed saved observation')
        return rows
    except (OSError,ValueError,KeyError,TypeError):
        return {'health-observation-state-'+source: ('CRIT','saved health observation unreadable: '+source)}


def expected_deps():
    """Read the authoritative inventory, not another independently maintained list."""
    from host_prerequisites import TOOLS
    return set(TOOLS)


def parse_deps(text):
    """Parse unique tool observations; malformed or duplicate lines are errors."""
    out = {}
    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):continue
        m = re.fullmatch(r"([A-Za-z0-9._-]+) (present|missing)", ln.strip())
        if not m or m[1] in out:raise ValueError('invalid/duplicate host dependency observation')
        out[m[1]]=m[2]
    return out


def deps_alerts(local_text, remote_text, remote_age_s):
    try:
        loc,rem=parse_deps(local_text),parse_deps(remote_text or '')
        expected=expected_deps()
    except (ValueError,OSError) as exc:
        return {'host-deps':('CRIT',str(exc))}
    problems=[]
    if set(loc)!=expected:
        problems.append('incomplete khalidWorks inventory: missing '+', '.join(sorted(expected-set(loc)))+
                        '; unexpected '+', '.join(sorted(set(loc)-expected)))
    missing=sorted(t for t,v in loc.items() if v=='missing')
    if missing:problems.append('required tool(s) missing on khalidWorks: '+', '.join(missing))
    if not rem:
        problems.append('sknana host dependency list missing; parity unknown')
        return {'host-deps':('CRIT' if missing or set(loc)!=expected else 'WARN','; '.join(problems))}
    if set(rem)!=expected:
        problems.append('incomplete sknana inventory: missing '+', '.join(sorted(expected-set(rem)))+
                        '; unexpected '+', '.join(sorted(set(rem)-expected)))
    diff=sorted(t for t in set(loc)|set(rem) if loc.get(t)!=rem.get(t))
    if diff:problems.append('host dependency parity broken: '+', '.join(
        f"{t} kW={loc.get(t,'unknown')} sknana={rem.get(t,'unknown')}" for t in diff))
    # Legacy status rows remain readable during rollout; structured reports
    # carry actual resolved paths and versions and are checked when published.
    from host_prerequisites import compatible
    for host,text in [('khalidWorks',local_text),('sknana',remote_text or '')]:
        records=re.findall(r'^# HOST-DEPS: (.+)$',text,re.M)
        if not records:problems.append(host+' structured dependency inventory missing')
        if records:
            try:
                report=json.loads(records[0])
                if len(records)!=1 or report.get('version')!=1 or set(report['tools'])!=expected:raise ValueError('inventory shape')
                for name,row in report['tools'].items():
                    if not isinstance(row,dict) or not row.get('path') or not compatible(name,row.get('version','')) or row.get('compatible') is not True or row.get('status')!=(loc if host=='khalidWorks' else rem).get(name):problems.append(host+' incompatible '+name)
            except (ValueError,KeyError,TypeError):problems.append(host+' malformed structured dependency inventory')
    if problems:return {'host-deps':('CRIT','; '.join(problems))}
    if remote_age_s is not None and remote_age_s>SKNANA_STALE_S:
        return {'host-deps':('WARN',f'sknana host dependency list is {remote_age_s//60:.0f} min old; parity unverified')}
    return {}


def bad_lessons(text):
    """Lessons start at '^<n>. ' with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).
    Returns [(n, text)] whose text, without the trailing '(YYYY-MM-DD)', is numeric-only or shorter than 40 characters."""
    from lesson_inventory import inventory,body
    try:rows=inventory(text,validate_bodies=False)
    except ValueError as error:return [('inventory',str(error))]
    bad=[]
    for n,text in rows:
        try:body(text)
        except ValueError:bad.append((n,text))
    return bad


def lessons_alerts(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return {"lessons-text": ("CRIT", f"standing lessons unreadable: {e}")}
    bad = bad_lessons(text)
    shadow = lesson_index_alerts(Path(path).parent)
    if not bad:
        return shadow
    return {**shadow, "lessons-text": ("CRIT", f"{len(bad)} standing lesson(s) have no real text (numeric-only or < 40 chars): "
                             + ", ".join(f"{n} «{t[:30]}»" for n, t in bad[:8]) + " (lesson 247: add lessons only via sup/add-lesson.sh \"<text>\")")}


def lesson_index_alerts(rules):
    """WARN-only index/selection shadow check; prompt consumers are unchanged.

    Run within the existing lessons-text observation budget. Even dependency,
    lock, or deadline failures here remain WARN; text-quality CRIT is unchanged.
    """
    try:
        try:
            from .lesson_select import check_shadow
        except ImportError:
            from lesson_select import check_shadow
        check_shadow(rules)
        return {}
    except (Exception, ObservationDeadline) as exc:
        return {'lessons-index-shadow': ('WARN',
                f'lesson index shadow validation: {type(exc).__name__}: {str(exc)[:200]}')}


def ledger_alerts(run=subprocess.run):
    try:
        r = run([sys.executable, A + "/sup/owner-ledger-chain.py", "verify"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return {}
        why = (r.stdout + r.stderr).strip().splitlines()
        return {"ledger-chain": ("CRIT", f"owner ledger chain verify FAILED (rc={r.returncode}): {(why[-1] if why else '')[:160]}")}
    except (subprocess.TimeoutExpired, TimeoutError):
        raise  # infrastructure latency is classified by the reader boundary
    except Exception as e:  # noqa: BLE001 - fail closed
        return {"ledger-chain": ("CRIT", f"owner ledger chain verify could not run: {type(e).__name__}")}


def persisted_alert(path):
    """Validate the publisher contract at the persisted-health boundary."""
    try:
        from jsonschema import validate, ValidationError
    except ImportError:
        return 'CRIT','health alert schema validator unavailable: jsonschema'
    try:
        record=json.loads(path.read_text())
        validate(record,dict(type='object',required=['severity','reason'],properties={
            'severity':dict(enum=['WARN','CRIT']),
            'reason':dict(type='string',minLength=1,pattern=r'\S')}))
        return record['severity'],record['reason']
    except (OSError,ValueError,ValidationError):
        return 'CRIT','malformed or unreadable health alert: '+path.name


def plan_alerts(state,plan=None):
    root=Path(state);plan=Path(plan or TASKS+'/master-plan.json')
    alerts={}
    recovery=root/'health-recovery.json'
    try:
        if recovery.is_symlink():
            raise ValueError('symlinked recovery receipt')
        report=json.loads(recovery.read_text())
        alerts.update(report['alerts'])
        if time.time()-report['observed']>1200:
            alerts['health-recovery']=('WARN','recovery observation stale; local enforcement checks continue')
    except FileNotFoundError:
        alerts['health-recovery']=recovery_unobserved(root, time.time())
    except (OSError,ValueError,KeyError,TypeError,RecursionError):
        alerts['health-recovery']=('CRIT','recovery observation unreadable; local enforcement checks continue')
    from plan_inputs import quarantine_alerts
    alerts.update(quarantine_alerts(root))
    override=root/'plan-start-override-status.json'
    if override.exists() or override.is_symlink():
        alerts['plan-start-override']=persisted_alert(override)
    marker=root/'enforce-merge-record'
    try:
        if not marker.exists() and not marker.is_symlink():
            alerts['enforcement-merge-record']=('CRIT','UNENFORCED_MERGE_RECORD: staged default pending supervisor live probe')
        elif marker.exists() or marker.is_symlink():
            if marker.is_symlink() or marker.read_text().strip() not in ('enforce','staged'):
                alerts['enforcement-merge-record']=('CRIT','invalid enforce-merge-record marker; merges refused')
            elif marker.read_text().strip()=='staged':
                alerts['enforcement-merge-record']=('CRIT','UNENFORCED_MERGE_RECORD: emergency staged kill switch is set')
    except OSError:alerts['enforcement-merge-record']=('CRIT','unreadable merge-record enforcement marker')
    observe=root/'enforcement-observe-failed'
    if observe.exists() or observe.is_symlink():
        alerts['enforcement-observe-failed']=('CRIT','merge enforcement observation failed; see baloot-log.txt (detection only; candidate gates still enforce)')
    question=root/'enforcement-question-alert.json'
    if question.exists() or question.is_symlink():
        alerts['enforcement-question-delivery']=persisted_alert(question)
    for name,key,severity,prefix,limit in [
        ('enforcement-lock-alert.json','enforcement-blocked-locks','WARN','',1500),
        ('enforcement-outside-merges.json','enforcement-outside-merges','CRIT','outside-slot main movement detected: ',200)]:
        path=root/name
        try:
            if path.exists() or path.is_symlink():
                if path.is_symlink():raise ValueError('symlinked health record')
                alerts[key]=(severity,prefix+path.read_text()[:limit])
        except (OSError,ValueError):alerts[key]=('CRIT','unreadable persisted health record: '+name)
    path=root/'enforcement-plan-alert.json'
    try:
        if path.exists():
            alerts['enforcement-plan']=persisted_alert(path)
        elif not plan.exists():
            lost=(root/'enforcement-plan-installed').exists()
            alerts['enforcement-plan']=('CRIT' if lost else 'WARN','installed plan lost; merges refused' if lost else 'UNINSTALLED_PLAN: plan-dependent gates unavailable; independent gates enforce')
    except (OSError,ValueError,KeyError,TypeError):alerts['enforcement-plan']=('CRIT','unreadable plan enforcement state')
    return alerts


def results_alerts(tasks_dir, marker):
    files = glob.glob(os.path.join(tasks_dir, "*-result.md"))
    try:
        seen = os.path.getmtime(marker)
    except OSError:
        seen = 0
    new = sorted((f for f in files if os.path.getmtime(f) > seen), key=os.path.getmtime, reverse=True)
    if not new:
        return {}
    names = ", ".join(os.path.basename(f) for f in new[:5])
    return {"unread-results": ("WARN", f"{len(new)} agent result file(s) newer than the supervisor's last read: {names}{' ...' if len(new) > 5 else ''}"
                               f" (read them, then touch {marker})")}


def nochange_alerts(paths, now, state=None):
    """Keep historical statistics separate from actionable, observed incidents."""
    try:
        for path in paths:
            if not Path(path).is_file():raise OSError(f'missing log {path}')
        spec=importlib.util.spec_from_file_location('nochange_metrics',Path(__file__).with_name('nochange_metrics.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.collect([Path(p) for p in paths],now)
        alerts=module.alerts(result)
        if state is None:return alerts
        alerts.pop('nochange-owner',None)
        root=Path(state);observation=root/'nochange-owner-observation.json'
        try:
            marker=root/'nochange-owner-since'
            if marker.is_symlink() or not marker.is_file():raise ValueError('rule-start marker missing/unreadable')
            since=marker.stat().st_mtime;epoch=now.timestamp()
            if not 0<since<=epoch:raise ValueError('rule-start marker timestamp invalid/future')
            response=subprocess.run(['gh','pr','list','-R','Khalid9814/baloot-platform','--state','open',
                '--limit','10000','--json','number'],capture_output=True,text=True,timeout=60,check=True)
            if response.returncode:raise ValueError('OPEN PR observation failed')
            opened=json.loads(response.stdout)
            if not isinstance(opened,list) or any(not isinstance(p,dict) or type(p.get('number'))!=int or p['number']<=0 for p in opened):
                raise ValueError('OPEN PR observation malformed')
            opened={str(p['number']) for p in opened}
            recent=module.collect([Path(p) for p in paths],now,hours=(epoch-since)/3600)
            actionable=[]
            for pr,row in recent['by_pr'].items():
                if str(pr) not in opened or row['count']<2:continue
                # Logs remain detection only. Authoritative repair transactions
                # enforce the owner's stop; handled files and mtime cannot resume it.
                try:from . import pr_lifecycle
                except ImportError:import pr_lifecycle
                central=pr_lifecycle.transact(root,int(pr),'state')
                if not central['stopped']:
                    alerts['nochange-owner-observation']=('WARN',f'log detector reports PR #{pr}; central confirmed epoch has {central["count"]} no-change rounds; detection cannot stop work')
                    continue
                cutoff=since;count=central['count']
                actionable.append(str(pr));dest=root/f'ESCALATE-{pr}'
                # Publish without check-then-truncate: preserve concurrent, specific
                # prep/supervisor evidence. The central claim-held stop remains authoritative.
                fd,tmp=tempfile.mkstemp(prefix='.nochange-escalation-',dir=root)
                try:
                    with os.fdopen(fd,'w') as f:
                        f.write(f'{pr} nochange-owner count={count} since={cutoff} logs='+','.join(map(str,paths))+'\n')
                        f.flush();os.fsync(f.fileno())
                    try:os.link(tmp,dest)
                    except FileExistsError:pass
                finally:os.unlink(tmp)
            if actionable:alerts['nochange-owner']=('WARN','OWNER escalation required for PRs: '+', '.join(sorted(actionable)))
            observation.unlink(missing_ok=True)
        except (subprocess.TimeoutExpired, TimeoutError):
            raise
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            reason=f'owner no-change observation unavailable: {exc}'
            alerts['nochange-owner-observation']=('WARN',reason)
            observation.write_text(json.dumps(dict(severity='WARN',reason=reason))+'\n')
        return alerts
    except (subprocess.TimeoutExpired, TimeoutError):
        raise
    except Exception as e:  # noqa: BLE001 - observation errors only alert, never gate
        return {'nochange-telemetry':('WARN',f'no-change telemetry unavailable: {e}')}


def check(now=None,publish=None,*,state=None):
    # A fixture may inject its complete state, including deadline persistence.
    state = str(state if state is not None else S)
    now=now or time.time()
    sup_path=str(Path(__file__).resolve().parent)
    if sup_path not in sys.path:sys.path.insert(0,sup_path)
    def deps():
        report=subprocess.run(['bash',A+'/sup/host-deps.sh'],capture_output=True,text=True,timeout=20)  # lesson 377: hang guard, not a speed bound (0.5 s failed at load 28)
        if report.returncode:raise ValueError('dependency producer failed')
        remote=Path(state)/'host-deps-sknana.txt'
        return deps_alerts(report.stdout,remote.read_text() if remote.exists() else '',now-remote.stat().st_mtime if remote.exists() else None)
    def agreements():
        from agreement_producer import wait_alerts
        return wait_alerts(state,now)
    readers = [
        ('host-deps',deps),('lessons-text',lambda:lessons_alerts(A+'/rules/standing-lessons.md')),
        ('ledger-chain',ledger_alerts),('enforcement-health',lambda:{**plan_alerts(state), **selftest_alerts(state,now), **blocker_alerts(state,now)}),
        ('agreement-health',agreements),('unread-results',lambda:results_alerts(TASKS,state+'/sup-results-seen')),
        ('nochange-telemetry',lambda:nochange_alerts([A+'/baloot-log.txt',state+'/sknana-log.txt'],datetime.fromtimestamp(now,timezone.utc),state=state))
    ]
    history = DeadlineHistory(Path(state)/'health-deadlines.json')
    result = ObservationResult()
    if history.corrupt:
        result['health-deadline-state'] = ('CRIT', 'health deadline streak state unreadable or malformed; reset')
    for key, reader in readers:
        started = time.monotonic()
        try:
            with observation_deadline(HEALTH_GUARDS[key]):
                rows = cached_observation(state,key,reader,now)
                result.update(rows)
        except (ObservationDeadline, subprocess.TimeoutExpired, TimeoutError) as error:
            result.outcomes[key] = 'unknown'
            prior = previous_observation(state,key)
            result.update(prior)
            result[key+'-observation' if key in prior else key] = deadline_alert(history, key, error, time.monotonic()-started, HEALTH_GUARDS[key])
        except Exception as error:
            result.outcomes[key] = 'unknown'
            prior = previous_observation(state,key)
            result.update(prior)
            history.finish(key, False)
            result[key+'-observation' if key in prior else key] = ('CRIT', f'health observation failed: {type(error).__name__}: {error}')
        else:
            result.outcomes[key] = 'alert' if rows else 'healthy'
            history.finish(key, False)
        if publish:
            publish(dict(result))
    return result


def landed_alerts(deployment=None,tooling=None,live=None):
    """Attest the running alias independently of whether the pilot is running."""
    from landing import verify_active
    deployment=Path(deployment or os.environ.get('AP3_DEPLOYMENT','/home/khalid/work/ap3-landed'))
    tooling=Path(tooling or '/home/khalid/work/ap3-tooling.git')
    live=Path(live or '/home/khalid/work/baloot-autopilot3')
    try:
        head=subprocess.check_output(['git','--git-dir='+str(tooling),'rev-parse','refs/heads/tooling'],text=True,timeout=10).strip()
        pinned=bool(os.environ.get('AP3_LANDED_GENERATION'))
        verify_active(deployment,head,None if pinned else live,check_aliases=not pinned)
        return {}
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        return {'landed-generation':('CRIT','live/tooling generation mismatch: '+str(error)[:300])}


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--state', default=S)
    p.add_argument('--recover', action='store_true')
    p.add_argument('--recovery-submitted', action='store_true')
    p.add_argument('--selftest', choices=['due', 'begin', 'finish', 'submit-failed', 'health'])
    p.add_argument('--rc', type=int)
    a = p.parse_args()
    if a.recovery_submitted:
        recovery_submitted(a.state)
        return 0
    if a.selftest and a.selftest != 'health':
        try:
            return selftest_transition(a.state, a.selftest, a.rc)
        except Exception as error:  # Scheduling exceptions must never share "not due" rc=1.
            if a.selftest not in ('due', 'begin'):
                raise
            print(f'selftest scheduling unknown: {error}', file=sys.stderr)
            return 2
    if a.recover:
        from pr_lifecycle import save
        with observation_deadline(55):
            rows = recovery_alerts(a.state, time.time())
        save(Path(a.state)/'health-recovery.json', dict(observed=time.time(), alerts=rows), durable=True)
        return 0
    rows = selftest_alerts(a.state, time.time()) if a.selftest else check(state=a.state)
    for k, (sev, msg) in sorted(rows.items()):
        print(f"{sev} {k}: {msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
