"""Authenticated agent requests for a clarification child question."""
# LIBRARY_ADMISSION: JSON | Python 3.12 stdlib json | loads/dumps | docs received 2026-11-24 | clarification.py
# LIBRARY_ADMISSION: hashing | Python 3.12 stdlib hashlib | sha256/encode | docs received 2026-11-24 | clarification.py
# LIBRARY_ADMISSION: text | stdlib unicodedata 3.12 | name/category/UTF-16 | docs receipt 2026-11-24 | clarification.py
# LIBRARY_ADMISSION: state IO | owner_record/pathlib | lock/atomic/read | docs 2026-11-24 | clarification.py
# LIBRARY_ADMISSION: CLI | argparse 3.12 | Parser/add_argument/parse_args | docs 2026-11-24 | clarification.py
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import unicodedata


def arabic_line(value):
    return (isinstance(value, str) and bool(value.strip()) and '\n' not in value and
            '\r' not in value and len(value) <= 500 and
            len(value.encode('utf-16-le')) // 2 <= 1000 and
            any(unicodedata.category(char).startswith('L') and
                'ARABIC' in unicodedata.name(char, '') for char in value))


def child_question(parent, followup):
    fixed_before = 'سؤال توضيح للسؤال الأصلي “'
    fixed_after = '”: ' + followup + ' أجب عن سؤال التوضيح في سطر واحد.'
    original = parent['question']
    quoted = original
    if len(original) > 1400:
        quoted = original[:1400] + '…'
    question = fixed_before + quoted + fixed_after
    if len(question.encode('utf-16-le')) // 2 > 3900:
        room = 3900 - len((fixed_before + '…' + fixed_after).encode('utf-16-le')) // 2
        prefix = ''
        for char in original:
            if len((prefix + char).encode('utf-16-le')) // 2 > room:
                break
            prefix += char
        question = fixed_before + prefix + '…' + fixed_after
    return question


def _refuse(api, code):
    raise api.Refused(code)


def request(bridge, question_id, followup):
    api = bridge._owner_api
    if (not isinstance(followup, str) or not followup.strip() or
            '\n' in followup or '\r' in followup):
        _refuse(api, 'clarification-text-line')
    try:
        units = len(followup.encode('utf-16-le')) // 2
    except UnicodeError:
        _refuse(api, 'clarification-text-line')
    if len(followup) > 500 or units > 1000:
        _refuse(api, 'clarification-text-length')
    if not arabic_line(followup):
        _refuse(api, 'clarification-text-arabic')
    try:
        bridge.connect()
    except api.Refused:
        _refuse(api, 'clarification-auth')
    with api.locked(bridge.state / '.owner-telegram.lock'):
        try:
            data = bridge.load()
        except (OSError, ValueError, TypeError, RecursionError):
            _refuse(api, 'clarification-state')
        if not isinstance(data, dict) or not isinstance(data.get('questions'), dict):
            _refuse(api, 'clarification-state')
        matches = [(key, row) for key, row in data['questions'].items()
                   if isinstance(row, dict) and row.get('id') == question_id]
        if len(matches) != 1:
            _refuse(api, 'clarification-parent-binding')
        storage_key, parent = matches[0]
        if (not isinstance(parent.get('key'), str) or
                not isinstance(parent.get('question'), str) or
                not isinstance(parent.get('id'), str)):
            _refuse(api, 'clarification-parent-binding')
        from agreement_inputs import question_key
        expected_key = question_key(parent.get('key', '').split(' question=', 1)[0].removeprefix(
            'AGREEMENT-INPUTS '), parent.get('question', ''))
        receipt = parent.get('receipt')
        pending = parent.get('pending')
        try:
            parent_hash = hashlib.sha256(parent['question'].encode()).hexdigest()
        except UnicodeError:
            _refuse(api, 'clarification-parent-binding')
        if (parent.get('key') != expected_key or parent_hash != parent.get('question_sha256') or
                not isinstance(receipt, dict) or
                not isinstance(receipt.get('reference'), str) or not isinstance(pending, dict) or
                pending.get('kind') != 'text'):
            _refuse(api, 'clarification-parent-binding')
        try:
            from plan_owner import Owner, PAIR
            plan = json.loads(bridge.plan.read_bytes()) if bridge.plan.exists() else {}
            owner = Owner(plan, bridge.ledger.read_text, bridge.chain.read_text,
                          state=bridge.state)
            block = owner.block(receipt['reference'])
            pair = PAIR.fullmatch(block)
            if (receipt.get('block') != block or not pair or
                    pair[1].split(' TELEGRAM ', 1)[0] != parent['key'] or
                    pair[2] != parent['question'] or not pair[3].strip()):
                _refuse(api, 'clarification-parent-binding')
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            _refuse(api, 'clarification-parent-binding')
        child = child_question(parent, followup)
        try:
            api.safe_fields(parent['key'], child, 'اعتمد')
        except (ValueError, TypeError, UnicodeError):
            _refuse(api, 'clarification-text-line')
        child_key = ('AGREEMENT-CLARIFICATION ' + question_id + ' receipt=' +
                     hashlib.sha256(receipt['reference'].encode()).hexdigest() + ' revision=1')
        binding = dict(parent_id=question_id, parent_key=parent['key'],
                       parent_question=parent['question'],
                       parent_question_sha256=parent['question_sha256'],
                       parent_receipt=receipt['reference'], child_key=child_key,
                       child_question=child,
                       child_question_sha256=hashlib.sha256(child.encode()).hexdigest(),
                       requested_by=os.getuid(), requested_at=api.time.strftime(
                           '%Y-%m-%dT%H:%M:%SZ', api.time.gmtime()),
                       followup_sha256=hashlib.sha256(followup.encode()).hexdigest(),
                       child_delivery='pending', audit_needed=True)
        if 'clarification' in parent:
            existing = parent['clarification']
            if not isinstance(existing, dict):
                _refuse(api, 'clarification-state')
            if existing.get('followup_sha256') != binding['followup_sha256']:
                _refuse(api, 'clarification-already-requested')
            return existing
        if parent.get('status') != 'answered':
            _refuse(api, 'clarification-parent-state')
        parent['clarification'] = binding
        bridge.save(data)
    try:
        bridge.audit('clarification-requested', request_id=question_id + ':' +
                     binding['child_question_sha256'], actor_uid=os.getuid(),
                     parent_id=question_id, child_id=hashlib.sha256(child_key.encode()).hexdigest(),
                     parent_sha256=parent['question_sha256'],
                     child_sha256=binding['child_question_sha256'])
    except (OSError, ValueError, TypeError):
        return binding
    with api.locked(bridge.state / '.owner-telegram.lock'):
        data = bridge.load()
        current = data['questions'][storage_key]['clarification']
        current['audit_needed'] = False
        bridge.save(data)
    binding['audit_needed'] = False
    return binding


def dispatch(bridge):
    api = bridge._owner_api
    with api.locked(bridge.state / '.owner-telegram.lock'):
        data = bridge.load()
        pending = [(key, row, row.get('clarification')) for key, row in
                   data.get('questions', {}).items() if isinstance(row, dict) and
                   isinstance(row.get('clarification'), dict) and
                   isinstance(row.get('id'), str) and
                   isinstance(row['clarification'].get('child_key'), str) and
                   isinstance(row['clarification'].get('child_question'), str) and
                   isinstance(row['clarification'].get('child_question_sha256'), str)]
        selected = [(key, row, clarification) for key, row, clarification in pending
                    if clarification.get('child_delivery') == 'pending']
    for storage_key, parent, clarification in selected:
        if clarification.get('audit_needed') is True:
            try:
                bridge.audit('clarification-requested', request_id=parent['id'] + ':' +
                             clarification['child_question_sha256'], actor_uid=clarification['requested_by'],
                             parent_id=parent['id'],
                             child_id=hashlib.sha256(clarification['child_key'].encode()).hexdigest(),
                             parent_sha256=parent['question_sha256'],
                             child_sha256=clarification['child_question_sha256'])
            except (OSError, ValueError, TypeError):
                continue
            with api.locked(bridge.state / '.owner-telegram.lock'):
                data = bridge.load()
                data['questions'][storage_key]['clarification']['audit_needed'] = False
                bridge.save(data)
        elif clarification.get('audit_needed') is not False:
            continue
        try:
            child = bridge.ask(clarification['child_key'], clarification['child_question'])
            status = 'sent'
        except (api.Refused, OSError, ValueError, KeyError, TypeError):
            status = 'uncertain'
            try:
                bridge.audit('clarification-child-uncertain', request_id=parent['id'] + ':' +
                             clarification['child_question_sha256'], parent_id=parent['id'],
                             child_sha256=clarification['child_question_sha256'])
            except (OSError, ValueError, TypeError):
                pass
        with api.locked(bridge.state / '.owner-telegram.lock'):
            data = bridge.load()
            current = data['questions'].get(storage_key, {}).get('clarification')
            if current and current.get('child_key') == clarification['child_key']:
                current['child_delivery'] = status
                if status == 'sent':
                    child_row = data['questions'].get(child['id'])
                    if child_row is None:
                        child_row = next((row for row in data['questions'].values()
                                          if row.get('key') == clarification['child_key']), None)
                    if child_row is not None:
                        child_row['clarification_parent'] = dict(
                            parent_id=parent['id'], parent_key=parent['key'],
                            parent_receipt=clarification['parent_receipt'],
                            child_key=clarification['child_key'],
                            child_question=clarification['child_question'],
                            child_question_sha256=clarification['child_question_sha256'],
                            parent_question_sha256=clarification['parent_question_sha256'])
                bridge.save(data)


def main(argv=None):
    support = Path(__file__).resolve().parents[1]
    if str(support) not in sys.path:
        sys.path.insert(0, str(support))
    from owner_telegram import Bridge, CONFIG, TASKS
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['clarify'])
    parser.add_argument('question_id')
    parser.add_argument('followup')
    parser.add_argument('--state', type=Path)
    parser.add_argument('--ledger', type=Path)
    parser.add_argument('--chain', type=Path)
    parser.add_argument('--plan', type=Path)
    parser.add_argument('--config', type=Path)
    args = parser.parse_args(argv)
    env_overrides = tuple(Path(os.environ[name]) if os.environ.get(name) else None for name in (
        'BALOOT_TEST_STATE', 'BALOOT_TEST_LEDGER', 'BALOOT_TEST_CHAIN',
        'BALOOT_TEST_PLAN', 'BALOOT_TEST_CONFIG'))
    overrides = (args.state, args.ledger, args.chain, args.plan, args.config) + env_overrides
    module_path = Path(__file__).resolve()
    landed = (bool(os.environ.get('AP3_LANDED_GENERATION')) or
              any(part in {'generations', 'current'} for part in module_path.parts))
    if any(overrides):
        if os.environ.get('BALOOT_TEST_CLARIFICATION') != '1' or landed:
            raise SystemExit(2)
    if os.environ.get('BALOOT_HOST') != 'khalidWorks':
        print('owner clarification refused', file=sys.stderr)
        return 1
    state = args.state or env_overrides[0] or Path('/home/khalid/work/baloot-autopilot3/baloot-state')
    try:
        metadata = state.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise OSError
        if stat.S_IMODE(metadata.st_mode) != 0o700:
            raise OSError
        store = state / 'owner-telegram-state.json'
        if store.exists() or store.is_symlink():
            store_metadata = store.lstat()
            if (store.is_symlink() or store_metadata.st_uid != os.getuid() or
                    not stat.S_ISREG(store_metadata.st_mode) or
                    stat.S_IMODE(store_metadata.st_mode) != 0o600):
                raise OSError
    except OSError:
        print('owner clarification refused', file=sys.stderr)
        return 1
    bridge = Bridge(state, args.ledger or env_overrides[1] or TASKS/'claude-ledger.md',
                    args.chain or env_overrides[2] or TASKS/'owner-answers.chain.tsv',
                    args.plan or env_overrides[3] or TASKS/'master-plan-v53.json',
                    args.config or env_overrides[4] or CONFIG)
    try:
        request(bridge, args.question_id, args.followup)
        return 0
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, Bridge._owner_api.Refused):
        print('owner clarification refused', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
