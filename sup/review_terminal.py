"""Trusted completion without a code verdict; signing remains deferred."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,re
from pathlib import Path
from review_contract import eligible,digest,deployment_path,read_deployment_json
from agreement_producer import atomic_json
from plan_records import utc

def collect(state,pr,head,attempt,inputs,session,comments,cursor=0):
    from merge_slot import review_reference
    dep=read_deployment_json(deployment_path(state,attempt),state=state,attempt=attempt);valid=[]
    if any(dep.get(k)!=v for k,v in dict(pr=pr,head=head,attempt=attempt,input_sha256=inputs,session=session).items()):raise ValueError('terminal deployment differs')
    for c in comments:
        if not isinstance(c,dict) or type(c.get('id')) is not int or c['id']<=cursor or not eligible(c):continue
        rows=re.findall(r'^REVIEW-TERMINAL: (.+)$',c.get('body',''),re.M)
        if len(rows)!=1:continue
        try:
            r=json.loads(rows[0]);ref=list(review_reference(c,pr))
            if (not isinstance(r,dict) or r.get('version')!=1 or r.get('kind')!='review-terminal' or r.get('status') not in ('STALE','INFRASTRUCTURE') or
                any(r.get(k)!=v for k,v in dict(pr=pr,head=head,attempt=attempt,input_sha256=inputs,session=session).items()) or
                not isinstance(r.get('diagnostic'),str) or not r['diagnostic'].strip() or
                not dep['dispatched_at']<=utc(r['completed_at'])<=utc(c['created_at'])):continue
            valid.append((c,r,ref))
        except (ValueError,KeyError,TypeError):continue
    if not valid:raise ValueError('no trusted terminal completion')
    c,r,ref=max(valid,key=lambda row:row[0]['id'])
    receipt=dict(version=1,pr=pr,head=head,deployment=dep,record=r,reference=ref,comment_sha256=digest(c['body']))
    path=Path(state)/'review-terminal';path.mkdir(exist_ok=True);atomic_json(path/(attempt+'.json'),receipt)
    return receipt
