"""Unwired, fail-closed Task effect GO protocol."""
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
        claim = canonical
    elif challenge.get('claim_generation') is not None:
        _fail('Task GO accept claim generation differs')
    ref = task_row.get('source_profile_ref')
    digest = actual_profile_digest
    if digest is None:
        profile = support.profile(task_row, profile_provider)
        digest = profile.get('digest') if isinstance(profile, dict) else None
    if not isinstance(ref, dict) or digest != ref.get('digest') or digest != challenge.get('source_profile_sha256'):
        _fail('Task GO profile differs from Task reference')
    actor = _input(actor)
    if not support.actor(actor): _fail('Task GO actor identity differs')
    if actor != challenge['holder'].get('identity'): _fail('Task GO actor differs from Task holder')
    return dict(schema='task-effect-go/v1', publication_id=challenge['publication_id'],
                challenge=challenge, actor={key: actor[key] for key in ('pid', 'boot', 'created')})
