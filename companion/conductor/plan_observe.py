"""Read-only REST and machine observations for the automatic slice loader."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from common import ClosedError, stamp
from github_io import GitHub
from plan_catalog import expected_paths, known_paths
from telemetry import slots


def required_json(path, kind):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ClosedError(f'{path.name}: read failed; no candidates this cycle') from exc
    if not isinstance(value, kind):
        raise ClosedError(f'{path.name}: invalid schema; no candidates this cycle')
    return value


def read_plan(directory):
    rows = required_json(directory / 'plan_slices.json', list)
    if not rows:
        raise ClosedError('plan_slices.json is empty; refusing to treat a failed read as an empty plan')
    found = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or row['id'] in found or not re.fullmatch(r'[A-Za-z0-9-]+', row['id'])
                or not isinstance(row.get('deps'), list) or not isinstance(row.get('paths'), list)
                or row.get('model_tier') not in ('terra', 'sol', 'luna')
                or row.get('machine') not in ('khalidWorks', 'sknana', 'either')):
            raise ClosedError('plan_slices.json: malformed/duplicate slice')
        found.add(row['id'])
        for path in row['paths']:
            if not isinstance(path, str) or Path(path).is_absolute() or '..' in Path(path).parts:
                raise ClosedError('plan_slices.json: unsafe path')
    return rows


def read_dispatched(directory):
    path = directory / 'plan_dispatched.json'
    state = required_json(path, dict) if path.exists() else {'version': 1, 'slices': {}}
    if state.get('version') != 1 or not isinstance(state.get('slices'), dict):
        raise ClosedError('plan_dispatched.json: invalid schema')
    for ident, record in state['slices'].items():
        if not isinstance(record, dict):
            raise ClosedError('plan_dispatched.json: invalid slice record')
        for phase, job in record.items():
            if phase not in ('packet', 'implementation') or not isinstance(job, dict):
                raise ClosedError('plan_dispatched.json: invalid phase')
            if (not re.fullmatch(r'[a-z0-9-]+', job.get('task', ''))
                    or job.get('task') != 'plan-' + ('packet-' if phase == 'packet' else 'impl-') + ident.lower()
                    or job.get('machine') not in ('khalidWorks', 'sknana')
                    or job.get('outcome') not in ('intent', 'queued', 'handed-off')):
                raise ClosedError('plan_dispatched.json: invalid reservation')
    return state


def capacity(config, now):
    """Same 6/4 limits and task names as supervise/run.sh; queues reserve seats."""
    result = slots(config, now)
    root = Path(config['paths']['tasks'])
    hb = root / 'sknana.heartbeat'
    result['holds'] = {'khalidWorks': '', 'sknana': ''}
    if (root / '.loadhold').exists() or (root / 'loadgov/.loadhold').exists():
        result['holds']['khalidWorks'] = 'loadgov .loadhold exists'
    fresh = hb.exists() and -60 <= stamp(now).timestamp() - hb.stat().st_mtime <= 300
    if fresh:
        text = hb.read_text()
        line = next((s[8:].strip() for s in text.splitlines() if s.startswith('RUNNING:')), None)
        names = [] if line == 'none' else (line or '').split()
        normalized = []
        for name in names:
            match = re.fullmatch(r'(?:.*/codex-tasks/)?([a-z0-9-]+?)(?:-last(?:\.md)?)?', name)
            if not match:
                fresh = False
                break
            normalized.append(match[1])
        fresh = fresh and line is not None and bool(normalized or line == 'none')
        if fresh:
            result['active']['sknana'] = sorted(set(normalized))
            result['free']['sknana'] = max(0, config['slots']['sknana'] - len(
                set(normalized) | set(result['queues']['sknana'])))
            load = re.search(r'(?m)^LOAD:\s*([0-9.]+)', text)
            hold = re.search(r'(?im)^(?:LOAD_HOLD|LOADHOLD|\.loadhold):\s*(?:1|yes|on|true)\b', text)
            if hold or (load and float(load[1]) > 20):
                result['holds']['sknana'] = 'remote load governor hold/high load'
    result['remote_fresh'] = fresh
    if not fresh:
        result['free']['sknana'] = 0
        result['holds']['sknana'] = 'remote heartbeat stale, missing or invalid (>300s)'
    return result


def running_scopes(config, inventory):
    root = Path(config['paths']['tasks'])
    names = set(n for group in ('active', 'queues') for tasks in inventory[group].values() for n in tasks)
    scopes = {}
    for name in names:
        if name.startswith(('pid-', 'autopilot-')):
            raise ClosedError(f'running task {name}: scope unavailable')
        path = root / f'{name}.md'
        try:
            text = path.read_text()
        except OSError as exc:
            raise ClosedError(f'running/queued task {name}: cannot read scope') from exc
        scopes[name] = {'text': text, 'paths': expected_paths(text) or known_paths(text)}
    # Old conductor reservations also contain exact scopes for live tasks.
    state_path = root / 'conductor/state.json'
    if state_path.exists():
        for record in required_json(state_path, dict).get('tasks', {}).values():
            if record.get('task') in scopes:
                scopes[record['task']]['paths'] += record.get('paths', [])
    return scopes


def paths_overlap(left, right):
    return any(a == b or a.startswith(b.rstrip('/') + '/') or b.startswith(a.rstrip('/') + '/')
               for a in left for b in right)


class RestSnapshot:
    """Never calls collect()/threads(): both use unavailable GraphQL."""
    def __init__(self, config, api=None):
        self.api = api or GitHub(config)
        self.prefix = 'repos/' + config['repo']
        self.main = self._main()
        self.prs = self.api.items(self.prefix + '/pulls?state=all&sort=updated&direction=desc&per_page=100')
        self.comments = self.api.items(self.prefix + '/issues/1527/comments?per_page=100')
        if not isinstance(self.prs, list) or not isinstance(self.comments, list):
            raise ClosedError('GitHub REST list observation incomplete')
        self.by_number, self.files, self.checked = {}, {}, {}
        self.scope_text, self.match_cache = [], {}
        for pr in self.prs:
            if (not isinstance(pr.get('number'), int) or pr.get('state') not in ('open', 'closed')
                    or not isinstance(pr.get('head', {}).get('sha'), str)):
                raise ClosedError('GitHub REST PR observation incomplete')
            self.by_number[pr['number']] = pr
            # Parse TASK_CODE fields once. Scanning every full PR body again
            # for each of 770 slices turns a minute-long cycle into minutes
            # of CPU work, even when no API call is outstanding.
            explicit = re.findall(r'(?im)^\s*TASK_CODE\s*[:=]\s*(.+)$', pr.get('body') or '')
            self.scope_text.append((pr, '\n'.join([pr.get('title', ''), pr['head'].get('ref', ''), *explicit])))
            if pr['state'] == 'open' and pr['number'] != 780:
                files = self.api.items(f'{self.prefix}/pulls/{pr["number"]}/files?per_page=100')
                if not isinstance(files, list) or any(not isinstance(f.get('filename'), str) for f in files):
                    raise ClosedError('GitHub REST open PR file list incomplete')
                self.files[pr['number']] = [f['filename'] for f in files]

    def _main(self):
        value = self.api.get(self.prefix + '/git/ref/heads/main')
        sha = value.get('object', {}).get('sha')
        if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{40}', sha):
            raise ClosedError('GitHub REST origin/main SHA missing')
        return sha

    def matches(self, row):
        codes = [row['id'], *row.get('aliases', [])]
        key = (tuple(codes), row.get('existing_pr'))
        if key not in self.match_cache:
            alternatives = []
            for code in codes:
                parts = re.findall(r'[A-Z]+|\d+', code.upper())
                alternatives.append(r'[-_ ]?'.join(map(re.escape, parts)))
            pattern = re.compile(r'(?<![A-Za-z0-9])(?:' + '|'.join(alternatives) + r')(?![A-Za-z0-9])', re.I)
            self.match_cache[key] = [pr for pr, text in self.scope_text if
                                     pr['number'] == row.get('existing_pr') or pattern.search(text)]
        return self.match_cache[key]

    def merged_pr(self, number):
        if number in self.checked:
            return self.checked[number]
        pr = self.by_number.get(number)
        if pr is None:
            pr = self.api.get(f'{self.prefix}/pulls/{number}')
            if pr.get('number') != number or pr.get('state') not in ('open', 'closed'):
                raise ClosedError(f'GitHub REST dependency #{number} incomplete')
        done = False
        if pr.get('merged_at'):
            sha = pr.get('merge_commit_sha')
            if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{40}', sha):
                raise ClosedError(f'GitHub REST dependency #{number} has no merge SHA')
            comparison = self.api.get(f'{self.prefix}/compare/{sha}...{self.main}')
            if comparison.get('status') not in ('ahead', 'identical', 'behind', 'diverged'):
                raise ClosedError('GitHub REST ancestry observation incomplete')
            done = comparison['status'] in ('ahead', 'identical')
        self.checked[number] = done
        return done

    def plan_pr_state(self, number):
        """Resolve a plan table's existing PR status against authoritative REST state."""
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise ClosedError('GitHub plan PR number is ambiguous')
        pr = self.by_number.get(number)
        if pr is None:
            pr = self.api.get(f'{self.prefix}/pulls/{number}')
        if (not isinstance(pr, dict) or pr.get('number') != number
                or pr.get('state') not in ('open', 'closed')
                or ('merged_at' in pr and pr.get('merged_at') is not None
                    and not isinstance(pr.get('merged_at'), str))):
            raise ClosedError(f'GitHub REST plan PR #{number} observation incomplete')
        if pr['state'] == 'open':
            if pr.get('merged_at') is not None:
                raise ClosedError(f'GitHub REST plan PR #{number} state is ambiguous')
            return 'OPEN'
        if pr.get('merged_at') is None:
            return 'CLOSED_UNMERGED'
        return 'MERGED' if self.merged_pr(number) else 'MERGED_NOT_ON_MAIN'

    def dependency_merged(self, dep, lookup):
        if dep.startswith('pr:'):
            return self.merged_pr(int(dep[3:]))
        row = lookup.get(dep, {'id': dep})
        return any(self.merged_pr(pr['number']) for pr in self.matches(row) if pr.get('merged_at'))

    def validate(self):
        opened = self.api.items(self.prefix + '/pulls?state=open&per_page=100')
        before = {(p['number'], p['head']['sha']) for p in self.prs if p['state'] == 'open'}
        after = {(p['number'], p['head']['sha']) for p in opened}
        if before != after or self._main() != self.main:
            raise ClosedError('GitHub REST main/open PRs changed during observation; retry next cycle')


def overlap_check(config, row):
    if not row['paths']:
        return ''  # Packet-only research has no implementation file claim yet.
    command = [sys.executable, config['paths']['overlapcheck']]
    for code in [row['id'], *row.get('aliases', [])]:
        command += ['--self-task', code]
    if row['id'].startswith('WD2-'):
        command += ['--self-task', 'WAVE-DESIGN-2']  # Published inventory, not a live sibling.
    result = subprocess.run(command + row['paths'], capture_output=True, text=True, timeout=120)
    if result.returncode == 3:
        return 'overlapcheck exit 3: open PR/live packet conflict'
    if result.returncode != 0 or 'RESULT: CLEAR' not in result.stdout:
        raise ClosedError(f'overlapcheck {row["id"]}: not clear (exit {result.returncode})')
    return ''
