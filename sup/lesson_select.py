#!/usr/bin/env python3
"""Read-only SHADOW lesson selection; no prompt consumer uses this module.

Schema v1 admits only unreviewed, universal, full-text lessons and empty core
and routing. It cannot authorize an omission. Reviewed routing/core delivery
requires a separately reviewed schema extension, not a bypass of validation.
"""
import argparse
import json
from pathlib import Path

try:
    from .lesson_index import load_generation
except ImportError:
    from lesson_index import load_generation


ROLE_MAP = {'prep': 'implementer', 'baloot': 'implementer',
            'cloud-review': 'reviewer', 'supervisor': 'supervisor'}


def _select(generation, role, flow):
    """Select from an already validated snapshot (private, schema-v1 only)."""
    index = generation['index']
    selected = []
    reasons = {}
    for row in index['lessons']:
        # Do not let narrowed applicability, tags or future routing silently
        # hide unreviewed material. load_generation rejects those in v1 too.
        if row['review_status'] != 'unreviewed':
            raise ValueError('shadow selector requires schema-v1 unreviewed lessons')
        selected.append(row['id'])
        reasons[str(row['id'])] = ['unreviewed: retain full source']
    if generation['core']['rules'] or generation['routing']['routes']:
        raise ValueError('shadow selector requires schema-v1 empty core and routes')
    text = index['preamble'] + ''.join(row['source_text'] for row in index['lessons'])
    manifest = dict(generation=generation['generation'], hashes=generation['hashes'],
                    role=role, applicability_role=ROLE_MAP.get(role), flow=flow,
                    routing='conservative: no reviewed classification',
                    selected_ids=selected, omitted_ids=[], reasons=reasons,
                    delivered_count=len(selected), archive_count=len(index['lessons']),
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
