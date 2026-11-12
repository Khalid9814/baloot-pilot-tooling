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
import glob, os, re, subprocess, sys, time
import json
import shlex
import tempfile
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

A = "/home/khalid/work/baloot-autopilot3"
S = A + "/baloot-state"
TASKS = "/home/khalid/work/codex-tasks"
SKNANA_STALE_S = 45 * 60   # ap3-sync runs every ~5 min; 45 min without a refresh means the sync itself is not running


def expected_deps():
    """Read the authoritative inventory, not another independently maintained list."""
    source=Path(__file__).with_name('host-deps.sh').read_text()
    loop=re.search(r'^for t in ([^;\n]+); do$',source,re.M)
    if not loop:raise ValueError('canonical host tool inventory unreadable')
    tools=set(shlex.split(loop[1]))
    tools.update(re.findall(r'echo "([A-Za-z0-9._-]+) present"',source))
    if not tools or any(not re.fullmatch(r'[A-Za-z0-9._-]+',t) for t in tools):
        raise ValueError('invalid canonical host tool inventory')
    return tools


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
    if problems:return {'host-deps':('CRIT','; '.join(problems))}
    if remote_age_s is not None and remote_age_s>SKNANA_STALE_S:
        return {'host-deps':('WARN',f'sknana host dependency list is {remote_age_s//60:.0f} min old; parity unverified')}
    return {}


def bad_lessons(text):
    """Lessons start at '^<n>. ' with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).
    Returns [(n, text)] whose text, without the trailing '(YYYY-MM-DD)', is numeric-only or shorter than 40 characters."""
    bad, cur_n, cur, top = [], None, [], 0
    def flush():
        if cur_n is not None:
            t = re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)\s*$", "", " ".join(x.strip() for x in cur).strip())
            if re.fullmatch(r"[\d\s.]*", t) or len(t) < 40:
                bad.append((cur_n, t))
    for ln in text.splitlines():
        m = re.match(r"^(\d+)\.(?:\s+|$)(.*)$", ln)
        if m and int(m.group(1)) > top:
            flush()
            cur_n, cur, top = int(m.group(1)), [m.group(2)], int(m.group(1))
        elif cur_n is not None:
            cur.append(ln)
    flush()
    return bad


def lessons_alerts(path):
    try:
        text = open(path, encoding="utf-8").read()
    except OSError as e:
        return {"lessons-text": ("CRIT", f"standing lessons unreadable: {e}")}
    bad = bad_lessons(text)
    if not bad:
        return {}
    return {"lessons-text": ("CRIT", f"{len(bad)} standing lesson(s) have no real text (numeric-only or < 40 chars): "
                             + ", ".join(f"{n} «{t[:30]}»" for n, t in bad[:8]) + " (lesson 247: add lessons only via sup/add-lesson.sh \"<text>\")")}


def ledger_alerts(run=subprocess.run):
    try:
        r = run([sys.executable, A + "/sup/owner-ledger-chain.py", "verify"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return {}
        why = (r.stdout + r.stderr).strip().splitlines()
        return {"ledger-chain": ("CRIT", f"owner ledger chain verify FAILED (rc={r.returncode}): {(why[-1] if why else '')[:160]}")}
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
    import json
    from pathlib import Path
    root=Path(state);plan=Path(plan or TASKS+'/master-plan.json')
    alerts={}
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
                # Existing supervisor handled records are a per-PR incident boundary,
                # never an authorization to resume or to merge.
                handled=[p.stat().st_mtime for p in root.glob(f'ESCALATE-{pr}.handled*') if p.is_file() and not p.is_symlink()]
                # Lesson 336: an owner CONTINUE decision (owner-continue-<pr>) restarts the PR's no-change count.
                cont=root/f'owner-continue-{pr}'
                if cont.is_file() and not cont.is_symlink():handled.append(cont.stat().st_mtime)
                cutoff=max([since,*handled])
                if cutoff>epoch:raise ValueError(f'future owner handling boundary for PR #{pr}')
                after=module.collect([Path(p) for p in paths],now,hours=(epoch-cutoff)/3600)
                count=after['by_pr'].get(str(pr),{}).get('count',0)
                if count<2:continue
                actionable.append(str(pr));dest=root/f'ESCALATE-{pr}'
                # Publish without check-then-truncate: preserve concurrent, specific
                # prep/supervisor evidence. Shared stop transaction is a separate task.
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
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            reason=f'owner no-change observation unavailable: {exc}'
            alerts['nochange-owner-observation']=('WARN',reason)
            observation.write_text(json.dumps(dict(severity='WARN',reason=reason))+'\n')
        return alerts
    except Exception as e:  # noqa: BLE001 - observation errors only alert, never gate
        return {'nochange-telemetry':('WARN',f'no-change telemetry unavailable: {e}')}


def check(now=None):
    now = now or time.time()
    alerts = {}
    def observe(key,reader):
        # A failed invariant cannot discard earlier results or prevent later
        # observers from running. Each source retains its own incident key.
        try:alerts.update(reader())
        except Exception as exc:  # noqa: BLE001 - observation failures alert only
            alerts[key]=('CRIT',f'health observation failed: {type(exc).__name__}: {exc}')
    try:
        report = subprocess.run(["bash", A + "/sup/host-deps.sh"], capture_output=True, text=True, timeout=60)
        if report.returncode:raise ValueError(f'host dependency producer failed rc={report.returncode}')
        loc = report.stdout
        rf = S + "/host-deps-sknana.txt"
        rem = open(rf).read() if os.path.exists(rf) else ""
        age = int(now - os.path.getmtime(rf)) if rem else None
        alerts.update(deps_alerts(loc, rem, age))
    except Exception as e:  # noqa: BLE001
        alerts["host-deps"] = ("CRIT", f"host dependency check failed: {type(e).__name__}")
    observe('lessons-text',lambda:lessons_alerts(A + "/rules/standing-lessons.md"))
    observe('ledger-chain',ledger_alerts)
    observe('enforcement-health',lambda:plan_alerts(S))
    # watchdog.py loads this file by spec; that does not add sup/ to sys.path.
    sup_path = str(Path(__file__).resolve().parent)
    if sup_path not in sys.path:
        sys.path.insert(0, sup_path)
    def agreements():
        from agreement_producer import wait_alerts
        return wait_alerts(S,now)
    observe('agreement-health',agreements)
    try:
        alerts.update(results_alerts(TASKS, S + "/sup-results-seen"))
    except Exception as e:  # noqa: BLE001
        alerts["unread-results"] = ("WARN", f"result-file check failed: {type(e).__name__}")
    observe('nochange-telemetry',lambda:nochange_alerts([A + "/baloot-log.txt", S + "/sknana-log.txt"], datetime.fromtimestamp(now, timezone.utc), state=S))
    return alerts


if __name__ == "__main__":
    for k, (sev, msg) in sorted(check().items()):
        print(f"{sev} {k}: {msg}")
