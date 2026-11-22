import hashlib
import json
import os
import re
import time

from . import go_support as support
from . import records

_now = time.time
_CHALLENGE = {'schema', 'publication_id', 'token', 'source_profile_sha256', 'holder', 'mode', 'paths',
              'generation', 'claim_generation', 'packet_sha256', 'pr', 'kind', 'worker_peer'}


def _fail(message):
    raise ValueError(message)


_peer = support.peer
_issuer = support.issuer


def _input(value):
    """Bound and normalize every public wire or in-process object."""
    try: raw = support.encode(value)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        _fail('Task GO message shape differs')
    if len(raw) > 65536: _fail('Task GO message exceeds size limit')
    try: return json.loads(raw)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        _fail('Task GO message shape differs')


_task = support.task
_profile = support.profile_identity
_effect = support.effect
_paths = support.paths
_expire = support.expire
_claim = support.claim
_challenge = support.challenge


def begin(state, *, task_code, generation, kind, request_token, session_provider=None,
          profile_provider=None, publication_id=None, mode=None, paths=None, claim=None):
    with records.locked(state):
        _expire(state, _now())
        paths = [] if paths is None else _input(paths)
        _effect(kind, mode, paths)
        if not isinstance(request_token, str) or not re.fullmatch('[0-9a-f]{64}', request_token): _fail('Task GO message shape differs')
        pub = publication_id or os.urandom(16).hex()
        if not isinstance(pub, str) or not re.fullmatch('[0-9a-f]{32}', pub): _fail('Task GO message shape differs')
        session = support.session(session_provider)
        row = _task(state, task_code, generation)
        profile = _profile(state, row, profile_provider)
        claim = _input(claim) if claim is not None else None
        saved_claim = _claim(state, row.get('pr'), claim)
        packet, holder = records.packet(row), records.context(row)
        target, _, _ = _paths(state, generation, pub)
        token_hash = hashlib.sha256(request_token.encode()).hexdigest()
        parent = target.parent
        if parent.exists():
            for other in parent.glob('*.json'):
                prior = records.load(other)
                support.reservation(prior)
                if prior.get('request_token_sha256') == token_hash:
                    if prior.get('phase') != 'starting':
                        _fail('Task GO reservation phase is unknown')
                    if prior.get('peer') != session['peer']:
                        _fail('Task GO authenticated SSH peer differs from reservation')
                    same = (prior.get('holder') == holder and prior.get('packet_sha256') == packet and
                            prior.get('effect_kind') == kind and prior.get('source_profile_sha256') == profile['digest'] and
                            prior.get('mode') == mode and prior.get('paths') == paths and
                            prior.get('pr') == row.get('pr') and prior.get('claim') == saved_claim and
                            prior.get('issuer_key_sha256') == session['issuer_key_sha256'] and
                            prior.get('account') == session['account'])
                    if not same:
                        _fail('Task GO begin replay conflicts with reservation')
                    return prior, _input(_challenge(prior))
                if (prior['phase'] in ('starting', 'registered') and
                        prior['effect_kind'] == kind):
                    _fail('Task GO effect already has unresolved custody')
        if target.exists(): _fail('Task GO begin replay conflicts with reservation')
        token, now = os.urandom(32).hex(), _now()
        reservation = dict(schema='task-publication/v1', publication_id=pub, task_code=task_code,
            generation=generation, packet_sha256=packet, effect_kind=kind, pr=row.get('pr'), claim=saved_claim,
            host=row.get('host'), source_profile_sha256=profile['digest'], holder=holder,
            actor=holder['identity'], peer=session['peer'], issuer_key_sha256=session['issuer_key_sha256'],
            account=session['account'], request_token_sha256=token_hash, token=token,
            token_sha256=hashlib.sha256(token.encode()).hexdigest(), phase='starting', created_at=now,
            deadline=now + 600, custody_deadline=now + 86400, mode=mode, paths=paths)
        challenge = _input(_challenge(reservation))
        records.save(target, reservation)
        return reservation, challenge


def accept(challenge, *, task_row, claim=None, profile_provider=None, actor=None, actual_profile_digest=None):
    challenge = _input(challenge)
    task_row = _input(task_row)
    claim = _input(claim) if claim is not None else None
    if not isinstance(challenge, dict) or set(challenge) != _CHALLENGE:
        _fail('Task GO message shape differs')
    if challenge.get('schema') != 'worker-task-challenge/v1':
        _fail('Task GO challenge schema differs')
    scalars = ('publication_id', 'token', 'source_profile_sha256', 'generation',
               'packet_sha256', 'kind')
    if (any(not isinstance(challenge.get(key), str) for key in scalars) or
            not re.fullmatch('[0-9a-f]{32}', challenge['publication_id']) or
            any(not re.fullmatch('[0-9a-f]{64}', challenge[key])
                for key in ('token', 'source_profile_sha256', 'packet_sha256')) or
            not re.fullmatch('[0-9a-f]{32}', challenge['generation']) or
            not isinstance(challenge.get('holder'), dict) or not isinstance(challenge.get('paths'), list) or
            not isinstance(challenge.get('worker_peer'), list) or len(challenge['worker_peer']) != 4 or
            not all(isinstance(part, str) for part in challenge['worker_peer']) or
            (challenge.get('pr') is not None and type(challenge['pr']) is not int)):
        _fail('Task GO message shape differs')
    _effect(challenge['kind'], challenge['mode'], challenge['paths'])
    if (challenge['generation'] != task_row.get('generation') or
            challenge['packet_sha256'] != records.packet(task_row) or challenge['pr'] != task_row.get('pr') or
            challenge['holder'] != records.context(task_row)):
        _fail('Task GO challenge differs from current Task')
    if claim is None and challenge.get('pr') is not None:
        _fail('Task GO claim is missing')
    if claim is not None:
        try:
            canonical = support.worker_claim(claim)
        except (OSError, ValueError, UnicodeError):
            _fail('Task GO claim is missing')
        if canonical['pr'] != challenge.get('pr'):
            _fail('Task GO claim differs from canonical claim')
        if canonical['generation'] != challenge.get('claim_generation'):
            _fail('Task GO accept claim generation differs')
    elif challenge.get('claim_generation') is not None:
        _fail('Task GO accept claim generation differs')
    ref = task_row.get('source_profile_ref')
    if actual_profile_digest is None:
        profile = support.profile(task_row, profile_provider)
        actual_profile_digest = profile.get('digest') if isinstance(profile, dict) else None
    if not isinstance(ref, dict) or actual_profile_digest != ref.get('digest') or actual_profile_digest != challenge.get('source_profile_sha256'):
        _fail('Task GO profile differs from Task reference')
    actor = _input(actor)
    if not support.actor(actor): _fail('Task GO actor identity differs')
    if actor != challenge['holder'].get('identity'): _fail('Task GO actor differs from Task holder')
    return dict(schema='task-effect-go/v1', publication_id=challenge['publication_id'],
                challenge=challenge, actor={key: actor[key] for key in ('pid', 'boot', 'created')})


def issue(state, message, session_provider=None, profile_provider=None):
    message = _input(message)
    if not isinstance(message, dict) or set(message) != {'schema', 'publication_id', 'challenge', 'actor'} or message.get('schema') != 'task-effect-go/v1':
        _fail('Task GO message shape differs')
    with records.locked(state):
        _expire(state, _now())
        pub = message.get('publication_id')
        if not isinstance(pub, str) or not re.fullmatch('[0-9a-f]{32}', pub):
            _fail('Task GO message shape differs')
        challenge = _input(message.get('challenge'))
        if not isinstance(challenge, dict) or challenge.get('publication_id') != pub:
            _fail('Task GO message shape differs')
        generation = challenge.get('generation')
        if not isinstance(generation, str) or not re.fullmatch('[0-9a-f]{32}', generation):
            _fail('Task GO message shape differs')
        reservation_path, receipt_path, _ = _paths(state, generation, pub)
        try:
            reservation = records.load(reservation_path)
        except (ValueError, UnicodeError, RecursionError):
            _fail('Task GO reservation is corrupt')
        if reservation is None:
            _fail('Task GO reservation or receipt is missing')
        support.reservation(reservation)
        if reservation.get('phase') not in ('starting', 'registered'):
            _fail('Task GO reservation phase is unknown')
        session = support.session(session_provider)
        try:
            row = _task(state, reservation['task_code'], reservation['generation'])
            profile = _profile(state, row, profile_provider)
            claim = _claim(state, row.get('pr'), reservation.get('claim'))
        except ValueError:
            _fail('Task GO reservation differs from current Task')
        if support.binding_differs(reservation, row, profile, claim):
            _fail('Task GO reservation differs from current Task')
        if session['peer'] != reservation['peer'] or session['issuer_key_sha256'] != reservation['issuer_key_sha256'] or session['account'] != reservation['account']:
            _fail('Task GO authenticated SSH peer differs from reservation')
        expected = _input(_challenge(reservation))
        actor = message.get('actor')
        if challenge != expected or not support.actor(actor) or actor != reservation['actor']:
            _fail('Task GO challenge differs from reservation')
        wanted = support.receipt(message, reservation)
        try:
            saved = records.load(receipt_path)
        except (ValueError, UnicodeError, RecursionError):
            _fail('Task GO replay conflicts with durable receipt')
        if saved is None:
            if reservation['phase'] == 'registered':
                _fail('Task GO replay conflicts with durable receipt')
            records.save(receipt_path, wanted)
        elif saved != wanted:
            _fail('Task GO replay conflicts with durable receipt')
        if reservation['phase'] != 'registered':
            records.save(reservation_path, dict(reservation, phase='registered', registered_at=_now()))
        return wanted


def finish(state, publication_id, task_code, generation, completion, profile_provider=None):
    completion = _input(completion)
    with records.locked(state):
        _expire(state, _now())
        if (not isinstance(publication_id, str) or not re.fullmatch('[0-9a-f]{32}', publication_id) or
                not isinstance(task_code, str) or not isinstance(generation, str) or not re.fullmatch('[0-9a-f]{32}', generation)):
            _fail('Task GO message shape differs')
        reservation_path, receipt_path, completion_path = _paths(state, generation, publication_id)
        try:
            reservation = records.load(reservation_path)
            saved_receipt = records.load(receipt_path)
            saved_completion = records.load(completion_path)
        except (ValueError, UnicodeError, RecursionError):
            _fail('Task GO reservation or receipt is missing')
        if reservation is None or saved_receipt is None:
            _fail('Task GO reservation or receipt is missing')
        support.reservation(reservation)
        if reservation.get('task_code') != task_code or reservation.get('generation') != generation or reservation.get('publication_id') != publication_id:
            _fail('Task GO reservation differs from current Task')
        if reservation['phase'] not in ('registered', 'completed'):
            _fail('Task GO reservation phase is unknown')
        try:
            row = _task(state, task_code, generation)
            profile = _profile(state, row, profile_provider)
            claim = _claim(state, row.get('pr'), reservation.get('claim'))
        except ValueError:
            _fail('Task GO reservation differs from current Task')
        if support.binding_differs(reservation, row, profile, claim):
            _fail('Task GO reservation differs from current Task')
        if (not isinstance(saved_receipt, dict) or saved_receipt.get('publication_id') != publication_id or
                saved_receipt.get('task_code') != task_code or saved_receipt.get('generation') != generation or
                saved_receipt.get('packet_sha256') != reservation['packet_sha256']):
            _fail('Task GO reservation or receipt is missing')
        if saved_completion is not None:
            if saved_completion != completion:
                _fail('Task GO completion replay differs')
            if reservation['phase'] != 'completed':
                records.save(reservation_path, dict(reservation, phase='completed', completed_at=_now()))
            return saved_completion
        if not isinstance(completion, dict) or completion.get('publication_id') != publication_id or completion.get('task_code') != task_code or completion.get('generation') != generation:
            _fail('Task GO completion identity differs')
        actor = completion.get('actor')
        if not support.actor(actor) or actor != reservation['actor']:
            _fail('Task GO completion identity differs')
        if reservation['phase'] == 'completed':
            _fail('Task GO completion replay differs')
        records.save(completion_path, completion)
        records.save(reservation_path, dict(reservation, phase='completed', completed_at=_now()))
        return completion
