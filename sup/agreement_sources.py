"""Source-backed agreement inputs and byte-preserving task-document handoff.

Only an explicit tasks: reference in primary_evidence admits an external file.
Never put that file's body into inputs.md or the position prompt.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from packet_fields import BRANCH_RULE, EXACT_PATH, section

TASKS = Path('/home/khalid/work/codex-tasks')
MAX_SOURCE_BYTES = 16 * 1024 * 1024
ADMIN_SOURCE = 'pilot:plan-administration'
# Extracted from prep.sh's recorded administrative defaults, owner #1527 c6769881753.
PLAN_ISSUE = '1527'
ADMIN_DEFAULTS = ('Plan administrative defaults (owner #1527 c6769881753): ISSUE 1527, '+
                  BRANCH_RULE+', draft PR, merge gate, README gate.')
ACCEPTANCE_SOURCE = 'pilot:acceptance-derivation'
ACCEPTANCE_DERIVATION = (
    'Under the owner-approved debate method (ledger L2946), the agents must derive '
    'acceptance criteria from the cited objective text, adopted plan slice, repository '
    'evidence, docs/rules for the sealed rules_version, and referenced PRs/issues. '
    'The debate must list measurable VERIFICATION and appropriate SAFETY_CHECK '
    'criteria in the agreed packet. Missing primary sources remain blocking; '
    'a free-text owner answer cannot replace primary evidence. Ask the owner only '
    'for reserved gaps: game-rule ambiguity under Owner-Reserved Game-Rule Decisions, '
    'missing owner authority, or conflicting owner decisions, with the reason class '
    'and concrete gap. Do not ask the owner to supply technical acceptance criteria.')
HEX = re.compile(r'[0-9a-f]{64}')
# Immutable v53 bytes named by the chained PLAN-APPROVAL at ledger L2328.
V53_FILE = 'master-plan-v53.json'
V53_SHA256 = '973df172a1b1af02967770aa996ea1fb47c73a23dd3ca1cbcf79501371e31c46'


def plan_row(objective, raw=None):
    """Resolve only a unique objective in the adopted, byte-pinned v53 plan."""
    raw = verified(read_regular(TASKS, V53_FILE) if raw is None else raw, V53_SHA256)
    plan = json.loads(raw)
    rows = [r for r in plan['slices'] if r.get('objective') == objective]
    if plan.get('version') != 'v53' or len(rows) != 1:
        raise ValueError('missing/ambiguous adopted plan objective')
    return rows[0]


def issue_constraint():
    return dict(source=ADMIN_SOURCE, verbatim=ADMIN_DEFAULTS)


def acceptance_constraint():
    """Read the pilot's packet-derivation policy, never an owner decision."""
    return dict(source=ACCEPTANCE_SOURCE, verbatim=ACCEPTANCE_DERIVATION)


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
            raw = stream.read(MAX_SOURCE_BYTES + 1)
            if len(raw) > MAX_SOURCE_BYTES:
                raise ValueError('agreement source exceeds MAX_SOURCE_BYTES')
            return raw
    finally:
        os.close(fd)


def read_tasks(source, sha256=None):
    return verified(read_regular(TASKS, tasks_path(source)), sha256)


def verified_comment(row, number, issue=None):
    """Apply the Provider's exact comment envelope contract to adapter data."""
    from merge_slot import review_reference
    if not isinstance(row,dict) or not isinstance(row.get('body'),str):
        raise ValueError('primary comment requires a complete metadata envelope')
    if issue is None:
        match=re.fullmatch(r'https://api.github.com/repos/Khalid9814/baloot-platform/issues/([1-9][0-9]*)',
                           row.get('issue_url','') if isinstance(row.get('issue_url'),str) else '')
        if not match:raise ValueError('primary comment belongs to another repository')
        issue=int(match[1])
    try:reference=review_reference(row,issue)
    except (AttributeError,TypeError,KeyError) as error:
        raise ValueError('primary comment metadata missing or mismatched') from error
    if reference[1]!=number:raise ValueError('primary comment id differs from cited reference')
    return row


def artifact_source(source, read_blob, read_comment):
    """Read an exact overlay receipt; this supplies context, never owner authority."""
    prefix = re.escape('https://github.com/Khalid9814/baloot-platform/')
    blob = re.fullmatch(prefix+r'blob/([0-9a-f]{40})/(.+)', source)
    if blob:
        path = blob[2]
        tasks_path('tasks:'+path)  # same canonical exact-path boundary
        return read_blob(blob[1], path)
    comment = re.fullmatch(prefix+r'(?:issues|pull)/([1-9][0-9]*)#issuecomment-([1-9][0-9]*)', source)
    if comment:
        row = verified_comment(read_comment(int(comment[2])),int(comment[2]),int(comment[1]))
        return row['body']
    raise ValueError('primary artifact requires an exact repository comment or commit-pinned blob')


def primary_special(source, sha256=None):
    """Shared resolver entry for both the producer and chooser primary_source."""
    if source.startswith('tasks:'):
        return read_tasks(source, sha256)
    if source == ADMIN_SOURCE:
        return ADMIN_DEFAULTS
    if source == ACCEPTANCE_SOURCE:
        return ACCEPTANCE_DERIVATION
    raise ValueError('unknown special primary source')


def declared(source, objective, raw=None, *, plan_source=None, allow_live=True):
    """Recorded consumers resolve the pinned root through their own transport."""
    path = tasks_path(source)
    pattern = r'(?<![A-Za-z0-9_./-])(?:codex-tasks/|tasks:)'+re.escape(path)+r'(?![A-Za-z0-9_./-])'
    if re.search(pattern, objective):
        return
    try:
        plan_raw = raw if path == V53_FILE else plan_source() if plan_source is not None else None
        if plan_raw is None and not allow_live:
            raise ValueError('declaration requires captured plan provenance')
        row = plan_row(objective, plan_raw)
        from agreement_inputs import citations, cited_pin
        if path == V53_FILE:return
        if ('tasks', path) in citations(row):
            pin=cited_pin(row,path)
            if pin is not None:verified(raw,pin)
            return
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ValueError('tasks source is not declared in the slice objective or adopted plan row')


def validate_row(key, row, objective, primary_source):
    if not isinstance(row, dict) or not isinstance(row.get('source'), str):
        raise ValueError('malformed source-backed '+key)
    source = row['source']
    if source == ADMIN_SOURCE and key != 'scope_constraints':
        raise ValueError('plan administration is a scope constraint only')
    if source == ACCEPTANCE_SOURCE:
        if key != 'scope_constraints' or row != acceptance_constraint():
            raise ValueError('acceptance derivation is an exact scope constraint only')
        return None
    if source.startswith('tasks:'):
        if key != 'primary_evidence' or set(row) != {'source', 'sha256'}:
            raise ValueError('tasks documents must be pinned primary_evidence references, never inline extracts')
        raw = verified(primary_source(source, row['sha256']), row['sha256'])
        from agreement_producer_parts.task_context import VerifiedPrimary
        if isinstance(primary_source, VerifiedPrimary):
            primary_source.declared_task(source, objective, row['sha256'], raw)
        else:
            declared(source, objective, raw, allow_live=False,
                     plan_source=lambda: verified(primary_source('tasks:'+V53_FILE, V53_SHA256), V53_SHA256))
        return raw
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


def generate_inputs(*args, **kwargs):
    """Manifest generation/retained refresh, also exposed by agreement_inputs.py."""
    from agreement_inputs import generate
    return generate(*args, **kwargs)


if __name__ == '__main__':
    print(ADMIN_DEFAULTS)
