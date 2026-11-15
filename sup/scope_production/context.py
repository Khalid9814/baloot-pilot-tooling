"""Current owner/source context for scope, matching the agreement and replay routes."""
from pathlib import Path
from .contract import sha


def provider(plan,args):
    from plan_evidence import TASKS
    from plan_next_parts.source_context import provider as contextual
    return contextual(args,plan,args.state,args.repo,[],[],TASKS)


def owner_constraint(slice_,provider):
    # Before the measurement guard is introduced, the existing effective scope
    # function is exactly the Owner-only verifier. Measurement integration
    # later rewires this import.
    from plan_scope import effective_expected_files as owner_expected_files
    owner=getattr(provider,'owner',None)
    original=(slice_.get('scope_measurement') or {}).get('original_expected_files',slice_.get('expected_files') or [])
    scope=owner_expected_files(dict(slice_,expected_files=original),owner)
    if scope['error']:raise ValueError(scope['error'])
    if not scope.get('evidence_url'):return None
    approved=scope['expected_files']
    if not set(original)<=set(approved):
        raise ValueError('current PLAN-SCOPE removes original exact paths; reconcile authority before measurement')
    raw=owner.block(scope['evidence_url']).encode()
    return dict(expected_files=approved,source=scope['evidence_url'],sha256=sha(raw),verbatim=raw.decode())
