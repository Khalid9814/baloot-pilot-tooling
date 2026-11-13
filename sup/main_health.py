"""Read main CI as green/red/unknown; scheduling never widens its authorization."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import json
import re
import subprocess
import sys
from merge_enforcement import run

REPO = 'Khalid9814/baloot-platform'


def observe():
    result = dict(state='unknown', head='', red=[], scheduled=[])
    try:
        head = json.loads(run(['gh', 'api', f'repos/{REPO}/commits/main']))['sha']
        if not isinstance(head, str) or not re.fullmatch('[0-9a-f]{40}', head):
            raise ValueError('main head unreadable')
        result['head'] = head
        checks = json.loads(run(['gh', 'api', f'repos/{REPO}/commits/{head}/check-runs?per_page=100', '--paginate', '--slurp']))
        runs = json.loads(run(['gh', 'api', f'repos/{REPO}/actions/runs?head_sha={head}&per_page=100', '--paginate', '--slurp']))
        if not isinstance(checks, list) or not isinstance(runs, list):
            raise ValueError('main CI pages unreadable')
        events = {}
        for page in runs:
            for row in page['workflow_runs']:
                events.setdefault(row['check_suite_id'], set()).add(row['event'])
        count = 0
        unknown = False
        for page in checks:
            for check in page['check_runs']:
                count += 1
                if check['status'] != 'completed':
                    if (check['app']['slug'] == 'github-actions' and
                            events.get(check['check_suite']['id']) == {'schedule'}):
                        continue  # Lesson 136: scheduled work never freezes merges.
                    unknown = True
                    continue
                conclusion = check['conclusion']
                if conclusion in ('success', 'skipped', 'neutral'):
                    continue
                if conclusion not in ('failure', 'timed_out', 'cancelled', 'action_required', 'startup_failure', 'stale'):
                    unknown = True
                    continue
                event = events.get(check['check_suite']['id'], set()) if check['app']['slug'] == 'github-actions' else {'external'}
                if len(event) != 1:
                    unknown = True
                    continue
                # Bind the exemption to this failed check's suite/event. Another
                # workflow's same-named job cannot conceal a push failure.
                target = 'scheduled' if event == {'schedule'} else 'red'
                result[target].append(f"{check['name']} [check {check['id']}]")
        result['state'] = 'red' if result['red'] else ('unknown' if unknown or not count else 'green')
    except (ValueError, KeyError, TypeError, OSError) as error:
        result['reason'] = str(error)
    except subprocess.SubprocessError as error:
        result['reason'] = str(error)
    return result


def permitted(health, labels):
    return health.get('state') == 'green' or 'autopilot:priority' in labels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-pr', type=int)
    parser.add_argument('--health', choices=['green', 'red', 'unknown'])
    args = parser.parse_args(argv)
    if args.allow_pr is None:
        print(json.dumps(observe()))
        return 0
    try:
        pr = json.loads(run(['gh', 'api', f'repos/{REPO}/pulls/{args.allow_pr}']))
        labels = {l['name'] for l in pr['labels']}
        return 0 if permitted(dict(state=args.health), labels) else 1
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return 1


if __name__ == '__main__':
    sys.exit(main())
