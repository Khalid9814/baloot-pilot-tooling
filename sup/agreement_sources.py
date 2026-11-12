"""Source-backed agreement inputs and byte-preserving task-document handoff.

Only an explicit tasks: reference in primary_evidence admits an external file.
Never put that file's body into inputs.md or the position prompt.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from packet_fields import EXACT_PATH, section

TASKS = Path('/home/khalid/work/codex-tasks')
ADMIN_SOURCE = 'pilot:plan-administration'
# Extracted from prep.sh's recorded administrative defaults, owner #1527 c6769881753.
PLAN_ISSUE = '1527'
ADMIN_DEFAULTS = ('Plan administrative defaults (owner #1527 c6769881753): ISSUE 1527, BASE main, '
                  'WORK_BRANCH codex/<task-code lowercase>, draft PR, merge gate, README gate.')
HEX = re.compile(r'[0-9a-f]{64}')


def issue_constraint():
    return dict(source=ADMIN_SOURCE, verbatim=ADMIN_DEFAULTS)


def tasks_path(source):
    if not isinstance(source, str) or not source.startswith('tasks:'):
        raise ValueError('task document requires a tasks: source')
    path = source[6:]
    if not EXACT_PATH.fullmatch(path) or any(p in ('.', '..') for p in path.split('/')):
        raise ValueError('tasks source requires an exact relative path under codex-tasks')
    return path


def verified(raw, digest):
    if not isinstance(digest, str) or not HEX.fullmatch(digest):
        raise ValueError('tasks source requires a pinned sha256')
    if not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('tasks source sha256 mismatch')
    return raw


def read_regular(root, path):
    """Walk dirfds without following any symlink, including parent components."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parts = path.split('/')
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('evidence must be a regular non-symlink file')
            return stream.read()
    finally:
        os.close(fd)


def read_tasks(source, sha256=None):
    return verified(read_regular(TASKS, tasks_path(source)), sha256)


def primary_special(source, sha256=None):
    """Shared resolver entry for both the producer and chooser primary_source."""
    if source.startswith('tasks:'):
        return read_tasks(source, sha256)
    if source == ADMIN_SOURCE:
        return ADMIN_DEFAULTS
    raise ValueError('unknown special primary source')


def declared(source, objective):
    path = tasks_path(source)
    if not re.search(r'(?<![A-Za-z0-9_./-])codex-tasks/'+re.escape(path)+r'(?![A-Za-z0-9_./-])', objective):
        raise ValueError('tasks source is not declared in the slice objective')


def validate_row(key, row, objective, primary_source):
    if not isinstance(row, dict) or not isinstance(row.get('source'), str):
        raise ValueError('malformed source-backed '+key)
    source = row['source']
    if source == ADMIN_SOURCE and key != 'scope_constraints':
        raise ValueError('plan administration is a scope constraint only')
    if source.startswith('tasks:'):
        if key != 'primary_evidence' or set(row) != {'source', 'sha256'}:
            raise ValueError('tasks documents must be pinned primary_evidence references, never inline extracts')
        declared(source, objective)
        return verified(primary_source(source, row['sha256']), row['sha256'])
    if set(row) != {'source', 'verbatim'} or not isinstance(row['verbatim'], str) or not row['verbatim'].strip():
        raise ValueError('malformed source-backed '+key)
    text = ADMIN_DEFAULTS if source == ADMIN_SOURCE else primary_source(source)
    if row['verbatim'] not in text:
        raise ValueError('non-verbatim '+key)
    return None


def references(inputs):
    rows = [r for r in inputs['primary_evidence'] if r['source'].startswith('tasks:')]
    if (len({r['source'] for r in rows}) != len(rows) or
            len({r['sha256'] for r in rows}) != len(rows)):
        raise ValueError('duplicate tasks source')
    return rows


def evidence_name(row):
    if not HEX.fullmatch(row.get('sha256', '')):
        raise ValueError('tasks source requires a pinned sha256')
    return 'evidence-'+row['sha256']+'.md'


def descriptors(inputs):
    return [dict(row, path='.autopilot/'+evidence_name(row)) for row in references(inputs)]


def snapshot_evidence(directory, inputs, primary_source):
    for row in references(inputs):
        raw = validate_row('primary_evidence', row, inputs['objective_intent'], primary_source)
        (directory/evidence_name(row)).write_bytes(raw)


def copy_position_evidence(directory, work, inputs):
    for row in references(inputs):
        name = evidence_name(row)
        (work/name).write_bytes(verified(read_regular(directory, name), row['sha256']))


def packet_evidence(text):
    if not any(line.startswith('EVIDENCE_FILE:') for line in text.splitlines()):
        return []
    value = section(text.splitlines(), 'EVIDENCE_FILE')
    if value is None:
        raise ValueError('duplicate EVIDENCE_FILE')
    rows = json.loads(value)
    if not isinstance(rows, list) or not rows:
        raise ValueError('EVIDENCE_FILE must be a nonempty JSON list')
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'source', 'sha256', 'path'}:
            raise ValueError('malformed EVIDENCE_FILE')
        tasks_path(row['source'])
        if row['path'] != '.autopilot/'+evidence_name(row):
            raise ValueError('EVIDENCE_FILE handoff path differs')
    if len({r['source'] for r in rows}) != len(rows) or len({r['path'] for r in rows}) != len(rows):
        raise ValueError('duplicate EVIDENCE_FILE source/path')
    return rows


def handoff_evidence(text):
    return [(Path(row['path']).name, read_tasks(row['source'], row['sha256'])) for row in packet_evidence(text)]


def check_evidence(directory, inputs, packet):
    if packet_evidence(packet) != descriptors(inputs):
        raise ValueError('packet EVIDENCE_FILE differs from pinned inputs')
    for row in references(inputs):
        verified(read_regular(directory, evidence_name(row)), row['sha256'])


if __name__ == '__main__':
    print(ADMIN_DEFAULTS)
