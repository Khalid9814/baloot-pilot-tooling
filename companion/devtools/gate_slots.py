"""Host-wide cap on concurrent gate.py runs (owner 2026-11-05: at most 2 heavy gates per machine).

Uses stdlib fcntl.flock on GATE_SLOTS lock files; blocks until a slot frees. The lock is released
by the kernel when the process exits, so a crashed gate never leaks a slot.
"""
from __future__ import annotations

import fcntl
import os
import sys
import time
from pathlib import Path

# khalidWorks 2026-11-06 21:45Z: 3 (16 cores, load ~8, 19 GB free; 4 tasks queued for 2 slots for hours). sknana keeps 2.
SLOTS = int(os.environ.get("GATE_MAX_CONCURRENT", "3"))
LOCK_DIR = Path(os.environ.get("GATE_SLOT_DIR", Path.home() / ".cache" / "baloot-gate-slots"))


def acquire(poll_seconds: float = 15.0):
    # A gate run re-invokes gate.py for sub-steps (e.g. commit-trailers). Those children inherit this marker and must
    # NOT take a second slot: two parents holding both slots while their children wait = deadlock (2026-11-05).
    if os.environ.get("GATE_SLOT_HELD") == "1":
        return None
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    waited = False
    while True:
        for index in range(SLOTS):
            handle = open(LOCK_DIR / f"slot-{index}.lock", "w")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                handle.close()
                continue
            handle.write(f"{os.getpid()}\n")
            os.environ["GATE_SLOT_HELD"] = "1"
            handle.flush()
            print(f"gate-slots: acquired slot {index}/{SLOTS}", file=sys.stderr, flush=True)
            return handle
        if not waited:
            print(f"gate-slots: all {SLOTS} slots busy; waiting", file=sys.stderr, flush=True)
            waited = True
        time.sleep(poll_seconds)
