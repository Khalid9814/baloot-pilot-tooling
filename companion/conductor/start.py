#!/usr/bin/env python3
"""Start only the two named local processes; print their explicit PIDs."""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def matches(pid, script):
    try:
        args = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        return os.fsencode(str(ROOT/script)) in args and b'--loop' in args
    except (FileNotFoundError, ProcessLookupError):
        return False


def start(name, script):
    pidfile = ROOT/f'{name}.pid'
    if pidfile.exists():
        pid = int(pidfile.read_text())
        if matches(pid, script):
            print(f'{name} already running PID {pid}')
            return
    with (ROOT/f'{name}.log').open('a') as log:
        child = subprocess.Popen([sys.executable, '-u', str(ROOT/script), '--loop'],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
    for _ in range(40):
        if child.poll() is not None:
            raise SystemExit(f'{name} refused to start; inspect {name}.log')
        if pidfile.exists() and pidfile.read_text().strip() == str(child.pid):
            print(f'{name} started PID {child.pid}')
            return
        time.sleep(.05)
    raise SystemExit(f'{name} startup unconfirmed; explicit spawned PID {child.pid}')


if __name__ == '__main__':
    start('dispatcher', 'dispatcher.py')
    start('daemon', 'conductor.py')
