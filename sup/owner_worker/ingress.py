"""Validate bounded worker envelopes at the central owner ledger boundary."""
import json
import hashlib
import base64
import os
from pathlib import Path
import sys

import jsonschema

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_record

MAX_ENVELOPE_BYTES = 20 * 1024 * 1024
MAX_OWNER_STATE_BYTES = 20 * 1024 * 1024
ENVELOPE_SCHEMA = {
    'type': 'object',
    'required': ['version', 'question_id', 'key', 'question', 'answer', 'origin',
                 'source_head', 'evidence'],
    'additionalProperties': False,
    'properties': {
        'version': {'const': 1},
        'question_id': {'type': 'string', 'minLength': 1, 'maxLength': 128},
        'key': {'type': 'string', 'minLength': 1, 'maxLength': 512},
        'question': {'type': 'string', 'minLength': 1, 'maxLength': 12000},
        'answer': {'type': 'string', 'minLength': 1, 'maxLength': 12000},
        'origin': {'const': 'worker'},
        'source_head': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'evidence': {
            'type': 'object',
            'required': ['inventory_b64', 'sidecar_b64', 'binding_b64'],
            'additionalProperties': False,
            'properties': {
                'inventory_b64': {'type': 'string', 'minLength': 1},
                'sidecar_b64': {'type': 'string', 'minLength': 1},
                'binding_b64': {'type': 'string', 'minLength': 1},
            },
        },
    },
}
VALIDATOR = jsonschema.Draft202012Validator(ENVELOPE_SCHEMA)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('invalid JSON constant: ' + value)


def _read_state(path):
    text = owner_record._snapshot(path, MAX_OWNER_STATE_BYTES)
    return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)


def decode(raw):
    if len(raw) > MAX_ENVELOPE_BYTES:
        raise ValueError('worker envelope exceeds byte limit')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object,
                           parse_constant=_invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('worker envelope malformed JSON') from error
    errors = list(VALIDATOR.iter_errors(value))
    if errors:
        raise ValueError('worker envelope schema refused')
    return value


def _evidence(envelope, state_root):
    evidence = envelope['evidence']
    inventory_raw = _decode(evidence['inventory_b64'], 1024 * 1024)
    sidecar_raw = _decode(evidence['sidecar_b64'], 18 * 1024 * 1024)
    binding_raw = _decode(evidence['binding_b64'], 4096)
    inventory = json.loads(inventory_raw.decode('utf-8'), object_pairs_hook=_unique_object,
                           parse_constant=_invalid_constant)
    sidecar = json.loads(sidecar_raw.decode('utf-8'), object_pairs_hook=_unique_object,
                         parse_constant=_invalid_constant)
    record = {
        'version': inventory.get('version'),
        'generation': inventory.get('generation'),
        'files': inventory.get('files'),
        'owner_evidence': sidecar,
    }
    import decision_inventory
    from owner_channel import _row_origin, require as require_owner

    def provider(path, limit=None, missing=None):
        if path.name == 'decision-inventory.json':
            return inventory_raw
        if path.name == 'decision-owner-evidence.json':
            return sidecar_raw
        if path.name == 'decision-owner-evidence.binding.json':
            return binding_raw
        encoded = inventory.get('files', {}).get(path.name)
        if encoded is not None:
            return decision_inventory._decode_worker_bytes(encoded, decision_inventory.DECISION_BYTES)
        return missing

    validated = decision_inventory.read_worker_evidence(
        state_root, record, read_file=provider)
    rows = validated['chain_rows']
    worker_rows = [row for row in rows if _row_origin(row) == 'worker']
    if not worker_rows:
        raise ValueError('worker evidence has no worker-origin row')
    for row in worker_rows:
        require_owner(
            json.loads(row[4]), rows, state=state_root,
            read_file=lambda path, missing=None: validated['receipts'].get(path.stem, missing)
            if path.parent.name == 'owner-telegram' else provider(path, missing=missing),
            selected_span=row[1])
    if not rows or rows[-1][3] != envelope['source_head']:
        raise ValueError('worker evidence source head differs')


def _decode(value, limit):
    decoded = base64.b64decode(value, validate=True)
    if base64.b64encode(decoded).decode('ascii') != value or len(decoded) > limit:
        raise ValueError('worker evidence encoding invalid')
    return decoded


def _paths():
    tasks = Path(os.environ.get('CODEX_TASKS', '/home/khalid/work/codex-tasks'))
    state = Path(os.environ.get('BALOOT_STATE', '/home/khalid/work/baloot-autopilot3/baloot-state'))
    return (state / 'owner-telegram-state.json', tasks / 'claude-ledger.md',
            tasks / 'owner-answers.chain.tsv', tasks / 'master-plan-v53.json')


def pending():
    state_path, _, _, _ = _paths()
    with owner_record.locked(state_path.parent / '.owner-telegram.lock'):
        state = _read_state(state_path)
        questions = state.get('questions')
        if not isinstance(questions, dict):
            raise ValueError('owner pending questions malformed')
        return [dict(question_id=row['id'], key=row['key'], question=row['question'])
                for row in questions.values()
                if row.get('status') == 'sent' and all(
                    isinstance(row.get(field), str) for field in ('id', 'key', 'question'))]


def submit(raw):
    envelope = decode(raw)
    state_path, ledger, chain, plan = _paths()
    _evidence(envelope, state_path.parent)
    with owner_record.locked(state_path.parent / '.owner-telegram.lock'):
        data = _read_state(state_path)
        questions = data.get('questions')
        if not isinstance(questions, dict):
            raise ValueError('owner pending questions malformed')
        matches = [row for row in questions.values()
                   if row.get('id') == envelope['question_id']]
        if len(matches) == 1 and matches[0].get('status') not in ('sent', 'worker-recording'):
            _quarantine(state_path.parent, raw)
            raise ValueError('duplicate worker response quarantined')
        if len(matches) != 1:
            raise ValueError('worker response is not for one pending central request')
        question = matches[0]
        if question.get('key') != envelope['key'] or question.get('question') != envelope['question']:
            raise ValueError('worker response differs from pending central request')
        answer_digest = hashlib.sha256(envelope['answer'].encode('utf-8')).hexdigest()
        if (question.get('status') == 'worker-recording' and
                question.get('worker_answer_sha256') != answer_digest):
            _quarantine(state_path.parent, raw)
            raise ValueError('conflicting worker response quarantined')
        question['status'] = 'worker-recording'
        question['worker_answer_sha256'] = answer_digest
        owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
        marker = 'WORKER question_id=' + envelope['question_id']
        try:
            receipt = owner_record.record(
                ledger, chain, plan, envelope['key'], envelope['question'], envelope['answer'],
                marker=marker, origin='worker')
        except ValueError as error:
            question['status'] = 'sent'
            question.pop('worker_answer_sha256', None)
            owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
            if 'worker receipt identity collision' in str(error):
                _quarantine(state_path.parent, raw)
                raise ValueError('conflicting worker response quarantined') from error
            raise
        question.update(status='answered', receipt=receipt)
        owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
        return receipt


def _quarantine(state_root, raw):
    directory = state_root / 'owner-worker-quarantine'
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink():
        raise ValueError('symlinked worker quarantine directory')
    owner_record.syncdir(state_root)
    digest = hashlib.sha256(raw).hexdigest()
    target = directory / (digest + '.json')
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        if target.is_symlink() or target.read_bytes() != raw:
            raise ValueError('worker quarantine collision') from None
        return
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    owner_record.syncdir(directory)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args == ['owner-pending-fetch']:
        print(json.dumps(pending(), ensure_ascii=False, separators=(',', ':')))
        return 0
    if args == ['owner-worker-submit']:
        receipt = submit(sys.stdin.buffer.read(MAX_ENVELOPE_BYTES + 1))
        print(json.dumps(receipt, ensure_ascii=False, separators=(',', ':')))
        return 0
    raise ValueError('unapproved owner ingress operation')


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('owner ingress refused: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
