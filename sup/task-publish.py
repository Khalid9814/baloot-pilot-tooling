#!/usr/bin/env python3
"""Trusted task effect boundary: durable actual child identity before GO."""
if __name__=='__main__':
    from pathlib import Path as _Path
    if any(p.name=='generations' for p in _Path(__file__).resolve().parents):
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shlex
import stat
import subprocess
import sys
import time
from task_close import publishers,records


def projection_spec(command,kind,pr,generation,slot,state,central,ssh):
    if kind!='projection':return None,None
    for index,value in enumerate(command):
        if value.endswith('/worker_transport.py'):
            args=command[index+1:]
            if args[:1]==['capture'] and len(args)>=6:
                if args[1]!=state or args[2]!=central or args[3]!=ssh:
                    raise ValueError('worker capture route differs from Task boundary')
                holder=json.loads(args[4])
                return dict(mode='capture',paths=sorted(args[5:])),holder
            if args[:1]==['working'] and len(args)==8:
                if (args[1]!=state or args[2]!=central or args[3]!=ssh or
                        args[4]!=str(pr) or args[6]!=generation or args[7]!=str(slot)):
                    raise ValueError('worker working route differs from Task boundary')
                return dict(mode='working',paths=['working-'+str(pr)]),None
            raise ValueError('fixed worker projection command required')
    raise ValueError('projection Task effect lacks worker transport entry')


def worker_local_go(a,challenge,process,command_holder):
    from task_close import accounting,producer_binding,run_custody,source_profile,worker_projections
    if not a.worker_state or not a.worker_slot:
        raise ValueError('worker Task effect needs its local slot custody path')
    holder=worker_projections.holder_context(challenge['holder'])
    if command_holder is not None and worker_projections.holder_context(command_holder)!=holder:
        raise ValueError('worker command holder differs from central Task context')
    source=source_profile.capture()
    if source.get('digest')!=challenge['source_profile_sha256']:
        raise ValueError('actual worker source differs from canonical Task source')
    actor=holder['claim']['identity'] if holder['claim'] else holder['identity']
    binding=producer_binding.capture(actor)
    if binding.get('source_profile_digest')!=source['digest']:
        raise ValueError('worker controller binding differs from actual source')
    producer_binding.recheck(binding)
    packet=challenge.get('holder',{}).get('packet')
    if not isinstance(packet,str) or worker_projections.sha(packet.encode())!=holder['packet_sha256']:
        raise ValueError('authenticated central Task packet is unavailable')
    captured=(worker_projections.binding(a.worker_state,holder,required=True)
              if holder['claim'] is None else None)
    if captured is not None:
        lease=json.loads(base64.b64decode(captured['data'],validate=True))
        if (lease.get('task_code')!=holder['task_code'] or lease.get('generation')!=holder['generation'] or
                lease.get('packet')!=packet or worker_projections.sha(lease['packet'].encode())!=holder['packet_sha256']):
            raise ValueError('worker slot projection differs from the central Task packet')
    publisher=publishers.identity(process.pid)
    actor_local=dict(actor,host='sknana')
    task=dict(task_code=holder['task_code'],generation=holder['generation'],host=holder['host'],
              identity=holder['identity'],packet=packet,pr=holder['pr'])
    if holder['pr'] is None:task['run']=str(Path(os.getcwd()).parent)
    run=run_custody.capture(a.worker_state,task,actor_local,
        {key:publisher[key] for key in ('pid','boot','created')},process.pid,pr=holder['pr'])
    go=dict(schema='task-effect-go/v1',scope='authenticated-worker-session/v1',
        publication_id=challenge['publication_id'],run_custody_id=run['id'],
        task_code=holder['task_code'],generation=holder['generation'],
        packet_sha256=holder['packet_sha256'],pr=holder['pr'],kind=a.kind,
        source_profile_sha256=source['digest'],publisheridentity=run['publisheridentity'],
        actoridentity=run['actoridentity'],group=run['group'],holder=challenge['holder'],
        mode=challenge.get('mode'),paths=challenge.get('paths'),worker_peer=challenge['worker_peer'],
        settlement_token=challenge['token'])
    if accounting.load(a.worker_state,'.task-close/task-effect-go/'+challenge['publication_id']+'.json') is not None:
        raise ValueError('worker Task GO receipt already exists')
    accounting.store(a.worker_state,'.task-close/task-effect-go/'+challenge['publication_id']+'.json',go)
    return dict(run_custody_id=run['id'],source_profile_sha256=source['digest'],
                publisher={key:run['publisheridentity'][key] for key in ('pid','boot','created')},
                group=process.pid,token=challenge['token'],go=go)


def child_go(writefd,receipt=None):
    raw=b'TASK-PUBLICATION-GO\n' if receipt is None else (
        b'TASK-PUBLICATION-GO '+json.dumps(receipt,separators=(',',':')).encode()+b'\n')
    os.write(writefd,raw);os.close(writefd)


def child_ready(fd):
    if not select.select([fd],[],[],65)[0]:return None
    chunks=bytearray()
    while len(chunks)<=4096 and b'\n' not in chunks:
        part=os.read(fd,min(4097-len(chunks),4096))
        if not part:break
        chunks.extend(part)
    os.close(fd)
    if len(chunks)>4096 or b'\n' not in chunks:return None
    line=bytes(chunks).split(b'\n',1)[0]
    if line==b'TASK-PUBLICATION-GO':return {}
    prefix=b'TASK-PUBLICATION-GO '
    if not line.startswith(prefix):return None
    try:
        value=json.loads(line[len(prefix):])
        if (not isinstance(value,dict) or set(value)!={'schema','publication_id','run_custody_id',
                'settlement_token','worker_peer'} or value.get('schema')!='worker-task-child-go/v1' or
                not re.fullmatch('[0-9a-f]{32}',str(value.get('publication_id',''))) or
                not re.fullmatch('[0-9a-f]{64}',str(value.get('run_custody_id',''))) or
                not re.fullmatch('[0-9a-f]{64}',str(value.get('settlement_token',''))) or
                not isinstance(value.get('worker_peer'),str) or not value['worker_peer']):
            return None
        return value
    except (ValueError,UnicodeError):return None


def worker_abort(server,challenge,reason):
    if (not isinstance(challenge,dict) or
            not re.fullmatch('[0-9a-f]{32}',str(challenge.get('publication_id',''))) or
            not re.fullmatch('[0-9a-f]{64}',str(challenge.get('token','')))):
        return False
    refusal=dict(op='abort',token=challenge['token'],reason=str(reason)[:256])
    try:
        server.stdin.write(json.dumps(refusal,separators=(',',':'))+'\n');server.stdin.flush()
        if not select.select([server.stdout],[],[],30)[0]:return False
        line=server.stdout.readline(8193)
        if len(line)>8192 or not line.endswith('\n') or not line.startswith('TASK-PUBLICATION-REFUSED '):return False
        value=json.loads(line.split(' ',1)[1])
        if (not isinstance(value,dict) or value.get('schema')!='worker-task-refusal/v1' or
                value.get('publication_id')!=challenge['publication_id'] or
                value.get('task_code')!=challenge.get('task_code') or
                value.get('generation')!=challenge.get('generation') or
                value.get('reason')!=refusal['reason'] or
                value.get('sha256')!=records.digest({k:v for k,v in value.items() if k!='sha256'})):
            return False
        server.stdin.close();server.wait(timeout=15)
        return server.returncode==0
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return False


def validate_worker_challenge(challenge,kind,pr,claim_generation,context,spec):
    """Bind the central challenge to Task generation and requested effect.

    A PR claim generation is independent from the canonical Task generation;
    the holder and local Task-slot binding provide the Task identity.
    """
    holder=challenge.get('holder') if isinstance(challenge,dict) else None
    holder_generation=holder.get('generation') if isinstance(holder,dict) else None
    holder_claim=holder.get('claim') if isinstance(holder,dict) else None
    expected_generation=(context or {}).get('generation') or holder_generation
    expected_code=(context or {}).get('task_code')
    if (not isinstance(challenge,dict) or challenge.get('schema')!='worker-task-challenge/v1' or
            not re.fullmatch('[0-9a-f]{32}',str(challenge.get('publication_id',''))) or
            not re.fullmatch('[0-9a-f]{64}',str(challenge.get('token',''))) or
            not re.fullmatch('[0-9a-f]{32}',str(holder_generation or '')) or
            challenge.get('kind')!=kind or
            (expected_code is not None and challenge.get('task_code')!=expected_code) or
            challenge.get('generation')!=expected_generation or
            challenge.get('generation')!=holder_generation or
            (pr is not None and (not isinstance(holder_claim,dict) or
                holder_claim.get('generation')!=claim_generation)) or
            challenge.get('pr')!=pr or
            challenge.get('mode')!=(spec or {}).get('mode') or
            challenge.get('paths')!=(spec or {}).get('paths',[])):
        raise ValueError('central worker challenge identity differs from requested effect')


def local_go(a,context,claim,process,record):
    """Observe actual local run custody before the code-owned GO receipt.

    Worker authentication and central projection settlement require their own
    authenticated protocol; a local observation cannot stand in for either.
    """
    from task_close import run_custody,source_profiles
    from repair_lifecycle.records import lease_identity,digest
    with records.locked(a.state):
        row=publishers.authorize(a.state,context,a.pr,claim)
        bound=lease_identity(a.state,a.pr,claim) if claim is not None else None
    actor=bound['identity'] if bound is not None else row['identity']
    observed=run_custody.capture(a.state,row,actor,record['identity'],process.pid,pr=a.pr)
    with records.locked(a.state):
        current=publishers.authorize(a.state,context,a.pr,claim)
        if current!=row:raise ValueError('canonical Task changed before local GO')
        path=records.member(a.state,f'task-publications/{record["generation"]}/{record["id"]}.json')
        if records.load(path)!=record:raise ValueError('publication changed before local GO')
        binding=source_profiles.require_actor(a.state,current,bound)
        record=dict(record,run_custody=observed,source_profile_sha256=current['source_profile_ref']['digest'],
                    producer_binding=binding,producer_binding_sha256=digest(binding))
        records.save(path,record)
        go=dict(schema='task-effect-go/v1',scope='local-only',publication_id=record['id'],
                run_custody_id=observed['id'],task_code=current['task_code'],generation=current['generation'],
                packet_sha256=records.packet(current),pr=a.pr,kind=a.kind,
                publisheridentity=observed['publisheridentity'],actoridentity=observed['actoridentity'],
                source_profile_sha256=current['source_profile_ref']['digest'])
        receipt=records.member(a.state,'.task-close/task-effect-go/'+record['id']+'.json')
        if records.load(receipt) is not None:raise ValueError('publication GO receipt already exists')
        records.save(receipt,go)
    return record


def child(command):
    from resource_lifetime import inherited_fds
    resources=inherited_fds()
    if any(not stat.S_ISREG(os.fstat(fd).st_mode) for fd in resources):
        raise ValueError('Task child accepts only regular resource lock descriptors, never source directories')
    readfd,writefd=os.pipe()
    try:
        process=subprocess.Popen([sys.executable,__file__,'--child',str(readfd),*command],
                                 start_new_session=True,pass_fds=(*resources,readfd))
    except BaseException:
        os.close(readfd);os.close(writefd);raise
    os.close(readfd)
    return process,writefd


def run(a):
    context=json.loads(a.context) if a.context else None
    claim=dict(host=a.host,pid=a.pid,generation=a.generation) if a.pr and a.generation else None
    if a.check:
        with records.locked(a.state):
            if a.host=='sknana':publishers.worker_check(a.state,context,a.pr,claim)
            else:publishers.authorize(a.state,context,a.pr,claim)
        return 0
    if a.hold and a.host=='sknana':
        if a.ssh:raise ValueError('central worker hold cannot recurse to another SSH route')
        spec=json.loads(a.effect_spec) if a.effect_spec else None
        with records.locked(a.state):
            challenge=publishers.worker_remote_begin(a.state,context,a.kind,a.pr,claim,a.worker_slot,spec)
        encoded=json.dumps(challenge,separators=(',',':'),ensure_ascii=False)
        if len(encoded.encode())>8*1024*1024:raise ValueError('canonical worker Task challenge exceeds byte bound')
        print('TASK-PUBLICATION-CHALLENGE '+encoded,flush=True)
        if not select.select([sys.stdin],[],[],60)[0]:raise ValueError('worker publication READY timed out')
        raw=sys.stdin.readline(8193)
        if len(raw)>8192 or not raw.endswith('\n'):raise ValueError('worker publication READY exceeded bound')
        try:ready=json.loads(raw)
        except ValueError:raise ValueError('worker publication READY is invalid') from None
        if not isinstance(ready,dict):raise ValueError('worker publication READY must be an object')
        if ready.get('op')=='abort':
            if set(ready)!={'op','token','reason'}:raise ValueError('worker refusal schema is invalid')
            with records.locked(a.state):
                refusal=publishers.worker_remote_abort(a.state,challenge['task_code'],challenge['generation'],
                    challenge['publication_id'],ready.get('token'),ready.get('reason',''))
            print('TASK-PUBLICATION-REFUSED '+json.dumps(refusal,separators=(',',':')),flush=True)
            return 0
        if (ready.get('op')!='ready' or
                set(ready)!={'op','run_custody_id','source_profile_sha256','publisher','group','token'}):
            raise ValueError('worker publication READY schema is invalid')
        try:
            with records.locked(a.state):
                go=publishers.worker_remote_ready(a.state,challenge['task_code'],challenge['generation'],
                    challenge['publication_id'],ready.get('token'),ready.get('source_profile_sha256'),
                    ready.get('run_custody_id'),ready.get('publisher'),ready.get('group'))
        except Exception as error:
            with records.locked(a.state):
                refusal=publishers.worker_remote_abort(a.state,challenge['task_code'],challenge['generation'],
                    challenge['publication_id'],ready.get('token'),type(error).__name__+': '+str(error)[:220])
            print('TASK-PUBLICATION-REFUSED '+json.dumps(refusal,separators=(',',':')),flush=True)
            return 0
        print('TASK-PUBLICATION-GO '+json.dumps(go,separators=(',',':')),flush=True)
        if not select.select([sys.stdin],[],[],5405)[0]:raise ValueError('worker publication completion timed out')
        raw=sys.stdin.readline(4097)
        if len(raw)>4096 or not raw.endswith('\n'):raise ValueError('worker publication DONE exceeded bound')
        try:done=json.loads(raw)
        except ValueError:raise ValueError('worker publication DONE is invalid') from None
        if (not isinstance(done,dict) or done.get('op')!='done' or
                set(done)!={'op','token','run_custody_id','exit_code','group_stopped'}):
            raise ValueError('worker publication DONE schema is invalid')
        with records.locked(a.state):
            receipt=publishers.worker_remote_finish(a.state,challenge['task_code'],challenge['generation'],
                challenge['publication_id'],done.get('token'),done.get('run_custody_id'),
                done.get('exit_code'),done.get('group_stopped'))
        print(json.dumps(receipt,separators=(',',':')),flush=True)
        return 0
    if a.hold:
        saved=json.loads(a.publisher)
        with records.locked(a.state):record=publishers.register(a.state,context,a.kind,saved,a.host,pr=a.pr,claim=claim,group=a.group)
        print('TASK-PUBLICATION-GO',flush=True)
        if not select.select([sys.stdin],[],[],5405)[0]:raise ValueError('Task publication connection uncertain')
        reply=sys.stdin.readline(4096);parts=reply.split()
        if len(parts)!=2 or parts[0]!='TASK-PUBLICATION-DONE':raise ValueError('Task publication completion uncertain')
        with records.locked(a.state):publishers.finish(a.state,record,int(parts[1]),certain=True)
        return 0
    if a.ssh and (a.host!='sknana' or not a.worker_state or not a.worker_slot):
        raise ValueError('authenticated worker route requires sknana host and local slot custody')
    spec,command_holder=projection_spec(a.command,a.kind,a.pr,a.generation,a.worker_slot,
                                        a.worker_state or '',a.state,a.ssh or '') if a.ssh else (None,None)
    process,go=child(a.command);server=None;record=None;worker_go=None;challenge=None
    try:
        if a.ssh:
            args=['python3',str(Path(a.state).parent/'sup/task-publish.py'),'--hold','--state',a.state,
                  '--kind',a.kind,'--host',a.host,'--pid',str(a.pid),'--context',a.context,
                  '--worker-slot',str(a.worker_slot or 0)]
            args+=['--worker-state',a.worker_state or '']
            if spec is not None:args+=['--effect-spec',json.dumps(spec,separators=(',',':'))]
            if a.pr:args+=['--pr',str(a.pr),'--generation',a.generation or '']
            server=subprocess.Popen([*shlex.split(a.ssh),'BALOOT2_SHADOW=0 '+shlex.join(args)],
                                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            if not select.select([server.stdout],[],[],60)[0]:raise ValueError('central worker session timed out')
            line=server.stdout.readline(8*1024*1024+1)
            if len(line.encode())>8*1024*1024 or not line.endswith('\n') or not line.startswith('TASK-PUBLICATION-CHALLENGE '):
                raise ValueError('central worker Task challenge was refused')
            challenge=json.loads(line.split(' ',1)[1])
            try:validate_worker_challenge(challenge,a.kind,a.pr,a.generation,context,spec)
            except ValueError:
                worker_abort(server,challenge,'challenge identity differs from the requested worker effect')
                raise
            try:worker_go=worker_local_go(a,challenge,process,command_holder)
            except Exception as error:
                worker_abort(server,challenge,type(error).__name__+': '+str(error))
                raise
            ready=dict(op='ready',**{key:worker_go[key] for key in
                ('run_custody_id','source_profile_sha256','publisher','group','token')})
            server.stdin.write(json.dumps(ready,separators=(',',':'))+'\n');server.stdin.flush()
            if not select.select([server.stdout],[],[],60)[0]:raise ValueError('central worker GO timed out')
            line=server.stdout.readline(65537)
            if len(line)>65536 or not line.endswith('\n') or not line.startswith('TASK-PUBLICATION-GO '):
                raise ValueError('central worker GO was refused')
            central_go=json.loads(line.split(' ',1)[1])
            if (not isinstance(central_go,dict) or
                    central_go.get('publication_id')!=challenge.get('publication_id') or
                    central_go.get('run_custody_id')!=worker_go['run_custody_id'] or
                    central_go.get('source_profile_sha256')!=worker_go['source_profile_sha256'] or
                    central_go.get('worker_peer')!=challenge.get('worker_peer') or
                    central_go.get('token_sha256')!=hashlib.sha256(worker_go['token'].encode()).hexdigest() or
                    central_go.get('publisheridentity')!=worker_go['go'].get('publisheridentity') or
                    central_go.get('actoridentity')!=worker_go['go'].get('actoridentity') or
                    central_go.get('group')!=worker_go['group'] or
                    any(central_go.get(key)!=challenge.get(key) for key in
                        ('task_code','generation','packet_sha256','pr','kind','holder','mode','paths'))):
                raise ValueError('central worker GO identity differs from local custody')
            child_go(go,dict(schema='worker-task-child-go/v1',
                publication_id=challenge['publication_id'],run_custody_id=worker_go['run_custody_id'],
                settlement_token=worker_go['token'],worker_peer=challenge['worker_peer']))
            go=None
        else:
            with records.locked(a.state):
                record=publishers.register(a.state,context,a.kind,publishers.identity(process.pid),a.host,
                                           pr=a.pr,claim=claim,group=process.pid)
            record=local_go(a,context,claim,process,record)
        if go is not None:child_go(go);go=None
        deadline=time.monotonic()+5400
        while process.poll() is None:
            if time.monotonic()>=deadline or server is not None and server.poll() is not None:
                raise ValueError('Task publication connection lost; retain execution custody')
            time.sleep(.025)
        certain=publishers.group_stopped(process.pid)
        if server is not None:
            if not certain:raise ValueError('worker publisher descendants remain unknown')
            done=dict(op='done',token=worker_go['token'] if worker_go else '',run_custody_id=worker_go['run_custody_id'] if worker_go else '',
                      exit_code=process.returncode,group_stopped=True)
            server.stdin.write(json.dumps(done,separators=(',',':'))+'\n');server.stdin.flush()
            if not select.select([server.stdout],[],[],30)[0]:raise ValueError('worker completion receipt unavailable')
            completion=server.stdout.readline(8193)
            if len(completion)>8192 or not completion.endswith('\n'):raise ValueError('worker completion receipt exceeded bound')
            try:completion=json.loads(completion)
            except ValueError:raise ValueError('worker completion receipt is invalid') from None
            if (not isinstance(completion,dict) or completion.get('schema')!='worker-task-completion/v1' or
                    completion.get('status')!='completed' or
                    completion.get('publication_id')!=challenge['publication_id'] or
                    completion.get('run_custody_id')!=worker_go['run_custody_id'] or
                    completion.get('exit_code')!=process.returncode or
                    completion.get('worker_peer')!=challenge.get('worker_peer') or
                    completion.get('sha256')!=records.digest({k:v for k,v in completion.items() if k!='sha256'})):
                raise ValueError('worker completion receipt differs from the exact process session')
            server.stdin.close();server.wait(timeout=15)
            if server.returncode:raise ValueError('Task publication receipt uncertain')
        else:
            with records.locked(a.state):publishers.finish(a.state,record,process.returncode,certain=certain)
        return process.returncode if certain else 75
    finally:
        pending_go=go is not None
        if go is not None:os.close(go)
        if process.poll() is None:publishers.stop(process)
        if pending_go and record is not None and not a.ssh:
            from task_close.publication_abort import before_go
            before_go(a.state,record,process)
        if server is not None and server.poll() is None:server.terminate();server.wait(timeout=2)


def main():
    p=argparse.ArgumentParser();p.add_argument('--state',required=True);p.add_argument('--context',default='')
    p.add_argument('--kind',default='publish');p.add_argument('--host',required=True);p.add_argument('--pid',type=int,required=True)
    p.add_argument('--pr',type=int);p.add_argument('--generation');p.add_argument('--ssh');p.add_argument('--hold',action='store_true')
    p.add_argument('--check',action='store_true');p.add_argument('--publisher');p.add_argument('--group',type=int)
    p.add_argument('--worker-state');p.add_argument('--worker-slot',type=int);p.add_argument('--effect-spec')
    p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
    if a.command[:1]==['--']:a.command=a.command[1:]
    if os.environ.get('BALOOT2_SHADOW','1')!='0':raise ValueError('shadow Task effect refuses execution')
    return run(a)


if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        fd=int(sys.argv[2])
        message=child_ready(fd)
        if message is None:sys.exit(1)
        environment=dict(os.environ);environment.pop('TASK_PRODUCER_SOURCE_FD',None)
        if message:
            environment['TASK_EFFECT_PUBLICATION_ID']=message['publication_id']
            environment['TASK_EFFECT_CUSTODY_ID']=message['run_custody_id']
            environment['TASK_EFFECT_SETTLEMENT_TOKEN']=message['settlement_token']
            environment['TASK_EFFECT_WORKER_PEER']=message['worker_peer']
        os.execvpe(sys.argv[3],sys.argv[3:],environment)
    try:sys.exit(main())
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:print(str(error),file=sys.stderr);sys.exit(75)
