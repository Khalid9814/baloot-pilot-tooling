#!/usr/bin/env python3
"""Stop verified explicit PIDs only. PAUSE is the immediate action kill switch."""
import os
import signal
from start import ROOT, matches

if __name__ == '__main__':
    for name, script in (('daemon','conductor.py'), ('dispatcher','dispatcher.py')):
        file = ROOT/f'{name}.pid'
        if not file.exists():
            print(f'{name}: no PID file')
            continue
        pid = int(file.read_text())
        if matches(pid, script):
            os.kill(pid, signal.SIGTERM)
            print(f'{name}: SIGTERM explicit PID {pid}')
        else:
            print(f'{name}: PID {pid} is absent/reused; no signal sent')
