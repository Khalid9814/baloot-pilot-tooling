"""Pure ROADMAP-LIVE rendering from a single complete conductor observation."""
from __future__ import annotations

import collections
import re
from zoneinfo import ZoneInfo

from backlog import pr_dependency, pr_matches, reconcile_backlog
from common import ClosedError, stamp

TITLE = 'ROADMAP-LIVE — خارطة الإطلاق الحية (تُولَّد تلقائياً من المنسّق؛ #929 أرشيف)'
LIMIT = 60000


def cell(value, length=100):
    if isinstance(value, list):
        value = ', '.join(map(str, value))
    text = str(value if value is not None else '').replace('|', '/').replace('\n', ' ').strip()
    return text[:length] + ('…' if len(text) > length else '')


def rank(track, config):
    return next(p['rank'] for p in config['priorities'] if re.search(p['pattern'], track))


def matches(pr, rows):
    return [row for row in rows if pr_matches(pr, row)]


def pr_rank(pr, rows, config):
    found = matches(pr, rows)
    if pr['number'] == 780:
        return 0
    if found:
        return min(rank(row.get('track', ''), config) for row in found)
    # Explicit track names/task codes only. A historical Refs #780 is not a dependency.
    text = pr['title'] + ' ' + pr['head'].get('ref', '')
    if re.search(r'(?i)\bchain\b|^S\d\d\b', text):
        return 0
    if re.search(r'(?i)\bv14|rules.?v?1\.4', text):
        return 1
    if re.search(r'(?i)\bdesign\b|\bDFIX', text):
        return 2
    return 3


def declared_dependencies(pr, snapshot, owner):
    """Explicit PR fields and latest trusted merge-order decision, never Refs."""
    declared = []
    for line in (pr.get('body') or '').splitlines():
        match = re.match(r'(?i)^\s*(?:depends[- ]on|dependencies|blocked[- ]by)\s*:?\s+(#.+)$', line)
        if match:
            declared += re.findall(r'#(\d+)\b', match[1])
    for comment in snapshot.get('supervisor_comments', []):
        body = re.sub(r'[*`]', '', comment.get('body') or '')
        if comment.get('user', {}).get('login') != owner:
            continue
        if not re.match(r'^\s*#*\s*(?:OWNER DECISIONS?|Supervisor decisions?)\b', body, re.I):
            continue
        order = re.search(r'(?i)(?<!\d)#' + str(pr['number']) + r'\s+merges?\s+after\s+([^\n.()]+)', body)
        if order:
            declared = re.findall(r'#(\d+)\b', order[1])
            break
    merged = {p['number'] for p in snapshot['all_prs'] if p.get('merged_at')}
    return ['#' + number for number in dict.fromkeys(declared) if int(number) not in merged]


def waiting_on(pr, status, rows, snapshot, owner=None):
    waiting = declared_dependencies(pr, snapshot, owner)
    lookup = {row['id']: row for row in rows}
    for row in matches(pr, rows):
        for dep in row['deps']:
            if dep.startswith('pr:'):
                done = any(p['number'] == pr_dependency(dep) and p.get('merged_at') for p in snapshot['all_prs'])
                label = '#' + dep[3:]
            else:
                cutoff = lookup.get(dep, {}).get('snapshot_at')
                done = any(p.get('merged_at') and pr_matches(p, {'id': dep}) and
                           (not cutoff or stamp(p['merged_at']) >= stamp(cutoff)) for p in snapshot['all_prs'])
                label = dep
            if not done:
                waiting.append(label)
    base = pr.get('base', {}).get('ref')
    if base and base != 'main':
        parents = [p for p in snapshot['open_prs'] if p['head'].get('ref') == base and p['number'] != pr['number']]
        waiting.append('قاعدة: ' + (', '.join('#' + str(p['number']) for p in parents) or base))
    if status['state'] == 'DIRTY':
        waiting.append('حل تعارض main')
    if not status['claude_pass']:
        waiting.append('مراجعة Claude للرأس الحالي')
    if status['bot']['state'] != 'clean':
        waiting.append('Codex: ' + status['bot']['state'])
    if status['open_threads']:
        waiting.append(f'حسم {len(status["open_threads"])} ملاحظات')
    if status['checks']['missing']:
        waiting.append('CI: ' + ', '.join(status['checks']['failed'] or status['checks']['missing']))
    if status['claude_pass'] and not status['signed_receipt']:
        waiting.append('إيصال المراجعة الموقّع')
    if pr['draft']:
        waiting.append('Ready بواسطة المراجع بعد اكتمال البوابات')
    if pr.get('mergeable') is None:
        waiting.append('mergeability غير محسومة')
    return '; '.join(dict.fromkeys(waiting)) or '—'


def render_roadmap(rows, snapshot, statuses, owners, config, now):
    rows = reconcile_backlog(rows, snapshot)
    prs = snapshot['open_prs']
    if set(statuses) != {str(pr['number']) for pr in prs}:
        raise ClosedError('roadmap: incomplete PR classifications')
    for pr in prs:
        if statuses[str(pr['number'])]['head'] != pr['head']['sha']:
            raise ClosedError('roadmap: classification head mismatch')
    local = stamp(now).astimezone(ZoneInfo(config['timezone']))
    merged = [p for p in snapshot['merged'] if stamp(p['merged_at']).astimezone(local.tzinfo).date() == local.date()
              and stamp(p['merged_at']) <= stamp(now)]
    counts = collections.Counter(row['status'] for row in rows)
    lines = [f'# {TITLE}\n', f'**آخر تحديث:** {local:%Y-%m-%d %H:%M} الرياض · المصدر: دورة المنسّق + GitHub · '
             'لا تعدّل هذا الجسم يدوياً. #929 أرشيف مفتوح؛ التعليقات والقرارات الجديدة على #1527.\n',
             '## الملخص\n', f'- اندماجات اليوم: **{len(merged)}** · الهدف {config["merge_target_per_hour"]} بالساعة · PRs مفتوحة: **{len(prs)}**',
             '- البنود: ' + ' · '.join(f'{key}={value}' for key, value in sorted(counts.items())) + f' · الإجمالي {len(rows)}',
             '- الأولوية: سلسلة #780 ← قواعد v1.4 ← التصميم ← البقية · شرط تجربة المالك: #1520\n']
    decisions = {}
    for item in sorted(owners, key=lambda item: (item['priority'], item['id'])):
        if item['kind'] == 'decision':
            decisions.setdefault(item['next'], []).append(item['what'])
    lines += [f'## يحتاج المالك الآن ({len(decisions)})\n']
    lines += [f'- **{cell(", ".join(names), 200)}** — {cell(question, 700)}' for question, names in decisions.items()] or ['- لا توجد قرارات مالك مفتوحة.']
    lines += ['\n## PRs المفتوحة الآن\n', '| PR | حالة المنسّق | الرأس | ينتظر | العنوان |', '|---|---|---|---|---|']
    for pr in sorted(prs, key=lambda p: (pr_rank(p, rows, config), p['number'])):
        status = statuses[str(pr['number'])]
        lines.append(f'| #{pr["number"]} | {status["state"]} | `{status["head"][:8]}` | '
                     f'{cell(waiting_on(pr, status, rows, snapshot, config["repo"].split("/")[0]), 800)} | {cell(pr["title"], 120)} |')
    lines += [f'\n## اليوم — {local:%Y-%m-%d} (الرياض)\n', '| الساعة | الاندماجات | PRs |', '|---|---|---|']
    hours = collections.defaultdict(list)
    for pr in sorted(merged, key=lambda p: p['merged_at']):
        hours[stamp(pr['merged_at']).astimezone(local.tzinfo).hour].append('#' + str(pr['number']))
    for hour in range(local.hour + 1):
        lines.append(f'| {hour:02d}:00–{hour:02d}:59 | {len(hours[hour])} | {", ".join(hours[hour]) or "—"} |')
    lines.append('\n## البنود حسب المسار\n')
    tracks = collections.defaultdict(list)
    for row in rows:
        tracks[row.get('track') or 'غير مصنّف'].append(row)
    tables = []
    order = ['READY', 'WIP', 'READY_AFTER', 'HELD', 'BLOCKED', 'OWNER-DECISION', 'OWNER-RESERVED', 'ALREADY-DONE', 'DUPLICATE']
    for track in sorted(tracks, key=lambda tr: (rank(tr, config), tr)):
        items = tracks[track]
        heading = f'### {cell(track)} ({len(items)})\n\n| الرقم | العنوان | الحالة | تعتمد على | الجهاز | سطور |\n|---|---|---|---|---|---|'
        body = [heading]
        for row in sorted(items, key=lambda r: (order.index(r['status']) if r['status'] in order else 99, r['id'])):
            body.append('| ' + ' | '.join(cell(row.get(key), length) for key, length in
                                         [('id', 30), ('title', 90), ('status', 24), ('deps', 150), ('machine', 15), ('est_lines', 15)]) + ' |')
        tables.append((track, '\n'.join(body)))
    return '\n'.join(lines), tables
