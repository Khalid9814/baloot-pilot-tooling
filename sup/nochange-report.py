#!/usr/bin/env python3
"""Report no-change events. Optional log paths make offline analysis possible."""
import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nochange_metrics import collect, proven_fixed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', nargs='*', type=Path)
    args = parser.parse_args()
    paths = args.logs or [Path('/home/khalid/work/baloot-autopilot3/baloot-log.txt'),
                          Path('/home/khalid/work/baloot-autopilot3/baloot-state/sknana-log.txt')]
    for path in paths:
        if not path.is_file():
            parser.error(f'log missing: {path}')
    now = datetime.now(timezone.utc)
    today = collect(paths, now)
    rate = f"{100 * today['nochange_rate']:.1f}%" if today['nochange_rate'] is not None else 'unknown'
    print(f"Last 24h totals: rounds={today['rounds']} nochange={today['nochange']} nochange_rate={rate} unclassified={today['unclassified']} preventable={today['preventable']} prevented={today['prevented']}")
    print('Last 24h: class | PR | rounds | agent-minutes (unknown count)')
    for (cls, pr), row in sorted(today['by_pair'].items()):
        print(f"{cls} | {pr} | {row['count']} | {row['minutes']:.1f} ({row['missing_minutes']})")
    print('7-day trend (rolling 24-hour periods ending UTC)')
    for days in range(6, -1, -1):
        end = now - timedelta(days=days)
        row = collect(paths, end)
        rate = f"{100 * row['nochange'] / row['rounds']:.1f}%" if row['rounds'] else 'unknown'
        print(f"{end:%Y-%m-%d %H:%M} | {row['nochange']}/{row['rounds']} | {rate}")
    recent = collect(paths, now, hours=48)
    print('Proven fixed (last 48h): ' + ('yes' if proven_fixed(recent) else 'no'))


if __name__ == '__main__':
    main()
