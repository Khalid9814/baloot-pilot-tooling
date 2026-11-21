"""Bounded capture and removal of a reserved remedy's deferral record."""
import errno
import json
import math
import os
import stat
import re
import sys


MAX_BYTES = 65536
_HASH = re.compile(r'[0-9a-f]{64}\Z')
_WAIT_KEYS = {
    'version', 'status', 'owner', 'slice_id', 'request', 'reason', 'packet',
    'request_sha256', 'effective_slice_sha256', 'packet_sha256',
    'packet_binding_problem', 'binding', 'completion_criteria', 'next_state',
    'wait_id',
}


def capture_wait_receipt(path):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('wait receipt refuses symlink') from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('wait receipt is not a regular file')
        chunks, remaining = [], MAX_BYTES + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise ValueError('wait receipt exceeds 65536 bytes')
    return raw


def _json_value(value):
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError('wait receipt schema invalid')
        return
    if type(value) is list:
        for item in value:
            _json_value(item)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError('wait receipt schema invalid')
            _json_value(item)
        return
    raise ValueError('wait receipt schema invalid')


def _wait_schema(row):
    if type(row) is not dict or set(row) != _WAIT_KEYS:
        raise ValueError('wait receipt schema invalid')
    strings = ('status', 'owner', 'slice_id', 'request', 'reason',
               'request_sha256', 'effective_slice_sha256', 'completion_criteria',
               'next_state', 'wait_id')
    if type(row['version']) is not int or row['version'] != 2:
        raise ValueError('wait receipt schema invalid')
    if any(type(row[key]) is not str for key in strings):
        raise ValueError('wait receipt schema invalid')
    if any(not _HASH.fullmatch(row[key]) for key in
           ('request_sha256', 'effective_slice_sha256', 'wait_id')):
        raise ValueError('wait receipt schema invalid')
    for key in ('packet', 'packet_sha256', 'packet_binding_problem'):
        if row[key] is not None and type(row[key]) is not str:
            raise ValueError('wait receipt schema invalid')
    if row['packet_sha256'] is not None and not _HASH.fullmatch(row['packet_sha256']):
        raise ValueError('wait receipt schema invalid')
    binding = row['binding']
    if binding is not None:
        if type(binding) is not dict:
            raise ValueError('wait receipt schema invalid')
        keys = set(binding)
        if keys == {'input_sha256', 'base', 'scope_sha256', 'status', 'rc'}:
            if (any(type(binding[k]) is not str for k in
                    ('input_sha256', 'base', 'scope_sha256')) or
                    binding['status'] is not None and type(binding['status']) is not str or
                    binding['rc'] is not None and type(binding['rc']) is not int):
                raise ValueError('wait receipt schema invalid')
        elif keys == {'slice', 'request', 'packet', 'scope', 'base', 'evidence',
                      'tooling', 'agreement_signature'}:
            if (type(binding['slice']) is not dict or type(binding['scope']) is not dict or
                    type(binding['tooling']) is not dict or
                    binding['evidence'] is not None and type(binding['evidence']) is not dict or
                    type(binding['request']) is not str or type(binding['base']) is not str or
                    binding['packet'] is not None and type(binding['packet']) is not str or
                    binding['agreement_signature'] is not None and
                    type(binding['agreement_signature']) is not str):
                raise ValueError('wait receipt schema invalid')
        else:
            raise ValueError('wait receipt schema invalid')
    try:
        _json_value(row)
    except RecursionError as exc:
        raise ValueError('wait receipt schema invalid') from exc


def read_wait_receipt(path):
    raw = capture_wait_receipt(path)
    if raw is None:
        return None
    old_limit = sys.getrecursionlimit()
    try:
        if old_limit < 10000:
            sys.setrecursionlimit(10000)
        row = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('invalid wait receipt JSON') from exc
    finally:
        if old_limit < 10000:
            sys.setrecursionlimit(old_limit)
    _wait_schema(row)
    return row


def wait_matches(path, expected):
    try:
        row = read_wait_receipt(path)
    except ValueError:
        return False
    return row is not None and row == expected


def clear_deferral(path, key, writer):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('deferred registry refuses symlink') from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('deferred registry is not a regular file')
        chunks = []
        remaining = MAX_BYTES + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise ValueError('deferred registry exceeds 65536 bytes')
    try:
        deferred = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('invalid deferred registry JSON') from exc
    if not isinstance(deferred, dict):
        raise ValueError('invalid deferred registry: expected object')
    deferred.pop(key, None)
    writer(path, deferred)
