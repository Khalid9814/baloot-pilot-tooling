"""Verify protected executable observations; never activate a gate or stage it."""
import json
import math
import os
from pathlib import Path
import time
from health_parts.merge_probe_context import regular,require_current_task
from health_parts.merge_probe_task import read_descriptor
from health_parts.merge_rollout_contract import digest,encoded,hex_value,MAX_WINDOW_SECONDS


def validate_execution(directory,binding):
    value=json.loads(regular(Path(directory)/'execution.json'))
    events=value.get('events',[]);entries=[e for e in events if e['kind']=='merge-entry']
    completed=[e for e in events if e['kind']=='completion']
    if (value.get('status')!='completed' or len(entries)!=1 or entries[0]['rc']!=0 or
        '--require-completion' not in entries[0]['args'] or entries[0]['args'][0]!='merge' or
        not completed or any(e.get('accepted') is not True or e['pr']!=binding['pr'] for e in completed) or
        not all(any(e['kind']==kind for e in events) for kind in ('producer-returned','writer-returned','dry-run'))):
        raise ValueError('probe lacks the actual full production call chain')
    transport=[json.loads(line) for line in regular(Path(directory)/'transport.jsonl').splitlines()]
    if not transport or any(e['kind'].startswith('refused') for e in transport):raise ValueError('probe attempted a forbidden effect')
    if not any(e['kind']=='GET' for e in transport):raise ValueError('probe lacks observed GET transport')
    return value


def read_observation(task,nonce,activation=None):
    """A new live Task may inspect a receipt, but cannot promote it to permission.

    A later Owner append requires the actual exact activation contract; arbitrary
    new decisions cannot reuse the old completion proof. No equality dead end.
    """
    current=require_current_task(task);_,descriptor=read_descriptor(task.descriptor)
    if not hex_value(nonce,64):raise ValueError('invalid probe nonce')
    source=descriptor['source'];root=Path(source['state'])/'.merge-probe-runs';directory=root/nonce
    for path in (root,directory):
        if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077:raise ValueError('probe receipt custody differs')
    raw=regular(directory/'receipt.json');value=json.loads(raw);task_raw=regular(directory/'task.json')
    original=json.loads(task_raw)
    for key in ('issued','expires','finished'):
        number=value.get(key)
        if type(number) not in (int,float) or not math.isfinite(number):
            raise ValueError('probe execution timestamps invalid')
    if (value['issued']!=original.get('issued') or value['expires']!=original.get('expires') or
            value.get('before')!=original.get('observation')):
        raise ValueError('probe execution differs from its original producer Task')
    # Task execution remains bounded to 300s and its descriptors are revoked on
    # exit. A later current Task may inspect historical evidence, never revive
    # the old Task. Activation separately reruns full current Completion.
    if not 0<=time.time()-value['finished']<=MAX_WINDOW_SECONDS:
        raise ValueError('historical probe evidence outside the fixed review window')
    if (encoded(value)!=raw or value.get('purpose')!='merge-readonly-observation' or value.get('status')!='completed' or
        value['task_sha256']!=digest(task_raw) or json.loads(task_raw)['nonce']!=nonce or
        value['before']!=value['after'] or {k:v for k,v in value['before'].items() if k!='owner_checkpoint'}!={k:v for k,v in current.items() if k!='owner_checkpoint'} or
        not value['issued']<=value['finished']<value['expires']):
        raise ValueError('probe receipt stale, refused or bound elsewhere')
    required={'execution.json','transport.jsonl','stdout.txt.sha256','stderr.txt.sha256'}
    artifacts=value.get('artifacts')
    if not isinstance(artifacts,dict) or set(artifacts)!=required or not all(hex_value(v,64) for v in artifacts.values()):
        raise ValueError('probe receipt requires the complete closed artifact index')
    for name,expected in artifacts.items():
        if '/' in name or name.startswith('.') or digest(regular(directory/name))!=expected:raise ValueError('probe artifact changed')
    for name in ('stdout.txt.sha256','stderr.txt.sha256'):
        content=regular(directory/name)
        if len(content)!=65 or content[-1:]!=b'\n' or not hex_value(content[:-1].decode(),64):raise ValueError('invalid output digest artifact')
    validate_execution(directory,current['binding'])
    from plan_owner import Owner,CHAIN
    tasks=Path(source['tasks']);chain=tasks/'owner-answers.chain.tsv';ledger=tasks/'claude-ledger.md'
    owner=Owner({},lambda:regular(ledger).decode(),lambda:regular(chain).decode(),
        expected_head=lambda:CHAIN.checkpoint_head(source['owner_checkpoint'],read=regular),state=source['state'])
    owner.blocks();rows=CHAIN.decode(owner.chain());anchor=value['before']['owner_checkpoint']
    positions=[i for i,row in enumerate(rows) if row[3]==anchor]
    if len(positions)!=1:raise ValueError('probe Owner anchor is not in the current verified chain')
    suffix=rows[positions[0]+1:]
    if suffix:
        from health_parts.merge_rollout_contract import verify_owner_assent,read_proposal
        if activation is None or len(suffix)!=1:raise ValueError('Owner extension needs an exact current activation contract')
        proposal,receipt=activation;parsed=read_proposal(proposal)
        if parsed['probe_sha256']!=digest(raw) or parsed['owner_anchor']!=anchor or suffix[0][2]!=receipt['evidence_sha256']:
            raise ValueError('activation does not bind this probe/Owner chronology')
        verify_owner_assent(proposal,receipt,owner,purpose='activate',current_binding=current['binding'],now=time.time())
    elif current['owner_checkpoint']!=anchor:raise ValueError('probe Owner chain context differs')
    if require_current_task(task)!=current:raise ValueError('probe consumer context changed')
    return dict(receipt_sha256=digest(raw),observation=value,current_context=current,
                activation_authorized=False,current_completion_authority_verified=False)


def read_current_observation(task,nonce):
    """A retained success is current only if every complete input inventory agrees."""
    result=read_observation(task,nonce)
    from health_parts.merge_probe_snapshot import inventory
    from health_parts import merge_probe_task
    _,descriptor=read_descriptor(task.descriptor);source=descriptor['source']
    sup=Path(merge_probe_task.__file__).resolve().parents[1]
    generation=sup.parents[1]
    landed=json.loads(regular(Path(source['deployment'])/'receipts'/(generation.name+'.json')))
    aliases={name:generation/'codex-tasks'/name for name in landed.get('companion_aliases',{})}
    inputs=dict(state=inventory(source['state'],state=True),tasks=inventory(source['tasks'],aliases=aliases),
                tools=inventory(sup))
    if inputs!=result['observation'].get('inputs'):
        raise ValueError('current completion inputs differ from retained executable proof')
    if require_current_task(task)!=result['current_context']:
        raise ValueError('current proof context changed across inventory')
    return dict(result,current_completion_authority_verified=True)
