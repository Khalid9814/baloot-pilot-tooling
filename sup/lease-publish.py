#!/usr/bin/env python3
"""Bounded central lease transaction around the actual publishing process."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse,fcntl,json,os,select,signal,subprocess,sys,time,shlex
from pathlib import Path
import psutil
from pr_lifecycle import apply_locked,save

def identity(pid):return dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time(),observed=time.time())
def publisher(command):
    # Start with no permission to execute. Persist THIS child's identity before
    # GO, so death of its coordinator never licenses recovery of a live writer.
    from resource_lifetime import inherited_fds
    return subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--child',*command],stdin=subprocess.PIPE,start_new_session=True,text=True,pass_fds=inherited_fds())
def stop(child):
    if child is not None and child.poll() is None:
        os.killpg(child.pid,signal.SIGTERM)
        try:child.wait(timeout=5)
        except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
def target(a,after=False,code=0):
    expected=getattr(a,'expected_head',None)
    if not expected:return
    row=json.loads(subprocess.check_output(['gh','api',f'repos/Khalid9814/baloot-platform/pulls/{a.pr}'],env=dict(os.environ,GH_NOCACHE='1'),timeout=30))
    actual=row.get('head',{}).get('sha') if row.get('state')=='open' else None
    result=getattr(a,'result_head',None)
    wanted=(result or expected) if after and code==0 else expected
    if actual!=wanted and not (after and code and result and actual==result):
        if after:save(Path(a.state)/f'stale-publication-{a.pr}-{expected}.json',dict(pr=a.pr,head=expected,reason='target moved during publication; owned output requires retirement/recovery'))
        raise ValueError('publication head superseded')

def locked(a):
    state=Path(a.state);lease=dict(host=a.host,pid=a.pid,generation=a.generation)
    with (state/'.claimlock.mutex').open('a') as lock:
        deadline=time.monotonic()+30
        while True:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise ValueError('publication claim mutex busy')
                time.sleep(.05)
        reference=None
        if a.worker_enclosing:
            if not select.select([sys.stdin],[],[],15)[0]:raise ValueError('enclosing worker GO reference timed out')
            raw=sys.stdin.readline(4098)
            if len(raw)>4096 or not raw.endswith('\n'):raise ValueError('enclosing worker GO reference exceeded bound')
            reference=json.loads(raw)
        apply_locked(state,a.pr,'check',lease=lease)
        target(a)
        path=state/f'publication-{a.pr}.json';child=None;task_record=None
        from task_close import publishers as task_publishers
        try:
            # prep/cloud publication already entered through task-publish.py.
            # Reuse that exact GO/run census rather than creating a second
            # Task record for this trusted wrapper's own writer child.
            enclosing=(task_publishers.worker_enclosing_go(state,a.pr,lease,reference)
                       if reference is not None else task_publishers.enclosing_go(state,None,a.pr,lease))
            if a.hold:
                saved=json.loads(a.publisher)
            else:
                child=publisher(a.command);saved=identity(child.pid)
            if enclosing is None:
                task_record=task_publishers.register(state,None,'publish',saved,a.host,pr=a.pr,claim=lease,
                                                    group=getattr(a,'publisher_group',None) if a.hold else child.pid)
            save(path,dict(host=a.host,generation=a.generation,identity=saved))
            if a.hold:
                print('LEASE-GRANTED',flush=True)
                # Timeout/EOF retains publisher custody; a fresh complete process
                # census must prove its actual execution PID dead before recovery.
                if select.select([sys.stdin],[],[],130)[0] and sys.stdin.readline().strip()=='PUBLICATION-DONE':
                    target(a,after=True);path.unlink(missing_ok=True)
                    task_publishers.finish(state,task_record,0,certain=True)
                return 0
            child.stdin.write('PUBLICATION-GO\n');child.stdin.flush();child.stdin.close()
            try:
                code=child.wait(timeout=120);target(a,after=True,code=code);return code
            finally:
                stop(child);path.unlink(missing_ok=True)
                certain=task_publishers.group_stopped(child.pid)
                task_publishers.finish(state,task_record,child.returncode,certain=certain)
        finally:stop(child)
def remote(a):
    child=publisher(a.command);server=None
    try:
        argv=['python3',str(Path(a.state).parent/'sup/lease-publish.py'),'--hold','--state',a.state,'--pr',str(a.pr),'--host',a.host,'--pid',str(a.pid),'--generation',a.generation,'--publisher',json.dumps(identity(child.pid),separators=(',',':'))]
        publication=os.environ.get('TASK_EFFECT_PUBLICATION_ID','')
        custody=os.environ.get('TASK_EFFECT_CUSTODY_ID','')
        token=os.environ.get('TASK_EFFECT_SETTLEMENT_TOKEN','')
        worker_peer=os.environ.get('TASK_EFFECT_WORKER_PEER','')
        reference=None
        if publication or custody or token or worker_peer:
            reference=dict(publication_id=publication,run_custody_id=custody,
                           settlement_token=token,worker_peer=worker_peer)
            argv.append('--worker-enclosing')
        argv+=['--publisher-group',str(child.pid)]
        if a.expected_head:argv+=['--expected-head',a.expected_head]
        if a.result_head:argv+=['--result-head',a.result_head]
        server=subprocess.Popen([*shlex.split(a.ssh),shlex.join(argv)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        if reference is not None:
            server.stdin.write(json.dumps(reference,separators=(',',':'))+'\n');server.stdin.flush()
        if not select.select([server.stdout],[],[],60)[0] or server.stdout.readline().strip()!='LEASE-GRANTED':raise ValueError('central lease publication not granted')
        child.stdin.write('PUBLICATION-GO\n');child.stdin.flush();child.stdin.close()
        deadline=time.monotonic()+120
        while child.poll() is None:
            if server.poll() is not None or time.monotonic()>=deadline:
                stop(child);raise ValueError('central publication connection lost or deadline exceeded; publisher stopped')
            time.sleep(.05)
        from task_close.publishers import group_stopped
        if not group_stopped(child.pid):raise ValueError('publisher descendants remain uncertain')
        server.stdin.write('PUBLICATION-DONE\n');server.stdin.flush();server.stdin.close();server.wait(timeout=15)
        if server.returncode:raise ValueError('central publication release unconfirmed')
        return child.returncode
    finally:
        stop(child)
        if server is not None:
            if server.poll() is None:server.terminate()
            try:server.wait(timeout=5)
            except subprocess.TimeoutExpired:server.kill();server.wait(timeout=5)
def main():
    p=argparse.ArgumentParser();p.add_argument('--state',required=True);p.add_argument('--pr',required=True,type=int);p.add_argument('--host',required=True);p.add_argument('--pid',required=True,type=int);p.add_argument('--generation',required=True);p.add_argument('--ssh');p.add_argument('--hold',action='store_true');p.add_argument('--publisher');p.add_argument('--publisher-group',type=int);p.add_argument('--expected-head');p.add_argument('--result-head');p.add_argument('--worker-enclosing',action='store_true');p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
    if a.command[:1]==['--']:a.command=a.command[1:]
    try:return remote(a) if a.ssh else locked(a)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:print(str(exc),file=sys.stderr);return 1
if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        if not select.select([sys.stdin],[],[],65)[0] or sys.stdin.readline().strip()!='PUBLICATION-GO':sys.exit(1)
        os.execvp(sys.argv[2],sys.argv[2:])
    sys.exit(main())
