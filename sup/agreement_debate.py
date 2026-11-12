"""Deterministic debate content and candidate-bound chained owner selections."""
import json
import re
from pathlib import Path

from packet_fields import POSITION_KEYS, validate_position, pilot_branches

MAX_ROUNDS = 5
REVISION_ATTESTATION = 'revised from shared inputs and both previous positions; I have not read any packet'
NONE = {'none', '[]', 'no', 'لا يوجد'}


def normalized(body, scope):
    fields = validate_position(body)
    fields = {key: ' '.join(value.split()) for key, value in fields.items()}
    fields['EXPECTED_FILES'] = json.dumps(scope['expected_files'], ensure_ascii=False)
    if fields['UNRESOLVED_QUESTIONS'].lower() in NONE:
        fields['UNRESOLVED_QUESTIONS'] = 'none'
    return fields


def differences(bodies, scope):
    a, b = (normalized(bodies[agent], scope) for agent in ('Codex', 'Claude'))
    return [key for key in POSITION_KEYS if a[key] != b[key]]


def resolved(bodies, scope):
    return all(normalized(body, scope)['UNRESOLVED_QUESTIONS'] == 'none' for body in bodies.values())


def proposal(s, scope, body, base, inputs):
    import agreement_sources as sources
    if not scope['expected_files']:
        raise ValueError('pilot requires effective expected_files before debate')
    pilot = dict(ISSUE_NUMBER=sources.PLAN_ISSUE, TASK_CODE=s['slice_id'],
                 TASK_TITLE=s['title'], OBJECTIVE=s['objective'], **pilot_branches(s['slice_id']))
    for key, value in pilot.items():
        if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
            raise ValueError('plan '+key+' must be a nonempty single line')
    # Use strict contract fields only; trailing free prose is preserved in positions.
    fields = normalized(body, scope)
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
    key = selection_key(sid, sha(directory/'owner-candidates.json'))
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


def verify_audit(directory, sid, base, scope, final, owner=None):
    """Replay every round's receipts/context/hashes at admission and on resume."""
    import packet_agreement as pa
    from agreement_producer import position_checks
    directory = Path(directory)
    audit = json.loads((directory/'debate.json').read_text())
    rows = audit['rounds']
    pa.require(1 <= len(rows) <= MAX_ROUNDS, 'invalid debate round count')
    previous = None
    runs, instances = set(), set()
    for n, row in enumerate(rows, 1):
        d = directory/f'round-{n}'
        pa.require(row['round'] == n, 'debate rounds not consecutive')
        pa.require(row['files'] == inventory(d), 'debate round changed files')
        pa.require((d/'inputs.md').read_bytes() == (directory/'inputs.md').read_bytes(), 'debate inputs changed')
        bodies = position_checks(d, base, n, reject=False)
        if n == 1:
            for agent in ('codex', 'claude'):
                pa.require(pa.sha(directory/(agent+'-position.md')) == pa.sha(d/(agent+'-position.md')),
                           'initial position changed')
        else:
            context = json.loads((d/'revision.json').read_text())
            pa.require(context == dict(round=n, positions=previous, pilot_scope=scope), 'revision context differs')
        for agent in ('codex', 'claude'):
            meta, _ = pa.document(d/(agent+'-position.md'))
            pa.require(meta['run_id'] not in runs and meta['instance_id'] not in instances, 'debate reused run/instance')
            runs.add(meta['run_id']); instances.add(meta['instance_id'])
        pa.require(row['differences'] == differences(bodies, scope), 'debate differences changed')
        expected_status = 'agreed' if not row['differences'] and resolved(bodies, scope) else 'disagreed'
        pa.require(row['status'] == expected_status, 'debate round status changed')
        pa.require(json.loads((d/'status.json').read_text()) == row, 'round status receipt changed')
        previous = bodies
    if final is None or audit['resolution'] == 'owner':
        if final is None:
            pa.require(len(rows) == MAX_ROUNDS, 'owner wait requires five rounds')
        verify_candidates(directory, sid, base, scope, audit, bodies)
    if final is None:
        return bodies
    if audit['resolution'] == 'consensus':
        pa.require(not differences(bodies, scope) and resolved(bodies, scope), 'debate has no consensus')
        chosen = bodies['Codex']
        expected_selection = None
    else:
        pa.require(audit['resolution'] == 'owner' and len(rows) == MAX_ROUNDS, 'invalid owner debate resolution')
        expected_selection = selection(owner, sid, directory)
        pa.require(expected_selection is not None and expected_selection == audit['owner_selection'], 'unverified owner packet selection')
        chosen = bodies[{'A': 'Codex', 'B': 'Claude'}[expected_selection['choice']]]
    pa.require(resolved(bodies, scope), 'latest positions have unresolved questions')
    pa.require(final == proposal(audit['slice'], scope, chosen, base, pa.document(directory/'inputs.md')[0]),
               'final differs from debate selection')
    return expected_selection


def verify_candidates(directory, sid, base, scope, audit, bodies):
    import packet_agreement as pa
    manifest = json.loads((directory/'owner-candidates.json').read_text())
    pa.require(manifest == dict(slice_id=sid, base=base, inputs_sha256=pa.sha(directory/'inputs.md'),
                               packets={c: pa.sha(directory/('owner-'+c+'.md')) for c in ('A', 'B')}),
               'owner candidate manifest changed')
    for choice, agent in (('A', 'Codex'), ('B', 'Claude')):
        pa.require((directory/('owner-'+choice+'.md')).read_text() ==
                   proposal(audit['slice'], scope, bodies[agent], base, pa.document(directory/'inputs.md')[0]),
                   'owner candidate differs from latest position')

def inventory(directory):
    from packet_agreement import sha
    directory = Path(directory)
    if directory.is_symlink(): raise ValueError('symlinked debate directory')
    result = {}
    for path in directory.rglob('*'):
        if path.is_symlink(): raise ValueError('symlink in debate artifacts')
        if path.is_file() and path != directory/'status.json':
            result[str(path.relative_to(directory))] = sha(path)
    return result
