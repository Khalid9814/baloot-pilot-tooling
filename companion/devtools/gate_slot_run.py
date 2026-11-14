"""Acquire a host gate slot FIRST, then run a command (the timed gate) while holding it.

Supervisor 2026-11-08 (lesson 41, #1647: 22 rounds, 12 with no change): the pilot ran
`timeout 2400 bash -c "python3 gate.py ..."`, and gate.py then WAITED for a gate_slots slot held by agents' own
gate.py runs. The wait consumed the 2400 s budget, so a PR "failed" as INFRA (timeout) with zero real failures and was
sent back for a pointless fix round. Here the slot is taken before the timer starts; the child inherits
GATE_SLOT_HELD=1, so gate.py does not take (or wait for) a second slot.

Supervisor 2026-11-09 (lesson 67, owner «اللي ماله فايده يحذف»): every gate run gets its own TMPDIR
(/tmp/gate-tmp-*), removed when the run ends, also when the run is stopped by SIGTERM/SIGINT (timeout). Test
temp dirs no longer pile up in /tmp (680k+ entries on khalidWorks slowed every temp-file operation).
A run killed with SIGKILL leaves one gate-tmp-* dir, which sup/tmp-clean.sh removes after 2 h.

Usage: gate_slot_run.py -- <command> [args...]
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_slots import acquire  # noqa: E402  (same directory, stdlib only)


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "--" or len(argv) < 2:
        print("usage: gate_slot_run.py -- <command> [args...]", file=sys.stderr)
        return 2
    handle = acquire()  # blocks until a slot is free; sets GATE_SLOT_HELD=1 in os.environ
    # Lesson 81 (owner 2026-11-09 «مهب قلت تستخدم الذاكرة اسرع؟»): test temp files go to RAM (/dev/shm) when >= 6 GB is free there;
    # tests create thousands of temp dirs (authoritative-boundary-*). Disk /tmp otherwise.
    base = "/tmp"
    try:
        st = os.statvfs("/dev/shm")
        if st.f_bavail * st.f_frsize >= 6 * 1024 ** 3:
            base = "/dev/shm"
    except OSError:
        pass
    tmp = tempfile.mkdtemp(prefix="gate-tmp-", dir=base)
    from resource_lifetime import lease
    lifetime=lease(tmp,owner=True);lifetime_handle=lifetime.__enter__()
    env = os.environ.copy()
    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp,PILOT_RESOURCE_FDS=str(lifetime_handle.fileno()))
    # Lesson 76 (#1659 09:36Z: `npm run test:verifier-targets` starts with `npm --prefix apps/api ci`, which hung ~37 min on the
    # network and burned the whole 2400 s budget): installs inside a gate prefer the local npm cache and fail fast on a dead network.
    env.setdefault("NPM_CONFIG_PREFER_OFFLINE", "true")
    env.setdefault("NPM_CONFIG_FETCH_TIMEOUT", "60000")
    env.setdefault("NPM_CONFIG_FETCH_RETRIES", "2")
    env.setdefault("NPM_CONFIG_AUDIT", "false")
    env.setdefault("NPM_CONFIG_FUND", "false")
    child: subprocess.Popen | None = None

    def stop(signum, _frame):
        if child is not None and child.poll() is None:
            os.killpg(child.pid,signum)
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGKILL)
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        child = subprocess.Popen(argv[1:], env=env,pass_fds=(lifetime_handle.fileno(),),start_new_session=True)
        return child.wait()
    finally:
        lifetime.__exit__(None,None,None)
        from resource_lifetime import retire
        # A child that retained the shared handle keeps custody after its
        # coordinator exits; leave that resource for the later owned sweep.
        retire(tmp,lambda _:True,require_owner=True)
        if handle is not None:
            handle.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
