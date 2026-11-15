"""Resumable measurement/review/install transaction with injected model effects."""
import fcntl
import json
import os
import re
from pathlib import Path
import tempfile
import uuid
from .contract import (PREFIX, MAX_TOTAL_BYTES, encoded, sha, open_entries, inventory,
                       source, verify_payload, validate_record, required, record_artifact)

from .storage import regular_directory, atomic, immutable, retain
from .phases import phase, SemanticRefusal
from .proof_policy import negative_review


def install(plan, slice_, record, provider, replace_digest=None):
    """Validate both reviews before replacing the sole effective per-slice record."""
    from .authority import source,unchanged,current_base
    base=record_artifact(provider,record['proposal'])['base']
    current_base(provider,base)
    current,expected=source(plan,slice_,provider,base)
    if expected!=replace_digest:raise ValueError('scope replacement identity changed before install')
    validate_record(plan, slice_, record, current)
    directory = regular_directory(Path(provider.state)/'plan-scopes')
    path = directory/(slice_['slice_id']+'.json')
    raw = encoded(record)
    lockpath = directory/'.lock'
    if lockpath.is_symlink(): raise ValueError('symlinked scope install mutex')
    with lockpath.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with unchanged(provider,base=base):
            current,expected=source(plan,slice_,provider,record_artifact(provider,record['proposal'])['base'])
            if expected!=replace_digest:raise ValueError('scope replacement identity changed inside install lock')
            payload,_=validate_record(plan,slice_,record,current)
            # Full proof verification may be lengthy. Recheck authority and current
            # source bytes after it, before either installing or accepting a no-op.
            current,expected=source(plan,slice_,provider,payload['base'])
            if expected!=replace_digest:raise ValueError('scope replacement identity changed after proof verification')
            verify_payload(plan,slice_,payload,current)
            # Recheck cited bytes even if they changed at the end of payload validation.
            from .provenance import verify as verify_primary
            verify_primary(slice_,payload,current)
            if path.is_symlink(): raise ValueError('symlinked scope record')
            if path.exists():
                old = path.read_bytes()
                if old == raw: return
                if sha(old) != replace_digest: raise ValueError('replacement requires exact prior scope record digest')
        # A late Owner/root/completion change must fail before active publication.
        if path.is_symlink():raise ValueError('symlinked scope record')
        if (sha(path.read_bytes()) if path.exists() else None)!=replace_digest:
            raise ValueError('scope wrapper changed before atomic install')
        from .partitions import stage
        pending=stage(current,slice_,record,replace_digest)
        if pending:return pending
        atomic(path, raw)


def produce(plan, slice_, provider, base, invoke, *, retry=False):
    """Four phases, each with at most three explicit attempts per exact input.

    retry remains a compatibility argument; it cannot bypass proof, backoff or budget.
    """
    from plan_scope_resolution import concrete
    sid = slice_['slice_id']
    if not required(slice_): return dict(status='not-required', slice_id=sid)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', sid): raise ValueError('invalid scope slice id')
    from .authority import source as current_source, unchanged
    verified_provider,replacement=current_source(plan,slice_,provider,base)
    from .context import owner_constraint
    constraint=owner_constraint(slice_,verified_provider)
    from .provenance import snapshot, descriptors
    primary = snapshot(slice_, provider, base)
    tree = inventory(provider, base)
    request = dict(slice_id=sid, objective=slice_['objective'], source_sha256=plan['_source_sha256'], base=base,
                   primary_sources=primary, owner_scope=constraint,
                   original_expected_files=slice_.get('expected_files') or [], open_entries=open_entries(slice_),
                   inventory={p:r for p,r in tree.items() if r['kind'] == 'blob' and r['mode'] in ('100644', '100755')})
    from .source_context import canonical, digest
    request.update(source_context=canonical(plan,slice_),source_context_sha256=digest(plan,slice_))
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
        if replacement is not None and not existing.exists():
            raise ValueError('verified previous scope record disappeared before renewal')
        if existing.is_symlink(): raise ValueError('symlinked previous scope record')
        if existing.exists():
            old = existing.read_bytes(); previous = sha(old)
            if previous!=replacement:raise ValueError('verified previous scope record changed before renewal')
            try:
                with unchanged(provider,base=base):
                    payload, metadata = validate_record(plan, slice_, json.loads(old), provider)
                    current,expected=current_source(plan,slice_,provider,base)
                    if expected!=previous:raise ValueError('scope replacement identity changed during resume verification')
                    verify_payload(plan,slice_,payload,current)
                    if payload['base'] == base: return dict(status='installed', slice_id=sid, **metadata)
            except (ValueError, KeyError, TypeError, OSError):
                # Never overwrite an unverified or packet-bound resolution.
                # A valid measurement for an older base may be renewed below.
                raise ValueError('existing scope record requires exact validated replacement/reconciliation') from None
        discovered = phase(directory, 'discover', 'Codex', request, invoke, lock.fileno())
        inspect = discovered['answer'].get('inspect')
        if not concrete(inspect) or len(inspect) > 60: raise ValueError('scope discovery requires 1..60 exact repository sources')
        sources = {}
        for path in inspect:
            remaining=MAX_TOTAL_BYTES-sum(map(len,sources.values()))
            sources[path]=source(provider,base,path,tree,remaining=remaining)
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
                ('slice_id', 'objective', 'source_sha256', 'source_context_sha256', 'base', 'original_expected_files', 'open_entries', 'owner_scope')},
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
                             dict(proposal=payload, proposal_sha256=proposal['evidence_sha256'], sources=documents, primary_sources=primary, source_context=request['source_context']), invoke, lock.fileno())
            verdict = response['answer']
            # The adapter/orchestrator supplies identity; models cannot grant
            # themselves authority or rewrite the reviewed subject/hash.
            review = dict(kind='SCOPE_MEASUREMENT_REVIEW', reviewer=response['identity'], proof=response['proof'],
                          slice_id=sid, sha256=proposal['evidence_sha256'], head=base, objective=slice_['objective'],
                          open_entries_sha256=sha(encoded(request['open_entries'])),
                          outcome=verdict.get('outcome'), findings=verdict.get('findings'), reason=verdict.get('reason'))
            if not isinstance(review['reason'], str) or not review['reason'].strip(): raise ValueError('scope review needs substantive rationale')
            reviews.append(retain(provider.state, review))
            if negative_review(review):
                raise SemanticRefusal('scope semantic review refusal retained: '+reviews[-1]['evidence_url'],reviews[-1])
        record = dict(proposal=proposal, reviews=reviews)
        pending=install(plan, slice_, record, provider, previous)
        with unchanged(provider,base=base):
            payload, metadata = validate_record(plan, slice_, record, provider)
            current,expected=current_source(plan,slice_,provider,base)
            if expected!=(previous if pending else sha(encoded(record))):raise ValueError('scope record changed during final verification')
            verify_payload(plan,slice_,payload,current)
            if pending:return dict(status='pending-partition',slice_id=sid,pending=pending,reason='New supervisor partition receipts required before atomic activation')
            return dict(status='installed', slice_id=sid, **metadata)
