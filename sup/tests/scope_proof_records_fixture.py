"""Synthetic sealed syscall fixtures, never physical or product qualification.

No Models/producer/phases/remedy import or invocation. The real isolation
verifier seals/checks supplied evidence; no verify_reply/verify mock is used.
"""
import copy
import json
from pathlib import Path
import uuid
from isolate_parts import scope_contract as sc
from isolation_policy import surface,POSITION_HOSTS,digest
from isolation_audit import access_events,seal
from sup.tests.test_isolation import fixture_config
from scope_production import contract as c,provenance,proofs,storage
from sup.tests.scope_contract_fixture import BASE,example


def sealed(provider,stage,subject,answer,*,agent='Codex',instance=None,run=None,mode='prove',complete=True,raw=None):
    source=subject['proposal'] if stage.startswith('review-') else subject
    model=json.loads(raw)['model'] if raw is not None else 'synthetic-'+agent
    if raw is None:
        raw=sc.encoded(dict(version=1,kind='SCOPED_ANALYSIS',nonce=uuid.uuid4().hex,
            base=source['base'],agent=agent,model=model,stage=stage,request=subject))
    envelope=json.loads(raw)
    if envelope['stage']!=stage or envelope['request']!=subject:
        raise ValueError('synthetic proof differs from exact supplied invocation')
    sc.request(raw,sc.digest(raw),base=source['base'],agent=agent,model=model)
    run=run or '20261114T000000Z-'+uuid.uuid4().hex[:12]
    instance=instance or 'synthetic-'+uuid.uuid4().hex
    # Different fixture directories also permit a deliberately reused run_id.
    name=uuid.uuid4().hex
    directory=provider.state/'synthetic-proof'/name;directory.mkdir(parents=True)
    root=provider.state/'synthetic-work'/name;task=root/'task';task.mkdir(parents=True)
    (task/'request.json').write_bytes(raw)
    config=fixture_config(root)
    hosts=set(POSITION_HOSTS)
    if agent=='Claude':hosts=(hosts-{'chatgpt.com'})|{'api.anthropic.com'}
    config.update(profile='position',purpose=sc.PURPOSE,flow='position',docs=False,workspace=None,
        extra_mounts=[],task_readonly=True,hosts=sorted(hosts),position_agent=agent,position_model=model,
        run_id=run,instance_id=instance)
    config['analysis']=sc.prepare(task,sc.digest(raw),base=source['base'],agent=agent,model=model)
    config.update(surface(config))
    path=directory/'analysis-response.json'
    path.write_bytes(sc.encoded(dict(kind='SCOPED_ANALYSIS_ANSWER',request_sha256=sc.digest(raw),
        agent=agent,stage=stage,answer=answer)))
    sc.finish(path,config)
    (directory/'config.json').write_text(json.dumps(config));(directory/'analysis-request.json').write_bytes(raw)
    (directory/'answer.sha256').write_text(sc.digest(path.read_bytes())+'\n')
    (directory/'trace.123').write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
    events,trace_ok=access_events(directory,config,mode)
    (directory/'access.json').write_text(json.dumps(events))
    (directory/'commands.json').write_text(json.dumps(dict(version=1,agent_failed=False,commands=[])))
    rows=[dict(seq=1,event='start'),dict(seq=2,event='complete',ok=True)]
    (directory/'proxy.jsonl').write_text(''.join(json.dumps(dict(row,run_id=run,config_hash=digest(config)))+'\n' for row in rows))
    seal(directory,config,run,mode,0,trace_ok and complete)
    return raw,directory,config


def proven(provider,stage,subject,answer,**kwargs):
    raw,directory,_=sealed(provider,stage,subject,answer,**kwargs)
    reference=proofs.capture(provider.state,directory,raw)
    reply=proofs.consume(provider,reference,raw=raw,stage=stage)
    return reference,reply


def record(provider,*,shape=0,measurement_identity=None,review_identity=None,documents=None):
    plan,row,payload=example(provider,shape)
    primary=provenance.snapshot(row,provider,BASE)
    request=dict(**{key:payload[key] for key in ('slice_id','objective','source_sha256','source_context_sha256','base',
                 'original_expected_files','open_entries','owner_scope')},primary_sources=primary,
                 inventory={p:r for p,r in c.inventory(provider,BASE).items() if r['kind']=='blob' and r['mode'] in ('100644','100755')})
    from scope_production.source_context import canonical
    request['source_context']=canonical(plan,row)
    if documents is None:
        documents={'docs/source.md':dict(sha256=c.sha(provider.files['docs/source.md']),text=provider.files['docs/source.md'].decode())}
    discovery,d=proven(provider,'discover',request,dict(inspect=list(documents)))
    measured,m=proven(provider,'measure',dict(request,sources=documents),
                     {key:payload[key] for key in ('expected_files','coverage','new_paths')},
                     **(measurement_identity(d) if measurement_identity else {}))
    payload.update(discovery_proof=discovery,measurement_proof=measured,measurement_agent=m['identity'])
    proposal=storage.retain(provider.state,payload)
    subject=dict(proposal=payload,proposal_sha256=proposal['evidence_sha256'],sources=documents,primary_sources=primary,source_context=request['source_context'])
    reviews=[];details={};verified_reviews={}
    for agent in ('Codex','Claude'):
        answer=dict(outcome='PASS',findings=[],reason='Compared exact source, every open entry, original paths and citations.')
        identity=review_identity(agent,d,m,verified_reviews) if review_identity else {}
        proof,reply=proven(provider,'review-'+agent.lower(),subject,answer,agent=agent,**identity)
        value=dict(kind='SCOPE_MEASUREMENT_REVIEW',reviewer=reply['identity'],proof=proof,
                   slice_id=row['slice_id'],sha256=proposal['evidence_sha256'],head=BASE,objective=row['objective'],
                   open_entries_sha256=c.sha(c.encoded(request['open_entries'])),**answer)
        reviews.append(storage.retain(provider.state,value));details[agent]=value;verified_reviews[agent]=reply
    return plan,row,dict(proposal=proposal,reviews=reviews),dict(payload=payload,subject=subject,discovery=d,measured=m,reviews=details)
