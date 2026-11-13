#!/usr/bin/env python3
"""Read-only SHADOW lesson selection; no prompt consumer uses this module.

Accepts conservative v1 and reviewed-metadata v2. Stale reviews always restore
full-source inclusion. Validation failures stop selection without raw fallback.
"""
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
from pathlib import Path

try:
    from .lesson_index import load_generation, review_status, metadata_review_hash, ROLES, FLOWS
except ImportError:
    from lesson_index import load_generation, review_status, metadata_review_hash, ROLES, FLOWS


ROLE_MAP = {'prep': 'implementer', 'baloot': 'implementer',
            'cloud-review': 'reviewer', 'supervisor': 'supervisor'}


def _select(generation, role, flow):
    """Core + matching route tags + all unreviewed/stale, then dependencies.

    Full source is retained even for reviewed classifications. A replacement
    must be directly reviewed, fresh AND included; a chain is never assumed to
    cover its predecessors. Dependencies always win over supersession.
    """
    index = generation['index']
    rows = {row['id']: row for row in index['lessons']}
    applicability_role = ROLE_MAP.get(role, role if role in ROLES else None)
    known = applicability_role is not None and flow in FLOWS
    def applicable(app):
        return ((applicability_role is None or applicability_role in app['roles']) and
                (flow not in FLOWS or '*' in app['flows'] or flow in app['flows']))
    routes = [route for route in generation['routing']['routes']
              if known and applicable(route['applicability'])]
    tags = {tag for route in routes for tag in route['tags']}
    selected, reasons = set(), {}
    def include(n, reason):
        selected.add(n)
        if reason not in reasons.setdefault(str(n), []):
            reasons[str(n)].append(reason)
    core_text = []
    for item in generation['core']['rules']:
        fresh = item['review']['source_sha256'] == metadata_review_hash(item, rows)
        if fresh:
            core_text.append(item['text'])
        for n in item['source_ids']:
            include(n, ('core:' if fresh else 'stale-core:') + item['id'])
    for row in rows.values():
        n = row['id']
        status = review_status(row)
        if status == 'unreviewed':
            include(n, 'unreviewed: retain full source')
        elif status == 'reviewed' and applicable(row['applicability']):
            if not routes:
                include(n, 'uncertain routing: retain full source')
            elif tags.intersection(row['tags']):
                include(n, 'matching route tags: ' + ','.join(sorted(tags.intersection(row['tags']))))
    # Only direct fresh reviewed replacements can justify an omission. Adding
    # conservative superseded entries cannot make another replacement eligible.
    for row in rows.values():
        if review_status(row) == 'superseded':
            if not all(review_status(rows[n]) == 'reviewed' and n in selected
                       for n in row['superseded_by']):
                include(row['id'], 'superseded: replacement not reviewed and included')
    pending = sorted(selected)
    while pending:
        n = pending.pop()
        for dependency in rows[n]['dependencies']:
            if dependency not in selected:
                pending.append(dependency)
            include(dependency, f'dependency:{n}')
    ordered = [n for n in rows if n in selected]
    omitted = [n for n in rows if n not in selected]
    text = index['preamble']
    if core_text:
        text += '\nCORE\n' + '\n'.join(core_text) + '\nTASK RULES\n'
    text += ''.join(rows[n]['source_text'] for n in ordered)
    manifest = dict(generation=generation['generation'], hashes=generation['hashes'],
                    role=role, applicability_role=applicability_role, flow=flow,
                    routing=('reviewed routes' if routes else 'conservative: no reviewed classification'),
                    selected_ids=ordered, omitted_ids=omitted, reasons=reasons,
                    delivered_count=len(ordered), archive_count=len(rows),
                    delivered_bytes=len(text.encode('utf-8')),
                    archive_bytes=len(generation['text'].encode('utf-8')))
    return dict(text=text, manifest=manifest)


def select(rules, role, flow):
    """Validate before selection; unknown context conservatively includes all.

    Raises on source/metadata/generation failure. Never reads a raw fallback.
    """
    return _select(load_generation(rules), role, flow)


def size_report(rules, flow='*'):
    """Compare all four roles on the same coherent generation, in UTF-8 bytes.

    Bytes include the archive preamble and exact source separators; JSON and
    manifest overhead are excluded. There is no token estimate or truncation.
    """
    generation = load_generation(rules)
    roles = {}
    for role in ROLE_MAP:
        manifest = _select(generation, role, flow)['manifest']
        roles[role] = {key: manifest[key] for key in (
            'applicability_role', 'selected_ids', 'omitted_ids', 'delivered_count',
            'archive_count', 'delivered_bytes', 'archive_bytes')}
    return dict(generation=generation['generation'], hashes=generation['hashes'],
                flow=flow, byte_basis='UTF-8 archive preamble + exact lesson source blocks',
                roles=roles)


def check_shadow(rules):
    """Fail if any role loses an ID or source byte while classification is empty."""
    generation = load_generation(rules)
    expected = [row['id'] for row in generation['index']['lessons']]
    for role in ROLE_MAP:
        result = _select(generation, role, '*')
        manifest = result['manifest']
        if (manifest['selected_ids'] != expected or manifest['omitted_ids'] or
                result['text'] != generation['text']):
            raise ValueError(f'shadow selection coverage mismatch for {role}')
    return len(expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('select', 'report', 'check'))
    parser.add_argument('rules', type=Path)
    parser.add_argument('--role', help='prep, baloot, cloud-review, supervisor; unknown includes all')
    parser.add_argument('--flow', default='*', help='unknown flow conservatively includes all')
    parser.add_argument('--manifest', action='store_true', help='select: emit manifest instead of text')
    args = parser.parse_args(argv)
    if args.command == 'select' and not args.role:
        parser.error('select requires --role')
    try:
        if args.command == 'report':
            print(json.dumps(size_report(args.rules, args.flow), ensure_ascii=False, indent=2))
        elif args.command == 'check':
            count = check_shadow(args.rules)
            print(f'lesson selection shadow valid: {count} lessons; all four roles; no omissions')
        else:
            result = select(args.rules, args.role, args.flow)
            if args.manifest:
                print(json.dumps(result['manifest'], ensure_ascii=False, indent=2))
            else:
                print(result['text'], end='')
    except (OSError, ValueError, UnicodeError) as exc:
        parser.exit(1, f'lesson selection invalid: {exc}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
