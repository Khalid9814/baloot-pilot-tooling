#!/usr/bin/env python3
"""Mechanical local pipeline conductor. No LLM and no merge/Ready/signing APIs."""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path
from string import Template
from zoneinfo import ZoneInfo

import yaml

from backlog import admission, read_backlog, task_claims
from common import ClosedError, action, atomic_json, atomic_text, dedupe, iso, load_json, lock, safe, stamp
from dispositions import read_dispositions, record_disposition
from github_io import GitHub
from owner_decisions import owner_actions
from pr_state import classify, review_request
from reporting import render
from plan_tasks import self_task_arguments
from telemetry import legacy_signals, queue_names, result_signals, slots

DIRECTORY = Path(__file__).resolve().parent


def load_config(directory):
    try:
        config = yaml.safe_load((directory / 'playbook.yaml').read_text())
        assert config['version'] == 1
        assert config['slots'] == {'khalidWorks': 4, 'sknana': 4}
        assert config['github']['max_bot_rerequests_per_head'] <= 2
        assert config['github']['bot_stuck_minutes'] >= 60
        assert config['interval_seconds'] >= 300
        assert set(config['owner_only']) <= {'decision', 'reserved', 'quota_exhaustion'}
        return config
    except (OSError, KeyError, TypeError, ValueError, AssertionError, yaml.YAMLError) as exc:
        raise ClosedError('playbook missing or invalid; all actions stopped') from exc


def overlap_command(config, row, name=None):
    name = name or 'conductor-' + row['id'].lower()
    return [sys.executable, config['paths']['overlapcheck'],
            *self_task_arguments(row, name), *row['paths']]


def check_overlap(config, row):
    command = overlap_command(config, row)
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ClosedError(f'overlapcheck {row["id"]}: unavailable; actions withheld') from exc
    if result.returncode == config['no_conflict']['api_error_exit']:
        raise ClosedError(f'overlapcheck {row["id"]}: exit 2/API error; actions withheld')
    if result.returncode not in (0, 3):
        raise ClosedError(f'overlapcheck {row["id"]}: unexpected exit {result.returncode}')
    if result.returncode == 3:
        return 'overlapcheck exit 3: open PR/live packet conflict'
    if not any(line.startswith('RESULT: CLEAR') for line in result.stdout.splitlines()):
        raise ClosedError(f'overlapcheck {row["id"]}: no CLEAR result')
    if any(line.startswith('WARN') for line in result.stdout.splitlines()):
        return 'overlapcheck WARN needs recorded human disposition (older packet/registry)'
    return ''


def task_text(config, row, name, directory):
    root = Path(config['paths']['tasks'])
    template = Template((directory / 'templates/opener-or-impl.md').read_text())
    return template.substitute(model=row['model_tier'], task=name, item=row['id'], title=row['title'],
                               sources=', '.join(row['sources']), machine=row['machine'], risk=row['risk'],
                               estimate=row['est_lines'], scope=row['scope'] or row['title'],
                               deps=', '.join(row['deps']) or 'none (independent first slice)',
                               paths='\n'.join('- ' + path for path in row['paths']),
                               overlap=shlex.join(overlap_command(config, row)), result=root / f'{name}-result.md')


def plan_feed(config, rows, snapshot, inventory, state, checker=check_overlap):
    root = Path(config['paths']['tasks'])
    claims = task_claims(root, rows)
    merged = {pr['number'] for pr in snapshot['merged']}
    free, plans, actions = dict(inventory['free']), [], []
    occupied = set(name for names in inventory['active'].values() for name in names)
    occupied.update(name for names in inventory['queues'].values() for name in names)
    reserved_paths = set(path for task in state.get('tasks', {}).values() if task['task'] in occupied for path in task.get('paths', []))
    lookup = {row['id']: row for row in rows}
    for row in sorted(rows, key=lambda row: row['priority']):
        reason = admission(row, merged, snapshot['all_prs'], claims, state, config, lookup)
        if not reason and not free[row['machine']]:
            reason = 'no free slot (running + pending reservations)'
        if not reason and reserved_paths.intersection(row['paths']):
            reason = 'same path reserved by another selected/running/queued task'
        if not reason:
            reason = checker(config, row)
        if row.get('verification'):
            row['admission'] = row.get('admission', '') + '; current admission: ' + (reason or 'SELECTED')
        elif row['status'] not in ('OWNER-RESERVED', 'OWNER-DECISION') or 'admission' not in row:
            row['admission'] = reason or 'SELECTED'
        if reason:
            if row['status'] in ('READY', 'READY_AFTER') and not reason.startswith(('already has', 'dependency', 'no free slot')):
                reserved = 'owner-reserved' in reason
                next_step = (f'المالك: حدد الموافقة المكتوبة أو إبقاء المهمة {row["id"]} محجوزة بسبب {reason}.' if reserved else
                             f'Claude: inspect {root / "conductor/backlog.json"} for {row["id"]}; record exact scope/approval or conflict disposition before launch')
                actions.append(action('feed-' + row['id'], ('مسار محجوز: ' if reserved else 'HOLD ') + row['id'], reason,
                                      next_step, row['priority'] if reserved else max(1, row['priority']), 'reserved' if reserved else 'claude'))
            continue
        name = 'conductor-' + row['id'].lower()
        if (root / f'{name}.md').exists():
            row['admission'] = 'task file already exists'
            continue
        plans.append(dict(row=row, name=name))
        free[row['machine']] -= 1
        reserved_paths.update(row['paths'])
    return plans, actions


def pr_actions(pr, status, config, now):
    number, sha, state = pr['number'], status['head'], status['state']
    prefix = f'gh pr view {number} -R {config["repo"]}'
    why = (f'head {sha[:12]}; bot={status["bot"]["state"]}; '
           f'open non-deferred threads={len(status["open_threads"])}; '
           f'required checks missing={len(status["checks"]["missing"])}')
    if status['checks']['failed']:
        phase = 'draft' if pr['draft'] else 'authoritative post-Ready'
        why += f'; {phase} failed: ' + ', '.join(status['checks']['failed'])
    if state == 'DIRTY':
        next_step = f'Claude: assign Codex a normal main-merge repair for PR #{number}; verify {sha}; never rebase/force-push'
    elif state == 'STALE_REVIEW':
        next_step = f'Claude: independently review full current head {sha} of PR #{number} and publish its exact-head verdict'
    elif state == 'CI_RED':
        next_step = f'Claude: assign Codex a root-cause repair for PR #{number} using {prefix} --json statusCheckRollup; inspect current run IDs in pr-states.json'
    elif state in ('BOT_RUNNING_STUCK', 'REVIEW_PASS_BOT_MISSING'):
        next_step = f'@codex review — exact head {sha} (conductor only if request cap/cooldown allows; otherwise Claude checks bot service)'
    elif state == 'MERGE_ELIGIBLE':
        next_step = f'Claude only: gh pr merge {number} -R {config["repo"]} --squash --match-head-commit {sha}'
    elif status['claude_pass'] and status['bot']['state'] == 'clean' and not status['open_threads']:
        if pr['draft']:
            next_step = f'Claude: verify/sign the independent receipt for {sha}, then gh pr ready {number} -R {config["repo"]}; await all post-Ready required checks'
        else:
            next_step = f'Claude: inspect missing checks/signed receipt on {sha}: {prefix} --json statusCheckRollup'
    else:
        next_step = f'Claude: inspect {prefix} --comments; independent review/receipt at {sha}, bot findings and thread disposition remain reviewer actions'
    needs_now = state in ('DIRTY', 'CI_RED', 'STALE_REVIEW', 'DRAFT_NEEDS_REVIEW', 'MERGE_ELIGIBLE')
    if state not in ('DIRTY', 'CI_RED', 'STALE_REVIEW'):
        if not status['claude_pass']:
            needs_now = True
            next_step = f'Claude: independently review full current head {sha} of PR #{number} and publish its exact-head verdict'
        elif state not in ('BOT_RUNNING_STUCK', 'REVIEW_PASS_BOT_MISSING') and status['bot']['state'] != 'running':
            needs_now = bool(state == 'MERGE_ELIGIBLE' or pr['draft'] or status['open_threads'] or status['bot']['state'] in ('findings', 'unknown') or
                             (status['checks']['green'] and not status['signed_receipt']))
    actions = [action('pr-' + str(number), f'#{number} {state}', why, next_step, 0 if state in ('DIRTY', 'CI_RED') else 1,
                      'claude' if needs_now else 'observation')]
    age = (stamp(now) - stamp(pr['updated_at'])).total_seconds() / 60
    if age > config['github']['inactive_minutes']:
        actions.append(action('inactive-' + str(number), f'#{number} no activity >90m', f'last activity {pr["updated_at"]}',
                              f'Claude: inspect the blocking stage for PR #{number} ({state}) and assign its next reviewer/repair action', 1))
    return actions


def merge_metrics(snapshot, config, now):
    local = stamp(now).astimezone(ZoneInfo(config['timezone']))
    dates = [stamp(pr['merged_at']).astimezone(ZoneInfo(config['timezone'])) for pr in snapshot['merged']]
    return dict(today=sum(dt.date() == local.date() for dt in dates),
                hour=sum(dt.replace(minute=0, second=0, microsecond=0) == local.replace(minute=0, second=0, microsecond=0) for dt in dates),
                rolling_hour=sum(stamp(now) - timedelta(hours=1) <= dt <= stamp(now) for dt in dates),
                target=config['merge_target_per_hour'], at=iso(now), local_date=local.date().isoformat())



def cycle(directory=DIRECTORY, dry=False, github=None, now=None, inventory_fn=slots,
          checker=check_overlap, signals_fn=legacy_signals, roadmap_fn=None):
    now, directory = stamp(now), Path(directory)
    config = load_config(directory)
    state_path = directory / 'state.json'
    with lock(directory / config['safety']['cycle_lock']):
        original = load_json(state_path, {})
        state, actions, metrics, inventory = copy.deepcopy(original), [], None, None
        rows, snapshot, statuses, feed, requests = [], None, {}, [], []
        paused = (directory / config['safety']['pause_file']).exists()
        api = github or GitHub(config)
        failed = False
        try:
            if paused:
                actions.append(action('paused', 'PAUSE: actions stopped', 'kill switch exists',
                                      f'Claude/owner: rm {directory / config["safety"]["pause_file"]} when ready to resume', 0))
            else:
                # Complete every read and overlapcheck before the first action.
                snapshot = api.collect()
                dispositions = read_dispositions(directory)
                inventory = inventory_fn(config, now)
                rows = read_backlog(config, directory=directory, snapshot=snapshot, inventory=inventory)
                actions += owner_actions(rows, config, dispositions, snapshot.get('supervisor_comments', []))
                metrics = merge_metrics(snapshot, config, now)
                for pr in snapshot['open_prs']:
                    status = classify(pr, snapshot['pins'], config, now)
                    statuses[str(pr['number'])] = status
                    actions += pr_actions(pr, status, config, now)
                    request = review_request(pr, status, config, state, now)
                    if request and request.get('blocked'):
                        actions.append(action('bot-cap-' + str(pr['number']), f'#{pr["number"]} bot request cap', request['blocked'],
                                              'Claude: inspect bot-service availability; do not add a third re-request on this head', 1))
                    elif request:
                        requests.append(request)
                feed, holds = plan_feed(config, rows, snapshot, inventory, state, checker)
                actions += holds
                actions += signals_fn(config, directory, dry=dry)
                actions += result_signals(config, inventory, snapshot, now, dispositions)
                if not inventory['remote_fresh']:
                    actions.append(action('sknana-heartbeat', 'SKNANA heartbeat stale/invalid', 'capacity unknown; remote autofeed disabled',
                                          f'Claude: inspect {Path(config["paths"]["tasks"]) / "sknana.heartbeat"} and restart the existing link on sknana', 1))
                for machine, free in inventory['free'].items():
                    if free:
                        actions.append(action('idle-' + machine, f'IDLE slots {machine}: {free}', 'free capacity observed; see selected/held backlog rows',
                                              f'Claude: inspect {directory / "backlog.json"} admission reasons; approve only exact eligible scope', 2))
                if metrics['hour'] < metrics['target']:
                    actions.append(action('merge-rate', f'Merges this hour {metrics["hour"]}/{metrics["target"]}', 'below owner target 5/hour',
                                          'Claude: handle MERGE_ELIGIBLE items, then exact-head review/Ready/CI bottlenecks listed above', 2))
                # Re-read every candidate head before performing any write.
                for request in requests:
                    api.confirm_head(request['pr'], request['head'])
                if not dry:
                    if (directory / config['safety']['pause_file']).exists():
                        raise ClosedError('PAUSE appeared during observation; actions withheld')
                    with lock(Path(config['safety']['queue_lock']), blocking=True):
                        live_inventory = inventory_fn(config, now)
                        # Reserve tasks before comments. If a comment fails, none
                        # of the staged task files/queues have been published.
                        allowed = dict(live_inventory['free'])
                        for plan in feed:
                            machine = plan['row']['machine']
                            if allowed[machine] <= 0:
                                raise ClosedError('slot inventory changed; actions withheld')
                            allowed[machine] -= 1
                        for request in requests:
                            if (directory / config['safety']['pause_file']).exists():
                                raise ClosedError('PAUSE appeared; remaining actions stopped')
                            api.confirm_head(request['pr'], request['head'])
                            # Persist intent first: an ambiguous POST failure is
                            # counted, never retried blindly after a crash.
                            state.setdefault('bot_requests', {})[request['key']] = dict(count=request['count'], at=iso(now), outcome='intent')
                            atomic_json(state_path, state)
                            api.request_review(request['pr'], request['head'], request['retry'])
                            state['bot_requests'][request['key']]['outcome'] = 'posted'
                            atomic_json(state_path, state)
                        for plan in feed:
                            if (directory / config['safety']['pause_file']).exists():
                                raise ClosedError('PAUSE appeared; remaining actions stopped')
                            row, name = plan['row'], plan['name']
                            target = Path(config['paths']['tasks']) / f'{name}.md'
                            # O_EXCL is a second guard against duplicate task files.
                            with target.open('x') as file:
                                file.write(task_text(config, row, name, directory))
                            state.setdefault('tasks', {})[row['id']] = dict(task=name, machine=row['machine'], paths=row['paths'], at=iso(now), outcome='reserved')
                            atomic_json(state_path, state)
                            queue = Path(config['paths']['tasks']) / config['queues'][row['machine']]
                            names = queue_names(queue)
                            atomic_text(queue, '\n'.join(dict.fromkeys(names + [name])) + '\n')
                            state['tasks'][row['id']]['outcome'] = 'queued'
                            atomic_json(state_path, state)
                for request in requests:
                    actions.append(action('requested-' + request['key'], ('WOULD request' if dry else 'Requested') + f' Codex #{request["pr"]}',
                                          f'exact-head Claude PASS; bot missing/stuck; retry {request["retry"]}/2',
                                          f'@codex review — exact head {request["head"]}', 1, 'observation'))
                for plan in feed:
                    row, name = plan['row'], plan['name']
                    actions.append(action('queued-' + row['id'], ('WOULD queue ' if dry else 'Queued ') + row['id'],
                                          f'{row["machine"]}; MODEL {row["model_tier"]}; dependency/duplicate/overlap gates passed',
                                          f'feeder consumes {config["queues"][row["machine"]]}: {name}', row['priority'], 'observation'))
        except (ClosedError, OSError, ValueError, KeyError, TypeError) as exc:
            failed = True
            message = safe(str(exc)) if isinstance(exc, ClosedError) else f'local observation failed ({type(exc).__name__}; raw output withheld)'
            actions.append(action('cycle-error', 'FAIL CLOSED: cycle actions stopped', message,
                                  f'Claude: inspect configuration/connectivity, then python3 {directory / "conductor.py"} --dry', 0,
                                  'quota_exhaustion' if 'quota_exhaustion:' in message else 'claude'))
        actions, history = dedupe(actions, original)
        mode = 'DRY RUN' if dry else 'PAUSED' if paused else 'FAIL CLOSED' if failed else 'LIVE'
        complete_statuses = statuses if snapshot and len(statuses) == len(snapshot['open_prs']) else None
        report = render(actions, metrics, config, now, mode, inventory, complete_statuses)
        if dry:
            atomic_text(directory / 'ACTIONS.dry.md', report)
        else:
            state.update(last_cycle=iso(now), last_mode=mode, action_history=history)
            if snapshot:
                state['supervise_heads'] = {str(pr['number']): {'head': pr['head']['sha'][:8], 'draft': pr['draft']} for pr in snapshot['open_prs']}
            if metrics:
                state['metrics'] = metrics
            atomic_json(state_path, state)
            if not failed and not paused:
                atomic_json(directory / 'backlog.json', rows)
            atomic_json(directory / 'pr-states.json', statuses)
            atomic_text(directory / config['reporting']['file'], report)
        print(report, end='')
        if not dry and not paused and not failed:
            # Optional publication runs after successful live cycle output.
            # The generator shares its lock/attempt gate with the standalone loop.
            try:
                if roadmap_fn is None:
                    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
                    from roadmap_live import refresh_safely
                    roadmap_fn = refresh_safely
                print(roadmap_fn(directory, config=config, reader=api, snapshot=snapshot,
                                 rows=rows, statuses=statuses, owners=actions, now=stamp()))
            except Exception as exc:
                print(f'ROADMAP-LIVE: FAIL CLOSED ({type(exc).__name__}); cycle continues')
        return 2 if failed else 0


def supervise_report(directory=DIRECTORY):
    """Compatibility entry point: CHANGES/NO CHANGE plus one cached action read."""
    directory = Path(directory)
    config = load_config(directory)
    root = Path(config['paths']['tasks'])
    state = load_json(directory / 'state.json', {})
    previous_path = root / 'supervise.state.json'
    with lock(directory / 'supervise.lock'):
        previous = load_json(previous_path, {'results': {}, 'heads': {}})
        output = []
        for path in sorted(root.glob('*-result.md')):
            modified = path.stat().st_mtime
            if previous['results'].get(path.name) != modified:
                previous['results'][path.name] = modified
                with path.open(errors='replace') as file:
                    first = file.readline().strip()
                output.append(f'RESULT {path.name[:-10]}: {safe(first)[:160]}')
        heads = state.get('supervise_heads', {})
        for number, item in heads.items():
            if previous['heads'].get(number) != item['head']:
                output.append(f'PR #{number} head {item["head"]} draft={str(item["draft"]).lower()}')
        for number in previous['heads']:
            if number not in heads and state.get('last_mode') == 'LIVE':
                output.append(f'PR #{number} closed/merged')
        if state.get('last_mode') == 'LIVE':
            previous['heads'] = {number: item['head'] for number, item in heads.items()}
        atomic_json(previous_path, previous)
    print(f'[{stamp().strftime("%H:%MZ")}] ' + ('CHANGES:' if output else 'NO CHANGE'))
    if output:
        print('\n'.join(output))
    path = directory / config['reporting']['file']
    if path.exists():
        print(path.read_text(), end='')
        if not state.get('last_cycle') or (stamp() - stamp(state['last_cycle'])).total_seconds() > config['interval_seconds'] * 2:
            print('ACTIONS: STALE conductor report; inspect the explicit daemon PID/timer')
    else:
        print(f'ACTIONS: no cycle yet; python3 {directory / "conductor.py"} --dry')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry', action='store_true')
    parser.add_argument('--loop', action='store_true')
    parser.add_argument('--supervise', action='store_true')
    parser.add_argument('--slot-limit', choices=['khalidWorks', 'sknana'])
    parser.add_argument('--disposition', metavar='ID')
    parser.add_argument('--note')
    args = parser.parse_args()
    try:
        if args.disposition:
            if not args.note or args.dry or args.loop or args.supervise or args.slot_limit:
                parser.error('--disposition requires --note and cannot be combined with cycle/control flags')
            record_disposition(DIRECTORY, args.disposition, args.note)
            print('Disposition recorded: ' + args.disposition)
            return 0
        if args.note is not None:
            parser.error('--note requires --disposition')
        if args.slot_limit:
            print(load_config(DIRECTORY)['slots'][args.slot_limit])
            return 0
        if args.supervise:
            supervise_report()
            return 0
        if not args.loop:
            return cycle(dry=args.dry)
        config = load_config(DIRECTORY)
        if socket.gethostname() != config['host']:
            raise ClosedError('daemon must run on the configured khalidWorks host')
        stopping = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stopping.set())
        signal.signal(signal.SIGINT, lambda *_: stopping.set())
        with lock(DIRECTORY / config['safety']['daemon_lock']):
            atomic_text(DIRECTORY / 'daemon.pid', str(os.getpid()) + '\n')
            while not stopping.is_set():
                started = time.monotonic()
                try:
                    cycle(dry=args.dry)
                except ClosedError as exc:
                    print('ACTIONS: FAIL CLOSED: ' + safe(str(exc)), flush=True)
                # Event wait is interruptible; service/loop holds no cycle lock.
                stopping.wait(max(1, config['interval_seconds'] - (time.monotonic() - started)))
            return 0
    except ClosedError as exc:
        print('ACTIONS: FAIL CLOSED: ' + safe(str(exc)))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
