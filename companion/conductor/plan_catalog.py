"""Import the slice ledgers without ever reading or writing the backlog cache."""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from backlog import clean, field, tables
from common import ClosedError, atomic_json, stamp

LEDGERS = {'planws-b-table.md': 119, 'planws-e-table.md': 35,
           'planws-fgh-table.md': 418, 'planws-ac-table.md': 196}
WAVES = ('wave780-table.md', 'wavev14-table.md', 'wavedesign2-table.md')
ALIASES = {'wave780-sec04-ss': 'A-SS', 'SEC04-SS': 'A-SS',
           'SEC04-SPEC-SUPPORT-01': 'A-SS', 'wave780-s30-dispatch': 'A-S30D'}
ROOTS = {'A': 'apps/api/src/admin', 'P': 'apps/api/src/platform',
         'L': 'apps/api/src/platform/launch', 'W': 'apps/web/admin-shell',
         'prisma': 'apps/api/prisma', 'platform': 'apps/api/src/platform',
         'admin': 'apps/api/src/admin', 'realtime': 'apps/api/src/realtime',
         'users': 'apps/api/src/users', 'game-protocol': 'packages/game-protocol'}
PATH = re.compile(r'(?<![\w/])(?:apps|scripts|packages|docs|\.github|prisma|A|P|L|W|platform|admin|realtime|users|game-protocol)/[\w./@\[\]-]+')
CODE = re.compile(r'(?m)^TASK_CODE:\s*([A-Za-z0-9][A-Za-z0-9-]*)')


def known_paths(text):
    text = re.sub(r'/home/khalid/work/(?:wt-[^/\s`]+|baloot-platform)/(?=(?:apps|scripts|packages|docs|\.github)/)', '', text)
    result = set()
    for match in PATH.finditer(text):
        path = match[0].rstrip('.,:')
        first, _, rest = path.partition('/')
        path = ROOTS.get(first, first) + '/' + rest
        if '..' not in path.split('/') and not path.endswith('/'):
            result.add(path)
    return sorted(result)


def expected_paths(body):
    """Only the EXPECTED_FILES list is authoritative, never verification paths."""
    match = re.search(r'(?im)^(?:#{1,3}\s+)?EXPECTED_FILES[^\n]*\n', body)
    if not match:
        return []
    result = []
    for line in body[match.end():].splitlines():
        if not line.strip():
            if result:
                break
            continue
        if line.startswith('#') or (not line.lstrip().startswith(('-', '*', '`')) and result):
            break
        paths = known_paths(line)
        for name in ('README.md', 'AGENTS.md', 'CLAUDE.md'):
            if re.search(r'(?<![\w/])`?' + re.escape(name) + r'`?(?![\w/])', line):
                paths.append(name)
        if line.lstrip().startswith(('-', '*')) and not paths:
            return []  # An unrecognized list entry is not a complete scope.
        if any(re.search(r'[{}*<>]', value) for value in re.findall(r'`([^`]+)`', line)):
            return []
        result.extend(paths)
    return sorted(set(result))


def packet_sections(text):
    matches = list(CODE.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.start():end]
        # Strip the next packet's preamble while retaining this packet's sections.
        body = re.split(r'(?m)^#{1,2} (?:WAVE-|Packet \d)', body)[0].strip()
        yield match[1], body


def meta(body, name):
    match = re.search(r'(?m)^' + re.escape(name) + r':\s*(.+)$', body)
    return match[1].strip() if match else ''


def complete_packet(body):
    return bool(expected_paths(body) and meta(body, 'BASE_BRANCH').split()[0:1] == ['main']
                and re.search(r'(?i)SAFETY_CHECK', body)
                and re.search(r'(?i)verif(?:ication|y)|\btests?\b', body)
                and re.search(r'(?i)done when|threat model|^Scope:', body, re.M))


def packet_index(comments):
    result = {}
    for comment in comments:
        url = comment.get('html_url', '')
        if not re.fullmatch(r'https://github.com/[^/]+/[^/]+/issues/1527#issuecomment-\d+', url):
            raise ClosedError('invalid #1527 packet comment URL')
        for code, body in packet_sections(comment['body'] or ''):
            if complete_packet(body):
                result[code.upper()] = {'body': body, 'packet_ref': url,
                                        'paths': expected_paths(body)}
    return result


def expand_short_ids(text):
    # WD2-H1/H2/L1 and LR-043/044/045 retain their shared prefix.
    pattern = r'\b((?:WD2-|LR-)[A-Z0-9]+)((?:/[A-Z0-9]+)+)(?![A-Za-z0-9-])'
    def expand(match):
        prefix = match[1].rsplit('-', 1)[0] + '-'
        return match[1] + ' ' + ' '.join(prefix + part for part in match[2].split('/')[1:])
    return re.sub(pattern, expand, text)


@lru_cache(maxsize=4)
def identifier_pattern(identifiers):
    if not identifiers:
        return re.compile(r'(?!)')
    return re.compile(r'(?<![\w-])(?:' + '|'.join(map(re.escape, sorted(identifiers, key=len, reverse=True))) + r')(?![\w-])', re.I)


def dependency_fields(text, identifiers, parents):
    text = expand_short_ids(clean(text))
    # Serialization is enforced by the path reservations/overlap gate. It is
    # not a requirement to merge a different, possibly owner-held change.
    text = re.sub(r'(?i);?\s*serialize U with A-UP', '', text)
    holds = sorted(set(re.findall(r'\bQ-[A-Z][A-Z-]*\b|\bO\d{3}\b', text)))
    deps = ['pr:' + n for n in re.findall(r'#(\d+)', text)]
    remainder = re.sub(r'#\d+|\bQ-[A-Z][A-Z-]*\b|\bO\d{3}\b', '', text)
    canonical = {ident.upper(): ident for ident in identifiers}
    def consume(match):
        deps.append(canonical[match[0].upper()])
        return ''
    remainder = identifier_pattern(tuple(identifiers)).sub(consume, remainder)
    # A parent is not a slice. Retain an explicit unresolved contract rather
    # than silently declaring an old foundation sufficient.
    remainder = identifier_pattern(tuple(parents)).sub(lambda m: ' parent-contract:' + m[0] + ' ', remainder)
    no_deps = ('', 'none', '—', 'merged foundations', 'none; supplied decisions already recorded')
    remaining = remainder.strip(' ;,.')
    conditions = []
    if text.lower() not in no_deps and remaining:
        remaining = re.sub(r'(?i)\b(?:merged|merge|done|and|none|provenance|compatibility|server)\b', '', remaining)
        remaining = remaining.strip(' ;,. /')
        # These are constraints for the future packet, not predecessor merges.
        if remaining and not re.fullmatch(r'(?i)(?:strict )?identity LOGIC=0(?: required)?', remaining):
            conditions = [remaining]
    return list(dict.fromkeys(deps)), holds, conditions


def track_for(row):
    parent, ident = row['parent_row'], row['id']
    if ident.startswith(('A-', 'PR-1500', 'PR-1502')) or parent in ('LR-119', 'LR-018', 'LR-019', 'LR-021', 'LR-022', 'LR-207'):
        return '#780'
    if ident.startswith('WD2-') or 'DESIGN' in parent or parent.startswith(('LR220', 'LR221', 'DFIX')):
        return 'design'
    if ident.startswith('V14-') or parent.startswith(('API', 'PROTO', 'OWN-')) or parent in ('MATCH-V14', 'THREE-OPEN', 'END-HAND', 'V14-ROUTES', 'MOB-TABLE-HOST'):
        return 'rules v1.4'
    if ident.startswith('C-') and not re.match(r'C-(?:\d|PLATE|PROFILE)', ident):
        return 'rules v1.4'
    return 'rest'


def apply_packets(rows, packets, *, promote=False):
    for row in rows:
        codes = [row['id'], *row.get('aliases', [])]
        packet = next((packets[c.upper()] for c in codes if c.upper() in packets), None)
        if not packet:
            continue
        row.update(packet_ref=packet['packet_ref'], paths=packet['paths'], paths_complete=True)
        # Runtime packet admission can promote a formerly unpacketized row.
        # A published packet never waives an owner hold or a merge dependency.
        if promote and row['status'] == 'READY_AFTER' and not row.get('conditions'):
            if re.match(r'READY-NOW\b', meta(packet['body'], 'STATUS')):
                row['status'] = 'READY-NOW' if not row['deps'] else 'READY_AFTER'


def build_catalog(root, comments):
    rows, counts = {}, {}
    for name, expected in LEDGERS.items():
        count = 0
        for line, raw in tables((root / name).read_text()):
            if 'logic' not in raw or 'machine' not in raw or 'row' not in raw:
                continue
            ident = clean(field(raw, 'slice id', 'slice', 'id'))
            state = clean(field(raw, 'state', 'kind'))
            estimate = clean(field(raw, 'est changed', 'est. changed', 'est changed lines'))
            if state == 'no separate PR':
                continue
            if estimate.isdigit() and int(estimate) > 0:
                count += 1
            elif state != 'OWNER-HELD':
                continue
            title = field(raw, 'title', 'independently useful title and files/modules',
                          'title / files and module seam', 'title and file/module seam')
            scope = title + ' ' + field(raw, 'files/modules and independently useful acceptance')
            row = dict(id=ident, parent_row=clean(raw['row']), title=clean(title),
                       est_lines=int(estimate) if estimate.isdigit() else None,
                       logic_lines=int(raw['logic']) if raw['logic'].isdigit() else None,
                       deps=[], dependency_text=field(raw, 'dependencies', 'deps (merge before branch from refreshed main)'),
                       model_tier=clean(field(raw, 'model tier', 'tier')),
                       machine=clean(raw['machine']), status='READY_AFTER', packet_ref=None,
                       paths=known_paths(scope), paths_complete=False, aliases=[],
                       sources=[f'{name}:{line}'], scope=scope, owner_question=[], conditions=[])
            if state == 'OWNER-HELD':
                row['status'] = 'OWNER-HELD'
            if state in ('OPEN-EXISTING', 'OPEN-ACTUAL') or re.search(r'Existing OPEN #', title):
                row['status'] = 'PR-OPEN'
                number = re.search(r'#(\d+)|PR-(\d+)', ident + ' ' + title)
                if number:
                    row['existing_pr'] = int(number[1] or number[2])
            row['track'] = track_for(row)
            rows[ident] = row
        if count != expected:
            raise ClosedError(f'{name}: expected {expected} counted slices; observed {count}')
        counts[name] = count

    # Waves enrich the same ledger slices; they are never second launch items.
    for alias, target in ALIASES.items():
        rows[target]['aliases'].append(alias)
    for name in WAVES:
        text = (root / name).read_text()
        for code, body in packet_sections(text):
            ident = ALIASES.get(code, code)
            if ident not in rows:
                raise ClosedError(f'{name}: packet has no matching ledger slice: {code}')
            row = rows[ident]
            row['sources'].append(name + ':packet:' + code)
            row['aliases'] = sorted(set(row['aliases'] + [code]) - {ident})
            row['track'] = '#780' if name == WAVES[0] else 'rules v1.4' if name == WAVES[1] else 'design'
            status = meta(body, 'STATUS')
            if status.startswith('READY-NOW') or name == WAVES[0]:
                row['status'] = 'READY-NOW'
            if name == WAVES[2]:
                # The wave's explicit blocker column is the exact merge order.
                entry = next(r for _, r in tables(text) if r.get('task_code') == ident)
                row['dependency_text'] = entry['blocker before execution'].split('; overlap')[0]
            if row['status'] == 'READY-NOW' and row['dependency_text'] == 'none':
                row['dependency_text'] = ''

    parents = defaultdict(list)
    for row in rows.values():
        parents[row['parent_row']].append(row['id'])
    for row in rows.values():
        deps, holds, conditions = dependency_fields(row['dependency_text'], rows, parents)
        row.update(deps=deps, owner_question=holds, conditions=conditions)
        if holds:
            row['status'] = 'OWNER-HELD'
        if deps or conditions:
            if row['status'] == 'READY-NOW':
                row['status'] = 'READY_AFTER'
        if row['id'] == 'V14-API-09B-CORE':
            row.update(deps=['pr:1523', 'pr:1476', 'pr:1472'], conditions=[], status='READY_AFTER')
        if row['id'] == 'V14-API-13B-STREAK-CORE':
            row.update(deps=['pr:1506'], conditions=[], status='READY_AFTER')
        row['order'] = list(rows).index(row['id'])
        if row['id'] in ('WD2-V0', 'WD2-H0', 'WD2-S0', 'WD2-A0'):
            row['prerequisite_packet'] = True
    result = list(rows.values())
    apply_packets(result, packet_index(comments))
    if sum(r['id'].startswith('WD2-') and bool(r['packet_ref']) for r in result) != 27:
        raise ClosedError('expected all 27 complete published design packets')
    return result, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--comments-json', type=Path, help='read-only REST capture for reproducible import')
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    if args.comments_json:
        comments = json.loads(args.comments_json.read_text())
    else:
        from conductor import load_config
        from github_io import GitHub
        api = GitHub(load_config(directory))
        comments = api.items(api.prefix + '/issues/1527/comments?per_page=100')
    rows, counts = build_catalog(directory.parent, comments)
    path = directory / 'plan_slices.json'
    if path.exists():
        backup = path.with_name(path.name + '.bak-' + stamp().strftime('%Y%m%d'))
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
    atomic_json(path, rows)
    print(json.dumps({'counted_sources': counts, 'unique_entries': len(rows),
                      'published_packets': sum(bool(r['packet_ref']) for r in rows)}, indent=2))


if __name__ == '__main__':
    main()
