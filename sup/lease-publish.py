#!/usr/bin/env python3
"""Bounded central lease transaction around the actual publishing process."""
import argparse,fcntl,json,os,select,signal,subprocess,sys,time,shlex
from pathlib import Path
import psutil
from pr_lifecycle import apply_locked,save

def identity(pid):return dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time(),observed=time.time())
def publisher(command):
    # Start with no permission to execute. Persist THIS child's identity before
    # GO, so death of its coordinator never licenses recovery of a live writer.
    return subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--child',*command],stdin=subprocess.PIPE,start_new_session=True,text=True)
def stop(child):
    if child is not None and child.poll() is None:
        os.killpg(child.pid,signal.SIGTERM)
        try:child.wait(timeout=5)
        except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait(timeout=5)
def locked(a):
    state=Path(a.state);lease=dict(host=a.host,pid=a.pid,generation=a.generation)
    with (state/'.claimlock.mutex').open('a') as lock:
        deadline=time.monotonic()+30
        while True:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise ValueError('publication claim mutex busy')
                time.sleep(.05)
        apply_locked(state,a.pr,'check',lease=lease)
        path=state/f'publication-{a.pr}.json';child=None
        try:
            if a.hold:
                saved=json.loads(a.publisher)
            else:
                child=publisher(a.command);saved=identity(child.pid)
            save(path,dict(host=a.host,generation=a.generation,identity=saved))
            if a.hold:
                print('LEASE-GRANTED',flush=True)
                # Timeout/EOF retains publisher custody; a fresh complete process
                # census must prove its actual execution PID dead before recovery.
                if select.select([sys.stdin],[],[],130)[0] and sys.stdin.readline().strip()=='PUBLICATION-DONE':path.unlink(missing_ok=True)
                return 0
            child.stdin.write('PUBLICATION-GO\n');child.stdin.flush();child.stdin.close()
            try:return child.wait(timeout=120)
            finally:stop(child);path.unlink(missing_ok=True)
        finally:stop(child)
def remote(a):
    child=publisher(a.command);server=None
    try:
        argv=[sys.executable,str(Path(__file__).resolve()),'--hold','--state',a.state,'--pr',str(a.pr),'--host',a.host,'--pid',str(a.pid),'--generation',a.generation,'--publisher',json.dumps(identity(child.pid),separators=(',',':'))]
        server=subprocess.Popen([*shlex.split(a.ssh),shlex.join(argv)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        if not select.select([server.stdout],[],[],60)[0] or server.stdout.readline().strip()!='LEASE-GRANTED':raise ValueError('central lease publication not granted')
        child.stdin.write('PUBLICATION-GO\n');child.stdin.flush();child.stdin.close()
        deadline=time.monotonic()+120
        while child.poll() is None:
            if server.poll() is not None or time.monotonic()>=deadline:
                stop(child);raise ValueError('central publication connection lost or deadline exceeded; publisher stopped')
            time.sleep(.05)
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
    p=argparse.ArgumentParser();p.add_argument('--state',required=True);p.add_argument('--pr',required=True,type=int);p.add_argument('--host',required=True);p.add_argument('--pid',required=True,type=int);p.add_argument('--generation',required=True);p.add_argument('--ssh');p.add_argument('--hold',action='store_true');p.add_argument('--publisher');p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
    if a.command[:1]==['--']:a.command=a.command[1:]
    try:return remote(a) if a.ssh else locked(a)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:print(str(exc),file=sys.stderr);return 1
if __name__=='__main__':
    if sys.argv[1:2]==['--child']:
        if not select.select([sys.stdin],[],[],65)[0] or sys.stdin.readline().strip()!='PUBLICATION-GO':sys.exit(1)
        os.execvp(sys.argv[2],sys.argv[2:])
    sys.exit(main())
