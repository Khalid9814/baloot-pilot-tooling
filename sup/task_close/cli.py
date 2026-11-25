"""Installed-generation entry point for confirmed merge Task close."""
# LIBRARY_ADMISSION: parsing | Python@3.12 argparse | ArgumentParser | stdlib docs 2026-11-25 | cli.py
# LIBRARY_ADMISSION: wake | Python@3.12 subprocess | run(check=True) | stdlib docs 2026-11-25 | cli.py
import argparse
from pathlib import Path
import subprocess
import sys


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', required=True)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--pr', required=True, type=int)
    args = parser.parse_args(argv)
    if args.pr <= 0:
        parser.error('--pr must be positive')
    generation = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(generation / 'sup'))
    from task_close.close import reconcile_for_merge

    def wake(_event_id):
        subprocess.run(
            ['systemctl', '--user', 'start', '--no-block', 'baloot-autopilot-prep@1.service'],
            check=True,
        )

    try:
        reconcile_for_merge(args.state, args.repo, args.pr, wake=wake)
    except Exception as exc:
        print(str(exc)[:240], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
