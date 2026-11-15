"""Typed child wait receipts bind a single transport to the current input identity."""
import json
import math
import re
import time
from pathlib import Path
from .contract import encoded


def number(value):
    return type(value) in (int,float) and math.isfinite(value)


def path(state,nonce):
    if not isinstance(nonce,str) or not re.fullmatch('[0-9a-f]{32}',nonce):
        raise ValueError('invalid scope child wait nonce')
    return Path(state)/'plan-scope-waits'/(nonce+'.json')


def publish(args,error,*,pending=None):
    from .storage import atomic,regular_directory
    binding=getattr(args,'attempt_binding',None);nonce=getattr(args,'attempt_nonce',None)
    if binding is None and nonce is None:return  # Standalone CLI has no outer transport.
    if not isinstance(binding,str) or not re.fullmatch('[0-9a-f]{64}',binding):
        raise ValueError('invalid scope child input binding')
    target=path(args.state,nonce);regular_directory(target.parent)
    now=time.time();due=error.next_due
    causes=('partition-reconciliation',) if pending is not None else ('capacity-wait','phase-backoff','reservation-wait')
    if error.cause not in causes:
        raise ValueError('unknown scope wait classification')
    if due is None:due=now+60
    if not number(due):raise ValueError('invalid scope wait due time')
    due=max(now+1,min(now+180,due))
    value=dict(version=1,kind='SCOPE_PARTITION_WAIT' if pending is not None else 'SCOPE_CHILD_WAIT',nonce=nonce,
        input_sha256=binding,slice_id=args.measure_slice,cause=error.cause,created=now,next_due=due)
    if pending is not None:value['pending']=pending
    atomic(target,encoded(value))


def consume(state,sid,binding,nonce,started,now,*,partition=False):
    from agreement_sources import read_regular
    target=path(state,nonce)
    value=json.loads(read_regular(target.parent,target.name))
    expected=dict(version=1,kind='SCOPE_PARTITION_WAIT' if partition else 'SCOPE_CHILD_WAIT',nonce=nonce,input_sha256=binding,slice_id=sid)
    if not isinstance(value,dict) or any(value.get(k)!=v for k,v in expected.items()):
        raise ValueError('scope wait receipt identity differs')
    created=value.get('created');due=value.get('next_due')
    causes=('partition-reconciliation',) if partition else ('capacity-wait','phase-backoff','reservation-wait')
    if (value.get('cause') not in causes or
            not number(created) or not number(due) or not started<=created<=now or
            not created<due<=created+180):
        raise ValueError('stale or malformed scope wait receipt')
    return value
