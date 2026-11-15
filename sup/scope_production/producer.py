"""Resumable measurement/review/install transaction with injected model effects."""
import fcntl
import json
import os
import re
from pathlib import Path
import tempfile
import uuid
from .contract import (PREFIX, MAX_TOTAL_BYTES, encoded, sha, open_entries, inventory,
                       source, verify_payload, validate_record, required)

from .storage import regular_directory, atomic, immutable, retain
from .phases import phase


def install(plan, slice_, record, provider, replace_digest=None):
    """Validate both reviews before replacing the sole effective per-slice record."""
    validate_record(plan, slice_, record, provider)
    directory = regular_directory(Path(provider.state)/'plan-scopes')
    path = directory/(slice_['slice_id']+'.json')
    raw = encoded(record)
    lockpath = directory/'.lock'
    if lockpath.is_symlink(): raise ValueError('symlinked scope install mutex')
    with lockpath.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_symlink(): raise ValueError('symlinked scope record')
        if path.exists():
            old = path.read_bytes()
            if old == raw: return
            if sha(old) != replace_digest: raise ValueError('replacement requires exact prior scope record digest')
        atomic(path, raw)


def produce(plan, slice_, provider, base, invoke, *, retry=False):
    """Four phases, each with at most three explicit attempts per exact input.

    retry remains a compatibility argument; it cannot bypass proof, backoff or budget.
    """
    from plan_scope_resolution import concrete
    sid = slice_['slice_id']
    if not required(slice_): return dict(status='not-required', slice_id=sid)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', sid): raise ValueError('invalid scope slice id')
    from .context import owner_constraint
    constraint=owner_constraint(slice_,provider)
    from .provenance import snapshot, descriptors
    primary = snapshot(slice_, provider, base)
    tree = inventory(provider, base)
    request = dict(slice_id=sid, objective=slice_['objective'], source_sha256=plan['_source_sha256'], base=base,
                   primary_sources=primary, owner_scope=constraint,
                   original_expected_files=slice_.get('expected_files') or [], open_entries=open_entries(slice_),
                   inventory={p:r for p,r in tree.items() if r['kind'] == 'blob' and r['mode'] in ('100644', '100755')})
    identity = sha(encoded(request))
    directory = regular_directory(Path(provider.state)/'plan-scope-measurements'/sid/identity)
    lockpath = directory/'.lock'
    if lockpath.is_symlink(): raise ValueError('symlinked scope measurement mutex')
    with lockpath.open('a') as lock:
        try:fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            from .phases import Deferred
            raise Deferred('scope phase still owns its process-tree reservation') from None
        existing = Path(provider.state)/'plan-scopes'/(sid+'.json')
        previous = None
        if existing.is_symlink(): raise ValueError('symlinked previous scope record')
        if existing.exists():
            old = existing.read_bytes(); previous = sha(old)
            try:
                payload, metadata = validate_record(plan, slice_, json.loads(old), provider)
                if payload['base'] == base: return dict(status='installed', slice_id=sid, **metadata)
            except (ValueError, KeyError, TypeError, OSError):
                # Never overwrite an unverified or packet-bound resolution.
                # A valid measurement for an older base may be renewed below.
                raise ValueError('existing scope record requires exact validated replacement/reconciliation') from None
        discovered = phase(directory, 'discover', 'Codex', request, invoke, lock.fileno())
        inspect = discovered['answer'].get('inspect')
        if not concrete(inspect) or len(inspect) > 60: raise ValueError('scope discovery requires 1..60 exact repository sources')
        sources = {p:source(provider, base, p, tree) for p in inspect}
        if sum(map(len, sources.values())) > MAX_TOTAL_BYTES: raise ValueError('scope inspection exceeds source byte budget')
        documents = {p:dict(sha256=sha(raw), text=raw.decode()) for p,raw in sources.items()}
        measured = phase(directory, 'measure', 'Codex', dict(request, sources=documents), invoke, lock.fileno())
        answer = measured['answer']
        assembly = directory/'assembly.json'
        if assembly.exists():
            if assembly.is_symlink(): raise ValueError('symlinked scope assembly')
            payload = json.loads(assembly.read_bytes())
        else:
            payload = dict(kind='SCOPE_MEASUREMENT', version=1, **{k:request[k] for k in
                ('slice_id', 'objective', 'source_sha256', 'base', 'original_expected_files', 'open_entries', 'owner_scope')},
                expected_files=answer.get('expected_files'), coverage=answer.get('coverage'), new_paths=answer.get('new_paths'),
                primary_sources=descriptors(primary), measurement_agent=measured['identity'],
                discovery_proof=discovered['proof'], measurement_proof=measured['proof'], author=dict(agent='supervisor', instance=identity))
            verify_payload(plan, slice_, payload, provider)
            immutable(assembly, encoded(payload))
        if (payload.get('measurement_agent') != measured['identity'] or
                any(payload.get(k) != answer.get(k) for k in ('expected_files', 'coverage', 'new_paths'))):
            raise ValueError('saved assembly differs from confirmed measurement response')
        verify_payload(plan, slice_, payload, provider)
        if any(c['path'] not in documents for row in payload['coverage'] for c in row['citations']):
            raise ValueError('measurement cited a source not supplied to the independent reviewers')
        proposal = retain(provider.state, payload)
        reviews = []
        for agent in ('Codex', 'Claude'):
            response = phase(directory, 'review-'+agent.lower(), agent,
                             dict(proposal=payload, proposal_sha256=proposal['evidence_sha256'], sources=documents, primary_sources=primary), invoke, lock.fileno())
            verdict = response['answer']
            # The adapter/orchestrator supplies identity; models cannot grant
            # themselves authority or rewrite the reviewed subject/hash.
            review = dict(kind='SCOPE_MEASUREMENT_REVIEW', reviewer=response['identity'], proof=response['proof'],
                          slice_id=sid, sha256=proposal['evidence_sha256'], head=base, objective=slice_['objective'],
                          open_entries_sha256=sha(encoded(request['open_entries'])),
                          outcome=verdict.get('outcome'), findings=verdict.get('findings'), reason=verdict.get('reason'))
            if not isinstance(review['reason'], str) or not review['reason'].strip(): raise ValueError('scope review needs substantive rationale')
            reviews.append(retain(provider.state, review))
            if review['outcome'] != 'PASS' or review['findings'] != []:
                raise ValueError('scope semantic review refusal retained: '+reviews[-1]['evidence_url'])
        record = dict(proposal=proposal, reviews=reviews)
        install(plan, slice_, record, provider, previous)
        _, metadata = validate_record(plan, slice_, record, provider)
        return dict(status='installed', slice_id=sid, **metadata)
