#!/usr/bin/env python3
"""Compatibility feeder: consume one local reservation under the conductor lock."""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import threading
from pathlib import Path

from common import ClosedError, atomic_text, iso, load_json, lock
from conductor import DIRECTORY, load_config
from telemetry import queue_names


def dispatch(directory=DIRECTORY, runner=subprocess.run, ignore_observation_hold=False):
    config = load_config(directory)
    root = Path(config['paths']['tasks'])
    with lock(Path(config['safety']['queue_lock']), blocking=True):
        if (directory / config['safety']['pause_file']).exists():
            return 'PAUSED'
        # Supervisor 2026-11-06 (diag-dispatcher-loop): a failed plan observation must stop NEW plan reservations,
        # not the consumption of tasks the supervisor/autopilot already admitted to feeder.queue (run.sh still
        # enforces capacity and load). The loop passes ignore_observation_hold=True; one-shot keeps the old policy.
        if not ignore_observation_hold and load_json(directory / 'state.json', {}).get('last_mode') == 'FAIL CLOSED':
            return 'HELD (conductor observation failed; wait for a successful cycle)'
        queue = root / config['queues']['khalidWorks']
        names = queue_names(queue)
        if not names:
            return 'EMPTY'
        name = names[0]
        # run.sh independently serializes all launchers and enforces the limit.
        result = runner([str(root / 'run.sh'), name], capture_output=True, text=True, timeout=20, cwd=root)
        output = result.stdout.strip()
        import re
        started = re.fullmatch(re.escape(name) + r' started (\d+) \(\d+/\d+\)', output)
        if started or 'already running' in output:
            atomic_text(queue, '\n'.join(names[1:]) + ('\n' if names[1:] else ''))
            if started:
                with (root / 'feeder.log').open('a') as file:
                    file.write(iso() + ' ' + output + '\n')
            return 'STARTED' if started else 'DUPLICATE'
        if not (root / f'{name}.md').exists():
            return f'HELD missing task file: {name}'
        return 'HELD (capacity/load/pause/launch failure; raw output withheld)'


def tick(directory=DIRECTORY, runner=subprocess.run, feed_fn=None):
    """Fill plan reservations automatically; retain the legacy consumer policy."""
    from plan_feed import feed_cycle
    report = (feed_fn or feed_cycle)(directory)
    return report, dispatch(directory, runner=runner, ignore_observation_hold=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--loop', action='store_true')
    args = parser.parse_args()
    if not args.loop:
        print(dispatch())
        return
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    with lock(DIRECTORY / 'dispatcher.lock'):
        atomic_text(DIRECTORY / 'dispatcher.pid', str(os.getpid()) + '\n')
        while not stopping.is_set():
            try:
                report, result = tick()
                from plan_feed import render_report
                print(iso() + ' ' + render_report(report, verbose=False), flush=True)
                if result not in ('EMPTY', 'PAUSED'):
                    print(iso() + ' ' + result, flush=True)
            except (ClosedError, OSError, subprocess.TimeoutExpired) as exc:
                print(iso() + ' FAIL CLOSED dispatcher: ' + type(exc).__name__, flush=True)
            stopping.wait(60)


if __name__ == '__main__':
    main()
