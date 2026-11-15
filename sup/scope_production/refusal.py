"""Supervisor-only semantic refusal receipts, independently proven by phase evidence."""
import json
import re
import time
from pathlib import Path
from .contract import encoded,sha,record_artifact,verify_payload
from .phases import SemanticRefusal,confirmed_refusal
from .waiting import number


def path(state,nonce):
    if not isinstance(nonce,str) or not re.fullmatch('[0-9a-f]{32}',nonce):
        raise ValueError('invalid scope refusal nonce')
    return Path(state)/'plan-scope-refusals'/(nonce+'.json')


def publish(args,error):
    from .storage import atomic,regular_directory
    if type(error) is not SemanticRefusal:raise ValueError('unproven scope refusal classification')
    binding=getattr(args,'attempt_binding',None);nonce=getattr(args,'attempt_nonce',None)
    if binding is None and nonce is None:return  # standalone CLI retains the review/phase proof only
    if not isinstance(binding,str) or not re.fullmatch('[0-9a-f]{64}',binding):
        raise ValueError('invalid scope refusal input binding')
    target=path(args.state,nonce);regular_directory(target.parent)
    atomic(target,encoded(dict(version=1,kind='SCOPE_CHILD_SEMANTIC_REFUSAL',nonce=nonce,
        input_sha256=binding,slice_id=args.measure_slice,created=time.time(),review=error.review)))


def consume(args,plan,slice_,base,expected,transport,finished):
    """Exit code/stdout/status cannot establish a permanent dispute."""
    from agreement_sources import read_regular
    from .context import provider as source_provider,owner_constraint
    from .authority import current,unchanged
    from .provenance import snapshot,descriptors
    from . import proof_policy
    target=path(args.state,transport['child_nonce'])
    receipt=json.loads(read_regular(target.parent,target.name))
    identity=dict(version=1,kind='SCOPE_CHILD_SEMANTIC_REFUSAL',nonce=transport['child_nonce'],
                  input_sha256=transport['input_sha256'],slice_id=slice_['slice_id'])
    if (not isinstance(receipt,dict) or set(receipt)!=set(identity)|{'created','review'} or
            any(receipt.get(k)!=v for k,v in identity.items()) or not number(receipt.get('created')) or
            not number(transport.get('started')) or not number(finished) or
            not transport['started']<=receipt['created']<=finished):
        raise ValueError('scope refusal receipt is malformed, stale or mismatched')
    provider=source_provider(plan,args)
    with unchanged(provider):
        row,effective,view,_=current(provider,slice_['slice_id'],base)
        review=record_artifact(view,receipt['review'])
        reply,payload,transaction=proof_policy.refusal(effective,row,review,view,base)
        confirmed_refusal(args.state,row['slice_id'],transaction,reply,review)
        # Full proofs may be lengthy; compare current source/Owner after them too.
        verify_payload(effective,row,payload,view)
        actual=dict(source_sha256=effective['_source_sha256'],slice_sha256=sha(encoded(row)),
                    owner_scope=owner_constraint(row,view),primary_sources=descriptors(snapshot(row,view,base)))
        if actual!=expected:raise ValueError('scope refusal no longer binds the current source')
    return receipt
