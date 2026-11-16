"""A5-15 proposal/Owner-assent contract, never sufficient runtime permission.

The runtime supplies current code-owned observations and separately verifies
executable proof. An assent alone is not a probe result or activation receipt.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re

REPO='Khalid9814/baloot-platform'
SUBJECT='MERGE-ENFORCEMENT'
MAX_WINDOW_SECONDS=86400
BINDING_FIELDS={'repo','pr','head','product_base','trusted_base','tooling_commit',
                'generation','host','boot_id','state_identity'}
PROPOSAL_FIELDS={'schema','purpose','binding','owner_anchor','issued_at','expires_at','nonce','probe_sha256'}


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def digest(raw):return hashlib.sha256(raw).hexdigest()


def hex_value(value, length):
    return isinstance(value,str) and bool(re.fullmatch('[0-9a-f]{'+str(length)+'}',value))


def timestamp(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',value):
        raise ValueError('rollout requires an exact UTC timestamp')
    return datetime.strptime(value,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


def binding(value):
    if not isinstance(value,dict) or set(value)!=BINDING_FIELDS:
        raise ValueError('rollout binding fields differ')
    if value['repo']!=REPO or type(value['pr']) is not int or value['pr']<=0:
        raise ValueError('rollout requires exact product repo/PR')
    for key in ('head','product_base','trusted_base','tooling_commit'):
        if not hex_value(value[key],40):raise ValueError('invalid rollout '+key)
    if value['trusted_base']==value['tooling_commit']:
        raise ValueError('trusted base cannot be candidate tooling HEAD')
    for key in ('generation','state_identity'):
        if not hex_value(value[key],64):raise ValueError('invalid rollout '+key)
    if not isinstance(value['host'],str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,252}',value['host']):
        raise ValueError('invalid rollout host')
    if not isinstance(value['boot_id'],str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',value['boot_id']):
        raise ValueError('invalid rollout boot identity')
    return dict(value)


def proposal(value):
    """Validate proposal data only. Construction cannot grant any permission."""
    if not isinstance(value,dict) or set(value)!=PROPOSAL_FIELDS or type(value['schema']) is not int or value['schema']!=1:
        raise ValueError('rollout proposal fields/schema differ')
    if value['purpose'] not in ('staged','activate'):raise ValueError('unknown rollout purpose')
    binding(value['binding'])
    if not hex_value(value['owner_anchor'],64) or not hex_value(value['nonce'],64):
        raise ValueError('rollout owner anchor/nonce missing')
    start,end=timestamp(value['issued_at']),timestamp(value['expires_at'])
    if not 0<end-start<=MAX_WINDOW_SECONDS:raise ValueError('rollout authorization window must be positive and at most 24 hours')
    proof=value['probe_sha256']
    if (value['purpose']=='staged' and proof is not None or
            value['purpose']=='activate' and not hex_value(proof,64)):
        raise ValueError('activate must bind an executable probe artifact; staging cannot claim one')
    return json.loads(encoded(value))


def read_proposal(raw):
    if not isinstance(raw,bytes):raise ValueError('rollout proposal must retain exact bytes')
    def unique(pairs):
        row={}
        for key,value in pairs:
            if key in row:raise ValueError('duplicate rollout field')
            row[key]=value
        return row
    value=proposal(json.loads(raw,object_pairs_hook=unique))
    if encoded(value)!=raw:raise ValueError('rollout proposal bytes are not canonical')
    return value


def question(raw):
    value=read_proposal(raw)
    action=('temporary omission of independent completion (candidate/Owner gates remain)' if value['purpose']=='staged'
            else 'activation only after independently verified executable probe')
    # Every binding is visible in the canonical question, not hidden behind a hash.
    result=f'Approve {SUBJECT} {action}: '+raw.decode()+f' sha256={digest(raw)}?'
    if len(result.encode('utf-16-le'))//2>3900:raise ValueError('rollout question exceeds existing channel bound')
    return result


@dataclass(frozen=True)
class OwnerAssent:
    """Current Owner assent only: never sufficient for probe/gate/activation."""
    purpose: str
    proposal_sha256: str
    evidence_url: str
    evidence_sha256: str
    checkpoint: str
    expires_at: str


def verify_owner_assent(raw, receipt, owner, *, purpose, current_binding, now):
    """Revalidate real Owner authority every time; no cached/boolean authority.

    Runtime wiring must supply current_binding from trusted code-owned readers,
    and independently verify executable proof before activating. A caller dict
    cannot establish that its host/head/generation were actually measured.
    """
    from plan_owner import AFFIRM, CHAIN, PAIR
    value=read_proposal(raw)
    if purpose not in ('staged','activate') or value['purpose']!=purpose:
        raise ValueError('rollout consumer purpose differs')
    if value['binding']!=binding(current_binding):raise ValueError('rollout current binding changed')
    if type(now) not in (int,float) or not math.isfinite(now):raise ValueError('invalid rollout observation time')
    if not timestamp(value['issued_at'])<=now<timestamp(value['expires_at']):raise ValueError('rollout proposal not current or expired')
    if (not isinstance(receipt,dict) or set(receipt)!={'evidence_url','evidence_sha256'} or
            not isinstance(receipt['evidence_url'],str) or
            not re.fullmatch(r'ledger:'+CHAIN.STAMP+r'#L[1-9][0-9]*',receipt['evidence_url']) or
            not hex_value(receipt['evidence_sha256'],64)):
        raise ValueError('exact chained Owner receipt required')
    checkpoint=owner.checkpoint()
    block=owner.block(receipt['evidence_url'],receipt['evidence_sha256'])
    pair=PAIR.fullmatch(block)
    if not pair or pair[2]!=question(raw):raise ValueError('Owner question does not bind exact rollout proposal')
    if pair[3].strip().rstrip('.!،') not in AFFIRM:raise ValueError('no explicit affirmative Owner rollout assent')
    stamp=CHAIN.OWNER.match(block)
    if not stamp or not timestamp(value['issued_at'])<=timestamp(stamp[1])<=now:
        raise ValueError('Owner rollout assent outside the proposal/observation window')
    owner.current(SUBJECT,{'kind':SUBJECT},block,{})
    rows=CHAIN.decode(owner.chain())
    anchors=[i for i,row in enumerate(rows) if row[3]==value['owner_anchor']]
    approvals=[i for i,row in enumerate(rows) if row[2]==receipt['evidence_sha256']]
    if len(anchors)!=1 or len(approvals)!=1 or anchors[0]>=approvals[0]:
        raise ValueError('Owner assent does not follow the proposal checkpoint anchor')
    if not rows or rows[-1][3]!=checkpoint or owner.checkpoint()!=checkpoint:
        raise ValueError('Owner checkpoint changed while validating rollout assent')
    return OwnerAssent(purpose,digest(raw),receipt['evidence_url'],receipt['evidence_sha256'],checkpoint,value['expires_at'])
