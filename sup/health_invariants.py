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
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

A = "/home/khalid/work/baloot-autopilot3"
S = A + "/baloot-state"
TASKS = "/home/khalid/work/codex-tasks"
SKNANA_STALE_S = 45 * 60   # ap3-sync runs every ~5 min; 45 min without a refresh means the sync itself is not running


def parse_deps(text):
    """'<tool> present|missing' lines -> {tool: state}. Unknown lines are ignored; an empty result means unreadable."""
    out = {}
    for ln in text.splitlines():
        m = re.fullmatch(r"([A-Za-z0-9._-]+) (present|missing)", ln.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def deps_alerts(local_text, remote_text, remote_age_s):
    a = {}
    loc, rem = parse_deps(local_text), parse_deps(remote_text or "")
    if not loc:
        a["host-deps"] = ("CRIT", "host dependency check could not read khalidWorks' own tool list (sup/host-deps.sh produced nothing)")
        return a
    if not rem:
        a["host-deps"] = ("WARN", "sknana host dependency list missing (baloot-state/host-deps-sknana.txt is written by ap3-sync); parity unknown")
        return a
    missing_kw = sorted(t for t, s in loc.items() if s == "missing")
    diff = sorted(t for t in set(loc) | set(rem) if loc.get(t) != rem.get(t))
    if diff:
        a["host-deps"] = ("CRIT", "host dependency parity broken: " + ", ".join(f"{t} kW={loc.get(t, 'unknown')} sknana={rem.get(t, 'unknown')}" for t in diff)
                          + " (a slot on the other host fails differently; install the tool, do not route around it)")
    elif missing_kw:
        a["host-deps"] = ("CRIT", "required tool(s) missing on BOTH hosts: " + ", ".join(missing_kw))
    if "host-deps" not in a and remote_age_s is not None and remote_age_s > SKNANA_STALE_S:
        a["host-deps"] = ("WARN", f"sknana host dependency list is {remote_age_s // 60:.0f} min old (ap3-sync refreshes it every ~5 min); parity unverified")
    return a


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
    question=root/'enforcement-question-alert.json'
    if question.exists():
        try:
            r=json.loads(question.read_text());alerts['enforcement-question-delivery']=(r['severity'],r['reason'])
        except (OSError,ValueError,KeyError,TypeError):alerts['enforcement-question-delivery']=('CRIT','unreadable pending question alert')
    reminder=root/'enforcement-lock-alert.json'
    if reminder.exists():alerts['enforcement-blocked-locks']=('WARN',reminder.read_text()[:1500])
    outside=root/'enforcement-outside-merges.json'
    if outside.exists():alerts['enforcement-outside-merges']=('CRIT','outside-slot main movement detected: '+outside.read_text()[:200])
    path=root/'enforcement-plan-alert.json'
    try:
        if path.exists():
            r=json.loads(path.read_text());alerts['enforcement-plan']=(r['severity'],r['reason'])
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
    """Report telemetry errors rather than treating missing logs as healthy."""
    try:
        for path in paths:
            if not Path(path).is_file():
                raise OSError(f"missing log {path}")
        spec = importlib.util.spec_from_file_location("nochange_metrics", Path(__file__).with_name("nochange_metrics.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.collect([Path(p) for p in paths], now)
        if state is not None:
            # Lesson 330: the first run after landing escalated merged/closed PRs (1710, 1720, 1723, 1724) from the
            # 24 h window. Only OPEN PRs are escalated, and only no-change rounds after the rule's start marker count.
            import json as _json, subprocess as _sp
            _since = Path(state) / 'nochange-owner-since'
            import time as _t
            _hours = max(0.0, (_t.time() - _since.stat().st_mtime) / 3600) if _since.is_file() else 0.0
            try:
                _open = {str(p['number']) for p in _json.loads(_sp.run(
                    ['gh', 'pr', 'list', '-R', 'Khalid9814/baloot-platform', '--state', 'open', '--limit', '200', '--json', 'number'],
                    capture_output=True, text=True, timeout=60, check=True).stdout)}
            except Exception:  # noqa: BLE001  unreadable -> escalate nothing (WARN below), never a false owner escalation
                _open = None
            recent = module.collect([Path(p) for p in paths], now, hours=_hours) if _hours > 0 else {'by_pr': {}}
            for pr, row in recent['by_pr'].items():
                # Lesson 336 (#1726, 22:38Z): an owner decision to continue a PR (owner-continue-<pr>) restarts its
                # no-change count; rounds before that decision were already put to the owner and must not re-escalate.
                _cont = Path(state) / f'owner-continue-{pr}'
                if row['count'] >= 2 and _cont.is_file() and (not _since.is_file() or _cont.stat().st_mtime > _since.stat().st_mtime):
                    _h = max(0.0, (_t.time() - _cont.stat().st_mtime) / 3600)
                    row = module.collect([Path(p) for p in paths], now, hours=_h)['by_pr'].get(pr, {'count': 0}) if _h > 0 else {'count': 0}
                if _open is not None and str(pr) in _open and row['count'] >= 2:
                    dest = Path(state) / f"ESCALATE-{pr}"
                    # Preserve a more specific existing escalation.
                    if not dest.exists():
                        dest.write_text(f"{pr} nochange-owner\n")
        return module.alerts(result)
    except Exception as e:  # noqa: BLE001 - fail closed
        return {"nochange-telemetry": ("WARN", f"no-change telemetry unavailable: {e}")}


def check(now=None):
    now = now or time.time()
    alerts = {}
    try:
        loc = subprocess.run(["bash", A + "/sup/host-deps.sh"], capture_output=True, text=True, timeout=60).stdout
        rf = S + "/host-deps-sknana.txt"
        rem = open(rf).read() if os.path.exists(rf) else ""
        age = int(now - os.path.getmtime(rf)) if rem else None
        alerts.update(deps_alerts(loc, rem, age))
    except Exception as e:  # noqa: BLE001
        alerts["host-deps"] = ("CRIT", f"host dependency check failed: {type(e).__name__}")
    alerts.update(lessons_alerts(A + "/rules/standing-lessons.md"))
    alerts.update(ledger_alerts())
    alerts.update(plan_alerts(S))
    try:
        alerts.update(results_alerts(TASKS, S + "/sup-results-seen"))
    except Exception as e:  # noqa: BLE001
        alerts["unread-results"] = ("WARN", f"result-file check failed: {type(e).__name__}")
    alerts.update(nochange_alerts([A + "/baloot-log.txt", S + "/sknana-log.txt"], datetime.fromtimestamp(now, timezone.utc), state=S))
    return alerts


if __name__ == "__main__":
    for k, (sev, msg) in sorted(check().items()):
        print(f"{sev} {k}: {msg}")
