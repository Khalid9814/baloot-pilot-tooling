"""Deterministic debate content and candidate-bound chained owner selections."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
import hashlib
import errno
import os
import contextvars
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from packet_fields import POSITION_KEYS, validate_position, pilot_branches

MAX_ROUNDS = 5
MAX_RECEIPT_BYTES = 1048576
REVISION_ATTESTATION = 'revised from shared inputs and both previous positions; I have not read any packet'
NONE = {'none', '[]', 'no', 'لا يوجد'}
NESTED_PROTOCOL = 'explicit-adoption-v1'
CONVERGENCE_PROTOCOL = 'explicit-adoption-v2'
# Treat a whole instruction-bearing field as binding: do not guess which
# substrings are executable commands or which library receipts are optional.
BINDING_KEYS = ('EXPECTED_FILES', 'README_IMPACT', 'LIBRARY_ADMISSION',
                'SAFETY_CHECK', 'VERIFICATION', 'MERGE_POLICY', 'NEXT_TASK', 'MEASURED_SIZE')
PROSE_KEYS = tuple(key for key in POSITION_KEYS if key not in BINDING_KEYS)
PILOT_BINDING_KEYS = ('BASE_BRANCH', 'WORK_BRANCH')
_RECEIPT_CAPTURE_SCOPE = contextvars.ContextVar('agreement_receipt_capture_scope', default=None)


def capture_receipt(path):
    """Capture one bounded receipt through a no-follow leaf descriptor."""
    scope = _RECEIPT_CAPTURE_SCOPE.get()
    key = os.path.abspath(os.fspath(path))
    if scope is not None and key in scope:
        return scope[key]
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError('packet agreement: symlinked receipt') from error
        if error.errno == errno.ENOENT:
            raise ValueError('packet agreement: missing receipt') from error
        raise ValueError('packet agreement: receipt could not be read safely') from error
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('packet agreement: receipt is not a regular file')
        chunks = []
        size = 0
        while size <= MAX_RECEIPT_BYTES:
            chunk = os.read(fd, min(65536, MAX_RECEIPT_BYTES + 1 - size))
            if not chunk:
                break
            chunks.append(chunk); size += len(chunk)
        if size > MAX_RECEIPT_BYTES:
            raise ValueError(f'packet agreement: receipt exceeds {MAX_RECEIPT_BYTES} bytes')
        raw = b''.join(chunks)
        if scope is not None:
            scope[key] = raw
        return raw
    except OSError as error:
        raise ValueError('packet agreement: receipt could not be read safely') from error
    finally:
        os.close(fd)


def parse_receipt(raw):
    try:
        value = json.loads(raw.decode('utf-8'))
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError, AttributeError):
        raise ValueError('packet agreement: malformed receipt') from None


@dataclass(frozen=True)
class AuthorityContext:
    """Every production/replay entry must supply the same owner authority."""
    slice_intent: dict
    base: str
    owner: object

    def __post_init__(self):
        if self.owner is None or not callable(getattr(self.owner, 'blocks', None)):
            raise ValueError('explicit agreement authority context requires owner')
        if not re.fullmatch(r'[0-9a-f]{40}', self.base):
            raise ValueError('agreement authority requires a full base identity')

    def scope(self):
        from plan_scope import effective_expected_files
        return effective_expected_files(self.slice_intent, self.owner)

    def validate_scope(self, directory):
        import packet_agreement as pa
        scope = self.scope()
        pa.require(not scope['error'], scope['error'] or 'scope authority refused')
        recorded = pa.document(Path(directory)/'agreement.md')[0].get('plan_scope')
        pa.require((recorded is None and not scope['evidence_url']) or recorded == scope,
                   'agreement plan-scope receipt differs from current owner decision')
        return scope


def position_layout(number):
    return dict(version=1, protocol=CONVERGENCE_PROTOCOL, round=number,
                positions={agent: '.' if number == 1 else agent.lower() for agent in ('Codex', 'Claude')})


def normalized(body, scope, legacy=False):
    fields = validate_position(body)
    if legacy:
        fields = {key: ' '.join(value.split()) for key, value in fields.items()}
        fields['EXPECTED_FILES'] = json.dumps(scope['expected_files'], ensure_ascii=False)
    else:
        # Path order is immaterial. Preserve prose and command whitespace (even
        # whitespace inside shell quotes can be significant).
        fields['EXPECTED_FILES'] = json.dumps(sorted(json.loads(fields['EXPECTED_FILES'])), ensure_ascii=False)
    if legacy and fields['UNRESOLVED_QUESTIONS'].lower() in NONE:
        fields['UNRESOLVED_QUESTIONS'] = 'none'
    return fields


def differences(bodies, scope, legacy=False):
    a, b = (normalized(bodies[agent], scope, legacy) for agent in ('Codex', 'Claude'))
    return [key for key in POSITION_KEYS if a[key] != b[key]]


def resolved(bodies, scope, legacy=False):
    return all(normalized(body, scope, legacy)['UNRESOLVED_QUESTIONS'] == 'none' for body in bodies.values())


def check_revision(metadata, body, context, agent):
    """An adoption records a model's exact copy, never permission to rewrite it."""
    peer = 'Claude' if agent == 'Codex' else 'Codex'
    previous = {name: validate_position(text) for name, text in context['positions'].items()}
    current = validate_position(body)
    decisions = metadata.get('field_decisions')
    if not isinstance(decisions, dict):
        raise ValueError('revision requires explicit field_decisions')
    required = {key for key in PROSE_KEYS if previous[agent][key] != previous[peer][key]}
    if not required <= decisions.keys() or not decisions.keys() <= set(PROSE_KEYS):
        raise ValueError('revision decisions omit prose differences or include binding fields')
    for key, decision in decisions.items():
        if not isinstance(decision, dict):
            raise ValueError('invalid revision decision: '+key)
        if decision == dict(action='ADOPT', **{'from': peer}):
            if current[key] != previous[peer][key]:
                raise ValueError('ADOPT must copy the other agent exact text: '+key)
        elif (set(decision) == {'action', 'reason'} and decision['action'] == 'OBJECTION' and
              isinstance(decision['reason'], str) and decision['reason'].strip()):
            pass
        else:
            raise ValueError('revision requires ADOPT or substantive OBJECTION: '+key)


def position_directory(directory, agent, number):
    """One versioned locator for launch, finalization, review and sealed replay.

    Historical unversioned debates are flat; adoption v1 revisions are nested.
    New v2 rounds declare their layout before either launcher executes. Never
    select a different contract merely because an unexpected path exists.
    """
    directory = Path(directory)
    agent = {'codex': 'Codex', 'claude': 'Claude'}.get(agent.lower())
    if agent is None or type(number) is not int or not 1 <= number <= MAX_ROUNDS:
        raise ValueError('invalid position agent/round')
    root = directory.parent if directory.name == f'round-{number}' else directory
    audit = root/'debate.json'
    if directory.is_symlink() or root.is_symlink() or audit.is_symlink():
        raise ValueError('symlinked position layout')
    protocol = None
    if audit.exists():
        from repair_lifecycle.records import read
        raw = read(audit, 1048576)
        if raw is None:
            raise FileNotFoundError(audit)
        record = json.loads(raw.decode('utf-8'))
        if not isinstance(record, dict):
            raise ValueError('debate protocol must be an object')
        protocol = record.get('protocol')
    if protocol not in (None, NESTED_PROTOCOL, CONVERGENCE_PROTOCOL):
        raise ValueError('unknown debate protocol')
    manifest = directory/'position-layout.json'
    if manifest.is_symlink():
        raise ValueError('symlinked position layout')
    if manifest.exists():
        declared = json.loads(manifest.read_text())
        if (not isinstance(declared, dict) or type(declared.get('version')) is not int or
                type(declared.get('round')) is not int or declared != position_layout(number) or
                audit.exists() and protocol != CONVERGENCE_PROTOCOL):
            raise ValueError('position layout manifest differs from protocol')
        nested = number > 1
    else:
        if protocol == CONVERGENCE_PROTOCOL or number > 1 and not audit.exists():
            raise ValueError('missing versioned position layout')
        nested = number > 1 and protocol == NESTED_PROTOCOL
    for author in ('codex', 'claude'):
        wrong = ([directory/(author+'-position.md'), directory/(author+'-isolation'),
                  directory/(author+'-launcher.log')] if nested else [directory/author])
        if any(p.exists() or p.is_symlink() for p in wrong):
            raise ValueError('mixed/unexpected position layout')
    work = directory/agent.lower() if nested else directory
    if directory.is_symlink() or work.is_symlink():
        raise ValueError('symlinked position layout')
    return work


def proposal(s, scope, body, base, inputs, legacy=False):
    import agreement_sources as sources
    if not scope['expected_files']:
        raise ValueError('pilot requires effective expected_files before debate')
    pilot = dict(ISSUE_NUMBER=sources.PLAN_ISSUE, TASK_CODE=s['slice_id'],
                 TASK_TITLE=s['title'], OBJECTIVE=s['objective'], **pilot_branches(s['slice_id']))
    for key, value in pilot.items():
        if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
            raise ValueError('plan '+key+' must be a nonempty single line')
    # Use strict contract fields only; trailing free prose is preserved in positions.
    fields = normalized(body, scope, legacy)
    if not legacy and json.loads(fields['EXPECTED_FILES']) != sorted(scope['expected_files']):
        raise ValueError('position EXPECTED_FILES differs from binding pilot scope')
    text = ''.join(key+': '+value+'\n' for key, value in (*pilot.items(), *fields.items()))
    if sources.descriptors(inputs):
        text += 'EVIDENCE_FILE: '+json.dumps(sources.descriptors(inputs))+'\n'
    return text+'MEASURED_BASE: '+base+'\n'


def selection_question(sid):
    return f'Choose packet for {sid}: A (Codex) or B (Claude)?'


def selection_key(sid, digest):
    return f'PACKET-SELECTION {sid} sha256={digest}'


def selection(owner, sid, directory):
    """Latest applicable record only. Never fall back past malformed/revoked evidence."""
    from packet_agreement import sha
    from plan_owner import CHAIN, PAIR
    from queue_registry import receipt
    if owner is None:
        return None
    directory = Path(directory)
    key = selection_key(sid, hashlib.sha256(capture_receipt(directory/'owner-candidates.json')).hexdigest())
    subject = re.compile(r'(?<![A-Za-z0-9._-])PACKET-SELECTION '+re.escape(sid)+r'(?![A-Za-z0-9._-])')
    blocks = [(span, block) for span, block in owner.blocks()
              if subject.search(block.split('Answer verbatim:', 1)[0])]
    if not blocks:
        return None
    span, block = blocks[-1]
    pair = PAIR.fullmatch(block)
    if not pair or pair[2] != selection_question(sid) or pair[3] not in ('A', 'B'):
        raise ValueError('malformed packet selection question/answer')
    header = pair[1].split(' TELEGRAM ', 1)[0]
    if header != key:
        raise ValueError('owner packet selection does not bind these candidate hashes')
    reference = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
    evidence = receipt(owner, reference)
    return dict(**evidence, choice=pair[3], packet_sha256=sha(directory/('owner-'+pair[3]+'.md')))


def verify_audit(directory, sid, base, scope, final, owner):
    """Replay every round using one bounded byte capture per receipt path."""
    captured = {}
    token = _RECEIPT_CAPTURE_SCOPE.set(captured)
    try:
        return _verify_audit_in_scope(directory, sid, base, scope, final, owner)
    finally:
        _RECEIPT_CAPTURE_SCOPE.reset(token)


def _verify_audit_in_scope(directory, sid, base, scope, final, owner):
    """Replay every round's receipts/context/hashes at admission and on resume."""
    import packet_agreement as pa
    from agreement_producer import position_checks
    directory = Path(directory)
    audit = json.loads((directory/'debate.json').read_text())
    authority = AuthorityContext(audit['slice'], base, owner)
    pa.require(audit['slice']['slice_id'] == sid and authority.scope() == scope and not scope['error'],
               'debate authority context differs')
    pa.require(audit.get('protocol') in (None, NESTED_PROTOCOL, CONVERGENCE_PROTOCOL), 'unknown debate protocol')
    legacy = audit.get('protocol') is None
    rows = audit['rounds']
    pa.require(1 <= len(rows) <= MAX_ROUNDS, 'invalid debate round count')
    previous = None
    runs, instances = set(), set()
    for n, row in enumerate(rows, 1):
        d = directory/f'round-{n}'
        pa.require(row['round'] == n, 'debate rounds not consecutive')
        captured = {}
        receipts = {}
        if n > 1:
            receipts['revision.json'] = capture_receipt(d/'revision.json')
            if not legacy:
                for agent in ('Codex', 'Claude'):
                    work = position_directory(d, agent, n)
                    rel = str((work/'revision.json').relative_to(d))
                    receipts[rel] = capture_receipt(work/'revision.json')
        receipts['status.json'] = capture_receipt(d/'status.json')
        captured.update({key: value for key, value in receipts.items() if key != 'status.json'})
        pa.require(row['files'] == inventory(d, captured), 'debate round changed files')
        pa.require((d/'inputs.md').read_bytes() == (directory/'inputs.md').read_bytes(), 'debate inputs changed')
        bodies = position_checks(d, base, n, reject=False)
        if n == 1:
            for agent in ('codex', 'claude'):
                pa.require(pa.sha(position_directory(directory, agent, 1)/(agent+'-position.md')) ==
                           pa.sha(position_directory(d, agent, n)/(agent+'-position.md')),
                           'initial position changed')
        else:
            context = parse_receipt(receipts['revision.json'])
            pa.require(context == dict(round=n, positions=previous, pilot_scope=scope), 'revision context differs')
            if not legacy:
                latest = dict(previous)
                for agent in ('Codex', 'Claude'):
                    work = position_directory(d, agent, n)
                    pa.require((work/'inputs.md').read_bytes() == (directory/'inputs.md').read_bytes(),
                               'agent revision inputs changed')
                    rel = str((work/'revision.json').relative_to(d))
                    pa.require(parse_receipt(receipts[rel]) ==
                               dict(round=n, positions=latest, pilot_scope=scope), 'agent revision context differs')
                    latest[agent] = bodies[agent]
        for agent in ('codex', 'claude'):
            work = position_directory(d, agent, n)
            meta, _ = pa.document(work/(agent+'-position.md'))
            pa.require(meta['run_id'] not in runs and meta['instance_id'] not in instances, 'debate reused run/instance')
            runs.add(meta['run_id']); instances.add(meta['instance_id'])
        pa.require(row['differences'] == differences(bodies, scope, legacy), 'debate differences changed')
        expected_status = 'agreed' if not row['differences'] and resolved(bodies, scope, legacy) else 'disagreed'
        pa.require(row['status'] == expected_status, 'debate round status changed')
        pa.require(parse_receipt(receipts['status.json']) == row, 'round status receipt changed')
        previous = bodies
    if final is None and audit['resolution'] == 'consensus':
        pa.require(rows[-1]['status'] == 'agreed' and resolved(bodies, scope, legacy), 'debate has no consensus')
        return bodies
    if final is None or audit['resolution'] == 'owner':
        if final is None:
            pa.require(len(rows) == MAX_ROUNDS, 'owner wait requires five rounds')
        verify_candidates(directory, sid, base, scope, audit, bodies)
    if final is None:
        return bodies
    if audit['resolution'] == 'consensus':
        pa.require(not differences(bodies, scope, legacy) and resolved(bodies, scope, legacy), 'debate has no consensus')
        chosen = bodies['Codex']
        expected_selection = None
    else:
        pa.require(audit['resolution'] == 'owner' and len(rows) == MAX_ROUNDS, 'invalid owner debate resolution')
        expected_selection = selection(owner, sid, directory)
        pa.require(expected_selection is not None and expected_selection == audit['owner_selection'], 'unverified owner packet selection')
        chosen = bodies[{'A': 'Codex', 'B': 'Claude'}[expected_selection['choice']]]
    pa.require(resolved(bodies, scope, legacy), 'latest positions have unresolved questions')
    pa.require(final == proposal(audit['slice'], scope, chosen, base, pa.document(directory/'inputs.md')[0], legacy),
               'final differs from debate selection')
    return expected_selection


def verify_candidates(directory, sid, base, scope, audit, bodies):
    import packet_agreement as pa
    manifest = parse_receipt(capture_receipt(directory/'owner-candidates.json'))
    pa.require(manifest == dict(slice_id=sid, base=base, inputs_sha256=pa.sha(directory/'inputs.md'),
                               packets={c: pa.sha(directory/('owner-'+c+'.md')) for c in ('A', 'B')}),
               'owner candidate manifest changed')
    for choice, agent in (('A', 'Codex'), ('B', 'Claude')):
        pa.require((directory/('owner-'+choice+'.md')).read_text() ==
                   proposal(audit['slice'], scope, bodies[agent], base, pa.document(directory/'inputs.md')[0],
                            legacy=audit.get('protocol') is None),
                   'owner candidate differs from latest position')

def inventory(directory, captured=None):
    from packet_agreement import sha
    directory = Path(directory)
    if directory.is_symlink(): raise ValueError('symlinked debate directory')
    result = {}
    for path in directory.rglob('*'):
        if path.is_symlink(): raise ValueError('symlink in debate artifacts')
        if path.is_file() and path != directory/'status.json':
            key = str(path.relative_to(directory))
            result[key] = (__import__('hashlib').sha256(captured[key]).hexdigest()
                           if captured is not None and key in captured else sha(path))
    return result
