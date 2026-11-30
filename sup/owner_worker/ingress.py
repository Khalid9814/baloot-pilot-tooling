"""Validate bounded worker envelopes at the central owner ledger boundary."""
import json
import hashlib
import os
from pathlib import Path
import stat
import sys
import time

import jsonschema

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
# LIBRARY_ADMISSION: strict JSON input/output | repo:sup/decision_inventory.py#_unique_json_object +
#     #_reject_json_constant + json | json.loads(object_pairs_hook=..., parse_constant=...), json.dumps |
#     Python 3.12 json docs and repository helpers checked 2026-11-27 | sup/owner_worker/ingress.py
# LIBRARY_ADMISSION: worker evidence base64 | repo:sup/decision_inventory.py#_decode_worker_bytes |
#     _decode_worker_bytes(value, limit) | Python 3.12 base64 docs and helper checked 2026-11-27 |
#     sup/owner_worker/ingress.py
# LIBRARY_ADMISSION: SHA-256 identities | hashlib | hashlib.sha256(data).hexdigest() |
#     Python 3.12 hashlib docs checked 2026-11-27 | sup/owner_worker/ingress.py
# LIBRARY_ADMISSION: durable writes | repo:sup/owner_record.py#atomic + #syncdir |
#     atomic(path, raw), syncdir(path) | repository helpers checked 2026-11-27 | sup/owner_worker/ingress.py
# LIBRARY_ADMISSION: envelope schema | jsonschema@4.10.3 |
#     Draft202012Validator(schema).iter_errors(value) | jsonschema 4.10.3 docs checked 2026-11-27 |
#     sup/owner_worker/ingress.py
# LIBRARY_ADMISSION: owner block parsing | repo:sup/plan_owner.py#PAIR |
#     PAIR.fullmatch(block) | existing repository parser checked 2026-11-27 | sup/owner_worker/ingress.py
import owner_record
from owner_telegram_parts.operation_state import derive_operation
import decision_inventory
from decision_inventory import _reject_json_constant, _unique_json_object
from owner_channel import _row_origin, require as require_owner, state_root
from agreement_sources import TASKS
from plan_owner import PAIR, CHAIN

MAX_ENVELOPE_BYTES = 20 * 1024 * 1024
MAX_OWNER_STATE_BYTES = 20 * 1024 * 1024
ENVELOPE_SCHEMA = {
    'type': 'object',
    'required': ['version', 'storage_key', 'question_id', 'key', 'question', 'answer', 'origin',
                 'source_head', 'evidence'],
    'additionalProperties': False,
    'properties': {
        'version': {'const': 1},
        'storage_key': {'type': 'string', 'minLength': 1, 'maxLength': 512,
                        'pattern': '^[^\\x00-\\x1f\\x7f«»]+$'},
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


def _read_state(path):
    text = owner_record._snapshot(path, MAX_OWNER_STATE_BYTES)
    return json.loads(text, object_pairs_hook=_unique_json_object,
                      parse_constant=_reject_json_constant)


def decode(raw):
    if len(raw) > MAX_ENVELOPE_BYTES:
        raise ValueError('worker envelope exceeds byte limit')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('worker envelope malformed JSON') from error
    errors = list(VALIDATOR.iter_errors(value))
    if errors:
        raise ValueError('worker envelope schema refused')
    return value


def _evidence(envelope, state_root):
    evidence = envelope['evidence']
    inventory_raw = decision_inventory._decode_worker_bytes(
        evidence['inventory_b64'], 1024 * 1024)
    sidecar_raw = decision_inventory._decode_worker_bytes(
        evidence['sidecar_b64'], 18 * 1024 * 1024)
    binding_raw = decision_inventory._decode_worker_bytes(evidence['binding_b64'], 4096)
    inventory = json.loads(inventory_raw.decode('utf-8'), object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant)
    sidecar = json.loads(sidecar_raw.decode('utf-8'), object_pairs_hook=_unique_json_object,
                         parse_constant=_reject_json_constant)
    record = {
        'version': inventory.get('version'),
        'generation': inventory.get('generation'),
        'files': inventory.get('files'),
        'owner_evidence': sidecar,
    }
    def provider(path, limit=None, missing=None):
        if path.name == 'decision-inventory.json':
            return inventory_raw
        if path.name == 'decision-owner-evidence.json':
            return sidecar_raw
        if path.name == 'decision-owner-evidence.binding.json':
            return binding_raw
        encoded = inventory.get('files', {}).get(path.name)
        if encoded is not None:
            return decision_inventory._decode_worker_bytes(
                encoded, decision_inventory.DECISION_BYTES)
        return missing

    validated = decision_inventory.read_worker_evidence(
        state_root, record, read_file=provider)
    rows = validated['chain_rows']
    worker_rows = [row for row in rows if _row_origin(row) == 'worker']
    if not worker_rows:
        raise ValueError('worker evidence has no worker-origin row')
    bound = []
    for row in worker_rows:
        block = json.loads(row[4])
        require_owner(
            block, rows, state=state_root,
            read_file=lambda path, missing=None: validated['receipts'].get(path.stem, missing)
            if path.parent.name == 'owner-telegram' else provider(path, missing=missing),
            selected_span=row[1])
        pair = PAIR.fullmatch(block)
        if pair is None:
            continue
        key_marker = ' WORKER question_id=' + envelope['question_id'] + ' storage_key=' + envelope['storage_key']
        owner_key = pair[1]
        if not owner_key.endswith(key_marker):
            continue
        key = owner_key[:-len(key_marker)]
        bound.append((key, pair[2], pair[3]))
    if len(bound) != 1 or bound[0] != (
            envelope['key'], envelope['question'], envelope['answer']):
        raise ValueError('worker envelope differs from validated worker answer')
    if not rows or rows[-1][3] != envelope['source_head']:
        raise ValueError('worker evidence source head differs')
    return bound[0]


def _paths():
    state = state_root()
    return (state / 'owner-telegram-state.json', TASKS / 'claude-ledger.md',
            TASKS / 'owner-answers.chain.tsv', TASKS / 'master-plan-v53.json')


def pending():
    state_path, _, _, _ = _paths()
    with owner_record.locked(state_path.parent / '.owner-telegram.lock'):
        state = _read_state(state_path)
        questions = state.get('questions')
        if not isinstance(questions, dict):
            raise ValueError('owner pending questions malformed')
        return [dict(storage_key=key, question_id=row['id'], key=row['key'], question=row['question'])
                for key, row in questions.items()
                if isinstance(row, dict) and row.get('status') == 'sent'
                and isinstance(key, str) and 0 < len(key) <= 512
                and all(
                    isinstance(row.get(field), str) for field in ('id', 'key', 'question'))]


def submit(raw):
    envelope = decode(raw)
    state_path, ledger, chain, plan = _paths()
    bound_key, bound_question, bound_answer = _evidence(envelope, state_path.parent)
    with owner_record.locked(state_path.parent / '.owner-telegram.lock'):
        data = _read_state(state_path)
        questions = data.get('questions')
        if not isinstance(questions, dict):
            raise ValueError('owner pending questions malformed')
        question = questions.get(envelope['storage_key'])
        if not isinstance(question, dict):
            raise ValueError('worker response is not for one pending central request')
        if question.get('status') == 'answered':
            _quarantine(state_path.parent, raw)
            raise ValueError('duplicate worker response quarantined')
        if question.get('status') not in ('sent', 'worker-recording'):
            raise ValueError('worker response is not for one pending central request')
        if (question.get('id') != envelope['question_id'] or question.get('key') != envelope['key']
                or question.get('question') != envelope['question']):
            raise ValueError('worker response differs from pending central request')
        answer_digest = hashlib.sha256(bound_answer.encode('utf-8')).hexdigest()
        if (question.get('status') == 'worker-recording' and
                question.get('worker_answer_sha256') != answer_digest):
            _quarantine(state_path.parent, raw)
            raise ValueError('conflicting worker response quarantined')
        prior = dict(question)
        duplicate = question.get('status') == 'worker-recording'
        question['status'] = 'worker-recording'
        question['worker_answer_sha256'] = answer_digest
        if not duplicate:
            _stamp_operation(question, prior)
        owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
        marker = 'WORKER question_id=' + envelope['question_id'] + ' storage_key=' + envelope['storage_key']
        try:
            receipt = owner_record.record(
                ledger, chain, plan, bound_key, bound_question, bound_answer,
                marker=marker, origin='worker')
        except ValueError as error:
            prior = dict(question)
            question['status'] = 'sent'
            question.pop('worker_answer_sha256', None)
            _stamp_operation(question, prior)
            owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
            if 'worker receipt identity collision' in str(error):
                _quarantine(state_path.parent, raw)
                raise ValueError('conflicting worker response quarantined') from error
            raise
        prior = dict(question)
        question.update(status='answered', receipt=receipt)
        _stamp_operation(question, prior)
        owner_record.atomic(state_path, json.dumps(data, ensure_ascii=False).encode())
        chain_text = owner_record._snapshot(chain, owner_record.MAX_CHAIN_BYTES)
        rows = CHAIN.decode(chain_text)
        matched = [row for row in rows if row[1].split('-')[0] == str(receipt['line'])
                   and json.loads(row[4]) == receipt['block']]
        if len(matched) != 1:
            raise ValueError('worker receipt reconciliation failed')
        return build_receipt(envelope, raw, receipt, matched[0][3])


def _stamp_operation(row, prior):
    stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    try:
        fields = derive_operation(row, prior, stamp, time.time(),
                                  (False, False, False, False, False))
    except Exception:
        fallback = {'id': row.get('id'), 'status': row.get('status')}
        fields = derive_operation(fallback, None, stamp, time.time(),
                                  (False, False, False, False, False))
        fields.pop('last_transition_at', None)
        row.pop('last_transition_at', None)
    row.update(fields)


def build_receipt(envelope, raw, record_receipt, chain_sha256, answer=None):
    block = record_receipt['block']
    answer = envelope['answer'] if answer is None else answer
    return dict(line=record_receipt['line'], timestamp=record_receipt['timestamp'],
                reference=record_receipt['reference'], block=block,
                storage_key=envelope['storage_key'], question_id=envelope['question_id'],
                envelope_sha256=hashlib.sha256(raw).hexdigest(),
                answer_sha256=hashlib.sha256(answer.encode('utf-8')).hexdigest(),
                block_sha256=hashlib.sha256(block.encode('utf-8')).hexdigest(),
                chain_sha256=chain_sha256)


def reconcile(raw):
    envelope = decode(raw)
    state_path, ledger, chain, plan = _paths()
    try:
        with owner_record.locked(state_path.parent / '.owner-telegram.lock'):
            before = [owner_record._snapshot(path, limit) for path, limit in (
                (state_path, MAX_OWNER_STATE_BYTES), (ledger, owner_record.MAX_LEDGER_BYTES),
                (chain, owner_record.MAX_CHAIN_BYTES), (plan, owner_record.MAX_PLAN_BYTES))]
            state = json.loads(before[0], object_pairs_hook=_unique_json_object,
                               parse_constant=_reject_json_constant)
            questions = state.get('questions')
            if not isinstance(questions, dict):
                raise ValueError('proof')
            row_state = questions.get(envelope['storage_key'])
            if not isinstance(row_state, dict):
                raise ValueError('proof')
            persisted_receipt = row_state.get('receipt')
            if not isinstance(persisted_receipt, dict):
                raise ValueError('proof')
            if (row_state.get('status') != 'answered' or row_state.get('id') != envelope['question_id']
                    or row_state.get('key') != envelope['key'] or row_state.get('question') != envelope['question']):
                raise ValueError('proof')
            policy = owner_record._policy(plan, before[2])
            expected = CHAIN.inventory(before[1], policy)
            CHAIN.verify(before[2], expected)
            rows = CHAIN.decode(before[2])
            matches = []
            for row in rows:
                block = json.loads(row[4])
                if (row[1].split('-')[0] != str(persisted_receipt['line'])
                        or not row[2] or block != persisted_receipt['block']):
                    continue
                matches.append((row, block))
            if len(matches) != 1:
                raise ValueError('proof')
            row, block = matches[0]
            origin = CHAIN.row_origin(row)
            if origin not in ('central', 'legacy', 'worker'):
                raise ValueError('proof')
            pair = PAIR.fullmatch(block)
            if pair is None:
                raise ValueError('proof')
            row_receipt = owner_record.receipt(int(row[1].split('-')[0]), block)
            if any(persisted_receipt.get(field) != row_receipt[field]
                   for field in ('line', 'timestamp', 'reference', 'block')):
                raise ValueError('proof')
            central_marker = ' TELEGRAM update_id='
            if origin in ('central', 'legacy') and not pair[1].startswith(
                    row_state['key'] + central_marker):
                raise ValueError('proof')
            if pair[2] != row_state['question']:
                raise ValueError('proof')
            if origin == 'worker':
                marker = ('WORKER question_id=' + envelope['question_id']
                          + ' storage_key=' + envelope['storage_key'])
                if pair[1] != row_state['key'] + ' ' + marker:
                    raise ValueError('proof')
            base_receipt = dict(persisted_receipt)
            result = build_receipt(envelope, raw, base_receipt, row[3], answer=pair[3])
            after = [owner_record._snapshot(path, limit) for path, limit in (
                (state_path, MAX_OWNER_STATE_BYTES), (ledger, owner_record.MAX_LEDGER_BYTES),
                (chain, owner_record.MAX_CHAIN_BYTES), (plan, owner_record.MAX_PLAN_BYTES))]
            if before != after:
                raise ValueError('proof')
            return result
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError('worker receipt reconciliation failed') from error


def _quarantine(state_root, raw):
    directory = state_root / 'owner-worker-quarantine'
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink():
        raise ValueError('symlinked worker quarantine directory')
    owner_record.syncdir(state_root)
    digest = hashlib.sha256(raw).hexdigest()
    target = directory / (digest + '.json')
    count = 0
    size = 0
    found = False
    with os.scandir(directory) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('worker quarantine entry is not a regular file')
            count += 1
            size += info.st_size
            if entry.name == target.name:
                found = True
                if Path(entry.path).read_bytes() != raw:
                    raise ValueError('worker quarantine collision')
    if found:
        return
    if count >= 128:
        raise ValueError('worker quarantine entry limit exceeded')
    if size + len(raw) > 64 * 1024 * 1024:
        raise ValueError('worker quarantine byte limit exceeded')
    owner_record.atomic(target, raw)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args == ['owner-pending-fetch']:
        print(json.dumps(pending(), ensure_ascii=False, separators=(',', ':')))
        return 0
    if args == ['owner-worker-submit']:
        receipt = submit(sys.stdin.buffer.read(MAX_ENVELOPE_BYTES + 1))
        print(json.dumps(receipt, ensure_ascii=False, separators=(',', ':')))
        return 0
    if args == ['owner-worker-reconcile']:
        receipt = reconcile(sys.stdin.buffer.read(MAX_ENVELOPE_BYTES + 1))
        print(json.dumps(receipt, ensure_ascii=False, separators=(',', ':')))
        return 0
    raise ValueError('unapproved owner ingress operation')


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('owner ingress refused: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
