#!/usr/bin/env python3
"""Lossless lesson metadata, conservative publication and shadow validation.

Schema v1 remains valid. Schema v2 permits independently reviewed routing
and supersession, with exact source-bound review freshness. Delivery remains
full-text; operative rewrites and enforcement exemptions are not admitted.
Source hashes cover exact UTF-8 numbered blocks, including their separators.
All roles and the '*' flow wildcard include supervisor maintenance and future
flows; the flow catalog records today's isolation names, not a restriction.
Core/routes use reviewed records; no prompt consumer is switched here.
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
import copy
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat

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
MAX_METADATA_BYTES = 4 * 1024 * 1024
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


# Keep the v1 schemas closed and unchanged. Versions are validated per file:
# v2 index + empty v1 core/routing permits an index-only, recoverable migration.
def choices(values, minimum=1):
    return {'type': 'array', 'minItems': minimum, 'uniqueItems': True,
            'items': {'enum': values}}


IDS = {'type': 'array', 'minItems': 1, 'uniqueItems': True,
       'items': {'type': 'integer', 'minimum': 1}}
NAME = {'type': 'string', 'pattern': r'^\S(?:.*\S)?$'}
REVIEW_SCHEMA = record({'author': NAME, 'reviewer': NAME, 'batch_id': NAME,
                        'source_sha256': HASH})
APPLICABILITY_SCHEMA = record({'roles': choices(ROLES), 'flows': choices(['*', *FLOWS])})
ENTRY_V2_SCHEMA = copy.deepcopy(ENTRY_SCHEMA)
ENTRY_V2_SCHEMA['properties'].update({
    'tags': choices(TAGS, 0), 'applicability': APPLICABILITY_SCHEMA,
    'review_status': {'enum': ['unreviewed', 'reviewed', 'superseded']},
    'superseded_by': dict(IDS, minItems=0),
    'review': {'anyOf': [{'type': 'null'}, REVIEW_SCHEMA]},
})
ENTRY_V2_SCHEMA['required'] += ['superseded_by', 'review']
INDEX_V2_SCHEMA = copy.deepcopy(INDEX_SCHEMA)
INDEX_V2_SCHEMA['properties']['schema_version'] = {'const': 2}
INDEX_V2_SCHEMA['properties']['lessons']['items'] = ENTRY_V2_SCHEMA
CORE_RULE_SCHEMA = record({
    'id': NAME, 'source_ids': IDS, 'text': NAME, 'rationale': NAME, 'review': REVIEW_SCHEMA,
})
CORE_V2_SCHEMA = record({'schema_version': {'const': 2},
                         'rules': {'type': 'array', 'maxItems': 20, 'items': CORE_RULE_SCHEMA}})
ROUTE_SCHEMA = record({'id': NAME, 'tags': choices(TAGS),
                       'applicability': APPLICABILITY_SCHEMA, 'review': REVIEW_SCHEMA})
ROUTING_V2_SCHEMA = copy.deepcopy(ROUTING_SCHEMA)
ROUTING_V2_SCHEMA['properties']['schema_version'] = {'const': 2}
ROUTING_V2_SCHEMA['properties']['routes'] = {'type': 'array', 'items': ROUTE_SCHEMA}


def versioned_schema(value, v1, v2):
    if not isinstance(value, dict) or type(value.get('schema_version')) is not int:
        raise ValueError('invalid lesson metadata schema version')
    return v2 if value['schema_version'] == 2 else v1


def validate_review(review):
    if any(value != value.strip() for value in review.values()):
        raise ValueError('review values must not have surrounding whitespace')
    if review['author'].casefold() == review['reviewer'].casefold():
        raise ValueError('review requires distinct author and reviewer identities')


def review_status(row):
    """Publication hashes must match; a stale review merely loses omission power."""
    if row['review_status'] == 'unreviewed':
        return 'unreviewed'
    return (row['review_status'] if row['review']['source_sha256'] == row['source_sha256']
            else 'unreviewed')


def metadata_review_hash(item, entries=None):
    """Core review binds its text, rationale, citations AND exact cited sources.

    Route review binds its complete predicate/tags. Lesson reviews instead bind
    the exact source block. No metadata may supply executable verification code.
    """
    payload = {key: value for key, value in item.items() if key != 'review'}
    if entries is not None:
        payload['sources'] = [entries[n]['source_sha256'] for n in item['source_ids']]
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')))


def migrate_index(text, index):
    """Lossless v1 -> v2 candidate; publish ONLY through add-lesson --update-index."""
    validate_index(text, index)
    result = copy.deepcopy(index)
    if result['schema_version'] == 1:
        result['schema_version'] = 2
        for row in result['lessons']:
            row.update(review=None, superseded_by=[])
    validate_index(text, result)
    return result


def validate_index_update(before, after, author, reviewer):
    """Tie changed classifications to the identities in the durable writer audit."""
    if not author.strip() or not reviewer.strip() or author.strip().casefold() == reviewer.strip().casefold():
        raise ValueError('metadata update requires distinct author and reviewer identities')
    if before['schema_version'] > after['schema_version']:
        raise ValueError('lesson metadata schema downgrade refused')
    old = {row['id']: row for row in before['lessons']}
    for row in after['lessons']:
        if row != old.get(row['id']) and row['review_status'] != 'unreviewed':
            review = row['review']
            if (review['author'] != author or review['reviewer'] != reviewer or
                    review_status(row) == 'unreviewed'):
                raise ValueError('changed classification requires current source review by writer identities')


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


def bootstrap(text, schema_version=SCHEMA_VERSION):
    preamble, blocks = parse_archive(text)
    index = dict(schema_version=SCHEMA_VERSION, source_sha256=sha256(text),
                 preamble=preamble, lessons=[dict(
                     id=n, source_sha256=sha256(source), source_text=source,
                     tags=[], applicability=dict(roles=list(ROLES), flows=['*']),
                     state='behaviour', review_status='unreviewed', delivery='full-text',
                     dependencies=[], operative=[], coverage=[], enforcement=None,
                     replacement=None) for n, source in blocks])
    if schema_version == 2:
        return migrate_index(text, index)
    if schema_version != 1:
        raise ValueError('unsupported bootstrap schema version')
    validate_index(text, index)
    return index


def empty_core(schema_version=SCHEMA_VERSION):
    return dict(schema_version=schema_version, rules=[])


def appended_index(before, index, after):
    """Refresh exact source slices without discarding existing metadata.

    Appending a separator changes the previous final block's source hash too.
    New entries retain bootstrap's unreviewed, universal full-text delivery.
    """
    validate_index(before, index)
    result = bootstrap(after, index['schema_version'])
    previous = {row['id']: row for row in index['lessons']}
    for row in result['lessons']:
        if row['id'] in previous:
            row.update({key: value for key, value in previous[row['id']].items()
                        if key not in ('source_text', 'source_sha256')})
    validate_index(after, result)
    return result


def empty_routing(schema_version=SCHEMA_VERSION):
    return dict(schema_version=schema_version, vocabulary_version=1,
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
    validate_schema(index, versioned_schema(index, INDEX_SCHEMA, INDEX_V2_SCHEMA))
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
        replacements = []
        if index['schema_version'] == 2:
            replacements = entry['superseded_by']
            status = entry['review_status']
            if status == 'unreviewed':
                if entry['review'] is not None or replacements:
                    raise ValueError('unreviewed lesson cannot carry review or supersession')
            else:
                if entry['review'] is None:
                    raise ValueError('reviewed lesson requires a review record')
                validate_review(entry['review'])
                if not entry['tags']:
                    raise ValueError('reviewed lesson requires routing tags')
                if (status == 'superseded') != bool(replacements):
                    raise ValueError('superseded lessons require explicit replacements only')
            if any(n not in ids for n in replacements):
                raise ValueError('dangling superseded_by lesson')
            flows = entry['applicability']['flows']
            if '*' in flows and flows != ['*']:
                raise ValueError('wildcard applicability must stand alone')
        graph[entry['id']] = entry['dependencies'] + replacements
    # Iterative removal avoids recursion limits even on large valid archives.
    remaining = set(ids)
    while remaining:
        ready = {n for n in remaining if not remaining.intersection(graph[n])}
        if not ready:
            raise ValueError('lesson dependency/supersession cycle')
        remaining -= ready


def validate_generation(text, index, core, routing):
    validate_index(text, index)
    validate_schema(core, versioned_schema(core, CORE_SCHEMA, CORE_V2_SCHEMA))
    validate_schema(routing, versioned_schema(routing, ROUTING_SCHEMA, ROUTING_V2_SCHEMA))
    if index['schema_version'] == 1 and (core['rules'] or routing['routes']):
        raise ValueError('v1 lesson metadata cannot authorize core/routes')
    entries = {row['id']: row for row in index['lessons']}
    for items in (core['rules'], routing['routes']):
        if len({item['id'] for item in items}) != len(items):
            raise ValueError('duplicate core/route ID')
        for item in items:
            validate_review(item['review'])
    if sum(len(item['text'].split()) for item in core['rules']) > 1200:
        raise ValueError('core exceeds 1200 words')
    for item in core['rules']:
        if any(n not in entries for n in item['source_ids']):
            raise ValueError('core has dangling source citations')
        if (item['review']['author'].casefold() != 'supervisor' or
                item['review']['reviewer'].casefold() != 'sol'):
            raise ValueError('core requires supervisor author and Sol review')
        # A stale core item is withheld by selection; its full sources survive.
    for route in routing['routes']:
        flows = route['applicability']['flows']
        if '*' in flows and flows != ['*']:
            raise ValueError('wildcard route must stand alone')
        if route['review']['source_sha256'] != metadata_review_hash(route):
            raise ValueError('route review hash mismatch')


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
        raw = {}
        for name in FILES:
            fd = os.open(Path(rules)/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError(f'{name} is not a regular file')
                chunks = bytearray()
                while len(chunks) <= MAX_METADATA_BYTES:
                    chunk = os.read(fd, min(64 * 1024,
                                            MAX_METADATA_BYTES + 1 - len(chunks)))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                data = bytes(chunks)
            finally:
                os.close(fd)
            if len(data) > MAX_METADATA_BYTES:
                raise ValueError(f'{name} exceeds {MAX_METADATA_BYTES} byte limit')
            raw[name] = data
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
    parser.add_argument('--migrate-v2', action='store_true', help='emit lossless candidate JSON; does not write')
    args = parser.parse_args(argv)
    try:
        if args.migrate_v2:
            generation = load_generation(args.rules)
            print(json.dumps(migrate_index(generation['text'], generation['index']), ensure_ascii=False, indent=2))
            return 0
        count = validate_files(args.rules)
    except (OSError, ValueError, UnicodeError) as exc:
        parser.exit(1, f'lesson index invalid: {exc}\n')
    print(f'lesson index valid: {count} lessons; shadow metadata (v1/v2)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
