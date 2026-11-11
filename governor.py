#!/usr/bin/env python3
"""Baloot load governor (supervisor 2026-10-30, owner: link all agents so they ease off together when the load rises).
Runs every minute (baloot-governor.timer). Reads kernel pressure (PSI: share of time tasks waited for CPU/memory/IO) plus load average,
decides one shared LEVEL and writes baloot-state/load-level (shell-sourceable). Every agent reads it:
  prep.sh   -> how many slots may START new runs (the queue slot is never paused) and VITEST_MAX_WORKERS for the whole run (Codex inherits it)
  gate.sh   -> re-reads the level before every gate command
  baloot.sh   -> VITEST_MAX_WORKERS for the merge slot's own work (the merge slot is never paused)
  watchdog  -> alerts when the machine stays red
Hysteresis: stepping UP is immediate, stepping DOWN needs 3 calm minutes in a row (no flapping).
Calibration: 16 cores; load 17 with CPU pressure avg60 ~13% is normal here; load 34 once froze the machine."""
import datetime as dt, json, os, re, time

A = "/home/khalid/work/baloot-autopilot3"; S = A + "/baloot-state"; W = S + "/watchdog"
os.makedirs(W, exist_ok=True)
LEVELS = {"green": (5, 4), "yellow": (3, 3), "red": (2, 2)}  # supervisor 2026-11-06 04:00Z: 5 again (reviewer moved to cloud, owner-approved plan); earlier 00:22Z back to 4 (load 25-33); owner 2026-11-05 ~18:00Z had raised green to 5; owner 2026-11-02 ~20:50Z: max 4 slots (heavy checks are serialized by .gate.lock)      # level -> (slots allowed to start, vitest workers)
ORDER = ["green", "yellow", "red"]
cores = os.cpu_count() or 16

def psi(res, kind):
    try:
        for ln in open(f"/proc/pressure/{res}"):
            if ln.startswith(kind):
                return {k: float(v) for k, v in (p.split("=") for p in ln.split()[1:4])}
    except OSError:
        pass
    return {"avg10": 0.0, "avg60": 0.0, "avg300": 0.0}

m = {
    "cpu10": psi("cpu", "some")["avg10"], "cpu60": psi("cpu", "some")["avg60"],
    "mem60": psi("memory", "some")["avg60"], "io60": psi("io", "full")["avg60"],
    "load1": float(open("/proc/loadavg").read().split()[0]),
}
if os.environ.get("BALOOT_GOV_TEST"):                       # unit-test hook: BALOOT_GOV_TEST="cpu60=35,load1=30"
    m.update({k: float(v) for k, v in (p.split("=") for p in os.environ["BALOOT_GOV_TEST"].split(","))})

reasons = []
raw = "green"
if m["cpu60"] >= 40 or m["load1"] >= 2.0 * cores or m["mem60"] >= 15 or m["io60"] >= 15:
    raw = "red"
elif m["cpu60"] >= 20 or m["load1"] >= 1.5 * cores or m["mem60"] >= 5 or m["io60"] >= 5:
    raw = "yellow"
if raw != "green":
    reasons = [f"{k}={m[k]:.1f}" for k in ("cpu60", "load1", "mem60", "io60")]

sf = W + "/gov.json"
try:  # deep review 2026-11-08: a truncated state file must not freeze the governor
    st = json.load(open(sf)) if os.path.exists(sf) else {}
except (OSError, ValueError):
    st = {}
now = time.time()
level = st.get("level", "green")
calm = st.get("calm", 0)
if ORDER.index(raw) > ORDER.index(level):
    level, calm = raw, 0                                    # up: immediate
elif ORDER.index(raw) < ORDER.index(level):
    calm += 1                                               # down: 3 calm minutes in a row, one step at a time
    if calm >= 3:
        level, calm = ORDER[ORDER.index(level) - 1], 0
else:
    calm = 0
changed = level != st.get("level", "green")
since = now if changed or "since" not in st else st["since"]
with open(sf + ".tmp", "w") as _f:
    json.dump({"level": level, "calm": calm, "since": since}, _f)
os.replace(sf + ".tmp", sf)

slots, workers = LEVELS[level]
tmp = S + "/load-level.tmp"
with open(tmp, "w") as f:
    f.write(f"LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={int(now)}\nSINCE={int(since)}\n")
    f.write("REASON='" + (" ".join(reasons) or "calm") + "'\n")
os.replace(tmp, S + "/load-level")
if changed:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(A + "/baloot-log.txt", "a") as f:
        f.write(f"{stamp} [governor] load level {st.get('level', 'green')} -> {level} (slots {slots}, vitest workers {workers}; {' '.join(reasons) or 'calm'})\n")
print(f"level={level} slots={slots} workers={workers} cpu60={m['cpu60']:.1f} load1={m['load1']:.1f} mem60={m['mem60']:.1f} io60={m['io60']:.1f}")
