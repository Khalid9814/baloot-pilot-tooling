"""Isolation proves the exact source-backed measurement and review subjects."""
from .contract import inventory,source,encoded,sha
from .proofs import consume


def measurement(plan,slice_,payload,provider):
    base=payload['base']
    discovery=consume(provider,payload['discovery_proof'],base=base,agent='Codex',stage='discover')
    measured=consume(provider,payload['measurement_proof'],base=base,agent='Codex',stage='measure')
    request=measured['envelope']['request']; prior=discovery['envelope']['request']
    if prior!={k:v for k,v in request.items() if k!='sources'}:
        raise ValueError('scope discovery and measurement subjects differ')
    for key in ('slice_id','objective','source_sha256','source_context_sha256','base','original_expected_files','open_entries','owner_scope'):
        if request.get(key)!=payload.get(key):raise ValueError('scope proof source/objective/base/open entries differ')
    from .source_context import canonical,digest
    if request.get('source_context')!=canonical(plan,slice_) or request.get('source_context_sha256')!=digest(plan,slice_):
        raise ValueError('scope proof canonical source context differs')
    tree=inventory(provider,base)
    if request.get('inventory')!={p:r for p,r in tree.items() if r['kind']=='blob' and r['mode'] in ('100644','100755')}:
        raise ValueError('scope proof inventory differs from exact base')
    inspected=discovery['answer'].get('inspect');documents=request.get('sources')
    if not isinstance(inspected,list) or not isinstance(documents,dict) or set(inspected)!=set(documents) or len(inspected)!=len(documents):
        raise ValueError('scope discovered and measured source identities differ')
    for path,document in documents.items():
        raw=source(provider,base,path,tree)
        if document!=dict(sha256=sha(raw),text=raw.decode()):raise ValueError('scope proof source bytes differ')
    if any(citation['path'] not in documents for row in payload['coverage'] for citation in row['citations']):
        raise ValueError('scope coverage citation absent from proven measurement sources')
    from .provenance import snapshot
    if request.get('primary_sources')!=snapshot(slice_,provider,base):raise ValueError('scope proof primary sources differ')
    if payload['measurement_agent']!=measured['identity'] or any(payload.get(k)!=measured['answer'].get(k)
            for k in ('expected_files','coverage','new_paths')):
        raise ValueError('scope proposal differs from its proven measurement')
    if (measured['identity']['instance']==discovery['identity']['instance'] or
            measured['isolation']['run_id']==discovery['isolation']['run_id']):
        raise ValueError('scope discovery and measurement must use separate instances/runs')
    return dict(measured,discovery_identity=discovery['identity'],discovery_isolation=discovery['isolation'])


def reviews(payload,records,proposal_digest,provider,measured):
    prior=measured['envelope']['request']
    # All four identities come from verified launcher receipts, never a claim
    # supplied by a proposal/review author. Discovery cannot double as review.
    seen={measured['identity']['instance'],measured['discovery_identity']['instance']}
    runs={measured['isolation']['run_id'],measured['discovery_isolation']['run_id']}
    for record in records:
        agent=record['reviewer']['agent']
        proof=consume(provider,record['proof'],base=payload['base'],agent=agent,stage='review-'+agent.lower())
        expected=dict(proposal=payload,proposal_sha256=proposal_digest,sources=prior['sources'],primary_sources=prior['primary_sources'],source_context=prior['source_context'])
        if proof['envelope']['request']!=expected or proof['identity']!=record['reviewer'] or any(
                proof['answer'].get(k)!=record.get(k) for k in ('outcome','findings','reason')):
            raise ValueError('scope review differs from its proven exact proposal verdict')
        if proof['identity']['instance'] in seen or proof['isolation']['run_id'] in runs:
            raise ValueError('scope reviews must use independent isolation instances/runs')
        seen.add(proof['identity']['instance']);runs.add(proof['isolation']['run_id'])

def negative_review(verdict):
    if (not isinstance(verdict,dict) or verdict.get('outcome') not in ('PASS','FAIL') or
            not isinstance(verdict.get('findings'),list) or not isinstance(verdict.get('reason'),str) or
            not verdict['reason'].strip()):
        raise ValueError('scope review verdict is malformed, not a proven semantic refusal')
    return verdict['outcome']=='FAIL' or bool(verdict['findings'])



def refusal(plan,row,review,provider,base):
    """Prove a negative review and its measured subject, without requiring PASS."""
    from .contract import verify_payload
    if not negative_review(review):raise ValueError('scope review is not a semantic refusal')
    agent=review['reviewer']['agent']
    if agent not in ('Codex','Claude'):raise ValueError('scope refusal reviewer is not independent')
    reply=consume(provider,review['proof'],base=base,agent=agent,stage='review-'+agent.lower())
    payload=reply['envelope']['request']['proposal']
    verify_payload(plan,row,payload,provider)
    if review['reviewer']['instance']==payload['author']['instance']:raise ValueError('scope refusal reviewer is not independent of the assembler')
    fields=dict(kind='SCOPE_MEASUREMENT_REVIEW',slice_id=row['slice_id'],sha256=sha(encoded(payload)),
                head=base,objective=row['objective'],open_entries_sha256=sha(encoded(payload['open_entries'])))
    if any(review.get(k)!=v for k,v in fields.items()):raise ValueError('scope refusal review binding differs')
    measured=measurement(plan,row,payload,provider)
    reviews(payload,[review],fields['sha256'],provider,measured)
    initial={k:v for k,v in measured['envelope']['request'].items() if k!='sources'}
    return reply,payload,sha(encoded(initial))
