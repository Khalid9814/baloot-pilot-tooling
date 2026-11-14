#!/usr/bin/env python3
"""Automatic plan-to-queue loader. Absent plan_feed.off means ON. REST only."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import subprocess
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

from backlog import has_code
from common import ClosedError, atomic_json, atomic_text, iso, lock, stamp
from plan_catalog import apply_packets, meta, packet_index
from plan_observe import (RestSnapshot, capacity, overlap_check, paths_overlap,
                          read_dispatched, read_plan, required_json, running_scopes)
from plan_tasks import task_name, task_text
from telemetry import queue_names

DIRECTORY = Path(__file__).resolve().parent
PRIORITY = {'#780': 0, 'rules v1.4': 1, 'design': 2, 'rest': 3}


def cycles(rows):
    graph = {r['id']: r['deps'] for r in rows}
    colors, stack, found = {}, [], {}
    def visit(ident):
        if colors.get(ident) == 1:
            chain = stack[stack.index(ident):] + [ident]
            for node in chain:
                found[node] = 'dependency cycle: ' + ' -> '.join(chain)
        elif not colors.get(ident) and ident in graph:
            colors[ident] = 1
            stack.append(ident)
            for dep in graph[ident]:
                visit(dep)
            stack.pop()
            colors[ident] = 2
    for row in rows:
        visit(row['id'])
    return found


def machines(row):
    # A source touch to mobile/Dart always routes to sknana. PostgreSQL is not
    # a reason to pin API work here: both hosts provide disposable PG18.
    if row['machine'] == 'sknana' or any(p.startswith('apps/mobile/') or p.endswith('.dart') for p in row['paths']):
        return ['sknana']
    return ['khalidWorks', 'sknana']


def row_packet(row, packets):
    return next((packets[c.upper()] for c in [row['id'], *row.get('aliases', [])]
                 if c.upper() in packets), None)


def occupied_slice(row, scopes):
    codes = [row['id'], *row.get('aliases', [])]
    for name, scope in scopes.items():
        # Only an explicit claim/header proves the same slice; dependency and
        # NEXT_TASK mentions elsewhere must not suppress unrelated work.
        header = re.split(r'\n\s*\n', scope['text'])[0]
        claims = re.findall(r'(?m)^(?:TASK_CODE|PLAN_SLICE):\s*(.*)$', scope['text'])
        if any(has_code(value, code) for code in codes for value in [name, header, *claims]):
            return name
    return ''


def evaluate(rows, snapshot, state, inventory, scopes, config, checker, preview=False, limit=10):
    packets = packet_index(snapshot.comments)
    original_refs = {r['id']: r['packet_ref'] for r in rows}
    apply_packets(rows, packets, promote=True)
    lookup = {r['id']: r for r in rows}
    cyclic = cycles(rows)
    waiting, eligible, selected, used = {}, [], [], set()
    reserved = [p for scope in scopes.values() for p in scope['paths']]
    jobs = state['slices']
    prerequisites = [r for r in rows if r.get('prerequisite_packet')]
    ordered = sorted(rows, key=lambda r: (PRIORITY.get(r['track'], 3),
                     0 if r.get('prerequisite_packet') else 1, r.get('order', 0), r['id']))
    for row in ordered:
        ident = row['id']
        packet = row_packet(row, packets)
        phase = 'implementation' if packet else 'packet'
        job = jobs.get(ident, {}).get(phase)
        name = task_name(row, phase)
        root = Path(config['paths']['tasks'])
        executed = any((root / (name + suffix)).exists() for suffix in ('-run.log', '-last.md', '-result.md'))
        reason = ''
        if row['status'] == 'PR-OPEN':
            number = row.get('existing_pr')
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                matches = snapshot.matches(row)
                if len(matches) == 1 and isinstance(matches[0].get('number'), int):
                    number = matches[0]['number']
                else:
                    reason = 'PR status ambiguous: no unique live PR match'
            if not reason:
                pr_status = snapshot.plan_pr_state(number)
                if pr_status == 'MERGED':
                    # A completed existing-PR slice is satisfied and is never
                    # recreated as a packet or implementation task.
                    continue
                if pr_status == 'OPEN':
                    reason = f'PR OPEN #{number}'
                elif pr_status == 'CLOSED_UNMERGED':
                    reason = f'PR CLOSED UNMERGED #{number}'
                elif pr_status == 'MERGED_NOT_ON_MAIN':
                    reason = f'PR MERGED BUT NOT ON origin/main #{number}'
                else:
                    raise ClosedError(f'{ident}: GitHub PR #{number} state is ambiguous')
        elif row['status'] == 'OWNER-HELD' or row.get('owner_question'):
            reason = 'OWNER-HELD: ' + ', '.join(row.get('owner_question', []))
        elif ident in cyclic:
            reason = cyclic[ident]
        elif not reason and row['status'] not in ('READY-NOW', 'READY_AFTER'):
            reason = 'table status ' + row['status']
        elif job and (job['outcome'] != 'intent' or name in scopes or executed):
            reason = f'already dispatched {phase}: ' + job['task']
        elif (root / (name + '.md')).exists() and not job:
            reason = 'task file already exists: ' + name
        elif snapshot.matches(row):
            prs = snapshot.matches(row)
            reason = 'existing PR(s): ' + ', '.join('#' + str(p['number']) + (' MERGED' if p.get('merged_at') else ' ' + p['state']) for p in prs)
        elif occupied_slice(row, scopes):
            reason = 'slice already running/queued: ' + occupied_slice(row, scopes)
        elif packet and re.match(r'(?:OWNER-|BLOCKED|SCOPE_REQUEST|NEEDS-)', meta(packet['body'], 'STATUS')):
            reason = 'packet hold: ' + meta(packet['body'], 'STATUS')
        elif row.get('conditions'):
            reason = 'unresolved prerequisite: ' + '; '.join(row['conditions'])
        else:
            for dep in row['deps']:
                if not snapshot.dependency_merged(dep, lookup):
                    reason = 'dependency not MERGED on origin/main: ' + dep
                    break
        if not reason and original_refs[ident] and not packet:
            raise ClosedError(f'{ident}: published packet missing/incomplete; no candidates this cycle')
        if not reason and packet and not original_refs[ident] and not meta(packet['body'], 'STATUS').startswith('READY-NOW'):
            reason = 'new packet must explicitly say STATUS: READY-NOW'
        if not reason and row['track'] == 'design' and not row.get('prerequisite_packet'):
            for first in prerequisites:
                if (not jobs.get(first['id'], {}).get('implementation') and not snapshot.matches(first)
                        and not occupied_slice(first, scopes)
                        and first['id'] not in {s['row']['id'] for s in selected}):
                    reason = 'design prerequisite packet must dispatch first: ' + first['id']
                    break
        if not reason and paths_overlap(row['paths'], reserved):
            reason = 'path overlap with a running/queued/selected task'
        if not reason:
            for number, paths in snapshot.files.items():
                if paths_overlap(row['paths'], paths):
                    reason = f'path overlap with open PR #{number}'
                    break
        allowed = [job['machine']] if job else machines(row)
        available = [m for m in allowed if inventory['free'][m] > 0 and not inventory['holds'][m]]
        if not reason and not preview and not any(m not in used for m in available):
            reason = 'capacity/load: ' + '; '.join(
                m + ': ' + (inventory['holds'][m] or ('one dispatch already selected this cycle' if m in used else f'{inventory["free"][m]} free seats')) for m in allowed)
        if not reason:
            if preview and len(selected) >= limit:
                waiting[ident] = 'beyond next-' + str(limit) + ' preview; not overlap-checked this cycle'
                continue
            # A single overlap-tool read failure cancels the WHOLE cycle, even
            # if an earlier candidate was clear. No queue writes happen here.
            reason = checker(config, row)
        if reason:
            waiting[ident] = reason
            continue
        if packet:
            row['status'] = 'READY-NOW'  # Only after a complete packet + MERGED deps.
        machine = next((m for m in available if preview or m not in used), allowed[0])
        plan = {'row': row, 'phase': phase, 'machine': machine, 'packet': packet}
        eligible.append(plan)
        if (preview and len(selected) < limit) or (not preview and machine not in used):
            selected.append(plan)
            used.add(machine)
            reserved.extend(row['paths'])
    return selected, waiting, len(eligible)


def disabled(directory, config):
    if (directory / 'plan_feed.off').exists():
        return 'OFF: conductor/plan_feed.off exists'
    if (directory / config['safety']['pause_file']).exists():
        return 'PAUSED: conductor/PAUSE exists'
    return ''


def backup(path):
    if path.exists():
        target = path.with_name(path.name + '.bak-' + stamp().strftime('%Y%m%d'))
        if not target.exists():
            # Exclusive creation never replaces a previous backup that day.
            with target.open('xb') as file:
                file.write(path.read_bytes())


def enqueue(directory, config, state, plans, records):
    root = Path(config['paths']['tasks'])
    prepared = []
    # Finish every task/queue read before the first durable reservation.
    for plan in plans:
        row, phase, machine = plan['row'], plan['phase'], plan['machine']
        name = task_name(row, phase)
        target = root / (name + '.md')
        text = task_text(config, row, machine, phase, plan['packet'])
        digest = hashlib.sha256(text.encode()).hexdigest()
        existing = state['slices'].get(row['id'], {}).get(phase)
        if existing and (existing['outcome'] != 'intent' or existing.get('sha256') != digest):
            raise ClosedError(f'{name}: reservation/content mismatch; refusing duplicate dispatch')
        if target.exists() and (not existing or hashlib.sha256(target.read_bytes()).hexdigest() != digest):
            raise ClosedError(f'{name}: existing task file mismatch; refusing duplicate dispatch')
        queue = root / config['queues'][machine]
        names = queue_names(queue)
        prepared.append((plan, name, target, text, digest, queue, names))
    backup(directory / 'plan_dispatched.json')
    for _, _, _, _, _, queue, _ in prepared:
        backup(queue)
    for plan, name, target, text, digest, queue, names in prepared:
        if disabled(directory, config):
            break
        row, phase, machine = plan['row'], plan['phase'], plan['machine']
        job = dict(task=name, machine=machine, paths=row['paths'], at=iso(),
                   outcome='intent', sha256=digest)
        state['slices'].setdefault(row['id'], {})[phase] = job
        atomic_json(directory / 'plan_dispatched.json', state)
        # Durable intent is saved BEFORE the queue handoff; a restart can never
        # independently create a second task/phase for this slice.
        if not target.exists():
            with target.open('x') as file:
                file.write(text)
                file.flush()
                import os
                os.fsync(file.fileno())
        if disabled(directory, config):
            break
        atomic_text(queue, '\n'.join(dict.fromkeys(names + [name])) + '\n')
        job['outcome'] = 'queued'
        atomic_json(directory / 'plan_dispatched.json', state)
        records.append({'id': row['id'], 'phase': phase, 'task': name, 'machine': machine})
    return records


def feed_cycle(directory=DIRECTORY, *, dry=False, limit=10, snapshot_factory=RestSnapshot,
               inventory_fn=capacity, checker=overlap_check, scopes_fn=running_scopes):
    from conductor import load_config
    directory = Path(directory)
    report = {'mode': 'DRY RUN' if dry else 'LIVE', 'queued': [], 'next': [], 'waiting': {},
              'needs_claude': []}
    try:
        config = load_config(directory)
        if disabled(directory, config):
            report.update(mode=disabled(directory, config))
            return report
        # Network observation must never hold the launch/legacy queue locks.
        # Dry runs take no locks and have no filesystem writes at all.
        with nullcontext() if dry else lock(directory / 'plan_feed.lock'):
            rows = read_plan(directory)
            state = read_dispatched(directory)
            old = copy.deepcopy(rows)
            inventory = inventory_fn(config, stamp())
            report['capacity'] = {'free': inventory['free'], 'holds': inventory['holds']}
            legacy_path = directory / 'state.json'
            if legacy_path.exists() and required_json(legacy_path, dict).get('last_mode') == 'FAIL CLOSED' and not dry:
                report['mode'] = 'HELD: conductor observation failed; legacy dispatcher holds launches'
                return report
            if not dry and not any(inventory['free'][m] and not inventory['holds'][m] for m in config['slots']):
                report['mode'] = 'HELD: no free unheld seat on either machine'
                return report
            scopes = scopes_fn(config, inventory)
            snapshot = snapshot_factory(config)
            selected, waiting, count = evaluate(rows, snapshot, state, inventory, scopes, config,
                                                checker, preview=dry, limit=limit)
            report['waiting'], report['eligible_count'] = waiting, count
            report['needs_claude'] = [
                {'id': ident, 'reason': reason}
                for ident, reason in waiting.items()
                if reason.startswith('PR CLOSED UNMERGED #')]
            report['main'] = snapshot.main
            report['next'] = [{'id': p['row']['id'], 'title': p['row']['title'], 'track': p['row']['track'],
                               'phase': p['phase'], 'machine': p['machine']} for p in selected]
            if dry:
                snapshot.validate()
                return report
            # Existing conductor: cycle -> queue; existing consumer: queue ->
            # launch. Match that order for a short, final handoff only.
            with lock(directory / config['safety']['cycle_lock']), lock(Path(config['safety']['queue_lock']), blocking=True), lock(directory / 'launch.lock', blocking=True):
                if read_plan(directory) != old or read_dispatched(directory) != state:
                    raise ClosedError('plan/reservations changed during observation; retry next cycle')
                if legacy_path.exists() and required_json(legacy_path, dict).get('last_mode') == 'FAIL CLOSED':
                    report['mode'] = 'HELD: conductor observation failed before handoff'
                    return report
                fresh = inventory_fn(config, stamp())
                fresh_scopes = scopes_fn(config, fresh)
                safe = []
                for plan in selected:
                    row, machine = plan['row'], plan['machine']
                    if not fresh['free'][machine] or fresh['holds'][machine]:
                        report['waiting'][row['id']] = 'capacity/load changed before queue handoff'
                    elif occupied_slice(row, fresh_scopes) or any(paths_overlap(row['paths'], s['paths']) for s in fresh_scopes.values()):
                        report['waiting'][row['id']] = 'running/queued scope changed before handoff'
                    else:
                        safe.append(plan)
                if disabled(directory, config):
                    report['mode'] = disabled(directory, config)
                    return report
                snapshot.validate()
                if rows != old:
                    backup(directory / 'plan_slices.json')
                    atomic_json(directory / 'plan_slices.json', rows)
                enqueue(directory, config, state, safe, report['queued'])
    except (ClosedError, OSError, ValueError, KeyError, TypeError, AssertionError, StopIteration,
            subprocess.TimeoutExpired, RecursionError) as exc:
        # Never write []/{} on a failed read, nor mutate the legacy backlog or
        # legacy state/ACTIONS/ROADMAP-LIVE. Exception output omits API payloads.
        report.update(mode='FAIL CLOSED', next=[], error=str(exc) if isinstance(exc, ClosedError)
                      else type(exc).__name__ + ': observation unavailable; no candidates this cycle')
    return report


def render_report(report, verbose=True):
    lines = ['PLAN-FEED: ' + report['mode']]
    if 'capacity' in report:
        for machine, free in report['capacity']['free'].items():
            lines.append(f'CAPACITY {machine}: {free} free; ' + (report['capacity']['holds'][machine] or 'load gate clear'))
    if report.get('error'):
        lines.append('REASON: ' + report['error'])
    if report['mode'] == 'DRY RUN':
        lines.append('NEXT (eligibility preview; live dispatch also requires a free, unheld seat; max one/machine/cycle):')
        lines.extend(f'{i}. {r["id"]} [{r["track"]}; {r["machine"]}; {r["phase"]}] {r["title"]}'
                     for i, r in enumerate(report['next'], 1))
    for item in report['queued']:
        lines.append(f'QUEUED {item["id"]} {item["phase"]} -> {item["machine"]}: {item["task"]}')
    lines.extend(f'NEEDS-CLAUDE {item["id"]}: {item["reason"]}'
                 for item in report.get('needs_claude', []))
    if not report['next'] and not report['queued']:
        lines.append('No candidates dispatched this cycle.')
    counts = Counter(report['waiting'].values())
    if verbose:
        lines.extend(f'WAIT {ident}: {reason}' for ident, reason in report['waiting'].items())
    else:
        lines.extend(f'WAIT {count}: {reason}' for reason, count in counts.most_common(8))
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', '--dry', action='store_true', required=True)
    parser.add_argument('--limit', type=int, default=10)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    report = feed_cycle(dry=True, limit=args.limit)
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_report(report))
    return 2 if report['mode'] == 'FAIL CLOSED' else 0


if __name__ == '__main__':
    raise SystemExit(main())
