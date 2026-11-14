"""Bounded supervisor reports; durable observations remain in state files."""
from common import iso, stamp


def collapse(items):
    grouped = {}
    for item in items:
        key = (item['kind'], item['why'] if item['why'].startswith('owner-reserved path:') else item['next'])
        grouped.setdefault(key, []).append(item)
    result = []
    for group in grouped.values():
        first = min(group, key=lambda item: (item['priority'], item['id']))
        row = dict(first)
        if len(group) > 1:
            identifiers = ', '.join(sorted(item['id'] for item in group))
            row['what'] += ' (' + identifiers + ')'
        result.append(row)
    return result


def summary(metrics, inventory, statuses, config):
    merges = (f'merges today={metrics["today"]}; hour={metrics["hour"]}/{metrics["target"]}; rolling60m={metrics["rolling_hour"]}'
              if metrics else f'merges unavailable; hour=?/{config["merge_target_per_hour"]}')
    capacity = '; '.join(f'{machine}={len(set(inventory["active"][machine]) | set(inventory["queues"][machine]))}/{limit} (free={inventory["free"][machine]})'
                         for machine, limit in config['slots'].items()) if inventory else 'unavailable'
    if statuses is None:
        counts = 'MERGE_ELIGIBLE=?; Claude review=?; bot=?; DIRTY=?'
    else:
        rows = list(statuses.values())
        counts = (f'MERGE_ELIGIBLE={sum(row["state"] == "MERGE_ELIGIBLE" for row in rows)}; '
                  f'Claude review={sum(not row["claude_pass"] for row in rows)}; '
                  f'bot={sum(row["bot"]["state"] in ("missing", "running") for row in rows)}; '
                  f'DIRTY={sum(row["state"] == "DIRTY" for row in rows)}')
    return f'SUMMARY: {merges}; slots {capacity}; {counts}'


def render(actions, metrics, config, now, mode, inventory=None, statuses=None):
    owner_kinds = set(config['owner_only'])
    ordinary = [item for item in actions if item['kind'] == 'claude']
    inactive = [item for item in ordinary if item['id'].startswith('inactive-')]
    ordinary = [item for item in ordinary if item not in inactive]
    if inactive:
        row = dict(inactive[0])
        row.update(id='inactive-prs', what='Inactive PRs: ' + ', '.join('#' + item['id'][9:] for item in sorted(inactive, key=lambda i: int(i['id'][9:]))),
                   why='No activity >90m; current blockers are recorded in pr-states.json',
                   next='Claude: triage the inactive PRs after the immediate repair/review actions')
        ordinary.append(row)
    owners = collapse([item for item in actions if item['kind'] in owner_kinds])
    order = lambda item: (item['priority'], -stamp(item['at']).timestamp(), item['id'])
    ordinary.sort(key=order)
    owners.sort(key=order)
    immediate = [item for item in ordinary if item['priority'] <= 1][:15]
    owner_now = [item for item in owners if item['priority'] <= 1][:10]
    later = len(ordinary) - len(immediate) + sum(item['kind'] == 'observation' for item in actions)
    lines = [summary(metrics, inventory, statuses, config), f'# CONDUCTOR — {iso(now)} — {mode}', '', 'ACTIONS:']
    for item in immediate:
        lines.append(f'- [P{item["priority"]}] {item["id"]} | {item["what"]} | why: {item["why"]} | next: {item["next"]}')
    if not immediate:
        lines.append('- None.')
    lines += ['', 'OWNER:']
    for item in owner_now:
        lines.append(f'- [P{item["priority"]}] {item["id"]} | {item["what"]} | السبب: {item["why"]} | المطلوب: {item["next"]}')
    if not owner_now:
        lines.append('- لا توجد قرارات مالك جديدة.')
    lines += ['', f'LATER: actions={later}; owner={len(owners) - len(owner_now)} (state.json / backlog.json / pr-states.json).']
    return '\n'.join(lines) + '\n'
