"""Baloot stuck/loop watchdog (supervisor 2026-10-30, owner request: alert us when a task spins for hours or a PR cycles).
Mechanical only (no model calls). Notify-only: it never kills or changes anything.
Writes: baloot-state/ALERTS.open (currently active alerts, read by sup/digest.sh), baloot-state/ALERTS.log (history),
        baloot-state/watchdog/outbox.txt (new alerts to push: watchdog.sh sends them to Telegram when configured).
Calibration (36 h, 219 prep runs): median run 41 min, p90 63, max 102; PR #1712 needed 19 fix rounds."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import collections, datetime as dt, fcntl, glob, json, os, re, signal, subprocess, time
from pathlib import Path
A = "/home/khalid/work/baloot-autopilot3"; S = A + "/baloot-state"; W = S + "/watchdog"
import sys
if A + "/sup" not in sys.path:
    sys.path.insert(0, A + "/sup")  # lesson 374: detectors import sup modules; never depend on detector order
os.makedirs(W, exist_ok=True)
now = dt.datetime.now(dt.timezone.utc)
parse = lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
mins = lambda t: (now - t).total_seconds() / 60
# fix4/B timing receipt: local detectors <= .307 s; 3=.379 s, 4=.765 s,
# 8=1.005 s, other external failures <= .139 s at load 17.86. Successful
# GitHub/systemd paths were unavailable: margins retain existing subprocess
# guards, not inferred p99s. Local guards >=9x; external guards reserve cleanup
# and multiple calls. Health gets 167 s + 13 s import/escalation reserve.
DETECTOR_GUARDS = {1:3, 2:20, 3:35, 4:20, 5:3, 6:3, 7:3, 8:180, 9:20,
                   10:3, 11:3, 12:30, 13:3, 14:15, 15:15, 16:20, 17:3}  # sum 379 s
from sup.health_invariants import DeadlineHistory, deadline_alert
external_deadline = time.monotonic()
detector_started = None
history = DeadlineHistory(Path(W)/'deadlines.json')
def sh(cmd):
    remaining = external_deadline-time.monotonic()
    if remaining <= 0:
        raise TimeoutError('watchdog external observation budget exhausted; local detectors continue')
    result = subprocess.run('set -o pipefail; '+cmd, shell=True, executable='/bin/bash',
                            capture_output=True, text=True, timeout=min(10, remaining))
    if result.returncode:
        raise RuntimeError('external observation/action failed rc='+str(result.returncode)+': '+result.stderr.strip()[:160])
    return result.stdout.strip()
def gh_status():
    remaining = external_deadline-time.monotonic()
    if remaining <= 0:
        raise TimeoutError('watchdog external observation budget exhausted; local detectors continue')
    result = subprocess.run(['bash', A + '/sup/gh-status.sh'], capture_output=True, text=True, timeout=min(15, remaining))
    if result.returncode not in (0, 1):
        raise RuntimeError('gh-status failed rc='+str(result.returncode)+': '+result.stderr.strip()[:160])
    return result.stdout.strip()
def gh_rows(cmd, limit):
    rows = json.loads(sh(cmd))
    if (not isinstance(rows, list) or len(rows) >= limit or
            any(not isinstance(row, dict) or type(row.get('number')) is not int or
                not isinstance(row.get('labels'), list) or
                any(not isinstance(label, dict) or not isinstance(label.get('name'), str)
                    for label in row['labels']) for row in rows)):
        raise ValueError('GitHub PR observation malformed or truncated')
    return rows
def tail_lines(path, limit, max_bytes=8*1024*1024):
    """Bound disk IO as well as retained memory; histories are observations only."""
    with open(path, 'rb') as source:
        size = source.seek(0, os.SEEK_END)
        offset = max(0, size-max_bytes)
        source.seek(offset)
        data = source.read(max_bytes)
    rows = data.decode('utf-8', errors='replace').splitlines(keepends=True)
    if offset and rows:
        rows.pop(0)  # the first line may have been cut mid-record
    return rows[-limit:]
sources = {}; outcomes = {'watchdog-publication':'healthy'}; inhibited_keys = set(); current_source = None; source_start = {}
alerts = {}; incidents = {}   # alert delivery binds ACKs to the observed incident
allpr, events = [], []  # independent detectors keep running after an unavailable input
if history.corrupt:
    alerts['watchdog-deadline-state'] = ('CRIT', 'watchdog deadline streak state unreadable or malformed; reset')
def capture_source():
    if current_source:
        for key, value in alerts.items():
            if key not in source_start or source_start[key] != value:
                sources[key] = current_source


def publish(final=False):
    capture_source()
    observed=dict(alerts)
    for key,value in list(observed.items()):
        if not isinstance(value,(tuple,list)) or len(value)!=2 or value[0] not in ('WARN','CRIT') or not isinstance(value[1],str):
            observed[key]=('CRIT','malformed detector alert: '+str(key))
    sf = W + "/state.json"
    try:  # deep review 2026-11-08: a truncated state file must not stop the watchdog forever
        state = json.loads(Path(sf).read_text()) if os.path.exists(sf) else {}
    except (OSError, ValueError):
        state = None
    if not isinstance(state, dict):
        alerts['watchdog-state'] = observed['watchdog-state'] = ('CRIT', 'watchdog state.json is unreadable or not an object; dedup state reset')
        state = {}
    for key, row in list(state.items()):
        try:
            if not isinstance(row, dict) or row.get('sev') not in ('WARN', 'CRIT') or not isinstance(row.get('msg'), str):
                raise ValueError('invalid alert record')
            if row.get('ack_binding') is not None and not isinstance(row['ack_binding'],dict):raise ValueError('invalid ACK binding')
            if 'incident' in row and not isinstance(row['incident'],dict):raise ValueError('invalid incident binding')
            stamp = parse(row['sent'])
            if stamp > now:
                raise ValueError('future delivery timestamp')
        except (ValueError, KeyError, TypeError):
            alerts['watchdog-state'] = observed['watchdog-state'] = ('CRIT', 'watchdog saved alert record is malformed; invalid dedup record discarded')
            del state[key]
    carried = set()
    for key, row in state.items():
        source = row.get('source')
        # Old untagged incidents are conservatively retained during any failed
        # source observation. New records always carry their detector owner.
        unknown = (outcomes.get(source) != 'healthy' if source else
                   (not final or any(v != 'healthy' for v in outcomes.values())))
        if key not in observed and (unknown or key in inhibited_keys):
            observed[key] = (row['sev'], row['msg'])
            carried.add(key)
            if row.get('incident'):
                incidents[key] = row['incident']
    cool = {"WARN": 180, "CRIT": 60}
    outbox, new_state = [], {} if final else dict(state)
    acks = {}
    try:
        for ln in open(S + "/ALERTS.ack"):
            parts = ln.split(None, 3)
            if len(parts) >= 3 and len(parts[1])<12 and parts[1].isdigit() and int(parts[1]) > now.timestamp():
                acks[parts[0]] = parts
    except OSError:
        pass
    for key, (sev, msg) in observed.items():
        prev = state.get(key)
        if key in carried:
            new_state[key] = dict(prev)
            continue
        last = parse(prev["sent"]) if prev else None
        cycling=key.startswith('cycling-'); match=re.search(r': rounds (\d+)/(\d+)',msg)
        incident=incidents.get(key,dict(round=int(match[1]),limit=int(match[2])) if match else {})
        a=acks.get(key); binding=prev.get('ack_binding') if prev else None; suppressed=False
        if a:
            identity=' '.join(a)
            if not binding or binding.get('identity')!=identity:
                binding=dict(identity=identity,incident=prev.get('incident') if prev else None,sev=prev.get('sev') if prev else None)
            round_ack=re.search(r'\brounds=(\d+)\b',' '.join(a[2:]))
            suppressed=bool(prev and binding.get('sev')==sev and (not cycling or
                (round_ack and len(round_ack[1])<12 and incident.get('round') is not None and incident['round']<=int(round_ack[1]) and binding.get('incident')==incident)))
            if suppressed:observed[key]=(sev,'[ACK '+' '.join(a[2:])+'] '+msg)
        changed=bool((cycling or key.startswith('held-esc-')) and prev and prev.get('incident')!=incident)
        if not suppressed and (prev is None or (mins(last)>=cool[sev] and not key.startswith('held-esc-')) or prev['sev']!=sev or changed):
            outbox.append(f"{'CRITICAL' if sev == 'CRIT' else 'WARNING'}: {msg}")
            new_state[key]=dict(sev=sev,sent=now.strftime('%Y-%m-%dT%H:%M:%SZ'),msg=msg,incident=incident)
            with open(S + "/ALERTS.log", "a") as f:
                f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} {sev} {key} {msg}\n")
            with open(A + "/baloot-log.txt", "a") as f:
                f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] {sev} {msg}\n")
        else:new_state[key]=dict(prev) if prev else {}
        new_state[key]['source'] = sources.get(key, prev.get('source') if prev else 'watchdog-publication')
        if binding:new_state[key]['ack_binding']=binding
    for key in state:
        if final and key not in observed:
            with open(S + "/ALERTS.log", "a") as f:
                f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} RESOLVED {key}\n")
    if outbox:
        with open(W + "/outbox.txt", "a") as f:
            f.write("\n".join(outbox) + "\n"); f.flush(); os.fsync(f.fileno())
    with open(sf + ".tmp", "w") as _f:
        json.dump(new_state, _f)
    os.replace(sf + ".tmp", sf)
    with open(S + "/ALERTS.open", "w") as f:
        for key, (sev, msg) in sorted(observed.items()):
            f.write(f"{sev} {key}: {msg}\n")
class DetectorDeadline(BaseException):
    pass
def deadline_signal(signum, frame):
    raise DetectorDeadline('watchdog individual observation deadline exceeded')
def checkpoint(detector):
    global external_deadline, detector_started, detector_guard, current_source, source_start
    signal.setitimer(signal.ITIMER_REAL, 0)
    detector_started = None
    publish()
    current_source = f'watchdog-detector-{detector}'
    source_start = dict(alerts)
    detector_guard = DETECTOR_GUARDS[detector]
    detector_started = time.monotonic()
    external_deadline = detector_started+detector_guard
    signal.setitimer(signal.ITIMER_REAL, detector_guard)

def detector_failed(key, error):
    outcomes[key] = 'unknown'
    signal.setitimer(signal.ITIMER_REAL, 0)
    if detector_started is not None and isinstance(error, (DetectorDeadline, subprocess.TimeoutExpired, TimeoutError)):
        elapsed = time.monotonic()-detector_started
        alerts[key] = deadline_alert(history, key, error, elapsed, detector_guard)
    else:
        history.finish(key, False)
        alerts[key] = ('CRIT', 'watchdog detector unavailable: ' + type(error).__name__ + ': ' + str(error)[:160])

def detector_completed(key):
    outcomes[key] = 'healthy'
    signal.setitimer(signal.ITIMER_REAL, 0)
    history.finish(key, False)
signal.signal(signal.SIGALRM, deadline_signal)
try:
    progress_path = Path(W, 'progress.json')
    try:
        progress = json.loads(progress_path.read_text()) if progress_path.exists() else {}
        if not isinstance(progress, dict) or not isinstance(progress.get('prs', {}), dict):
            raise ValueError('invalid progress record')
        for field in ('observed_since', 'last_merge'):
            if field in progress and parse(progress[field]) > now:
                raise ValueError('future progress timestamp')
    except (OSError, ValueError, TypeError, KeyError):
        alerts['watchdog-progress-state'] = ('CRIT', 'watchdog progress state malformed; starting a new observation interval')
        progress = {}
    for key,row in list(progress.get('prs',{}).items()):
        try:
            if not key.isdecimal() or int(key)<=0 or not isinstance(row,dict):raise ValueError('invalid PR progress key/row')
            if parse(row['progress'])>now or ('event' in row and parse(row['event'])>now):raise ValueError('future progress/event')
            identity=row.get('identity')
            if identity is not None and (not isinstance(identity,list) or len(identity)!=2 or
                (identity[0] is not None and not isinstance(identity[0],str)) or not isinstance(identity[1],list) or
                any(not isinstance(x,str) for x in identity[1])):raise ValueError('invalid progress identity')
        except (ValueError,TypeError,KeyError):
            del progress['prs'][key]
            alerts['watchdog-progress-state']=('CRIT','malformed per-PR progress discarded; other PR observations retained')
    progress.setdefault('observed_since', now.strftime('%Y-%m-%dT%H:%M:%SZ'))
    progress.setdefault('prs', {})
    def last_progress(pr, timestamps=(), identity=None):
        key = str(pr)
        row = progress['prs'].setdefault(key, {'progress': now.strftime('%Y-%m-%dT%H:%M:%SZ')})
        if identity is not None:
            if 'identity' in row and row['identity'] != identity:
                row['progress'] = now.strftime('%Y-%m-%dT%H:%M:%SZ')
            row['identity'] = identity
        if timestamps:
            latest = max(timestamps)
            if 'event' not in row or latest > parse(row['event']):
                row['event'] = latest.strftime('%Y-%m-%dT%H:%M:%SZ')
                row['progress'] = row['event']
        return parse(row['progress'])
    def meaningful(msg, pr):
        return bool(re.search(rf'(?:\[(?:sk-)?prep\d+\] (?:fixing|preparing open|adopting) PR #{pr}\b|'
                              rf'PR #{pr} (?:merged \(|sent back|fix round \d+ produced|prepared[;:]|prepared at|fixed[; (]|review fix pushed|pushed)|'
                              rf'AUTOREVIEW #{pr} \w+ (?:PASS|CHANGES))', msg))
    # Detector 1: read bounded event histories.
    try:
        checkpoint(1)
        lines = tail_lines(A + "/baloot-log.txt", 30000)
        try:
            lines += [re.sub(r"\[prep(\d+)\]", r"[sk-prep\1]", x) for x in tail_lines(S + "/sknana-log.txt", 15000)]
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
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-1', error)
    else:
        detector_completed('watchdog-detector-1')
    # Detector 5: retained cross-host sync outcome.
    try:
        checkpoint(5)
        from sync_result import success, outstanding
        unresolved,_=outstanding(S)
        if unresolved:
            alerts['sync-quarantine']=('CRIT','sync authority unresolved: '+', '.join(unresolved))
        path=Path(S)/'sync-result.json'
        try:
            result=json.loads(path.read_text())
            pointer=Path('/home/khalid/work/codex-tasks/.ap3-current.json')
            generation=json.loads(pointer.read_text())['generation'] if pointer.exists() else result.get('code_generation')
            if not success(result,generation,now=now.timestamp()):
                failed=result.get('status') in ('failed','deferred')
                alerts['sync-mismatch' if failed else 'sync-observation']=('CRIT' if failed else 'WARN','sync failed/deferred/stale/future or generation differs; '+str(result.get('reason','')))
        except (OSError,ValueError,KeyError,TypeError):alerts['sync-observation']=('WARN','durable sync result absent or malformed; no verified recovery')
        if 'sync-observation' in alerts or 'sync-mismatch' in alerts:
            retained=Path(W)/'sync.json'
            try:legacy=json.loads(retained.read_text())
            except (OSError,ValueError):legacy={}
            directory=Path('/home/khalid/work/codex-tasks/sknana-cmd')
            for source in directory.glob('*.out'):
                try:
                    if 'SYNC-MISMATCH' in ''.join(tail_lines(source,10000,1024*1024)):
                        legacy=dict(status='mismatch',source=str(source));break
                except OSError:continue
            if legacy.get('status')=='mismatch':
                retained.write_text(json.dumps(legacy));alerts['sync-mismatch']=('CRIT','prior sync failure retained until fresh verified generation/revision success')

    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-5', error)
    else:
        detector_completed('watchdog-detector-5')
    # Detector 6: pending remote commands.
    try:
        checkpoint(6)
        _cd = "/home/khalid/work/codex-tasks/sknana-cmd/"
        entries = {p.name: p for p in Path(_cd).iterdir() if p.is_file()}
        _pend = [p for name,p in entries.items() if p.suffix in (".cmd", ".taking") and p.stem+".out" not in entries]
        _outs2 = [p for p in entries.values() if p.suffix == ".out"]
        _newest_out = max((os.path.getmtime(f) for f in _outs2), default=0)
        _oldest_pend = min((os.path.getmtime(f) for f in _pend), default=None)
        if _oldest_pend is not None and now.timestamp() - _oldest_pend > 900:
            alerts["sknana-down"] = ("CRIT", f"Suknana answers no commands: {len(_pend)} pending, newest answer {int((now.timestamp() - _newest_out) // 60)} min ago; sync-gated releases (unhold) cannot complete: ask the owner to wake/restart Suknana (lesson 243)")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-6', error)
    else:
        detector_completed('watchdog-detector-6')
    # Detector 7: review dispatch.
    try:
        checkpoint(7)
        _arl = "/home/khalid/work/baloot-autopilot3/autoreview/autoreview.log"
        _cut = (now - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _nf = sum(1 for _l in tail_lines(_arl, 3000) if " failed for #" in _l and _l[:20] >= _cut)
        if _nf >= 2:
            alerts["review-dispatch"] = ("CRIT", f"cloud review dispatch failed {_nf} times in 30 min (see autoreview/cloud/dispatch.log): PRs wait for reviews that are never sent (lesson 282)")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-7', error)
    else:
        detector_completed('watchdog-detector-7')
    # Detector 10: merge-slot age.
    try:
        checkpoint(10)
        cur = S + "/current"
        if os.path.exists(cur) and os.path.getsize(cur) > 0:
            age = (now.timestamp() - os.path.getmtime(cur)) / 60
            pr = open(cur).read().split()[0]
            if age > 90:
                alerts["slot-held"] = ("CRIT", f"merge slot has been held by #{pr} for {age:.0f} min")
            elif age > 45:
                alerts["slot-held"] = ("WARN", f"merge slot has been held by #{pr} for {age:.0f} min")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-10', error)
    else:
        detector_completed('watchdog-detector-10')
    # Detector 11: host load.
    try:
        checkpoint(11)
        from governor_snapshot import snapshot as governor_snapshot, alerts as governor_alerts
        lf = S + "/load-level"
        alerts.update(governor_alerts(lf,now.timestamp()))
        if not governor_alerts(lf,now.timestamp()):
            observation=governor_snapshot(lf,now.timestamp())
            if observation['level']=='red':
                red_min=(now.timestamp()-observation['since'])/60
                if red_min>20:alerts['load-red']=('CRIT' if red_min>60 else 'WARN',f'machine load has been RED for {red_min:.0f} min; slots limited to 2')
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-11', error)
    else:
        detector_completed('watchdog-detector-11')
    # Detector 13: unhandled escalations.
    try:
        checkpoint(13)
        # One complete inventory supplies hold authority before any escalation
        # is delivered; a failed inventory is unknown, never an unheld PR.
        escalation_names = os.listdir(S)
        held_rows = {}; hold_unknown = False
        if any(re.fullmatch(r'ESCALATE-[0-9]+', name) for name in escalation_names):
            try:
                held_rows = {str(r['number']): r for r in gh_rows(
                    'gh pr list -R Khalid9814/baloot-platform --state open --limit 200 --json number,labels,headRefOid', 200)}
            except (Exception, DetectorDeadline) as error:
                hold_unknown = True
                detector_failed('watchdog-detector-13', error)
        for name in os.listdir(S):
            m = re.fullmatch(r"ESCALATE(?:-([0-9a-z-]+))?", name)
            if m:
                key = m.group(1) or "merge-slot"
                hold_note = ''
                if hold_unknown and key.isdecimal():
                    alerts['escalation-observation-'+key] = ('WARN',
                        f'escalation {key} open; hold unknown; {Path(S,name).read_text().strip()[:200]}')
                    hold_note = '; hold unknown'
                row = held_rows.get(key)
                if row:
                    labels = {l['name']: l for l in row['labels']}
                    hold = labels.get('autopilot:hold') or labels.get('hold')
                    if hold:
                        reason = hold.get('description') or 'owner hold; awaiting explicit release'
                        message = f"HELD escalation {key}: {reason}; {Path(S,name).read_text().strip()[:200]}"
                        alerts['held-esc-'+key] = ('WARN', message)
                        incidents['held-esc-'+key] = dict(head=row.get('headRefOid'),reason=reason)
                        continue
                age = (now.timestamp() - os.path.getmtime(os.path.join(S, name))) / 60
                _ao = os.path.join(S, f"awaiting-owner-{key}")
                if os.path.exists(_ao):
                    _ao_age = (now.timestamp() - os.path.getmtime(_ao)) / 60
                    if _ao_age > 360:
                        alerts[f"awaiting-owner-{key}"] = ("WARN", f"escalation {key} waits for the owner for {_ao_age:.0f} min: {Path(_ao).read_text().strip()[:120]}{hold_note}")
                    continue
                if age > 10:
                    alerts[f"unhandled-esc-{key}"] = ("CRIT", f"escalation {key} unhandled for {age:.0f} min (supervisor action needed){hold_note}")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-13', error)
    else:
        if not hold_unknown:
            detector_completed('watchdog-detector-13')
    # Detector 17: review wait.
    try:
        checkpoint(17)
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
            if mins(t) > 75 and mins(t) < 24*60:
                alerts[f"review-wait-{pr}"] = ("WARN", f"PR #{pr} has waited {mins(t):.0f} min for the cloud review of {sha}")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-17', error)
    else:
        detector_completed('watchdog-detector-17')
    # Detector 2: current preparation invocation.
    try:
        checkpoint(2)
        _slots = sorted({int(x) for x in re.findall(r"baloot-autopilot-prep@(\d+)\.service", sh("systemctl --user list-units 'baloot-autopilot-prep@*' --all --no-legend --plain"))} | set(range(1, 7)))
        for slot in _slots:  # lesson 122: derived from the real units (dedicated slot 7 was never watched)
            st = sh(f"systemctl --user show baloot-autopilot-prep@{slot}.service -p ActiveState -p InactiveExitTimestampMonotonic --value | tr '\\n' ' '").split()
            if len(st) < 2 or st[0] not in ("active", "activating") or not st[1].isdigit() or st[1] == "0":
                continue
            up = float(Path("/proc/uptime").read_text().split()[0])
            run_min = (up - int(st[1]) / 1e6) / 60
            start_dt = now - dt.timedelta(minutes=run_min)
            what, rundir = "", ""
            for t, msg in reversed(events):
                if t >= start_dt and any(msg.startswith(f"[prep{slot}] "+prefix) for prefix in ("fixing PR", "implementing next", "adopting", "preparing open PR")):
                    what = re.sub(r" in /home.*", "", msg.split("] ", 1)[1])[:80]
                    m = re.search(r"(/home/khalid/work/baloot-autopilot3/baloot-runs/prep\d+\.\w+)", msg)
                    rundir = m.group(1) if m else ""
                    break
            now_dt = dt.datetime.now(dt.timezone.utc)
            q_sec, q_since = 0.0, None
            for t, msg in events:
                if t < start_dt or not msg.startswith(f"[prep{slot}] "):
                    continue
                mq = re.search(r"local gate started after waiting (\d+)s", msg)
                if mq:
                    q_sec += int(mq.group(1)); q_since = None
                elif ("local gate queued: both heavy-check slots busy" in msg or "local gate queued: heavy-check slot busy (" in msg):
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
            dirs = rundir if rundir and os.path.isdir(rundir) else ""
            if dirs and run_min > 45:
                newest = sh(f"find {dirs} -maxdepth 1 -type f -printf '%T@\\n' | sort -n | tail -1")
                if newest:
                    idle = (now.timestamp() - float(newest)) / 60
                    if idle > 40 and q_since is None:
                        alerts[f"stalled-{slot}"] = ("CRIT" if idle > 80 else "WARN", f"slot {slot} produced no output for {idle:.0f} min while running ({what})")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-2', error)
    else:
        detector_completed('watchdog-detector-2')
    # Detector 3: Claude authentication.
    try:
        checkpoint(3)
        try:
            _ca = subprocess.run([os.path.expanduser("~/.npm-global/bin/claude"), "auth", "status"], capture_output=True, text=True, timeout=30)
            _logged = '"loggedIn": true' in (_ca.stdout or "")
        except (subprocess.TimeoutExpired, TimeoutError):
            raise
        except Exception as _e:  # noqa: BLE001 - any failure to read the status is itself the alert
            _logged = False
        if not _logged:
            alerts["claude-auth"] = ("CRIT", "claude CLI is NOT logged in on khalidWorks: cloud reviews and supervisor wakes stop. Owner fix: sudo -iu khalid; ~/.npm-global/bin/claude auth login")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-3', error)
    else:
        detector_completed('watchdog-detector-3')
    # Detector 4: cycling and split checkpoints.
    try:
        checkpoint(4)
        rounds = collections.defaultdict(list)
        for t, msg in events:
            m = re.match(r"\[(?:sk-)?prep\d+\] fixing PR #(\d+)", msg)
            if m:
                rounds[m.group(1)].append(t)
        for name in os.listdir(S):
            match = re.fullmatch(r'ESCALATE-(\d+)', name)
            if match and 'split-checkpoint' in Path(S, name).read_text():
                rounds.setdefault(match[1], [])
        for pr, ts_ in rounds.items():
            n24 = sum(1 for t in ts_ if mins(t) <= 24 * 60)
            infra = sum(1 for t, msg in events if mins(t) <= 24 * 60 and re.search(rf"PR #{pr}: last result was infrastructure-only", msg))
            try:
                lim = int(open(os.path.join(S, 'fix-round-limit')).read().strip() or 5)
            except Exception:
                lim = 5
            escalation = Path(S, f'ESCALATE-{pr}')
            split_checkpoint = escalation.is_file() and 'split-checkpoint' in escalation.read_text()
            if n24 < max(3, lim - 2) and not split_checkpoint:
                continue
            state = sh(f"cd /home/khalid/work/baloot-platform && gh pr view {pr} -R Khalid9814/baloot-platform --json state --jq .state 2>/dev/null")
            if state != "OPEN":
                continue
            rev = sum(1 for t, msg in events if mins(t) <= 24 * 60 and (re.match(rf"AUTOREVIEW #{pr} \w+ CHANGES", msg) or re.search(rf"PR #{pr} sent back for fixing \(review\)", msg) or re.search(rf"PR #{pr} pre-review blocked", msg)))  # lesson 64: pre-review BLOCK is a review cycle
            nochg = sum(1 for t, msg in events if mins(t) <= 24 * 60 and re.search(rf"PR #{pr} fix round \d+ produced no change", msg))
            try:
                fc = int(open(os.path.join(S, f"fixcount-{pr}")).read().strip() or 0)
            except Exception:
                fc = 0
            try:
                oc = int(open(os.path.join(S, f"owner-continue-{pr}")).read().strip() or 0)
            except Exception:
                oc = 0
            try:
                _esc = open(os.path.join(S, f"ESCALATE-{pr}")).read()
            except Exception:
                _esc = ""
            sev = "CRIT" if "split-checkpoint" in _esc else "WARN"
            incidents[f'cycling-{pr}']=dict(round=fc,owner_continue=oc,limit=lim,checkpoint=_esc)
            alerts[f"cycling-{pr}"] = (sev, f"PR #{pr}: rounds {fc - oc}/{lim} since last owner decision; {n24} fix rounds in 24h ({rev} after independent-review CHANGES, {nochg} with no change, rest gate/env; {infra} infra-only re-runs not counted); "
                                       + (f"limit {lim} reached: SPLIT per owner rule (lesson 132)" if sev == "CRIT" else "mostly gate/env/no-change: find the shared root cause"))
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-4', error)
    else:
        detector_completed('watchdog-detector-4')
    # Detector 8: health invariants.
    try:
        checkpoint(8)
        try:
            import importlib.util as _ilu
            _hs = _ilu.spec_from_file_location("health_invariants", A + "/sup/health_invariants.py"); _hm = _ilu.module_from_spec(_hs); _hs.loader.exec_module(_hm)
            _health_result = _hm.check(now.timestamp())
            alerts.update(_health_result)
            _health_unknown = 'unknown' in getattr(_health_result, 'outcomes', {}).values()
            if os.environ.get('AP3_DEPLOYMENT'):
                alerts.update(_hm.landed_alerts())
        except (subprocess.TimeoutExpired, TimeoutError):
            raise
        except Exception as _e:  # noqa: BLE001
            raise  # whole-source failure must retain its prior incidents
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
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-8', error)
    else:
        detector_completed('watchdog-detector-8')
        if _health_unknown:
            outcomes['watchdog-detector-8'] = 'unknown'
    # Detector 9: merge throughput.
    try:
        checkpoint(9)
        merges = [t for t, msg in events if re.search(r"PR #\d+ merged \(", msg)]
        _ghs = gh_status()
        if _ghs.startswith("OUTAGE"):
            inhibited_keys.add("no-merges")
            alerts["github-outage"] = ("WARN", f"GitHub outage (githubstatus.com): {_ghs[7:160]}; merge slot waits, CI failures are not PR defects")
        if merges:
            progress['last_merge'] = max([*merges, *([parse(progress['last_merge'])] if 'last_merge' in progress else [])]).strftime('%Y-%m-%dT%H:%M:%SZ')
        if not _ghs.startswith('OUTAGE'):
            gap = mins(parse(progress.get('last_merge', progress['observed_since'])))
            if gap > 240:
                alerts["no-merges"] = ("CRIT", f"no PR merged for {gap:.0f} min")
            elif gap > 120:
                alerts["no-merges"] = ("WARN", f"no PR merged for {gap:.0f} min")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-9', error)
    else:
        detector_completed('watchdog-detector-9')
    # Detector 12: PR progress.
    try:
        checkpoint(12)
        _progress_outage = gh_status().startswith("OUTAGE")
        if not _progress_outage:
            _prs = gh_rows("gh pr list -R Khalid9814/baloot-platform --state open --limit 200 --json number,labels,headRefOid", 200)
            for _p in _prs:
                _lb = {l["name"] for l in _p.get("labels", [])}
                if "autopilot" not in _lb or _lb & {"autopilot:hold", "autopilot:escalated", "hold"}:
                    continue
                _n = _p["number"]
                _last = [t for t, msg in events if meaningful(msg, _n)]
                identity = [_p.get('headRefOid'), sorted(_lb)]
                _age = mins(last_progress(_n, _last, identity))
                if _p.get('headRefOid'):
                    try:
                        import sys
                        if A+'/sup' not in sys.path:
                            sys.path.insert(0, A+'/sup')
                        from owner_requests import Requests, TTL
                        from merge_slot import collect
                        active = Requests(S, now.timestamp()).load()['active']
                        if (active and active['pr'] == _n and active['head'] == _p['headRefOid'] and
                                now.timestamp()-active['requested'] < TTL):
                            current = collect('/home/khalid/work/baloot-platform', S, _n)
                            request = Requests(S, now.timestamp())
                            if request.refresh(request.load(), current)['active']:
                                continue
                    except (subprocess.TimeoutExpired, TimeoutError):
                        raise
                    except Exception as error:
                        alerts['owner-wait-observation'] = ('WARN', 'owner wait could not be validated: '+str(error)[:160])
                _w, _c = (60, 120) if "autopilot:prepared" in _lb else (120, 180)
                if _age > _c:
                    alerts[f"stalled-{_n}"] = ("CRIT", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))}); find the condition it waits on")
                    _ef = f"{S}/ESCALATE-stalled-{_n}"
                    # Lesson 348: the supervisor marks handling as ESCALATE-<key>.handled-<reason> (every other detector reads
                    # that form); this detector only knew ".handled", so it re-wrote the escalation after every handling.
                    # A handled record made after the PR's last pilot event covers this stall; a newer stall escalates again.
                    _last_event = now.timestamp() - _age * 60
                    _handled = [p for p in glob.glob(_ef + ".handled*") if os.path.getmtime(p) >= _last_event]
                    if not os.path.exists(_ef) and not _handled:
                        open(_ef, "w").write(f"{_n} stalled {_age:.0f} min; labels {sorted(_lb)}\n")
                elif _age > _w:
                    alerts[f"stalled-{_n}"] = ("WARN", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))})")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-12', error)
    else:
        detector_completed('watchdog-detector-12')
        if _progress_outage:
            outcomes['watchdog-detector-12'] = 'inhibited'
    # Detector 14: preparation liveness.
    try:
        checkpoint(14)
        rows = gh_rows("gh pr list -R Khalid9814/baloot-platform --state open --limit 100 --label autopilot:needs-fix --json number,labels,updatedAt", 100)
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
            since = mins(last_progress(pr, last))
            if since is not None and since > 90:
                alerts[f"starved-{pr}"] = ("WARN" if since < 180 else "CRIT", f"PR #{pr} needs a fix but no slot started it for {since:.0f} min ({'first' if 'autopilot:first' in labels else 'normal'} priority)")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-14', error)
    else:
        detector_completed('watchdog-detector-14')
    # Detector 15: review failures.
    try:
        checkpoint(15)
        allpr = gh_rows("gh pr list -R Khalid9814/baloot-platform --state open --limit 100 --label autopilot --json number,labels", 100)
        for r in allpr:
            labels = {l["name"] for l in r["labels"]}
            if not labels & {"autopilot:needs-fix", "autopilot:prepared", "autopilot:preparing", "autopilot:hold", "autopilot:escalated", "autopilot:ready"}:
                cur = open(S + "/current").read().split()[0] if os.path.exists(S + "/current") and os.path.getsize(S + "/current") else ""
                if str(r["number"]) != cur:
                    alerts[f"orphan-{r['number']}"] = ("CRIT", f"PR #{r['number']} has the autopilot label but no state label (needs-fix/prepared/hold...): no slot will ever pick it")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-15', error)
    else:
        detector_completed('watchdog-detector-15')
    # Detector 16: stale preparing recovery.
    try:
        checkpoint(16)
        try:
            _skw_fresh = (now.timestamp() - os.path.getmtime(S + "/sknana-working.txt")) < 180
            _skw = set(open(S + "/sknana-working.txt").read().split()) if _skw_fresh else None
        except OSError:
            _skw = None
        for r in allpr:
            labels = {l["name"] for l in r["labels"]}
            n = str(r["number"])
            stamp = S + f"/stale-preparing-{n}"
            if "autopilot:preparing" not in labels:
                Path(stamp).unlink(missing_ok=True)
                continue
            # Retirement and liveness share the claim layer's birth identity and mutex.
            import sys
            sys.path.insert(0,A+'/sup')
            from claim_identity import retire_dead
            with open(S+'/.claimlock.mutex','a') as mutex:
                try:fcntl.flock(mutex,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:continue
                live=not retire_dead(S,int(n))
            if live:
                Path(stamp).unlink(missing_ok=True)
                continue
            if not os.path.exists(stamp):
                open(stamp, "w").write(str(int(now.timestamp())))
                continue
            age = (now.timestamp() - int(open(stamp).read().strip() or now.timestamp())) / 60
            if age >= 15:
                with open(S+'/.claimlock.mutex', 'a') as mutex:
                    try:
                        fcntl.flock(mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue  # claim transaction in progress; retry on next observation
                    if not retire_dead(S,int(n)):
                        continue
                    fresh = json.loads(sh(f'gh pr view {n} -R Khalid9814/baloot-platform --json labels'))
                    if 'autopilot:preparing' not in {label['name'] for label in fresh['labels']}:
                        os.remove(stamp)
                        continue
                    if not retire_dead(S,int(n)):
                        continue
                    sh(f'gh pr edit {n} -R Khalid9814/baloot-platform --remove-label autopilot:preparing')
                    os.remove(stamp)
                    with open(A + '/baloot-log.txt', 'a') as f:
                        f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] HEALED PR #{n}: autopilot:preparing without a live round for {age:.0f} min; label removed so a slot picks it\n")
    except (Exception, DetectorDeadline) as error:  # One observation must never abort independent alerts.
        detector_failed('watchdog-detector-16', error)
    else:
        detector_completed('watchdog-detector-16')
    with progress_path.with_suffix('.tmp').open('w') as out:
        json.dump(progress, out)
    os.replace(progress_path.with_suffix('.tmp'), progress_path)
    capture_source()
    current_source = 'watchdog-plan-action'
    source_start = dict(alerts)
    outcomes[current_source] = 'healthy'
    try:
        action = Path(S, 'plan-next-action.json')
        if action.is_file():
            record = json.loads(action.read_text())
            alerts['plan-next-action-'+record['identity'][:12]] = ('CRIT', record['reason'])
    except (OSError, ValueError, KeyError, TypeError) as error:
        outcomes[current_source] = 'unknown'
        alerts['plan-next-action'] = ('WARN', 'chooser action record unreadable: '+str(error)[:160])
    signal.setitimer(signal.ITIMER_REAL, 0)
    publish(final=True)
    print(f"watchdog: {len(alerts)} active")
finally:
    signal.setitimer(signal.ITIMER_REAL, 0)
