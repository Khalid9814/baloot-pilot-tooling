"""Exact PR claim-directory retirement after durable Task publisher drain.

Caller owns the central claim mutex throughout capture/retire. This module
never infers publisher death, acquires chooser/run locks, or removes unknown
claim files. Partial deletion belongs only to its durable event-specific intent.
"""
import hashlib
import json
import math
import os
import re
import stat

from repair_lifecycle.records import digest
from . import records

FILES = frozenset({'holder', 'generation', 'identity.json', 'purpose',
                   'repair-protocol.json', 'task-protocol.json'})
LIMIT = 65536


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _read(fd, name):
    try:
        member = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except OSError as error:
        raise ValueError('claim-retirement-member-unreadable: ' + name) from error
    try:
        before = os.fstat(member)
        _require(stat.S_ISREG(before.st_mode) and before.st_size <= LIMIT,
                 'claim-retirement-unsafe-member: ' + name)
        chunks = []; size = 0
        while True:
            chunk = os.read(member, min(8192, LIMIT + 1 - size))
            if not chunk:
                break
            chunks.append(chunk); size += len(chunk)
            _require(size <= LIMIT, 'claim-retirement-member-too-large: ' + name)
        after = os.fstat(member)
        _require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                 (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                 'claim-retirement-member-changed: ' + name)
        raw = b''.join(chunks)
        return dict(sha256=hashlib.sha256(raw).hexdigest(), hex=raw.hex())
    finally:
        os.close(member)


def _opened(state, pr):
    path = records.member(state, f'claimlock-{pr}')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return path, None
    except OSError as error:
        raise ValueError('claim-retirement-directory-unreadable') from error
    return path, fd


def _directory(fd):
    info = os.fstat(fd)
    _require(stat.S_ISDIR(info.st_mode), 'claim-retirement-directory-unsafe')
    return dict(device=info.st_dev, inode=info.st_ino)


def _entries(fd):
    names = set(os.listdir(fd))
    _require(names <= FILES, 'claim-retirement-unknown-files-held: ' + ', '.join(sorted(names - FILES)))
    return {name: _read(fd, name) for name in sorted(names)}


def _drain(row, drain):
    _require(isinstance(drain, dict) and drain.get('schema') == 'task-publisher-drain/v1' and
             drain.get('task_code') == row['task_code'] and drain.get('generation') == row['generation'] and
             drain.get('packet_sha256') == records.packet(row) and isinstance(drain.get('receipts'), list) and
             isinstance(drain.get('registry_sha256'), str) and
             re.fullmatch('[0-9a-f]{64}', drain['registry_sha256']), 'claim-retirement-publisher-drain-required')


def _claim_binding(before, task):
    from repair_lifecycle.records import REPAIR_PROTOCOL
    files = before['files']
    holder = bytes.fromhex(files['holder']['hex']).decode().split()
    identity = json.loads(bytes.fromhex(files['identity.json']['hex']))
    _require(len(holder) == 2 and holder[0] in ('khalidWorks', 'sknana') and holder[1].isdigit() and
             isinstance(identity, dict) and type(identity.get('pid')) is int and identity['pid'] == int(holder[1]) > 0 and
             isinstance(identity.get('boot'), str) and bool(identity['boot']) and
             type(identity.get('created')) in (int, float) and math.isfinite(identity['created']) and identity['created'] > 0,
             'claim-retirement-holder-identity-conflict')
    claim = dict(host=holder[0], generation=before['generation'],
                 identity={key: identity[key] for key in ('pid', 'boot', 'created')})
    marker = dict(schema='task-claim-capability/v1', protocol='task-publication-v1', claim=claim,
                  task=dict(task_code=task['task_code'], generation=task['generation'], packet_sha256=records.packet(task)))
    _require(task.get('effect_protocol') == 'task-publication-v1' and
             bytes.fromhex(files['purpose']['hex']) == b'repair\n' and
             json.loads(bytes.fromhex(files['repair-protocol.json']['hex'])) == dict(protocol=REPAIR_PROTOCOL, lease=claim) and
             json.loads(bytes.fromhex(files['task-protocol.json']['hex'])) == marker and
             before['capability_sha256'] == digest(marker), 'claim-retirement-capability-binding-conflict')
    return dict(kind='exact-task-go-capable-claim', claim=claim, marker_sha256=digest(marker))


def capture(state, row, drain, pr):
    """Capture complete exact typed claim custody into the immutable event."""
    from .capability import enforce_no_legacy
    state = records.root(state)
    _require(type(pr) is int and pr > 0, 'claim-retirement-invalid-pr')
    _drain(row, drain)
    inspection = enforce_no_legacy(state, row, pr)
    path, fd = _opened(state, pr)
    if fd is None:
        return None
    try:
        directory = _directory(fd)
        files = _entries(fd)
        _require(set(files) == FILES, 'claim-retirement-incomplete-typed-claim-held')
        raw_generation = bytes.fromhex(files['generation']['hex'])
        _require(re.fullmatch(b'[0-9a-f]{32}\n?', raw_generation), 'claim-retirement-generation-invalid')
        generation = raw_generation.decode().strip()
        marker = json.loads(bytes.fromhex(files['task-protocol.json']['hex']))
        receipt = next((value for value in inspection['receipts']
                        if value.get('kind') == 'exact-task-go-capable-claim'), None)
        _require(receipt is not None and receipt in drain['receipts'] and
                 receipt['claim']['generation'] == generation and
                 receipt['marker_sha256'] == digest(marker), 'claim-retirement-exact-capability-drain-required')
        # Inspect every byte before the event can grant retirement authority.
        _require(_directory(fd) == directory and _entries(fd) == files,
                 'claim-retirement-capture-changed')
        before = dict(schema='task-pr-claim-snapshot/v1', pr=pr, generation=generation,
                      directory=directory, files=files, capability_sha256=digest(marker))
        _require(_claim_binding(before, row) in drain['receipts'], 'claim-retirement-exact-capability-drain-required')
        return before
    finally:
        os.close(fd)


def _validate(before, pr):
    _require(isinstance(before, dict) and set(before) ==
             {'schema', 'pr', 'generation', 'directory', 'files', 'capability_sha256'} and
             before['schema'] == 'task-pr-claim-snapshot/v1' and before['pr'] == pr and
             isinstance(before['generation'], str) and re.fullmatch('[0-9a-f]{32}', before['generation']) and
             isinstance(before['directory'], dict) and set(before['directory']) == {'device', 'inode'} and
             all(type(before['directory'][key]) is int and before['directory'][key] >= 0 for key in ('device', 'inode')) and
             isinstance(before['files'], dict) and set(before['files']) == FILES,
             'claim-retirement-snapshot-invalid')
    for name, value in before['files'].items():
        _require(isinstance(value, dict) and set(value) == {'sha256', 'hex'} and
                 isinstance(value['hex'], str) and len(value['hex']) <= LIMIT * 2,
                 'claim-retirement-snapshot-member-invalid: ' + name)
        raw = bytes.fromhex(value['hex'])
        _require(hashlib.sha256(raw).hexdigest() == value['sha256'], 'claim-retirement-snapshot-sha-conflict')
    _require(bytes.fromhex(before['files']['generation']['hex']).decode().strip() == before['generation'],
             'claim-retirement-snapshot-generation-conflict')
    marker = json.loads(bytes.fromhex(before['files']['task-protocol.json']['hex']))
    _require(digest(marker) == before['capability_sha256'], 'claim-retirement-snapshot-capability-conflict')


def _sync(state):
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def retire(state, event):
    """CAS exact claim directory to absence with durable partial-delete replay."""
    from .locks import terminal
    state, saved = terminal(state, event)
    pr = saved['identity']['pr']
    before = saved.get('claim_before')
    path, fd = _opened(state, pr)
    if before is None:
        if fd is not None:
            os.close(fd)
            raise ValueError('claim-retirement-no-owned-snapshot: current claim preserved')
        return dict(status='absent', pr=pr, event_id=saved['id'])
    try:
        _validate(before, pr)
        drain = records.load(records.journal_path(state, saved['id']))['drain']
        _drain(saved['task_before'], drain)
        receipt = _claim_binding(before, saved['task_before'])
        if fd is not None:
            _require(receipt in drain['receipts'], 'claim-retirement-exact-capability-drain-required')
        intent_path = records.member(state, '.task-close/claim-retirements/' + saved['id'] + '.json')
        expected = dict(schema='task-pr-claim-retirement/v1', event_id=saved['id'],
                        event_sha256=digest(saved), before_sha256=digest(before))
        intent = records.load(intent_path, 65536)
        _require(intent is None or (isinstance(intent, dict) and set(intent) == set(expected) | {'phase'} and
                 all(intent[key] == value for key, value in expected.items()) and intent['phase'] in ('prepared', 'done')),
                 'claim-retirement-intent-conflict')
        if fd is None:
            if intent is None or intent['phase'] != 'done':
                records.save(intent_path, dict(expected, phase='done'))
            return dict(status='absent', pr=pr, event_id=saved['id'])
        _require(intent is None or intent['phase'] != 'done', 'claim-retirement-replacement-after-done-held')
        directory = _directory(fd)
        files = _entries(fd)
        _require(directory == before['directory'], 'claim-retirement-directory-replaced-held')
        if intent is None:
            _require(files == before['files'], 'claim-retirement-before-image-conflict')
            records.save(intent_path, dict(expected, phase='prepared'))
        else:
            _require(all(value == before['files'][name] for name, value in files.items()),
                     'claim-retirement-replay-member-conflict')
            _require('generation' in files or not files, 'claim-retirement-generation-missing-before-final-step')
        # Exact preflight above checks ALL remaining members before any unlink.
        # Keep generation until every other file is gone, so interruption never
        # loses the UUID while an unchanged claim member still remains.
        for name in sorted(files, key=lambda value: (value == 'generation', value)):
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
        _require(not os.listdir(fd), 'claim-retirement-additional-member-held')
        current = path.stat(follow_symlinks=False)
        _require((current.st_dev, current.st_ino) == (directory['device'], directory['inode']),
                 'claim-retirement-directory-changed-before-rmdir')
        os.rmdir(path)
        _sync(state)
        records.save(intent_path, dict(expected, phase='done'))
        return dict(status='retired', pr=pr, event_id=saved['id'], generation=before['generation'])
    finally:
        if fd is not None:
            os.close(fd)
