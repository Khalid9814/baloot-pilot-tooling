"""Immutable primary evidence tree publication and resolution."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from jsonschema import Draft7Validator

TOKEN = r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}'
HEX = r'[0-9a-f]{40}'
INDEX_SCHEMA = {'type': 'object', 'required': ['schema', 'pr', 'artifacts'],
                'additionalProperties': False, 'properties': {
                    'schema': {'const': 'baloot-primary-evidence-index/v1'},
                    'pr': {'type': 'integer'}, 'artifacts': {'type': 'array', 'items': {
                        'type': 'object', 'required': ['head', 'run', 'transcript_sha256', 'identity_sha256'],
                        'additionalProperties': False, 'properties': {k: {} for k in
                            ('head', 'run', 'transcript_sha256', 'identity_sha256')}}}}}
IDENTITY_SCHEMA = {'type': 'object', 'required': ['version', 'pr', 'head', 'run', 'sha256'],
                   'additionalProperties': False, 'properties': {k: {} for k in
                       ('version', 'pr', 'head', 'run', 'sha256')}}
REFERENCE_SCHEMA = {'type': 'object', 'required': ['schema', 'pr', 'head', 'run', 'transcript_path',
                    'identity_path', 'transcript_sha256', 'identity_sha256'], 'additionalProperties': False,
                    'properties': {k: {} for k in ('schema', 'pr', 'head', 'run', 'transcript_path',
                        'identity_path', 'transcript_sha256', 'identity_sha256')}}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('invalid JSON constant')


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique, parse_constant=_constant)


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _parts(state, pr, head, run):
    if type(pr) is not int or pr <= 0:
        raise ValueError('invalid PR')
    if not isinstance(head, str) or not re.fullmatch(HEX, head):
        raise ValueError('invalid head')
    if not isinstance(run, str) or '..' in run or not re.fullmatch(TOKEN, run):
        raise ValueError('invalid run')
    root = Path(state)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('invalid state root')
    return root, str(pr), head, run


def _read(root, path, limit, reader=None):
    if reader is not None:
        return reader(path.as_posix(), limit)
    path = root / path
    if path.is_symlink():
        raise ValueError('symlink evidence member')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('invalid evidence member')
        raw = os.read(fd, limit + 1)
        if len(raw) > limit:
            raise ValueError('oversized evidence member')
        return raw
    finally:
        os.close(fd)


def _save(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.evidence-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _identity(pr, head, run, transcript):
    return dict(version=1, pr=int(pr), head=head, run=run, sha256=_hash(transcript))


def _reference(pr, head, run, transcript, identity):
    base = f'evidence/{pr}'
    return dict(schema='baloot-primary-evidence-reference/v1', pr=int(pr), head=head, run=run,
                transcript_path=f'{base}/{head}/{run}/transcript.md',
                identity_path=f'{base}/{head}/{run}/identity.json',
                transcript_sha256=_hash(transcript), identity_sha256=_hash(identity))


def publish(state, pr, head, run, transcript):
    root, pr, head, run = _parts(state, pr, head, run)
    if not isinstance(transcript, bytes) or not transcript.strip():
        raise ValueError('nonempty transcript required')
    from pr_lifecycle import claim_mutex
    directory = root / 'evidence' / pr
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / '.index.lock'
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _publish_locked(root, pr, head, run, transcript)


def _publish_locked(root, pr, head, run, transcript):
    directory = root / 'evidence' / pr
    index_path = directory / 'index.json'
    index = {'schema': 'baloot-primary-evidence-index/v1', 'pr': int(pr), 'artifacts': []}
    if index_path.exists():
        index = _json(index_path.read_bytes())
        if not Draft7Validator(INDEX_SCHEMA).is_valid(index) or type(index.get('pr')) is not int:
            raise ValueError('immutable primary evidence index/artifact disagreement')
    for row in index['artifacts']:
        if (not re.fullmatch(HEX, row['head']) or not isinstance(row['run'], str) or
                not re.fullmatch(TOKEN, row['run']) or '..' in row['run']):
            raise ValueError('immutable primary evidence index/artifact disagreement')
        if row['run'] == run and row['head'] != head:
            raise ValueError('immutable primary evidence identity mismatch')
    identity = json.dumps(_identity(pr, head, run, transcript), sort_keys=True,
                          separators=(',', ':')).encode()
    ref = _reference(pr, head, run, transcript, identity)
    existing = next((r for r in index['artifacts'] if r['head'] == head and r['run'] == run), None)
    if existing:
        result = resolve(root, int(pr), head, run)
        if result['transcript'] != transcript:
            raise ValueError('immutable primary evidence identity mismatch')
        return ref
    if len(index['artifacts']) >= 100:
        raise ValueError('immutable primary evidence index full')
    target = directory / head / run
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        raise ValueError('immutable primary evidence identity mismatch')
    stage = Path(tempfile.mkdtemp(prefix='.stage-', dir=target.parent))
    try:
        _save(stage / 'transcript.md', transcript)
        _save(stage / 'identity.json', identity)
        os.replace(stage, target)
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        index['artifacts'].append(dict(head=head, run=run, transcript_sha256=_hash(transcript),
                                       identity_sha256=_hash(identity)))
        _save(index_path, json.dumps(index, sort_keys=True, separators=(',', ':')).encode())
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    project_legacy(root, int(pr), head, run)
    return ref


def resolve(state, pr, head, run, *, read=None):
    root, pr, head, run = _parts(state, pr, head, run)
    index_path = Path('evidence') / pr / 'index.json'
    try:
        index = _json(_read(root, index_path, 1024 * 1024, read))
    except FileNotFoundError as exc:
        raise ValueError('immutable primary evidence reference missing') from exc
    if (not Draft7Validator(INDEX_SCHEMA).is_valid(index) or type(index.get('pr')) is not int or
            index['pr'] != int(pr)):
        raise ValueError('immutable primary evidence index/artifact disagreement')
    seen = set()
    for item in index['artifacts']:
        key = (item['head'], item['run'])
        if (not isinstance(item['head'], str) or not re.fullmatch(HEX, item['head']) or
                not isinstance(item['run'], str) or '..' in item['run'] or
                not re.fullmatch(TOKEN, item['run']) or key in seen):
            raise ValueError('immutable primary evidence index/artifact disagreement')
        seen.add(key)
    rows = [row for row in index['artifacts'] if row['head'] == head and row['run'] == run]
    if len(rows) != 1:
        raise ValueError('immutable primary evidence reference missing')
    row = rows[0]
    base = Path('evidence') / pr / head / run
    try:
        transcript = _read(root, base / 'transcript.md', 32 * 1024 * 1024, read)
        raw_identity = _read(root, base / 'identity.json', 4096, read)
    except FileNotFoundError as exc:
        raise ValueError('immutable primary evidence pair incomplete') from exc
    identity = _json(raw_identity)
    if (not Draft7Validator(IDENTITY_SCHEMA).is_valid(identity) or type(identity.get('version')) is not int or
            type(identity.get('pr')) is not int or identity != _identity(pr, head, run, transcript) or
            row['transcript_sha256'] != _hash(transcript) or row['identity_sha256'] != _hash(raw_identity)):
        raise ValueError('immutable primary evidence index/artifact disagreement')
    reference = _reference(pr, head, run, transcript, raw_identity)
    if not Draft7Validator(REFERENCE_SCHEMA).is_valid(reference):
        raise ValueError('immutable primary evidence index/artifact disagreement')
    return dict(pr=int(pr), head=head, run=run, transcript=transcript, identity=identity, reference=reference)


def project_legacy(state, pr, head, run):
    result = resolve(state, pr, head, run)
    path = Path(state) / f'evidence-{pr}.md'
    sidecar = Path(str(path) + '.identity.json')
    _save(path, result['transcript'])
    _save(sidecar, json.dumps(result['identity'], sort_keys=True, separators=(',', ':')).encode())
    return path
