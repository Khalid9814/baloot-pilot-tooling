#!/usr/bin/env python3
"""Baloot stuck/loop watchdog (supervisor 2026-10-30, owner request: alert us when a task spins for hours or a PR cycles).
Mechanical only (no model calls). Notify-only: it never kills or changes anything.
Writes: baloot-state/ALERTS.open (currently active alerts, read by sup/digest.sh), baloot-state/ALERTS.log (history),
        baloot-state/watchdog/outbox.txt (new alerts to push: watchdog.sh sends them to Telegram when configured).
Calibration (36 h, 219 prep runs): median run 41 min, p90 63, max 102; PR #1712 needed 19 fix rounds."""
import collections, datetime as dt, json, os, re, subprocess

A = "/home/khalid/work/baloot-autopilot3"; S = A + "/baloot-state"; W = S + "/watchdog"
os.makedirs(W, exist_ok=True)
now = dt.datetime.now(dt.timezone.utc)
parse = lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
mins = lambda t: (now - t).total_seconds() / 60
sh = lambda cmd: subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout.strip()
alerts = {}   # key -> (severity, message)

# ---- read the tail of the log once
with open(A + "/baloot-log.txt", errors="replace") as f:
    lines = f.readlines()[-30000:]
# supervisor 2026-11-08 (false "starved #1647" alert: its rounds ran on sknana, whose log is shipped separately): merge sknana's log
try:
    with open(S + "/sknana-log.txt", errors="replace") as f:
        # review finding 2: sknana slots log the same "[prepN]" prefixes; tag them so per-slot checks only see khalidWorks lines
        lines += [re.sub(r"\[prep(\d)\]", r"[sk-prep\1]", x) for x in f.readlines()[-15000:]]
except OSError:
    pass
lines.sort()
events = []
rx = re.compile(r"^(\S+Z) (.*)$")
for ln in lines:
    m = rx.match(ln)
    if m:
        try:
            events.append((parse(m.group(1)), m.group(2).rstrip()))
        except ValueError:
            pass

# ---- R1/R2: long or stalled preparation runs
_slots = sorted({int(x) for x in re.findall(r"baloot-autopilot-prep@(\d+)\.service", sh("systemctl --user list-units 'baloot-autopilot-prep@*' --all --no-legend --plain"))} | set(range(1, 7)))
for slot in _slots:  # lesson 122: derived from the real units (dedicated slot 7 was never watched)
    # supervisor 2026-11-08: the old pgrep pattern ('baloot-autopilot/prep.sh') never matched the live pilot; ask systemd instead
    st = sh(f"systemctl --user show baloot-autopilot-prep@{slot}.service -p ActiveState -p InactiveExitTimestampMonotonic --value | tr '\\n' ' '").split()
    if len(st) < 2 or st[0] not in ("active", "activating") or not st[1].isdigit() or st[1] == "0":
        continue
    up = float(open("/proc/uptime").read().split()[0])
    run_min = (up - int(st[1]) / 1e6) / 60
    what, rundir = "", ""
    for t, msg in reversed(events):
        if msg.startswith(f"[prep{slot}] fixing PR") or msg.startswith(f"[prep{slot}] implementing next") or msg.startswith(f"[prep{slot}] adopting"):
            what = re.sub(r" in /home.*", "", msg.split("] ", 1)[1])[:80]
            m = re.search(r"(/home/khalid/work/baloot-autopilot3/baloot-runs/prep\d\.\w+)", msg)
            rundir = m.group(1) if m else ""
            break
    # supervisor 2026-11-08 (lesson 43): time spent QUEUED for a heavy-check slot (owner cap: two at a time) is capacity, not a
    # stuck run; slots 1-3 raised repeated CRIT wakes while their gates waited 27-37 min. Judge the ACTIVE time; the queue
    # time stays visible in the message, and a run over 300 min in total still alerts whatever the reason.
    now_dt = dt.datetime.now(dt.timezone.utc)
    start_dt = now_dt - dt.timedelta(minutes=run_min)
    q_sec, q_since = 0.0, None
    for t, msg in events:
        if t < start_dt or not msg.startswith(f"[prep{slot}] "):
            continue
        mq = re.search(r"local gate started after waiting (\d+)s", msg)
        if mq:
            q_sec += int(mq.group(1)); q_since = None
        elif "local gate queued: both heavy-check slots busy" in msg:
            q_since = t
        elif "local gate lock wait timed out" in msg and q_since is not None:
            q_sec += (t - q_since).total_seconds(); q_since = None
    if q_since is not None:
        q_sec += (now_dt - q_since).total_seconds()
    q_min = q_sec / 60
    act_min = run_min - q_min
    qn = f", {q_min:.0f} min of it queued for a heavy-check slot" if q_min >= 1 else ""
    if act_min > 150 or run_min > 300:
        alerts[f"slow-{slot}"] = ("CRIT", f"slot {slot} has been running {run_min:.0f} min ({what}{qn}); normal is ~40 active, max seen 102")
    elif act_min > 110:
        alerts[f"slow-{slot}"] = ("WARN", f"slot {slot} has been running {run_min:.0f} min ({what}{qn}); normal is ~40 active, max seen 102")
    # the run directory is written in the log line that started the run; never guess by mtime (old dirs gave a false alarm)
    dirs = rundir if rundir and os.path.isdir(rundir) else ""
    if dirs and run_min > 45:
        newest = sh(f"find {dirs} -maxdepth 1 -type f -printf '%T@\\n' | sort -n | tail -1")
        if newest:
            idle = (now.timestamp() - float(newest)) / 60
            # lesson 48: a slot whose current state is "queued for a heavy-check slot" (q_since set above) writes nothing while it
            # waits; that is capacity, not a stall. The queue time is already reported by the slow-slot check.
            if idle > 40 and q_since is None:
                alerts[f"stalled-{slot}"] = ("CRIT" if idle > 80 else "WARN", f"slot {slot} produced no output for {idle:.0f} min while running ({what})")

# ---- R14 (lesson 82, Aqar transfer item 14): the claude CLI login. Cloud reviews and supervisor wakes depend on it; a lost
# login stopped Aqar's reviews and escalation pushes silently for 30 min. Fix: sudo -iu khalid; ~/.npm-global/bin/claude auth login
try:
    _ca = subprocess.run([os.path.expanduser("~/.npm-global/bin/claude"), "auth", "status"], capture_output=True, text=True, timeout=30)
    _logged = '"loggedIn": true' in (_ca.stdout or "")
except Exception as _e:  # noqa: BLE001 - any failure to read the status is itself the alert
    _logged = False
if not _logged:
    alerts["claude-auth"] = ("CRIT", "claude CLI is NOT logged in on khalidWorks: cloud reviews and supervisor wakes stop. Owner fix: sudo -iu khalid; ~/.npm-global/bin/claude auth login")

# ---- R3: a PR cycling through fix rounds / repeated escalations
rounds = collections.defaultdict(list)
for t, msg in events:
    m = re.match(r"\[prep\d\] fixing PR #(\d+)", msg)
    if m:
        rounds[m.group(1)].append(t)
for pr, ts_ in rounds.items():
    n24 = sum(1 for t in ts_ if mins(t) <= 24 * 60)
    # lesson 61: an infra-only gate re-run (no Codex, no code change) is not a fix round; do not count it toward cycling
    infra = sum(1 for t, msg in events if mins(t) <= 24 * 60 and re.search(rf"PR #{pr}: last result was infrastructure-only", msg))
    n24 = max(0, n24 - infra)
    # lesson 132: one decision point with prep.sh (baloot-state/fix-round-limit, owner: 5 rounds then split)
    try:
        lim = int(open(os.path.join(S, 'fix-round-limit')).read().strip() or 5)
    except Exception:
        lim = 5
    if n24 < max(3, lim - 2):
        continue
    state = sh(f"cd /home/khalid/work/baloot-platform && gh pr view {pr} -R Khalid9814/baloot-platform --json state --jq .state 2>/dev/null")
    if state != "OPEN":
        continue
    # supervisor 2026-11-08: separate review-driven repair cycles (owner rule: >4 -> split) from gate/no-change/environment rounds
    rev = sum(1 for t, msg in events if mins(t) <= 24 * 60 and (re.match(rf"AUTOREVIEW #{pr} \w+ CHANGES", msg) or re.search(rf"PR #{pr} sent back for fixing \(review\)", msg) or re.search(rf"PR #{pr} pre-review blocked", msg)))  # lesson 64: pre-review BLOCK is a review cycle
    nochg = sum(1 for t, msg in events if mins(t) <= 24 * 60 and re.search(rf"PR #{pr} fix round \d+ produced no change", msg))
    # lesson 138: the split decision uses the SAME counter as prep.sh (fixcount-<pr> minus owner-continue-<pr>), not review events or a 24h
    # window (#1692 got a SPLIT CRIT at 4 rounds because 3 pre-review blocks + 2 CHANGES counted as 5 "review cycles").
    try:
        fc = int(open(os.path.join(S, f"fixcount-{pr}")).read().strip() or 0)
    except Exception:
        fc = 0
    try:
        oc = int(open(os.path.join(S, f"owner-continue-{pr}")).read().strip() or 0)
    except Exception:
        oc = 0
    # lesson 140: prep.sh is the ONLY place that decides the split (it writes ESCALATE-<pr> "split-checkpoint" when a PR needs round lim+1);
    # fixcount reaches lim while round lim is still RUNNING, so the watchdog only mirrors prep's decision.
    try:
        _esc = open(os.path.join(S, f"ESCALATE-{pr}")).read()
    except Exception:
        _esc = ""
    sev = "CRIT" if "split-checkpoint" in _esc else "WARN"
    alerts[f"cycling-{pr}"] = (sev, f"PR #{pr}: rounds {fc - oc}/{lim} since last owner decision; {n24} fix rounds in 24h ({rev} after independent-review CHANGES, {nochg} with no change, rest gate/env; {infra} infra-only re-runs not counted); "
                               + (f"limit {lim} reached: SPLIT per owner rule (lesson 132)" if sev == "CRIT" else "mostly gate/env/no-change: find the shared root cause"))
# ---- lesson 162: the newest sknana ap3-sync result must verify by hash (SYNC-VERIFY OK); a mismatch means sknana runs other code
try:
    import glob as _g
    _outs = sorted((f for f in _g.glob("/home/khalid/work/codex-tasks/sknana-cmd/*.out")), key=os.path.getmtime, reverse=True)
    for _f in _outs[:30]:
        _t = open(_f, errors="replace").read()
        if "ap3-sync done" in _t:
            if "SYNC-MISMATCH" in _t:
                alerts["sync-mismatch"] = ("CRIT", "sknana ap3-sync hash mismatch: " + _t.split("SYNC-MISMATCH:", 1)[1].strip()[:200] + " (lesson 162: re-run ap3-sync; fix the sync, not the host)")
            break
except Exception:
    pass
# ---- lesson 243 (2026-11-11): Suknana went offline ~03:55Z; 21 commands piled up unanswered for 2.5 h, sync-gated releases
# (sup/unhold.sh) silently failed and nothing alerted. A pending .cmd older than 15 min with no .out newer than 15 min = host down.
try:
    import glob as _g2
    _cd = "/home/khalid/work/codex-tasks/sknana-cmd/"
    _pend = [f for f in _g2.glob(_cd + "*.cmd") if not os.path.exists(f[:-4] + ".out")]
    _outs2 = _g2.glob(_cd + "*.out")
    _newest_out = max((os.path.getmtime(f) for f in _outs2), default=0)
    _oldest_pend = min((os.path.getmtime(f) for f in _pend), default=None)
    if _oldest_pend is not None and now.timestamp() - _oldest_pend > 900 and now.timestamp() - _newest_out > 900:
        alerts["sknana-down"] = ("CRIT", f"Suknana answers no commands: {len(_pend)} pending, newest answer {int((now.timestamp() - _newest_out) // 60)} min ago; sync-gated releases (unhold) cannot complete: ask the owner to wake/restart Suknana (lesson 243)")
except Exception:
    pass
# ---- lesson 282 (2026-11-11): cloud review dispatch failed for hours (E2BIG: job message > 128 KiB argv) and nothing alerted;
# PRs waited on a review that was never sent. >= 2 dispatch failures in the last 30 min of autoreview.log = CRIT.
try:
    _arl = "/home/khalid/work/baloot-autopilot3/autoreview/autoreview.log"
    _cut = (now - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _nf = sum(1 for _l in open(_arl, errors="replace").read().splitlines()[-3000:] if " failed for #" in _l and _l[:20] >= _cut)
    if _nf >= 2:
        alerts["review-dispatch"] = ("CRIT", f"cloud review dispatch failed {_nf} times in 30 min (see autoreview/cloud/dispatch.log): PRs wait for reviews that are never sent (lesson 282)")
except Exception:
    pass
# ---- Owner 2026-11-11 DAILY-POLISH F1 (one health-invariant block) + F5: (a) review dispatch = the lesson-282 block above;
# (b) host tool parity khalidWorks vs sknana, (c) standing lessons with no real text, (d) owner ledger chain verify -> CRIT;
# F5 agent *-result.md newer than baloot-state/sup-results-seen -> WARN. Logic + tests: sup/health_invariants.py. Fail closed.
try:
    import importlib.util as _ilu
    _hs = _ilu.spec_from_file_location("health_invariants", A + "/sup/health_invariants.py"); _hm = _ilu.module_from_spec(_hs); _hs.loader.exec_module(_hm)
    alerts.update(_hm.check(now.timestamp()))
except Exception as _e:  # noqa: BLE001
    alerts["health-invariants"] = ("CRIT", f"health invariant block failed to run: {type(_e).__name__}: {str(_e)[:120]}")
esc = collections.Counter()
for name in os.listdir(S):
    m = re.match(r"ESCALATE-(?:resolved-)?(\d+)[.-]", name)
    if m:
        esc[m.group(1)] += 1
for pr, n in esc.items():
    if n >= 3:
        state = sh(f"cd /home/khalid/work/baloot-platform && gh pr view {pr} -R Khalid9814/baloot-platform --json state --jq .state 2>/dev/null")
        if state == "OPEN":
            alerts[f"escalated-{pr}"] = ("WARN", f"PR #{pr} was escalated and resolved {n} times: ask the owner whether to split or stop it")

# ---- R5: nothing merges
merges = [t for t, msg in events if re.search(r"PR #\d+ merged \(", msg)]
# Lesson 119: during a GitHub outage the merge slot waits on purpose; report the outage instead of "no merges".
_ghs = sh("bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh")
if _ghs.startswith("OUTAGE"):
    alerts["github-outage"] = ("WARN", f"GitHub outage (githubstatus.com): {_ghs[7:160]}; merge slot waits, CI failures are not PR defects")
    merges = []
if merges:
    gap = mins(merges[-1])
    if gap > 240:
        alerts["no-merges"] = ("CRIT", f"no PR merged for {gap:.0f} min")
    elif gap > 120:
        alerts["no-merges"] = ("WARN", f"no PR merged for {gap:.0f} min")

# ---- R6: merge slot held too long by one PR
cur = S + "/current"
if os.path.exists(cur) and os.path.getsize(cur) > 0:
    age = (now.timestamp() - os.path.getmtime(cur)) / 60
    pr = open(cur).read().split()[0]
    if age > 90:
        alerts["slot-held"] = ("CRIT", f"merge slot has been held by #{pr} for {age:.0f} min")
    elif age > 45:
        alerts["slot-held"] = ("WARN", f"merge slot has been held by #{pr} for {age:.0f} min")

# ---- R7: the load governor has been RED for a long time (machine overloaded)
lf = S + "/load-level"
if os.path.exists(lf):
    kv = dict(re.findall(r"^(\w+)=(.*)$", open(lf).read(), re.M))
    if kv.get("LEVEL") == "red":
        red_min = (now.timestamp() - int(kv.get("SINCE", "0") or 0)) / 60
        if red_min > 60:
            alerts["load-red"] = ("CRIT", f"machine load has been RED for {red_min:.0f} min ({kv.get('REASON', '')}); slots limited to 2")
        elif red_min > 20:
            alerts["load-red"] = ("WARN", f"machine load has been RED for {red_min:.0f} min ({kv.get('REASON', '')}); slots limited to 2")

# ---- R-STALL (lesson 122, owner «اي مشكلة بالطيار لازم تعالج من جذورها علشان ما ترجع بطريقة اخرى»): ONE net for every way a PR can
# get stuck (a wait that can never end: #1647 arwait 6 h, #1689 expired trial, #1690 missing marker). Any open autopilot PR with no log
# event for too long is reported with its last event, whatever the cause: prepared 60/120 min, needs-fix 120/180 min. CRIT writes
# ESCALATE-stalled-<pr> once. Owner holds, escalated PRs and a GitHub outage are excluded.
if not sh("bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh").startswith("OUTAGE"):
    try:
        _prs = json.loads(sh("gh pr list -R Khalid9814/baloot-platform --state open --limit 200 --json number,labels") or "[]")
    except ValueError:
        _prs = []
    for _p in _prs:
        _lb = {l["name"] for l in _p.get("labels", [])}
        if "autopilot" not in _lb or _lb & {"autopilot:hold", "autopilot:escalated", "hold"}:
            continue
        _n = _p["number"]
        _last = [t for t, msg in events if re.search(rf"#{_n}\b", msg) and not msg.startswith(("[watchdog]", "[wake]", "light-gate-sync"))]  # only real pilot work counts
        if not _last:
            continue
        # Lesson 238: a PR whose latest pilot event says it waits for an OWNER decision (.github exact-diff / merge approval) is not a
        # pilot stall; it is listed in codex-tasks/owner-morning-requests.md for the owner instead of re-alerting every 10 min.
        _lastmsg = [msg for t, msg in events if re.search(rf"#{_n}\b", msg) and not msg.startswith(("[watchdog]", "[wake]", "light-gate-sync"))]
        if _lastmsg and re.search(r"waits for the owner (approval|merge)", _lastmsg[-1]):
            continue
        _age = mins(_last[-1])
        _w, _c = (60, 120) if "autopilot:prepared" in _lb else (120, 180)
        if _age > _c:
            alerts[f"stalled-{_n}"] = ("CRIT", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))}); find the condition it waits on")
            _ef = f"{S}/ESCALATE-stalled-{_n}"
            if not os.path.exists(_ef) and not os.path.exists(_ef + ".handled"):
                open(_ef, "w").write(f"{_n} stalled {_age:.0f} min; labels {sorted(_lb)}\n")
        elif _age > _w:
            alerts[f"stalled-{_n}"] = ("WARN", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))})")

# ---- R8 (supervisor 2026-11-08, #1675 sat 30 min escalated unseen): an ESCALATE file nobody handled
for name in os.listdir(S):
    m = re.fullmatch(r"ESCALATE-([0-9a-z-]+)", name)
    if m:
        age = (now.timestamp() - os.path.getmtime(os.path.join(S, name))) / 60
        # Lesson 130: an escalation the supervisor has already put to the OWNER (awaiting-owner-<key> holds the question) is handled
        # by the supervisor; it is reminded once every 6 h as WARN instead of a CRIT every 10 min.
        _ao = os.path.join(S, f"awaiting-owner-{m.group(1)}")
        if os.path.exists(_ao):
            _ao_age = (now.timestamp() - os.path.getmtime(_ao)) / 60
            if _ao_age > 360:
                alerts[f"awaiting-owner-{m.group(1)}"] = ("WARN", f"escalation {m.group(1)} waits for the owner for {_ao_age:.0f} min: {open(_ao).read().strip()[:120]}")
            continue
        if age > 10:
            alerts[f"unhandled-esc-{m.group(1)}"] = ("CRIT", f"escalation {m.group(1)} unhandled for {age:.0f} min (supervisor action needed)")

# ---- R9 (2026-11-08, #1686 waited 2h unpicked): a needs-fix PR that no slot has started for a long time
try:
    rows = json.loads(sh("gh pr list -R Khalid9814/baloot-platform --state open --limit 100 --label autopilot:needs-fix --json number,labels,updatedAt") or "[]")
except ValueError:
    rows = []
for r in rows:
    labels = {l["name"] for l in r["labels"]}
    if labels & {"autopilot:preparing", "autopilot:hold", "autopilot:escalated"}:
        continue
    pr = str(r["number"])
    try:  # a PR a live sknana slot holds is not starved
        if pr in open(S + "/sknana-working.txt").read().split() and (now.timestamp() - os.path.getmtime(S + "/sknana-working.txt")) < 300:
            continue
    except OSError:
        pass
    last = [t for t, msg in events if re.search(rf"(fixing|preparing open) PR #{pr}\b|push failed for #{pr}\b|PR #{pr} (sent back|left the queue|escalated|.*back to needs-fix|pre-review blocked|fix round \d+ produced no change)|AUTOREVIEW #{pr} \w+ CHANGES", msg)]
    since = mins(last[-1]) if last else None
    if since is not None and since > 90:
        alerts[f"starved-{pr}"] = ("WARN" if since < 180 else "CRIT", f"PR #{pr} needs a fix but no slot started it for {since:.0f} min ({'first' if 'autopilot:first' in labels else 'normal'} priority)")

# ---- R11 (2026-11-08, #1685 sat 6 h with no state label after a hold was lifted): an open autopilot PR with NO state label is invisible
try:
    allpr = json.loads(sh("gh pr list -R Khalid9814/baloot-platform --state open --limit 100 --label autopilot --json number,labels") or "[]")
except ValueError:
    allpr = []
for r in allpr:
    labels = {l["name"] for l in r["labels"]}
    if not labels & {"autopilot:needs-fix", "autopilot:prepared", "autopilot:preparing", "autopilot:hold", "autopilot:escalated", "autopilot:ready"}:
        cur = open(S + "/current").read().split()[0] if os.path.exists(S + "/current") and os.path.getsize(S + "/current") else ""
        if str(r["number"]) != cur:
            alerts[f"orphan-{r['number']}"] = ("CRIT", f"PR #{r['number']} has the autopilot label but no state label (needs-fix/prepared/hold...): no slot will ever pick it")

# ---- R12 (2026-11-08, lesson 45, #1672): a PR left with autopilot:preparing but no live round anywhere (no kW working-<pr>
# file, not in sknana's FRESH working list) is skipped by every slot. Seen stale for 15+ min -> heal it: drop :preparing (the
# needs-fix label stays, so the next free slot takes it) and log. A network outage that also failed the label edit caused it.
try:
    _skw_fresh = (now.timestamp() - os.path.getmtime(S + "/sknana-working.txt")) < 180
    _skw = set(open(S + "/sknana-working.txt").read().split()) if _skw_fresh else None
except OSError:
    _skw = None
for r in allpr:
    labels = {l["name"] for l in r["labels"]}
    n = str(r["number"])
    stamp = S + f"/stale-preparing-{n}"
    live = os.path.exists(S + f"/working-{n}") or _skw is None or n in _skw
    if "autopilot:preparing" not in labels or live:
        if os.path.exists(stamp):
            os.remove(stamp)
        continue
    if not os.path.exists(stamp):
        open(stamp, "w").write(str(int(now.timestamp())))
        continue
    age = (now.timestamp() - int(open(stamp).read().strip() or now.timestamp())) / 60
    if age >= 15:
        sh(f"gh pr edit {n} -R Khalid9814/baloot-platform --remove-label autopilot:preparing > /dev/null 2>&1")
        os.remove(stamp)
        with open(A + "/baloot-log.txt", "a") as f:
            f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] HEALED PR #{n}: autopilot:preparing without a live round for {age:.0f} min; label removed so a slot picks it\n")

# ---- R10 (2026-11-08): a prepared PR waiting for the independent cloud review too long
waits = {}   # deep review 2026-11-08: latest waiting sha per PR; cleared by its verdict, a newer head, or the merge
for t, msg in events:
    m = re.match(r"PR #(\d+) waits for the auto-review PASS on (\w+)", msg)
    if m:
        if waits.get(m.group(1), ("", None))[0] != m.group(2):
            waits[m.group(1)] = (m.group(2), t)
    m = re.match(r"AUTOREVIEW #(\d+) (\w+) ", msg)
    if m and waits.get(m.group(1), ("",))[0] == m.group(2):
        waits.pop(m.group(1), None)
    m = re.search(r"PR #(\d+) merged \(", msg)
    if m:
        waits.pop(m.group(1), None)
waits = {(pr, sha): t for pr, (sha, t) in waits.items()}
for (pr, sha), t in waits.items():
    if mins(t) > 75 and mins(t) < 24 * 60:
        alerts[f"review-wait-{pr}"] = ("WARN", f"PR #{pr} has waited {mins(t):.0f} min for the cloud review of {sha}")

# ---- dedup + outputs
sf = W + "/state.json"
try:  # deep review 2026-11-08: a truncated state file must not stop the watchdog forever
    state = json.load(open(sf)) if os.path.exists(sf) else {}
except (OSError, ValueError):
    state = {}
cool = {"WARN": 180, "CRIT": 60}
outbox, new_state = [], {}
# supervisor 2026-11-08: acknowledged alerts (baloot-state/ALERTS.ack: "<key> <until-epoch> <reason>") stay visible in ALERTS.open but
# do not notify/wake again until the ack expires; a cycling ack is void once the PR gets MORE rounds than when it was acknowledged.
acks = {}
try:
    for ln in open(S + "/ALERTS.ack"):
        parts = ln.split(None, 3)
        if len(parts) >= 3 and parts[1].isdigit() and int(parts[1]) > now.timestamp():
            acks[parts[0]] = parts
except OSError:
    pass
for key in list(alerts):
    a = acks.get(key)
    if not a:
        continue
    m_now = re.search(r": (\d+) fix rounds", alerts[key][1]); m_ack = re.search(r"rounds=(\d+)", a[2] if len(a) > 2 else "")
    if key.startswith("cycling-") and m_now and m_ack and int(m_now.group(1)) > int(m_ack.group(1)):
        continue  # got worse after the ack: notify again
    alerts[key] = (alerts[key][0], "[ACK " + (a[3].strip() if len(a) > 3 else "") + "] " + alerts[key][1])
    state[key] = {"sev": alerts[key][0], "sent": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "msg": alerts[key][1]}
for key, (sev, msg) in alerts.items():
    prev = state.get(key)
    last = parse(prev["sent"]) if prev else None
    if prev is None or mins(last) >= cool[sev] or prev["sev"] != sev:
        outbox.append(f"{'CRITICAL' if sev == 'CRIT' else 'WARNING'}: {msg}")
        new_state[key] = {"sev": sev, "sent": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "msg": msg}
        with open(S + "/ALERTS.log", "a") as f:
            f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} {sev} {key} {msg}\n")
        with open(A + "/baloot-log.txt", "a") as f:
            f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] {sev} {msg}\n")
    else:
        new_state[key] = prev
for key in state:
    if key not in alerts:
        with open(S + "/ALERTS.log", "a") as f:
            f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} RESOLVED {key}\n")
with open(sf + ".tmp", "w") as _f:
    json.dump(new_state, _f)
os.replace(sf + ".tmp", sf)
with open(S + "/ALERTS.open", "w") as f:
    for key, (sev, msg) in sorted(alerts.items()):
        f.write(f"{sev} {key}: {msg}\n")
with open(W + "/outbox.txt", "w") as f:
    f.write("\n".join(outbox) + ("\n" if outbox else ""))
print(f"watchdog: {len(alerts)} active, {len(outbox)} new")
