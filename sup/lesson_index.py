#!/usr/bin/env python3
"""Lossless lesson metadata, conservative publication and shadow validation.

Schema v1 deliberately accepts only unreviewed behaviour/full-text records,
empty core and empty routes. It cannot authorize selection or exemptions.
Source hashes cover exact UTF-8 numbered blocks, including their separators.
All roles and the '*' flow wildcard include supervisor maintenance and future
flows; the flow catalog records today's isolation names, not a restriction.
Selection and reviewed exemptions need a later schema extension.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator, ValidationError

try:
    from .lesson_inventory import inventory
except ImportError:
    from lesson_inventory import inventory

SCHEMA_VERSION = 1
TAGS = ['authority', 'scope', 'agreement', 'git', 'merge', 'review', 'ci',
        'testing', 'libraries', 'verification', 'security', 'isolation',
        'github', 'scheduling', 'resources', 'sync', 'recovery', 'observability']
ROLES = ['implementer', 'reviewer', 'supervisor']
FLOWS = ['prep-fix', 'prep-implementation', 'prep-roadmap', 'prep-library',
         'prep-review', 'merge-slot', 'autopilot', 'autopilot-review',
         'packet-dryrun', 'luna-review', 'position']
FILES = ('standing-lessons.index.json', 'lessons-core.json', 'lessons-routing.json')
HASH = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
EMPTY = {'type': 'array', 'maxItems': 0}


def record(properties):
    return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}


ENTRY_SCHEMA = record({
    'id': {'type': 'integer', 'minimum': 1},
    'source_sha256': HASH, 'source_text': {'type': 'string', 'minLength': 1},
    'tags': EMPTY,
    'applicability': record({'roles': {'const': ROLES}, 'flows': {'const': ['*']}}),
    'state': {'const': 'behaviour'}, 'review_status': {'const': 'unreviewed'},
    'delivery': {'const': 'full-text'},
    'dependencies': {'type': 'array', 'uniqueItems': True,
                     'items': {'type': 'integer', 'minimum': 1}},
    'operative': EMPTY, 'coverage': EMPTY,
    'enforcement': {'type': 'null'}, 'replacement': {'type': 'null'},
})
INDEX_SCHEMA = record({
    'schema_version': {'const': SCHEMA_VERSION}, 'source_sha256': HASH,
    'preamble': {'type': 'string'},
    'lessons': {'type': 'array', 'minItems': 1, 'items': ENTRY_SCHEMA},
})
CORE_SCHEMA = record({'schema_version': {'const': SCHEMA_VERSION}, 'rules': EMPTY})
ROUTING_SCHEMA = record({
    'schema_version': {'const': SCHEMA_VERSION}, 'vocabulary_version': {'const': 1},
    'tags': {'const': TAGS}, 'roles': {'const': ROLES}, 'flows': {'const': FLOWS},
    'routes': EMPTY,
})


def sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def parse_archive(text):
    """Reuse canonical numbering/body validation; retain exact source slices."""
    rows = inventory(text)
    starts = list(re.finditer(r'^(\d+)\.(?:[^\S\n]+|(?=\n|$))', text, re.M))
    if [int(m[1]) for m in starts] != [n for n, _ in rows]:
        raise ValueError('archive boundary/ID mismatch')
    blocks = [(int(m[1]), text[m.start():starts[i+1].start()
               if i+1 < len(starts) else len(text)]) for i, m in enumerate(starts)]
    return text[:starts[0].start()], blocks


def bootstrap(text):
    preamble, blocks = parse_archive(text)
    index = dict(schema_version=SCHEMA_VERSION, source_sha256=sha256(text),
                 preamble=preamble, lessons=[dict(
                     id=n, source_sha256=sha256(source), source_text=source,
                     tags=[], applicability=dict(roles=list(ROLES), flows=['*']),
                     state='behaviour', review_status='unreviewed', delivery='full-text',
                     dependencies=[], operative=[], coverage=[], enforcement=None,
                     replacement=None) for n, source in blocks])
    validate_index(text, index)
    return index


def empty_core():
    return dict(schema_version=SCHEMA_VERSION, rules=[])


def appended_index(before, index, after):
    """Refresh exact source slices without discarding existing metadata.

    Appending a separator changes the previous final block's source hash too.
    New entries retain bootstrap's unreviewed, universal full-text delivery.
    """
    validate_index(before, index)
    result = bootstrap(after)
    previous = {row['id']: row for row in index['lessons']}
    for row in result['lessons']:
        if row['id'] in previous:
            row.update({key: value for key, value in previous[row['id']].items()
                        if key not in ('source_text', 'source_sha256')})
    validate_index(after, result)
    return result


def empty_routing():
    return dict(schema_version=SCHEMA_VERSION, vocabulary_version=1,
                tags=list(TAGS), roles=list(ROLES), flows=list(FLOWS), routes=[])


def validate_schema(value, schema):
    try:
        Draft202012Validator(schema).validate(value)
    except ValidationError as exc:
        # Do not embed an entire source entry in watchdog alerts.
        path = '/'.join(map(str, exc.absolute_path)) or '<root>'
        raise ValueError(f'invalid lesson metadata at {path} ({exc.validator})') from exc


def render_archive(index):
    return index['preamble'] + ''.join(row['source_text'] for row in index['lessons'])


def validate_index(text, index):
    validate_schema(index, INDEX_SCHEMA)
    preamble, blocks = parse_archive(text)
    entries = index['lessons']
    ids = [entry['id'] for entry in entries]
    if ids != [n for n, _ in blocks]:
        raise ValueError('lesson IDs missing, extra, duplicate or out of order')
    if index['source_sha256'] != sha256(text):
        raise ValueError('archive source hash mismatch')
    if index['preamble'] != preamble or render_archive(index) != text:
        raise ValueError('archive round-trip mismatch')
    graph = {}
    for entry, (_, source) in zip(entries, blocks):
        if entry['source_text'] != source or entry['source_sha256'] != sha256(source):
            raise ValueError(f'lesson {entry["id"]} source text/hash mismatch')
        if any(n not in ids for n in entry['dependencies']):
            raise ValueError(f'lesson {entry["id"]} has a dangling dependency')
        graph[entry['id']] = entry['dependencies']
    # Iterative removal avoids recursion limits even on large valid archives.
    remaining = set(ids)
    while remaining:
        ready = {n for n in remaining if not remaining.intersection(graph[n])}
        if not ready:
            raise ValueError('lesson dependency cycle')
        remaining -= ready


def validate_generation(text, index, core, routing):
    validate_index(text, index)
    validate_schema(core, CORE_SCHEMA)
    validate_schema(routing, ROUTING_SCHEMA)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'duplicate JSON key: {key}')
        obj[key] = value
    return obj


def load_json(path):
    return json.loads(Path(path).read_bytes().decode('utf-8'), object_pairs_hook=unique_object)


@contextmanager
def archive_snapshot(rules):
    """Nonblocking shared writer lock; do not create/replace its stable inode.

    Supported archive/index writers and the sync packer use this same inode.
    A durable pending journal blocks readers until recovery completes.
    """
    rules = Path(rules)
    with (rules/'standing-lessons.md.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        try:
            if (rules/'.standing-lessons.pending').exists():
                raise ValueError('lesson publication pending recovery')
            yield (rules/'standing-lessons.md').read_bytes().decode('utf-8')
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def load_generation(rules):
    """Read and validate one coherent generation, including exact file hashes.

    The returned values are detached from the live files before releasing the
    shared lock. A selector must never reopen any of them outside this snapshot.
    """
    with archive_snapshot(rules) as text:
        raw = {name: (Path(rules)/name).read_bytes() for name in FILES}
        index, core, routing = [json.loads(raw[name].decode('utf-8'),
                                         object_pairs_hook=unique_object) for name in FILES]
        validate_generation(text, index, core, routing)
        hashes = {'standing-lessons.md': sha256(text)}
        hashes.update({name: hashlib.sha256(data).hexdigest() for name, data in raw.items()})
        generation = sha256(json.dumps(hashes, sort_keys=True, separators=(',', ':')))
        return dict(text=text, index=index, core=core, routing=routing,
                    hashes=hashes, generation=generation)


def validate_files(rules):
    return len(load_generation(rules)['index']['lessons'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rules', type=Path, help='rules directory to validate (read only)')
    args = parser.parse_args(argv)
    try:
        count = validate_files(args.rules)
    except (OSError, ValueError, UnicodeError) as exc:
        parser.exit(1, f'lesson index invalid: {exc}\n')
    print(f'lesson index valid: {count} lessons; stage-1 shadow metadata')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
