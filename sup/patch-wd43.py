# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/watchdog.py'
s = open(p).read()
old = '''    if run_min > 150:
        alerts[f"slow-{slot}"] = ("CRIT", f"slot {slot} has been running {run_min:.0f} min ({what}); normal is ~40, max seen 102")
    elif run_min > 110:
        alerts[f"slow-{slot}"] = ("WARN", f"slot {slot} has been running {run_min:.0f} min ({what}); normal is ~40, max seen 102")'''
assert s.count(old) == 1
new = '''    # supervisor 2026-11-08 (lesson 43): time spent QUEUED for a heavy-check slot (owner cap: two at a time) is capacity, not a
    # stuck run; slots 1-3 raised repeated CRIT wakes while their gates waited 27-37 min. Judge the ACTIVE time; the queue
    # time stays visible in the message, and a run over 300 min in total still alerts whatever the reason.
    now_dt = dt.datetime.now(dt.timezone.utc)
    start_dt = now_dt - dt.timedelta(minutes=run_min)
    q_sec, q_since = 0.0, None
    for t, msg in events:
        if t < start_dt or not msg.startswith(f"[prep{slot}] "):
            continue
        mq = re.search(r"local gate started after waiting (\\d+)s", msg)
        if mq:
            q_sec += int(mq.group(1)); q_since = None
        elif "local gate queued: both heavy-check slots busy" in msg:
            q_since = t
    if q_since is not None:
        q_sec += (now_dt - q_since).total_seconds()
    q_min = q_sec / 60
    act_min = run_min - q_min
    qn = f", {q_min:.0f} min of it queued for a heavy-check slot" if q_min >= 1 else ""
    if act_min > 150 or run_min > 300:
        alerts[f"slow-{slot}"] = ("CRIT", f"slot {slot} has been running {run_min:.0f} min ({what}{qn}); normal is ~40 active, max seen 102")
    elif act_min > 110:
        alerts[f"slow-{slot}"] = ("WARN", f"slot {slot} has been running {run_min:.0f} min ({what}{qn}); normal is ~40 active, max seen 102")'''
s = s.replace(old, new)
open(p, 'w').write(s)
print('ok')
