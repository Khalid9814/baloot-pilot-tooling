#!/usr/bin/env python3
# Owner 2026-11-11 DAILY-POLISH P3 + P4, run by clean-runs.sh (every 30 min on each host). Disk use was 79%.
#  disk    (P3): remove whole baloot-runs/<run> dirs untouched for 24 h that no process uses (cwd, cmdline or open fd under the dir;
#                the merge slot's current dir and main-baseline are never removed), and Baloot-repo worktrees under /tmp untouched for
#                24 h and not in use (locked worktrees are skipped) via git worktree remove --force + git worktree prune.
#  orphans (P4): SIGTERM test runners / Codex runs started by the Baloot pilot (node --test, vitest, codex exec) older than 6 h whose
#                working directory is gone, or whose run is no longer active: its pilot unit is inactive or was restarted after the
#                process started (a later run), or, outside a pilot unit, no live pilot-unit process uses its run dir. Explicit PIDs
#                only; Aqar and every non-pilot process are never touched.
# Every removal and kill is logged (baloot-log.txt summary/kill lines; the full removal list in clean-runs.log). --dry-run changes nothing.
import os, re, shutil, signal, subprocess, sys, time

A = "/home/khalid/work/baloot-autopilot3"
RUNS = A + "/baloot-runs"
REPO = "/home/khalid/work/baloot-platform"
LOG = A + "/baloot-log.txt"
CLOG = A + "/clean-runs.log"
DAY = 24 * 3600
ORPHAN_AGE = 6 * 3600
PILOT_UNITS = re.compile(r"/(baloot-autopilot-prep@\d+\.service|baloot-autopilot-main\.service|baloot-main-baseline\.service|baloot-autoreview\.service)$")


def ts():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def say(msg, dry, full=None):
    line = f"{ts()} [reaper]{' DRYRUN' if dry else ''} {msg}"
    print(line)
    if not dry:
        with open(LOG, "a") as f:
            f.write(line + "\n")
        if full:
            with open(CLOG, "a") as f:
                f.write("".join(f"{ts()} {x}\n" for x in full))


def procs():
    """[(pid, cwd, argv, cgroup, start_epoch)] for every readable process."""
    out, btime = [], None
    for ln in open("/proc/stat"):
        if ln.startswith("btime "):
            btime = int(ln.split()[1])
    hz = os.sysconf("SC_CLK_TCK")
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            argv = open(f"/proc/{p}/cmdline", "rb").read().split(b"\0")
            argv = [a.decode(errors="replace") for a in argv if a]
            cwd = os.readlink(f"/proc/{p}/cwd")
            cg = open(f"/proc/{p}/cgroup").read().strip().splitlines()[-1].split(":", 2)[-1]
            st = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()
            start = btime + int(st[19]) / hz
        except (OSError, IndexError, ValueError):
            continue
        out.append((int(p), cwd, argv, cg, start))
    return out


def fds(pid):
    try:
        return [os.readlink(f"/proc/{pid}/fd/{f}") for f in os.listdir(f"/proc/{pid}/fd")]
    except OSError:
        return []


def under(path, root):
    path = path.replace(" (deleted)", "")
    return path == root or path.startswith(root.rstrip("/") + "/")


def newest_mtime(d):
    m = os.lstat(d).st_mtime
    try:
        for e in os.scandir(d):
            try:
                m = max(m, e.stat(follow_symlinks=False).st_mtime)
            except OSError:
                pass
    except OSError:
        pass
    return m


def used_paths(ps):
    refs = set()
    for pid, cwd, argv, _, _ in ps:
        refs.add(cwd.replace(" (deleted)", ""))
        refs.update(a for a in argv if a.startswith("/"))
        refs.update(f for f in fds(pid) if f.startswith("/"))
    return refs


def disk(dry, now=None, runs=RUNS, repo=REPO, ps=None):
    now = now or time.time()
    ps = procs() if ps is None else ps
    refs = used_paths(ps)
    try:
        cur = open(A + "/baloot-state/current").read().split()
        cur = cur[1] if len(cur) > 1 else ""
    except OSError:
        cur = ""
    removed, kept_inuse = [], 0
    for e in sorted(os.scandir(runs), key=lambda x: x.name) if os.path.isdir(runs) else []:
        d = e.path
        if not e.is_dir(follow_symlinks=False) or e.name == "main-baseline" or d == cur.rstrip("/"):
            continue
        if now - newest_mtime(d) < DAY:
            continue
        if any(under(r, d) for r in refs):
            kept_inuse += 1
            continue
        if not dry:
            shutil.rmtree(d, ignore_errors=True)
            if os.path.exists(d):
                continue
        removed.append(d)
    wts = []
    if os.path.isdir(repo):
        cur_wt, locked = None, False
        porcelain = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"], capture_output=True, text=True).stdout.splitlines() + [""]
        for ln in porcelain:
            if ln.startswith("worktree "):
                cur_wt, locked = ln[9:], False
            elif ln.startswith("locked"):
                locked = True
            elif ln == "" and cur_wt:
                w, cur_wt = cur_wt, None
                if not w.startswith("/tmp/") or locked or not os.path.isdir(w):
                    continue
                if now - newest_mtime(w) < DAY or any(under(r, w) for r in refs):
                    continue
                if not dry and subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", w], capture_output=True).returncode:
                    continue
                wts.append(w)
        if not dry:
            subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True)
    if removed or wts:
        say(f"disk cleanup: removed {len(removed)} run dir(s) idle > 24 h and {len(wts)} /tmp worktree(s) idle > 24 h "
            f"({kept_inuse} idle run dir(s) kept: in use); list in clean-runs.log", dry,
            [f"[reaper] removed run dir {x}" for x in removed] + [f"[reaper] removed worktree {x}" for x in wts])
    return removed, wts


def is_runner(argv):
    if not argv:
        return False
    b = os.path.basename(argv[0])
    rest = argv[1:]
    if b in ("node", "nodejs"):
        if "--test" in rest or any(a.startswith("--test-") for a in rest) or any("vitest" in a for a in rest[:2]):
            return True
        return bool(rest) and os.path.basename(rest[0]) == "codex" and "exec" in rest[1:3]
    if b == "vitest" or b == "codex" or "codex-linux" in argv[0]:
        return b == "vitest" or "exec" in rest[:2]
    return False


def unit_active_since(unit):
    """(active?, InactiveExitTimestampMonotonic seconds = start of the current run; oneshot prep units stay "activating") of a user unit."""
    r = subprocess.run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "InactiveExitTimestampMonotonic", "--value"],
                       capture_output=True, text=True).stdout.split()
    if len(r) < 2:
        return False, 0.0
    return r[0] in ("active", "activating", "reloading"), int(r[1] or 0) / 1e6


def orphans(dry, now=None, ps=None, unit_state=unit_active_since, kill=os.kill):
    now = now or time.time()
    ps = procs() if ps is None else ps
    boot = time.time() - time.monotonic()
    killed = []
    unit_cache = {}
    # run dirs used by live processes inside pilot units (the driver scripts of active runs)
    unit_refs = set()
    for pid, cwd, argv, cg, start in ps:
        if PILOT_UNITS.search(cg) and not is_runner(argv):
            for r in [cwd] + [a for a in argv if a.startswith(RUNS)] + [f for f in fds(pid) if f.startswith(RUNS)]:
                m = re.match(re.escape(RUNS) + r"/[^/ ]+", r.replace(" (deleted)", ""))
                if m:
                    unit_refs.add(m.group(0))
    for pid, cwd, argv, cg, start in ps:
        if not is_runner(argv) or now - start < ORPHAN_AGE:
            continue
        um = PILOT_UNITS.search(cg)
        in_runs = under(cwd, RUNS)
        if not um and not in_runs:
            continue                                   # not started by the Baloot pilot
        why = None
        if cwd.endswith(" (deleted)") or not os.path.isdir(cwd):
            why = "working directory no longer exists"
        elif um:
            unit = um.group(1)
            if unit not in unit_cache:
                unit_cache[unit] = unit_state(unit)
            active, since_mono = unit_cache[unit]
            if not active:
                why = f"{unit} is not active"
            elif boot + since_mono > start + 60:
                why = f"{unit} started a later run"
        else:
            m = re.match(re.escape(RUNS) + r"/[^/ ]+", cwd)
            if not m or m.group(0) not in unit_refs:
                why = "its run dir belongs to no active pilot run"
        if not why:
            continue
        line = f"killed PID {pid} (age {(now - start) / 3600:.1f} h; {why}): {' '.join(argv)[:160]}"
        if not dry:
            try:
                kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                continue
        killed.append(pid)
        say(line, dry)
    return killed


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    what = [a for a in sys.argv[1:] if not a.startswith("--")] or ["disk", "orphans"]
    if "orphans" in what:
        orphans(dry)
    if "disk" in what:
        disk(dry)
