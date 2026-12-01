"""Validate and recover the durable standing lesson publication journal.

# LIBRARY_ADMISSION: journal recovery I/O and locking | Python@3.12 stdlib |
# pathlib.Path, os.open, os.replace, fcntl.flock, tempfile.mkstemp, os.fsync |
# Python 3.12 Library Reference pathlib/os/fcntl/tempfile, checked 2026-11-24 |
# sup/lessons/recovery.py
# LIBRARY_ADMISSION: journal parsing and identity | Python@3.12 stdlib + lesson_index |
# json.loads(object_pairs_hook), hashlib.sha256, json.dumps(sort_keys=True) |
# Python 3.12 Library Reference json/hashlib and sup/lesson_index.py,
# checked 2026-11-24 | sup/lessons/recovery.py
"""

import argparse
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile


class JournalRefusal(ValueError):
    """A retained journal cannot safely be completed."""


INSTALLER_INTENT = object()
INVALID_TRANSACTION = 'invalid lesson transaction; retain intent and reconcile'


def _load(path):
    from lesson_index import unique_object
    return json.loads(Path(path).read_bytes().decode('utf-8'), object_pairs_hook=unique_object)


def _identity(record):
    payload = {key: value for key, value in record.items() if key != 'id'}
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def _sync(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publish(path, data, mode=0o600):
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix='.lesson-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync(path.parent)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _installer_intent(record):
    return (
        isinstance(record, dict)
        and set(record) == {'operation', 'manifest_sha256'}
        and record.get('operation') == 'ap3-sync'
        and isinstance(record.get('manifest_sha256'), str)
        and re.fullmatch('[0-9a-f]{64}', record['manifest_sha256']) is not None
    )


def _transaction(path):
    path = Path(path)
    pending = path.parent / '.standing-lessons.pending'
    if pending.is_symlink():
        raise JournalRefusal(INVALID_TRANSACTION)
    if not pending.exists():
        return None
    try:
        record = _load(pending)
    except (OSError, UnicodeError, ValueError, RecursionError, ModuleNotFoundError) as error:
        raise JournalRefusal(INVALID_TRANSACTION) from error
    if _installer_intent(record):
        return INSTALLER_INTENT
    return record


def _shape(record):
    if not isinstance(record, dict):
        raise JournalRefusal(INVALID_TRANSACTION)
    version = record.get('version')
    base = {'version', 'id', 'text', 'number', 'before', 'after', 'mode', 'date'}
    extra = {'operation', 'index_before', 'index_after', 'index_mode', 'author', 'reviewer'}
    auxiliary = {'aux_before', 'aux_after', 'aux_modes'}
    expected = base if version == 2 else base | extra | (auxiliary if version == 4 else set())
    if version not in (2, 3, 4) or set(record) != expected:
        raise JournalRefusal(INVALID_TRANSACTION)
    if any(not isinstance(record.get(key), str) for key in ('text', 'before', 'after', 'id')):
        raise JournalRefusal(INVALID_TRANSACTION)
    if record['id'] != _identity(record):
        raise JournalRefusal(INVALID_TRANSACTION)
    return version


def _prepare(record, source):
    from lesson_index import (
        FILES,
        appended_index,
        load_json,
        metadata_review_hash,
        validate_generation,
        validate_index_update,
    )
    from lesson_inventory import encoded_lesson, inventory

    def lesson_count(text):
        rows = inventory(text)
        return rows[-1][0] if rows else 0

    source = Path(source)
    version = _shape(record)
    before = record['before']
    number = record['number']
    mode = record['mode']
    operation = record.get('operation', 'append')
    if operation not in ('append', 'update'):
        raise JournalRefusal(INVALID_TRANSACTION)
    if (type(number) is not int or number != lesson_count(before) + (operation == 'append') or
            type(mode) is not int or mode not in (0o600, 0o640, 0o644, 0o660, 0o664) or
            mode != stat.S_IMODE(source.stat().st_mode)):
        raise JournalRefusal('invalid lesson number/mode; retain intent and reconcile')
    stamp = record.get('date')
    try:
        from datetime import date
        if not isinstance(stamp, str) or date.fromisoformat(stamp).isoformat() != stamp:
            raise ValueError('invalid date')
    except (TypeError, ValueError) as error:
        raise JournalRefusal(INVALID_TRANSACTION) from error
    expected = before
    if operation == 'append':
        expected = before + '\n' + str(number) + '. ' + encoded_lesson(record['text']) + ' (' + stamp + ')\n'
    if record['after'] != expected or lesson_count(expected) != number:
        raise JournalRefusal('lesson transaction is not the exact append-only transformation')
    index_path = source.parent / FILES[0]
    if version == 2:
        old_index = load_json(index_path)
        try:
            validate_generation(before, old_index, *(load_json(source.parent / name) for name in FILES[1:]))
        except ValueError:
            validate_generation(expected, old_index, *(load_json(source.parent / name) for name in FILES[1:]))
            old_index = appended_index(expected, old_index, before)
        record = dict(
            record,
            version=3,
            operation='append',
            index_before=old_index,
            index_after=appended_index(before, old_index, expected),
            index_mode=stat.S_IMODE(index_path.stat().st_mode),
            author='',
            reviewer='',
        )
        record['id'] = _identity(record)
    old_aux = record.get('aux_before')
    if old_aux is None:
        old_aux = [load_json(source.parent / name) for name in FILES[1:]]
    new_aux = record.get('aux_after', old_aux)
    if version == 4:
        modes = record.get('aux_modes')
        if (operation != 'update' or not isinstance(old_aux, list) or not isinstance(new_aux, list) or
                len(old_aux) != 2 or len(new_aux) != 2 or not isinstance(modes, list) or len(modes) != 2):
            raise JournalRefusal(INVALID_TRANSACTION)
        for name, old, new, item_mode in zip(FILES[1:], old_aux, new_aux, modes):
            path = source.parent / name
            if (type(item_mode) is not int or item_mode not in (0o600, 0o640, 0o644, 0o660, 0o664) or
                    item_mode != stat.S_IMODE(path.stat().st_mode) or load_json(path) not in (old, new)):
                raise JournalRefusal('core/routing changed outside pending transaction')
    validate_generation(before, record.get('index_before'), *old_aux)
    validate_generation(expected, record.get('index_after'), *new_aux)
    if operation == 'append':
        if record['index_after'] != appended_index(before, record['index_before'], expected):
            raise JournalRefusal('append changed lesson metadata')
    else:
        if record['text'] or not isinstance(record['author'], str) or not isinstance(record['reviewer'], str):
            raise JournalRefusal(INVALID_TRANSACTION)
        validate_index_update(record['index_before'], record['index_after'], record['author'], record['reviewer'])
        for old, new, key in zip(old_aux, new_aux, ('rules', 'routes')):
            if old['schema_version'] > new['schema_version']:
                raise JournalRefusal('lesson metadata schema downgrade refused')
            previous = {item['id']: item for item in old[key]}
            for item in new[key]:
                if item != previous.get(item['id']):
                    review = item['review']
                    if review['author'] != record['author'] or review['reviewer'] != record['reviewer']:
                        raise JournalRefusal('core/route review must match writer identities')
                    if key == 'rules' and review['source_sha256'] != metadata_review_hash(
                            item, {row['id']: row for row in record['index_after']['lessons']}):
                        raise JournalRefusal('changed core requires current source-bound review')
    if (type(record.get('index_mode')) is not int or
            record['index_mode'] not in (0o600, 0o640, 0o644, 0o660, 0o664) or
            record['index_mode'] != stat.S_IMODE(index_path.stat().st_mode)):
        raise JournalRefusal('invalid lesson index mode')
    current = source.read_text(encoding='utf-8')
    if current not in (before, record['after']):
        raise JournalRefusal('lesson changed outside pending transaction; retain intent and reconcile')
    if load_json(index_path) not in (record['index_before'], record['index_after']):
        raise JournalRefusal('index changed outside pending transaction; retain intent and reconcile')
    return record, expected, old_aux, new_aux


def validate_pending_locked(rules):
    """Read and validate a pending writer journal without publishing anything."""
    rules = Path(rules)
    source = rules / 'standing-lessons.md'
    transaction = _transaction(source)
    if transaction is None or transaction is INSTALLER_INTENT:
        return transaction
    try:
        _prepare(transaction, source)
    except (OSError, UnicodeError, ValueError, RecursionError, KeyError, TypeError,
            IndexError, AttributeError) as error:
        if isinstance(error, JournalRefusal):
            raise
        raise JournalRefusal(INVALID_TRANSACTION) from error
    return True


def _recover_locked(rules, queue):
    from lesson_index import FILES, load_json, validate_generation
    rules = Path(rules)
    source = rules / 'standing-lessons.md'
    pending = rules / '.standing-lessons.pending'
    transaction = _transaction(source)
    if transaction is None or transaction is INSTALLER_INTENT:
        return transaction
    try:
        record, expected, old_aux, new_aux = _prepare(transaction, source)
        index_path = rules / FILES[0]
        if source.read_text(encoding='utf-8') != record['after']:
            _publish(source, record['after'], record['mode'])
        if load_json(index_path) != record['index_after']:
            _publish(index_path, json.dumps(record['index_after'], ensure_ascii=False, indent=2) + '\n',
                     record['index_mode'])
        if record['version'] == 4:
            for name, value, mode in zip(FILES[1:], new_aux, record['aux_modes']):
                path = rules / name
                if load_json(path) != value:
                    _publish(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n', mode)
        validate_generation(source.read_text(encoding='utf-8'), load_json(index_path),
                            *(load_json(rules / name) for name in FILES[1:]))
        if record.get('operation', 'append') == 'update':
            audit = rules / ('.standing-lessons.update-' + record['id'] + '.json')
            _publish(audit, json.dumps(record, sort_keys=True))
        text_hash = hashlib.sha256(record['text'].encode()).hexdigest()
        operation = record.get('operation', 'append')
        name = 'lesson-' + (text_hash if operation == 'append' else record['id']) + '-' + str(record['number']) + '.cmd'
        target = Path(queue) / name
        if target.is_symlink():
            raise JournalRefusal('symlinked sync destination')
        if not target.is_file() or target.read_text(encoding='utf-8') != 'ap3-sync\n':
            _publish(target, 'ap3-sync\n')
        pending.unlink()
        _sync(rules)
        return True
    except (OSError, UnicodeError, ValueError, RecursionError, KeyError, TypeError,
            IndexError, AttributeError) as error:
        if isinstance(error, JournalRefusal):
            raise
        raise JournalRefusal(INVALID_TRANSACTION) from error


def recover_pending_locked(rules, queue):
    """Finish a validated transaction when the caller already holds LOCK_EX."""
    return _recover_locked(rules, queue)


def recover_pending(rules, queue, lock_path=None):
    """Try pack-time recovery without waiting behind an active lesson writer."""
    rules = Path(rules)
    if lock_path is None:
        lock_path = rules / 'standing-lessons.md.lock'
    descriptor = os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise JournalRefusal('non-regular lesson lock target')
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EAGAIN):
                return False
            raise
        return _recover_locked(rules, queue)
    finally:
        os.close(descriptor)


def main(argv=None):
    import sys
    args = sys.argv[1:] if argv is None else argv
    positional_count = len([arg for arg in args if not arg.startswith('-')])
    if positional_count != 2 or args.count('--nonblocking') > 1:
        raise SystemExit('usage: recovery.py <rules> <queue>')
    parser = argparse.ArgumentParser(
        prog='recovery.py',
        usage='recovery.py <rules> <queue>',
        description='Try journal recovery without waiting for an active writer.',
        add_help=False,
    )
    parser.add_argument('--nonblocking', action='store_true', help='defer when the lesson lock is busy')
    parser.add_argument('rules')
    parser.add_argument('queue')
    parsed = parser.parse_args(args)
    nonblocking = parsed.nonblocking
    positional = [parsed.rules, parsed.queue]
    try:
        if nonblocking:
            try:
                lock_path = (Path(positional[0]) / 'standing-lessons.md.lock').resolve(strict=True)
                result = recover_pending(*positional, lock_path=lock_path)
            except FileNotFoundError as error:
                raise JournalRefusal(INVALID_TRANSACTION) from error
        else:
            result = _recover_locked(*positional)
        if result is INSTALLER_INTENT:
            raise JournalRefusal(INVALID_TRANSACTION)
        if result is True:
            print('lesson publication recovered; ap3-sync queued')
        return 0
    except JournalRefusal as error:
        print('REFUSE: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
