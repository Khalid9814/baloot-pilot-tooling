"""Scope additions require an exact retained-packet authorization, never prose."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from plan_records import sha,artifact,independent
from plan_scope_resolution import concrete

def resolve(raw,pr,payload,authorize):
    from nochange_preflight import packet_paths
    import re
    codes=re.findall(r'^TASK_CODE: *([A-Za-z0-9._-]+)$',raw.decode(),re.M)
    if (payload.get('kind')!='PACKET_SCOPE_AMENDMENT' or codes!=[payload.get('task_code')] or
        payload.get('pr')!=pr or payload.get('packet_sha256')!=sha(raw) or not concrete(payload.get('added_paths')) or
        set(payload['added_paths'])&set(packet_paths(raw.decode())) or not authorize(payload)):
        raise ValueError('unverified scope amendment or packet identity differs')
    return payload['added_paths']

def approved_paths(provider,raw,pr,wrapper):
    proposal=wrapper['proposal'];payload=artifact(proposal,provider.read)
    def authorized(value):
        if 'owner' in wrapper:
            answer=provider.owner.approved(value['task_code'],wrapper['owner'])
            return answer.get('question')==f'Approve packet scope amendment {value["task_code"]} sha256={proposal["evidence_sha256"]}?'
        reviews=[artifact(r,provider.read) for r in wrapper.get('reviews',[])]
        return len(reviews)==2 and {r.get('reviewer',{}).get('agent') for r in reviews}=={'Claude','Codex'} and all(independent(r,value.get('author'),value['task_code'],proposal['evidence_sha256']) for r in reviews)
    return resolve(raw,pr,payload,authorized)
if __name__=='__main__':
    import sys,json
    from pathlib import Path
    from plan_evidence import Provider
    state,repo,pr,packet=sys.argv[1:];path=Path(state)/f'packet-amendment-{pr}.json'
    if path.exists():
        provider=Provider({'slices':[]},state,repo,[],[])
        print('\n'.join(approved_paths(provider,Path(packet).read_bytes(),int(pr),json.loads(path.read_text()))))
