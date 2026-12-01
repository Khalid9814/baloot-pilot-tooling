"""Immutable, indexed primary evidence publication and resolution."""
# LIBRARY_ADMISSION: index serialization and consistent snapshot | sqlite3 stdlib Python 3.12 |
#     sqlite3.connect, Connection.backup, Connection.execute, fetchall, fetchone, in_transaction, close |
#     PRAGMA integrity_check | Python 3.12 Library Reference sqlite3, checked 2026-11-28 |
#     sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: shared lock | in-repo pr_lifecycle |
#   claim_mutex(state), held-lock boundary | sup/pr_lifecycle.py origin/main 5b051c5 |
#   source checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: durable evidence directory chain | in-repo pr_lifecycle |
#   ensure_durable_directory(state, tuple_directory) | sup/pr_lifecycle.py source checked 2026-11-26 |
#   sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: object validation | jsonschema 4.10.3 |
#   Draft202012Validator.validate | pinned CI docs checked 2026-11-27 |
#     sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: JSON parsing and serialization | json stdlib Python 3.12 |
#   object_pairs_hook, parse_constant, dumps |
#   Python 3.12 Library Reference json checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: token grammar | re stdlib Python 3.12 | fullmatch |
#   Python 3.12 Library Reference re checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: path derivation | pathlib stdlib Python 3.12 | Path, relative_to, parts |
#   Python 3.12 Library Reference pathlib checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: component and bounded leaf safety | os/stat stdlib Python 3.12 |
#   lstat, open flags, fstat, S_ISREG, read |
#   Python 3.12 Library Reference os/stat checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: staged durable writes | tempfile/os stdlib Python 3.12 |
#   mkstemp, replace, fsync |
#   Python 3.12 Library Reference tempfile/os checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
# LIBRARY_ADMISSION: hashing and response encoding | hashlib/base64 stdlib Python 3.12 |
#   sha256, b64encode |
#   Python 3.12 Library Reference hashlib/base64 checked 2026-11-26 | sup/primary_evidence_parts/evidence.py
import base64
import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import nullcontext
from pathlib import Path

import jsonschema

from pr_lifecycle import claim_mutex, ensure_durable_directory


TRANSCRIPT_LIMIT = 32 * 1024 * 1024
IDENTITY_SCHEMA = {
    'type': 'object', 'required': ['version', 'pr', 'head', 'run', 'transcript_sha256'],
    'additionalProperties': False,
    'properties': {
        'version': {'const': 1}, 'pr': {'type': 'integer', 'minimum': 1},
        'head': {'type': 'string', 'pattern': '^[0-9a-f]{40}$'},
        'run': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'},
        'transcript_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
    },
}
REFERENCE_SCHEMA = {
    'type': 'object',
    'required': ['schema', 'pr', 'head', 'run', 'transcript_path', 'identity_path',
                 'transcript_sha256', 'identity_sha256'],
    'additionalProperties': False,
    'properties': {
        'schema': {'const': 'baloot-primary-evidence-reference/v1'},
        'pr': {'type': 'integer', 'minimum': 1},
        'head': {'type': 'string', 'pattern': '^[0-9a-f]{40}$'},
        'run': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'},
        'transcript_path': {
            'type': 'string',
            'pattern': '^evidence/[1-9][0-9]*/[0-9a-f]{40}/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/transcript[.]md$',
        },
        'identity_path': {
            'type': 'string',
            'pattern': '^evidence/[1-9][0-9]*/[0-9a-f]{40}/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/identity[.]json$',
        },
        'transcript_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'identity_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
    },
}
ROW_SCHEMA = {
    'type': 'object',
    'required': ['pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'],
    'additionalProperties': False,
    'properties': {
        'pr': {'type': 'integer', 'minimum': 1},
        'head': {'type': 'string', 'pattern': '^[0-9a-f]{40}$'},
        'run': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'},
        'transcript_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'identity_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
    },
}


def _refuse(message):
    raise ValueError(message)


def _tokens(pr, head, run):
    # jsonschema treats 17.0 as an integer; the API requires a real int.
    if type(pr) is not int or pr <= 0:
        _refuse('invalid PR')
    if not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40}', head):
        _refuse('invalid head')
    if (not isinstance(run, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', run)
            or '..' in run):
        _refuse('invalid run')


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _refuse('duplicate JSON key')
        result[key] = value
    return result


def _json(raw):
    return json.loads(raw, object_pairs_hook=_pairs,
                      parse_constant=lambda value: _refuse('non-finite JSON value'))


def _safe_tree(state, target):
    state = Path(state)
    target = Path(target)
    try:
        relative = target.relative_to(state)
    except ValueError as error:
        raise ValueError('evidence path escaped state') from error
    current = state
    try:
        state_info = os.lstat(state)
    except FileNotFoundError:
        state_info = None
    if state_info and stat.S_ISLNK(state_info.st_mode):
        _refuse('evidence symlink refused')
    for part in ('', *relative.parts):
        if part:
            current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            _refuse('evidence symlink refused')
        if current != target and not stat.S_ISDIR(info.st_mode):
            _refuse('evidence component is not a directory')


def _read(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            _refuse('evidence leaf is not regular')
        chunks = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
        if len(raw) > limit:
            _refuse('evidence leaf oversized')
        return raw
    finally:
        os.close(fd)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _validated_rows(connection):
    try:
        schema = connection.execute('PRAGMA table_info(evidence)').fetchall()
        expected = [
            ('pr', 'INTEGER', 1, 0),
            ('head', 'TEXT', 1, 0),
            ('run', 'TEXT', 1, 0),
            ('transcript_sha256', 'TEXT', 1, 0),
            ('identity_sha256', 'TEXT', 1, 0),
        ]
        if [(row[1], row[2], row[3], row[5]) for row in schema] != expected:
            raise ValueError('invalid evidence index row')
        if connection.execute('PRAGMA user_version').fetchone() != (0,):
            raise ValueError('invalid evidence index row')
        unique = connection.execute('PRAGMA index_list(evidence)').fetchall()
        keys = [
            connection.execute(
                'PRAGMA index_info("%s")' % row[1].replace('"', '""')
            ).fetchall()
            for row in unique if row[2]
        ]
        if not any([column[2] for column in index] == ['pr', 'head', 'run'] for index in keys):
            raise ValueError('invalid evidence index row')
        rows = connection.execute(
            'SELECT pr, head, run, transcript_sha256, identity_sha256 FROM evidence'
        ).fetchall()
    except Exception as error:
        raise ValueError('invalid evidence index row') from error
    records = [dict(zip(('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), row))
               for row in rows]
    try:
        for record in records:
            jsonschema.Draft202012Validator(ROW_SCHEMA).validate(record)
    except jsonschema.ValidationError as error:
        raise ValueError('invalid evidence index row') from error
    return sorted(records, key=lambda row: (row['pr'], row['head'], row['run']))


def canonical_index_digest(rows):
    from .index import canonical_digest
    return canonical_digest(rows)


def tuple_digests(rows):
    result = {}
    for row in rows:
        base = 'evidence/%s/%s/%s/' % (row['pr'], row['head'], row['run'])
        result[base + 'transcript.md'] = row['transcript_sha256']
        result[base + 'identity.json'] = row['identity_sha256']
    return result


def tuple_records(rows):
    result = {}
    for row in rows:
        base = 'evidence/%s/%s/%s/' % (row['pr'], row['head'], row['run'])
        result[base + 'transcript.md'] = row
        result[base + 'identity.json'] = row
    return result


def validate_tuple_member(name, raw, row):
    parts = Path(name).parts
    if len(parts) != 5 or parts[0] != 'evidence':
        _refuse('invalid evidence index row')
    pr = int(parts[1])
    head, run, leaf = parts[2:]
    _tokens(pr, head, run)
    if leaf == 'transcript.md':
        if not raw.strip() or len(raw) > TRANSCRIPT_LIMIT:
            _refuse('invalid evidence index row')
        return
    if leaf != 'identity.json':
        _refuse('invalid evidence index row')
    try:
        identity = _json(raw)
        jsonschema.Draft202012Validator(IDENTITY_SCHEMA).validate(identity)
    except (ValueError, jsonschema.ValidationError) as error:
        raise ValueError('invalid evidence index row') from error
    expected = {
        'version': 1,
        'pr': pr,
        'head': head,
        'run': run,
        'transcript_sha256': row['transcript_sha256'],
    }
    if identity != expected:
        _refuse('invalid evidence index row')


def transferred_rows(raw, directory):
    import sqlite3
    fd, name = tempfile.mkstemp(prefix='.transfer-index-', dir=directory)
    os.close(fd)
    try:
        Path(name).write_bytes(raw)
        connection = sqlite3.connect(name)
        try:
            if connection.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                _refuse('invalid evidence index snapshot')
            return _validated_rows(connection)
        finally:
            connection.close()
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('invalid evidence index snapshot') from error
    finally:
        os.unlink(name)


def member_digest(name, raw, directory):
    if name != 'evidence/index.sqlite3':
        return _digest(raw)
    return canonical_index_digest(transferred_rows(raw, directory))


def project_index(raw, pr, directory):
    import sqlite3
    rows=transferred_rows(raw,directory)
    selected=[row for row in rows if row['pr']==int(pr)]
    fd,name=tempfile.mkstemp(prefix='.project-index-',dir=directory)
    os.close(fd)
    try:
        connection=sqlite3.connect(name)
        try:
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
            )
            connection.executemany(
                'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                [tuple(row[key] for key in ('pr','head','run','transcript_sha256','identity_sha256'))
                 for row in selected],
            )
            connection.commit()
            projected=Path(name).read_bytes()
        finally:
            connection.close()
        return projected,canonical_index_digest(selected)
    finally:
        os.unlink(name)


def prepare_index_transfer(row, directory):
    raw = base64.b64decode(row['data'], validate=True)
    rows = transferred_rows(raw, directory)
    if canonical_index_digest(rows) != row['sha256']:
        raise ValueError('state content hash differs: evidence/index.sqlite3')
    return raw, tuple_digests(rows), tuple_records(rows)


def merged_index_payload(local, incoming, directory):
    if not Path(local).exists():
        return incoming
    fd, incoming_path = tempfile.mkstemp(prefix='.incoming-index-', dir=directory)
    os.close(fd)
    fd, merged_path = tempfile.mkstemp(prefix='.merged-index-', dir=directory)
    os.close(fd)
    try:
        Path(incoming_path).write_bytes(incoming)
        merge_scoped_rows(local, incoming_path, merged_path)
        return Path(merged_path).read_bytes()
    finally:
        os.unlink(incoming_path)
        os.unlink(merged_path)


def snapshot_transfer(state, claim_locked=False):
    fd, name = tempfile.mkstemp(prefix='.index-snapshot-', dir=state)
    os.close(fd)
    try:
        raw, rows = snapshot_index(state, Path(name), claim_locked=claim_locked)
        return raw, rows, canonical_index_digest(rows), tuple_digests(rows), tuple_records(rows)
    finally:
        os.unlink(name)


def snapshot_index(state, destination, *, claim_locked=False):
    import sqlite3
    state = Path(state)
    source = state / 'evidence' / 'index.sqlite3'
    journal = source.with_name(source.name + '-journal')
    if source.is_symlink():
        _refuse('invalid evidence index snapshot')
    if claim_locked and (journal.exists() or journal.is_symlink()):
        _refuse('immutable primary evidence snapshot has hot journal')
    source_db = None
    target_db = None
    try:
        source_db = sqlite3.connect(f'file:{source}?mode=ro', uri=True)
        target_db = sqlite3.connect(destination)
        source_db.backup(target_db)
        if target_db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            _refuse('invalid evidence index snapshot')
        rows = _validated_rows(target_db)
        return destination.read_bytes(), rows
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('invalid evidence index snapshot') from error
    finally:
        if target_db is not None:
            target_db.close()
        if source_db is not None:
            source_db.close()


def merge_scoped_rows(local, incoming, destination=None):
    import sqlite3
    source = sqlite3.connect(incoming)
    target_path = destination or local
    target = sqlite3.connect(target_path)
    try:
        if destination:
            local_db = sqlite3.connect(f'file:{local}?mode=ro', uri=True)
            try:
                local_db.backup(target)
            finally:
                local_db.close()
        rows = _validated_rows(source)
        _validated_rows(target)
        target.execute('BEGIN IMMEDIATE')
        for row in rows:
            identity = (row['pr'], row['head'], row['run'])
            existing = target.execute(
                'SELECT transcript_sha256, identity_sha256 FROM evidence WHERE pr=? AND head=? AND run=?',
                identity,
            ).fetchone()
            digests = (row['transcript_sha256'], row['identity_sha256'])
            if existing and existing != digests:
                _refuse('conflicting indexed evidence identity')
            target.execute('INSERT OR IGNORE INTO evidence VALUES (?, ?, ?, ?, ?)',
                           (*identity, *digests))
        target.execute('COMMIT')
    except BaseException:
        if target.in_transaction:
            target.execute('ROLLBACK')
        raise
    finally:
        source.close()
        target.close()


def _stage(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staged = tempfile.mkstemp(prefix='.evidence-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staged, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


def _ensure_file(state, path, expected):
    _safe_tree(state, path)
    try:
        existing = _read(path, max(len(expected), TRANSCRIPT_LIMIT))
    except FileNotFoundError:
        _stage(path, expected)
        return
    if existing != expected:
        _refuse('published evidence conflict')


def _connect(state):
    import sqlite3

    root = Path(state) / 'evidence'
    _safe_tree(state, root)
    root.mkdir(parents=True, exist_ok=True)
    _safe_tree(state, root)
    database = root / 'index.sqlite3'
    _safe_tree(state, database)
    connection = sqlite3.connect(database, timeout=30, isolation_level=None)
    connection.execute('PRAGMA journal_mode=DELETE')
    connection.execute('''CREATE TABLE IF NOT EXISTS evidence (
        pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL,
        transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL,
        UNIQUE(pr, head, run))''')
    return connection


def _reference(pr, head, run, transcript_digest, identity_digest):
    return {
        'schema': 'baloot-primary-evidence-reference/v1', 'pr': pr, 'head': head, 'run': run,
        'transcript_path': f'evidence/{pr}/{head}/{run}/transcript.md',
        'identity_path': f'evidence/{pr}/{head}/{run}/identity.json',
        'transcript_sha256': transcript_digest, 'identity_sha256': identity_digest,
    }


def publish(state, pr, head, run, transcript, *, claim_locked=False):
    """Publish an immutable tuple and its database row."""
    _tokens(pr, head, run)
    if not isinstance(transcript, bytes) or not transcript.strip():
        _refuse('nonempty transcript required')
    if len(transcript) > TRANSCRIPT_LIMIT:
        _refuse('transcript oversized')
    state = Path(state)
    _safe_tree(state, state / 'evidence' / str(pr) / head / run)
    _safe_tree(state, state / 'evidence' / 'index.sqlite3')
    lock = nullcontext() if claim_locked else claim_mutex(state)
    with lock:
        connection = _connect(state)
        try:
            connection.execute('BEGIN IMMEDIATE')
            rows = connection.execute(
                'SELECT pr, head, run, transcript_sha256, identity_sha256 FROM evidence WHERE pr=?',
                (pr,),
            ).fetchall()
            for row in rows:
                jsonschema.Draft202012Validator(ROW_SCHEMA).validate(dict(zip(
                    ('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), row)))
            transcript_digest = _digest(transcript)
            identity = {'version': 1, 'pr': pr, 'head': head, 'run': run,
                        'transcript_sha256': transcript_digest}
            jsonschema.Draft202012Validator(IDENTITY_SCHEMA).validate(identity)
            identity_bytes = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
            identity_digest = _digest(identity_bytes)
            existing = connection.execute(
                'SELECT transcript_sha256, identity_sha256 FROM evidence WHERE pr=? AND head=? AND run=?',
                (pr, head, run),
            ).fetchone()
            if existing and existing != (transcript_digest, identity_digest):
                _refuse('published evidence conflict')
            if not existing and len(rows) >= 100:
                _refuse('evidence tuple limit reached')
            directory = state / 'evidence' / str(pr) / head / run
            transcript_path = directory / 'transcript.md'
            identity_path = directory / 'identity.json'
            _safe_tree(state, directory)
            ensure_durable_directory(state, directory)
            _ensure_file(state, transcript_path, transcript)
            _ensure_file(state, identity_path, identity_bytes)
            if not existing:
                connection.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                                   (pr, head, run, transcript_digest, identity_digest))
            reference = _reference(pr, head, run, transcript_digest, identity_digest)
            jsonschema.Draft202012Validator(REFERENCE_SCHEMA).validate(reference)
            connection.execute('COMMIT')
            return reference
        except BaseException:
            if connection.in_transaction:
                connection.execute('ROLLBACK')
            raise
        finally:
            connection.close()


def resolve(state, pr, head, run):
    """Resolve an exact indexed tuple and return validated reference and bytes."""
    _tokens(pr, head, run)
    state = Path(state)
    connection = _connect(state)
    try:
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute(
            'SELECT pr, head, run, transcript_sha256, identity_sha256 FROM evidence WHERE pr=? AND head=? AND run=?',
            (pr, head, run),
        ).fetchone()
        if row is None:
            _refuse('indexed evidence missing')
        record = dict(zip(('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), row))
        jsonschema.Draft202012Validator(ROW_SCHEMA).validate(record)
        transcript_path = state / 'evidence' / str(pr) / head / run / 'transcript.md'
        identity_path = state / 'evidence' / str(pr) / head / run / 'identity.json'
        _safe_tree(state, transcript_path)
        _safe_tree(state, identity_path)
        try:
            transcript = _read(transcript_path, TRANSCRIPT_LIMIT)
            identity_bytes = _read(identity_path, 4096)
        except FileNotFoundError as error:
            raise ValueError('indexed evidence tuple incomplete or stale') from error
        identity = _json(identity_bytes)
        jsonschema.Draft202012Validator(IDENTITY_SCHEMA).validate(identity)
        if (identity != {'version': 1, 'pr': pr, 'head': head, 'run': run,
                         'transcript_sha256': record['transcript_sha256']} or
                _digest(transcript) != record['transcript_sha256'] or
                _digest(identity_bytes) != record['identity_sha256']):
            _refuse('indexed evidence tuple incomplete or stale')
        reference = _reference(pr, head, run, record['transcript_sha256'], record['identity_sha256'])
        jsonschema.Draft202012Validator(REFERENCE_SCHEMA).validate(reference)
        connection.execute('COMMIT')
        return {'reference': reference, 'transcript_b64': base64.b64encode(transcript).decode('ascii')}
    except BaseException:
        if connection.in_transaction:
            connection.execute('ROLLBACK')
        raise
    finally:
        connection.close()
