#!/usr/bin/env python3
"""Trusted task effect boundary: durable actual child identity before GO."""
if __name__=='__main__':
    from pathlib import Path as _Path
    if any(p.name=='generations' for p in _Path(__file__).resolve().parents):
        from landed_entry import fence
        fence(__file__)
import argparse
import json
import os
from pathlib import Path
import select
import shlex
import stat
import subprocess
import sys
import time
from task_close import publishers,records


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
        with records.locked(a.state):publishers.authorize(a.state,context,a.pr,claim)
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
    process,go=child(a.command);server=None;record=None
    try:
        if a.ssh:
            args=['python3',str(Path(a.state).parent/'sup/task-publish.py'),'--hold','--state',a.state,
                  '--kind',a.kind,'--host',a.host,'--pid',str(a.pid),'--context',a.context,
                  '--publisher',json.dumps(publishers.identity(process.pid)),'--group',str(process.pid)]
            if a.pr:args+=['--pr',str(a.pr),'--generation',a.generation or '']
            server=subprocess.Popen([*shlex.split(a.ssh),shlex.join(args)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            if not select.select([server.stdout],[],[],60)[0] or server.stdout.readline().strip()!='TASK-PUBLICATION-GO':
                raise ValueError('central Task publication not granted')
        else:
            with records.locked(a.state):
                record=publishers.register(a.state,context,a.kind,publishers.identity(process.pid),a.host,
                                           pr=a.pr,claim=claim,group=process.pid)
            record=local_go(a,context,claim,process,record)
        os.write(go,b'TASK-PUBLICATION-GO\n');os.close(go);go=None
        deadline=time.monotonic()+5400
        while process.poll() is None:
            if time.monotonic()>=deadline or server is not None and server.poll() is not None:
                raise ValueError('Task publication connection lost; retain execution custody')
            time.sleep(.025)
        certain=publishers.group_stopped(process.pid)
        if server is not None:
            if not certain:raise ValueError('worker publisher descendants remain unknown')
            server.stdin.write('TASK-PUBLICATION-DONE '+str(process.returncode)+'\n');server.stdin.flush()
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
    p.add_argument('--check',action='store_true');p.add_argument('--publisher');p.add_argument('--group',type=int);p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
    if a.command[:1]==['--']:a.command=a.command[1:]
    if os.environ.get('BALOOT2_SHADOW','1')!='0':raise ValueError('shadow Task effect refuses execution')
    return run(a)


if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        fd=int(sys.argv[2])
        if not select.select([fd],[],[],65)[0] or os.read(fd,64).strip()!=b'TASK-PUBLICATION-GO':sys.exit(1)
        os.close(fd)
        environment=dict(os.environ);environment.pop('TASK_PRODUCER_SOURCE_FD',None)
        os.execvpe(sys.argv[3],sys.argv[3:],environment)
    try:sys.exit(main())
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:print(str(error),file=sys.stderr);sys.exit(75)
