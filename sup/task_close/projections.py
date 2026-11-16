"""Generation-owned derived files retire by exact retained preimage only."""
import json
import re
from . import records,local_projection_receipts as local


def register(state,code,generation,names):
    """Caller holds shared claim mutex; retain actual stable local inodes."""
    row=records.current(state,code,generation);owned=list(row.get('projections',[]))
    if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task projection reconciliation required')
    from .source_profiles import require
    require(state,row)
    local.check_count(owned)
    if not isinstance(names,(list,tuple)) or len(names)>local.MAX_TARGETS:
        raise ValueError('bounded local task projections required')
    for name in names:
        if not re.fullmatch(r'(?:claims/slot[1-9][0-9]*|task-lease-slot[1-9][0-9]*\.json|priority-task\.(?:inflight|taken)-slot[1-9][0-9]*-[^/]+\.md|working-[1-9][0-9]*)',name):
            raise ValueError('unrecognized task projection family')
        raw,value=local.read(state,name)
        if raw is None:continue
        if name.startswith('working-') and raw.strip()!=str(row['identity']['pid']).encode():
            raise ValueError('working projection has another owner')
        if name.startswith('claims/') and (('TASK_CODE: '+code).encode() not in raw or generation.encode() not in raw):
            raise ValueError('claim projection lacks exact Task generation')
        if name.startswith('priority-task.') and ('TASK_CODE: '+code).encode() not in raw:
            raise ValueError('priority projection has another Task')
        if name.startswith('task-lease-slot'):
            parsed=json.loads(raw)
            if parsed.get('generation')!=generation or parsed.get('task_code')!=code:
                raise ValueError('slot projection has another task generation')
        previous=next((x for x in owned if x.get('host','khalidWorks')=='khalidWorks' and x['path']==name),None)
        if previous is not None and previous!=value:raise ValueError('task projection preimage changed')
        if previous is None:owned.append(value)
    local.check_count(owned)
    records.save(records.member(state,'task-leases/'+code+'.json'),dict(row,projections=owned))
    return owned


def plan(row,drain=None):
    local.check_count(row.get('projections',[]))
    values=[local.packet(row)]
    for value in row.get('projections',[]):
        if value.get('host','khalidWorks')!='sknana':local.validate(value)
        if value not in values:values.append(value)
    for receipt in (drain or {}).get('receipts',[]):
        if receipt.get('kind')=='exact-task-go-capable-working':
            # Remote plans/ACKs retain their existing exact target schema. A
            # central working census cannot invent local or worker ownership.
            if receipt.get('host','khalidWorks')=='sknana':continue
            found=[v for v in values if v.get('host','khalidWorks')=='khalidWorks' and
                   v['path']==receipt['path'] and v['sha256']==receipt['sha256']]
            if len(found)!=1:raise ValueError('local working projection lacks captured inode stamp')
    return values


def retire(state,event):
    """Caller holds shared claim mutex; ALL local preimages precede unlink."""
    event=records.event(state,event)
    row=records.task(state,event['identity']['task_code']);identity=event['identity']
    if (not records.belongs(row,identity) or row.get('terminal_event')!=event['id'] or
            row.get('phase') not in ('closing','released')):
        raise ValueError('projection close task generation changed')
    remote=[v for v in event['projections'] if v.get('host')=='sknana']
    if remote:
        ack=records.load(records.member(state,'.task-close/worker-acks/'+event['id']+'.json'))
        if ack is None or ack.get('status')!='retired' or ack.get('event_id')!=event['id'] or ack.get('targets')!=remote:
            raise ValueError('worker projection retirement pending exact receipt')
    return local.retire(state,[v for v in event['projections'] if v.get('host')!='sknana'])


def register_remote(state,code,generation,holder,values):
    """Only exact current claim context may advance an owned worker snapshot."""
    row=records.current(state,code,generation)
    proof=None
    if isinstance(values,dict):
        if set(values)!={'holder','projections','handoff'} or values['holder']!=normalized(holder):
            raise ValueError('worker publication result differs from actual holder')
        proof=values['handoff'];values=values['projections']
    expected=remote_holder(state,row,holder,admitting=True)
    if proof!=holder.get('handoff'):raise ValueError('worker handoff receipt differs')
    if not isinstance(values,list) or len(values)>64:raise ValueError('bounded worker projections required')
    owned=list(row.get('projections',[]));history=list(row.get('projection_history',[]))
    holders=list(row.get('projection_holders',[]));seen=set()
    for value in values:
        if (not isinstance(value,dict) or set(value)!={'host','path','sha256','task_code','generation'} or
                value['host']!='sknana' or value['task_code']!=code or value['generation']!=generation or
                not re.fullmatch('[0-9a-f]{64}',str(value['sha256'])) or
                not re.fullmatch(r'(?:claims/slot[1-9][0-9]*|task-lease-slot[1-9][0-9]*\.json|priority-task\.(?:inflight|taken)-slot[1-9][0-9]*-[^/]+\.md|working-[1-9][0-9]*)',value['path']) or
                value['path'] in seen):
            raise ValueError('invalid worker derived projection')
        seen.add(value['path'])
        previous=next((x for x in owned if x.get('host')=='sknana' and x['path']==value['path']),None)
        if previous is not None and previous!=value:
            if (proof is None or value['path']!='working-'+str(holder.get('pr')) or
                    proof['before_targets']!=[previous] or proof['before_holder'] not in holders or
                    proof['after_claim']!=expected['claim']):
                raise ValueError('worker projection generation preimage changed')
            if len(history)>=32:raise ValueError('worker projection handoff history requires reconciliation')
            history.append(dict(before_holder=proof['before_holder'],before_target=previous,
                                after_holder=expected,after_target=value,handoff=proof))
            owned.remove(previous);owned.append(value)
        elif previous is None:owned.append(value)
    if proof is not None and 'working-'+str(holder.get('pr')) not in seen:
        raise ValueError('working handoff lacks actual after snapshot')
    if expected not in holders:holders.append(expected)
    records.save(records.member(state,'task-leases/'+code+'.json'),dict(row,projections=owned,
                 projection_holders=holders,projection_history=history))
    return owned


def worker_plan(state,code,generation,holder):
    row=records.task(state,code)
    if row['generation']!=generation:raise ValueError('worker plan Task changed')
    remote_holder(state,row,holder)
    if row.get('phase')!='closing' or not row.get('terminal_event'):return None
    event=records.event(state,row['terminal_event'])
    targets=[v for v in event['projections'] if v.get('host')=='sknana']
    return dict(schema='worker-projection-plan/v1',host='sknana',event_id=event['id'],identity=event['identity'],
                task=dict(task_code=code,generation=generation,packet_sha256=records.packet(row),host='sknana',
                          phase='closing',terminal_event=event['id'],pr=event['identity']['pr']),targets=targets)


def worker_ack(state,code,generation,holder,receipt):
    plan=worker_plan(state,code,generation,holder)
    if plan is None or not isinstance(receipt,dict):raise ValueError('worker retirement lacks current terminal plan')
    # The only accepted result is the installed worker's complete exact-target
    # receipt; no boolean success or caller-supplied new target establishes it.
    if (receipt.get('event_id')!=plan['event_id'] or receipt.get('status')!='retired' or
            receipt.get('targets')!=plan['targets']):raise ValueError('worker retirement receipt differs')
    records.save(records.member(state,'.task-close/worker-acks/'+plan['event_id']+'.json'),receipt)
    return receipt


def normalized(holder):
    return {k:v for k,v in holder.items() if k!='handoff'}


def actor_context(state,pr,host,pid,generation,slot):
    from .capability import _find,MARKER,PROTOCOL,_task_identity
    from repair_lifecycle.records import lease_identity
    row=_find(state,pr)
    if row is None:return None
    records.current(state,row['task_code'],row['generation'])
    if row.get('effect_protocol')!=PROTOCOL:raise ValueError('legacy worker Task requires reconciliation')
    actual=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))
    marker=records.load(records.member(state,f'claimlock-{pr}/'+MARKER))
    expected=dict(schema='task-claim-capability/v1',protocol=PROTOCOL,claim=actual,
                  task=_task_identity(row))
    if marker!=expected:raise ValueError('worker projection needs actual Task GO claim capability')
    if host!='sknana' or type(slot) is not int or slot<=0:raise ValueError('worker projection actor/slot required')
    result=dict(records.context(row),packet_sha256=records.packet(row),
                claim=dict(actual,pid=actual['identity']['pid']),slot=slot,pr=pr)
    target=next((v for v in row.get('projections',[]) if v.get('host')=='sknana' and v['path']=='working-'+str(pr)),None)
    if target is not None:
        prior=[h for h in row.get('projection_holders',[]) if h.get('pr')==pr]
        if not prior:raise ValueError('working snapshot has no registered holder')
        before=prior[-1]
        if before!=result:
            if any(before.get(k)!=result.get(k) for k in ('task_code','generation','host','identity','packet_sha256','pr')):
                raise ValueError('working handoff Task binding changed')
            if (before.get('claim') or {}).get('generation')==generation:
                raise ValueError('working claim slot changed without new generation')
            result['handoff']=dict(schema='worker-projection-handoff/v1',before_holder=before,
                                   before_targets=[target],after_claim=result['claim'])
    return result


def remote_holder(state,row,holder,*,admitting=False):
    if not isinstance(holder,dict) or holder.get('task_code')!=row['task_code'] or holder.get('generation')!=row['generation']:
        raise ValueError('worker Task generation changed')
    if holder.get('claim'):
        if holder.get('packet_sha256')!=records.packet(row):raise ValueError('worker Task packet changed')
        if admitting:
            expected=actor_context(state,holder['pr'],'sknana',holder['claim']['pid'],holder['claim']['generation'],holder['slot'])
            if expected!=holder:raise ValueError('worker actual claim context changed')
        elif normalized(holder) not in row.get('projection_holders',[]):raise ValueError('worker holder was not registered')
    elif (any(holder.get(k)!=v for k,v in records.context(row).items()) or
            holder.get('packet_sha256')!=records.packet(row) or holder.get('host')!='sknana' or
            type(holder.get('slot')) is not int or holder['slot']<=0 or holder.get('handoff') is not None):
        raise ValueError('worker creator context changed')
    return normalized(holder)
