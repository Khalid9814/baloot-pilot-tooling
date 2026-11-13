"""Shared owner-only reporting; dispositions do not grant execution authority."""
import re

from common import action, stamp
from dispositions import recorded
from backlog import has_code


def comment_dispositions(rows, records, comments, owner):
    """Reporting only: explicit, later owner answers never authorize task admission.

    Unsupported prose remains open. Structured answers can name exact IDs, slash
    abbreviations, or an explicitly cancelled family of replacement slices.
    Existing seed/CLI records are copied and never rewritten.
    """
    effective = dict(records)
    answer = re.compile(r'(?i)^(?:KEEP|APPROVED|MERGE AS-IS|SUPERSEDED)\b|^[«"]?(?:شغله|نعم)[»"]?(?:\s|$)')
    for comment in comments:
        body = re.sub(r'[*`]', '', comment.get('body') or '')
        if comment.get('user', {}).get('login') != owner or not re.match(r'^\s*#*\s*OWNER DECISIONS?\b', body, re.I):
            continue
        for paragraph in body.splitlines():
            if '?' in paragraph or '؟' in paragraph:
                continue
            paragraph = re.sub(r'^\s*\d+(?:[–-]\d+)?[.)]\s*', '', paragraph)
            label, _, explanation = paragraph.partition(':')
            command = re.split(r'\s[—–]\s', label, maxsplit=1)
            explicit = bool(answer.search(command[-1].strip()) or answer.search(label.strip()) or
                            re.match(r'(?:owner says the )?decisions were already made and recorded\b', explanation.strip(), re.I))
            groups = re.findall(r'(?:^|[:;])\s*(?:the )?([A-Z][A-Z0-9-]+) replacement slices are NOT launched\b', paragraph)
            expanded = command[0] if explicit else ''
            for match in re.finditer(r'\b([A-Z]+-)(\d+(?:/\d+)+)\b', expanded):
                expanded += ' ' + ' '.join(match[1] + number for number in match[2].split('/'))
            for row in rows:
                if not (has_code(expanded, row['id']) or any(row['id'].startswith(group + '-') for group in groups)):
                    continue
                if stamp(comment['created_at']) <= stamp(row.get('snapshot_at') or 0):
                    continue
                old = effective.get(row['id'])
                if old and stamp(old['at']) >= stamp(comment['created_at']):
                    continue
                effective[row['id']] = dict(at=comment['created_at'], by=owner,
                    note=f'Owner answer: #{comment.get("tracker_issue", "?")} c{comment["id"]}')
    return effective


def owner_actions(rows, config, dispositions=None, comments=()):
    dispositions = comment_dispositions(rows, dispositions or {}, comments, config['repo'].split('/')[0])
    groups = {}
    for row in rows:
        if recorded(dispositions or {}, row['id'], row.get('snapshot_at') or 0):
            continue
        if row['status'] in ('DONE', 'MERGED', 'CLOSED'):
            continue
        if any(row['id'] in approved.get('plan_items', []) for approved in config['approved_github_items']):
            continue  # Recorded owner approval is not a new owner question.
        if row['owner_decision'].upper().startswith('Y'):
            question = row['owner_decision'].split(':', 1)[-1].strip()
            kind = 'decision'
        elif row['status'] == 'OWNER-DECISION':
            question = row['scope'] or row['title']
            exact = re.search(r'(?i)question(?: for owner/counsel)?:\s*(.+?\?)', question)
            question = exact[1] if exact else question
            kind = 'decision'
        elif row['status'] == 'OWNER-RESERVED':
            question = row['scope'] or row['title']
            kind = 'reserved'
        else:
            continue
        question = config.get('owner_arabic_prompts', {}).get(row['id'], question)
        groups.setdefault((kind, question), []).append(row)
    return [action('owner-' + group[0]['id'], 'قرار مطلوب: ' + ', '.join(row['id'] for row in group) if kind == 'decision' else 'بند محجوز للمالك: ' + ', '.join(row['id'] for row in group),
                   'الخطة تسجل قرارًا أو صلاحية محجوزة؛ لا إطلاق تلقائي.',
                   'المالك: ' + question, min(row.get('priority', 0) for row in group), kind) for (kind, question), group in groups.items()]

