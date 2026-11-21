#!/usr/bin/env python3
"""Classify scope evidence; model prose and model verdicts never admit packets.

Exit 0: SCOPE_OK, 2: SCOPE_GAPS, 1: infrastructure/input/protocol failure.
The model discovers rule obligations; the pilot checks their typed evidence,
repository boundary, exact citation and membership in the packet's scope.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import errno
import os
from pathlib import Path
import stat
import sys

from packet_fields import EXACT_PATH, parse_expected

MAX_RESPONSE_BYTES = 262144


def read_response(path):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
    if hasattr(os, 'O_NOFOLLOW'):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('response is not a regular file') from error
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('response is not a regular file')
        chunks = []
        remaining = MAX_RESPONSE_BYTES + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        snapshot = b''.join(chunks)
    finally:
        os.close(fd)
    if len(snapshot) > MAX_RESPONSE_BYTES:
        raise ValueError('response exceeds 262144 bytes')
    try:
        return snapshot.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('response is not valid UTF-8') from error


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError('non-JSON constant: ' + value)


def record(value, keys, label):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('invalid ' + label + ' fields')


def relative_file(path, repo):
    if (not EXACT_PATH.fullmatch(path) or
            any(part in ('.', '..', '.git') for part in path.split('/'))):
        return False
    resolved = (repo / path).resolve()
    return resolved.is_relative_to(repo) and not resolved.is_dir()


def cited_rule(rule, repo):
    if rule is None or not relative_file(rule['path'], repo):
        return False
    source = repo / rule['path']
    if not source.is_file():
        return False
    lines = source.read_text(encoding='utf-8').splitlines()
    quote = rule['quote'].splitlines()
    start = rule['line'] - 1
    return bool(quote) and lines[start:start + len(quote)] == quote


def canonical(rows):
    # Deduplicate and order by content so model ordering cannot change a receipt.
    encoded = {json.dumps(row, sort_keys=True, ensure_ascii=True) for row in rows}
    return [json.loads(row) for row in sorted(encoded)]


def classify(raw, packet, repository):
    try:
        model = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except json.JSONDecodeError as error:
        raise ValueError('response is not one complete JSON document') from error
    except RecursionError as error:
        raise ValueError('response JSON nesting limit exceeded') from error
    record(model, ('version', 'complete', 'blockers', 'findings', 'notes'), 'response')
    if type(model['version']) is not int or model['version'] != 2:
        raise ValueError('unsupported response version')
    if model['complete'] is not True or model['blockers'] != []:
        raise ValueError('scope inspection incomplete or blocked; no admission verdict')
    if not isinstance(model['findings'], list) or not isinstance(model['notes'], list):
        raise ValueError('findings and notes must be arrays')
    if not all(isinstance(note, str) and note.strip() for note in model['notes']):
        raise ValueError('notes must be nonempty strings')
    expected, bad = parse_expected(packet.splitlines())
    if not expected or bad:
        raise ValueError('packet EXPECTED_FILES is not an exact nonempty scope')
    repo = Path(repository).resolve(strict=True)
    if not repo.is_dir():
        raise ValueError('repository is not a directory')
    gaps = []
    notes = [dict(reason='review note', note=note) for note in model['notes']]
    for finding in model['findings']:
        record(finding, ('path', 'action', 'required_change', 'rule', 'reason'), 'finding')
        if (not isinstance(finding['path'], str) or
                finding['action'] not in ('CHANGE', 'READ', 'NONE') or
                type(finding['required_change']) is not bool or
                not isinstance(finding['reason'], str) or not finding['reason'].strip()):
            raise ValueError('invalid finding types/values')
        rule = finding['rule']
        if rule is not None:
            record(rule, ('path', 'line', 'quote'), 'rule')
            if (not isinstance(rule['path'], str) or type(rule['line']) is not int or
                    rule['line'] < 1 or not isinstance(rule['quote'], str) or not rule['quote'].strip()):
                raise ValueError('invalid rule citation types/values')
        if not relative_file(finding['path'], repo):
            why = 'external path, directory or prose; not a repository-relative file'
        elif finding['path'] in expected:
            why = 'already in EXPECTED_FILES'
        elif finding['action'] != 'CHANGE':
            why = 'read-only input or no change needed'
        elif not finding['required_change']:
            why = 'no repository rule requires a change'
        elif not cited_rule(rule, repo):
            why = 'no verifiable repository rule citation requiring the change'
        else:
            gaps.append(finding)
            continue
        notes.append(dict(reason=why, finding=finding))
    gaps = canonical(gaps)
    return dict(version=2, complete=model['complete'], blockers=model['blockers'], verdict='SCOPE_GAPS' if gaps else 'SCOPE_OK',
                expected_files=sorted(expected), gaps=gaps, notes=canonical(notes))


def main():
    try:
        packet, repository, output = sys.argv[1:]
        result = classify(read_response(output),
                          Path(packet).read_text(encoding='utf-8'), repository)
    except (OSError, ValueError, RuntimeError, RecursionError) as error:
        print('DRYRUN_INFRA_ERROR: ' + str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, ensure_ascii=True))
    return 2 if result['gaps'] else 0


if __name__ == '__main__':
    sys.exit(main())
