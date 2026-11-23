"""One claim mutex fences head, evidence and label mutations at exact head."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,json,os,subprocess,sys,time
from pathlib import Path

def mutate(state,pr,head,current,action,result_head=None):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        publication=state/f'publication-{pr}.json'
        if (state/f'claimlock-{pr}').exists() or publication.exists():raise ValueError('another generation owns PR publication')
        if current()!=head:raise ValueError('publication target superseded')
        # Publish durable same-PR custody before releasing the shared mutex.
        from pr_lifecycle import save
        saved=dict(host='khalidWorks',identity=dict(pid=os.getpid(),boot=open('/proc/sys/kernel/random/boot_id').read().strip(),created=__import__('psutil').Process().create_time(),observed=time.time()))
        save(publication,saved)
    try:result=action()
    except BaseException:raise
    else:
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            # External human writes are not under the pilot mutex; retain recovery evidence.
            if (state/f'claimlock-{pr}').exists():raise ValueError('another generation owns PR publication')
            after=current()
            expected_after=(result_head or head) if result in (0,None) else head
            if after!=expected_after and not (result not in (0,None) and result_head and after==result_head):
                save(state/f'stale-publication-{pr}-{head}.json',dict(pr=pr,head=head,reason='head moved during mutation; inspect and retire owned outputs'))
                raise ValueError('head moved during publication')
            publication.unlink(missing_ok=True)
        return result
if __name__=='__main__':
    state,pr,head,*command=sys.argv[1:]
    if command[:1]==['--']:command=command[1:]
    def current():
        row=json.loads(subprocess.check_output(['gh','api',f'repos/Khalid9814/baloot-platform/pulls/{pr}'],env=dict(os.environ,GH_NOCACHE='1')))
        if row.get('state')!='open':raise ValueError('target not open')
        return row['head']['sha']
    try:
        result_head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip() if command[:2]==['git','push'] else None
        sys.exit(mutate(state,int(pr),head,current,lambda:subprocess.run(command,timeout=120).returncode,result_head))
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:print(str(exc),file=sys.stderr);sys.exit(75)
