"""Versioned packet admission receipts shared by every producer and consumer.

Unbound historical markers require a fresh dry-run or explicit acceptance. The
complete reviewed report is embedded, so concurrent report publication cannot
substitute a different run's evidence. This is scope evidence, not merge consent.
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
from datetime import datetime
import errno
import hashlib
from io import BytesIO as B, TextIOWrapper as T
import json
import os
from pathlib import Path
import re
import stat
import sys
from jsonschema import Draft7Validator

from packet_scope import parse_expected
from packet_dryrun_verdict import unique_object, invalid_constant


_RECEIPT_SCHEMA = {
    'type': 'object',
    'required': ['version', 'packet_sha256', 'base', 'reviewed_base', 'issued_at',
                 'verdict', 'complete', 'report', 'report_sha256', 'override'],
    'properties': {key: {} for key in ('version', 'packet_sha256', 'base', 'reviewed_base', 'issued_at',
                                       'verdict', 'complete', 'report', 'report_sha256', 'override')},
    'additionalProperties': False,
}
_OVERRIDE_SCHEMA = {
    'type': 'object', 'required': ['kind', 'reason'], 'additionalProperties': False,
    'properties': {'kind': {}, 'reason': {}},
}
_REPORT_SCHEMA = {
    'type': 'object',
    'required': ['version', 'complete', 'blockers', 'verdict', 'expected_files', 'gaps', 'notes'],
    'properties': {key: {} for key in ('version', 'complete', 'blockers', 'verdict',
                                       'expected_files', 'gaps', 'notes')},
    'additionalProperties': False,
}


def _has_shape(value, schema):
    return Draft7Validator(schema).is_valid(value)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def measured_base(text):
    rows = re.findall(r'^MEASURED_BASE: *([^\r\n]*)$', text, re.M)
    if len(rows) > 1 or rows and not re.fullmatch('[0-9a-f]{40}', rows[0]):
        raise ValueError('invalid packet MEASURED_BASE')
    return rows[0] if rows else None


def validate(row, packet_hash, text):
    if not isinstance(packet_hash, str) or not re.fullmatch('[0-9a-f]{64}', packet_hash):
        raise ValueError('invalid packet hash')
    if (not _has_shape(row, _RECEIPT_SCHEMA) or
        type(row['version']) is not int or row['version'] != 2 or row['packet_sha256'] != packet_hash or
        row['base'] != measured_base(text) or row['verdict'] != 'SCOPE_OK' or row['complete'] is not True):
        raise ValueError('receipt version, packet, base or completeness mismatch')
    datetime.strptime(row['issued_at'], '%Y-%m-%dT%H:%M:%SZ')
    paths, bad = parse_expected(text.splitlines())
    if not paths or bad: raise ValueError('receipt packet scope unavailable')
    if row['override'] is not None:
        proof = row['override']
        if (not _has_shape(proof, _OVERRIDE_SCHEMA) or
            proof['kind'] != 'supervisor-acceptance' or not isinstance(proof['reason'], str) or
            len(proof['reason'].strip()) < 20 or row['report'] is not None or row['report_sha256'] is not None or
            row['reviewed_base'] is not None):
            raise ValueError('explicit override provenance missing')
    else:
        report = row['report']
        if (not isinstance(row['reviewed_base'], str) or not re.fullmatch('[0-9a-f]{40}', row['reviewed_base']) or
            not _has_shape(report, _REPORT_SCHEMA) or
            type(report['version']) is not int or report['version'] != 2 or report['verdict'] != 'SCOPE_OK' or
            report['complete'] is not True or report['blockers'] != [] or
            report['gaps'] != [] or not isinstance(report['notes'], list) or
            report['expected_files'] != sorted(paths) or row['report_sha256'] != digest(canonical(report))):
            raise ValueError('reviewed report identity, scope or verdict mismatch')
    return row


def encode(packet_hash, text, issued_at, report=None, reviewed_base=None, reason=None):
    complete = report.get('complete') if isinstance(report, dict) else reason is not None
    row = dict(version=2, packet_sha256=packet_hash, base=measured_base(text), reviewed_base=reviewed_base,
               issued_at=issued_at, verdict='SCOPE_OK', complete=complete, report=report,
               report_sha256=digest(canonical(report)) if report is not None else None,
               override=dict(kind='supervisor-acceptance', reason=reason) if reason is not None else None)
    validate(row, packet_hash, text)
    return canonical(row)+b'\n'


def load(state, packet_hash, text):
    if not isinstance(packet_hash, str) or not re.fullmatch('[0-9a-f]{64}', packet_hash):
        raise ValueError('invalid packet hash')
    root_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
    try:
        packet_ok_fd = os.open('packet-ok', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                               dir_fd=root_fd)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
            raise ValueError('receipt missing or symlinked') from None
        raise
    finally:
        os.close(root_fd)
    try:
        try:
            receipt_fd = os.open(packet_hash, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=packet_ok_fd)
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
                raise ValueError('receipt missing or symlinked') from None
            raise
        try:
            if not stat.S_ISREG(os.fstat(receipt_fd).st_mode):
                raise ValueError('receipt is not a regular file')
            with os.fdopen(receipt_fd, 'rb') as receipt:
                receipt_fd = None
                try:
                    raw = receipt.read()
                except OSError as error:
                    if error.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
                        raise ValueError('receipt missing or symlinked') from None
                    raise
        finally:
            if receipt_fd is not None:
                os.close(receipt_fd)
    finally:
        os.close(packet_ok_fd)
    row = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    return validate(row, packet_hash, text)


def problem(state, packet_hash, text):
    try: load(state, packet_hash, text)
    except (OSError, ValueError, TypeError, KeyError) as error: return str(error)
    return None


def main():
    from repair_lifecycle.records import read
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('command', choices=('check','dryrun','accept'))
    ap.add_argument('state'); ap.add_argument('packet_hash'); ap.add_argument('packet')
    ap.add_argument('--report'); ap.add_argument('--reviewed-base'); ap.add_argument('--issued-at'); ap.add_argument('--reason')
    a = ap.parse_args()
    try:
        packet_raw = read(a.packet, 1048576)
        if packet_raw is None:
            raise FileNotFoundError(errno.ENOENT, 'No such file or directory', a.packet)
        text = T(B(packet_raw), encoding='utf-8', newline=None).read()
        if a.command == 'check': load(a.state, a.packet_hash, text)
        else:
            report_raw = read(a.report, 1048576) if a.command == 'dryrun' else None
            if a.command == 'dryrun' and report_raw is None:
                raise FileNotFoundError(errno.ENOENT, 'No such file or directory', a.report)
            report = json.loads(T(B(report_raw), encoding='utf-8', newline=None).read(),
                object_pairs_hook=unique_object, parse_constant=invalid_constant) if a.command == 'dryrun' else None
            sys.stdout.buffer.write(encode(a.packet_hash, text, a.issued_at, report, a.reviewed_base,
                                           a.reason if a.command == 'accept' else None))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print('packet receipt refused: '+str(error), file=sys.stderr); return 1


if __name__ == '__main__': sys.exit(main())
