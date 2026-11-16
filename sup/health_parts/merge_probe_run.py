"""Dormant supervisor-only executable probe; no CLI, model calls or activation."""
import json
import os
from pathlib import Path
import shutil
import signal
import tempfile
import time
import threading
from health_parts.merge_probe_context import regular,require_current_task
from health_parts.merge_probe_task import read_descriptor
from health_parts.merge_rollout_contract import digest,encoded
from health_parts.merge_probe_snapshot import inventory,publish,diagnostic
from scope_production.storage import read_regular


def retain(workspace,directory,result):
    for name in ('execution.json','transport.jsonl','stdout.txt','stderr.txt','worker-failure.json'):
        path=workspace/name
        if path.exists() or path.is_symlink():
            content=read_regular(path,32*1024*1024)
            if name in ('stdout.txt','stderr.txt'):
                name=name+'.sha256';content=(digest(content)+'\n').encode()
            if name in result['artifacts']:
                if result['artifacts'][name]!=digest(content):raise ValueError('probe capture changed after publication')
            else:
                publish(directory,name,content);result['artifacts'][name]=digest(content)


def run(task):
    before=require_current_task(task);task.consume();raw,descriptor=read_descriptor(task.descriptor)
    source=descriptor['source'];state=Path(source['state']);tasks=Path(source['tasks'])
    from health_parts import merge_probe_task
    sup=Path(merge_probe_task.__file__).resolve().parents[1]
    if not os.path.samefile(__file__,sup/'health_parts/merge_probe_run.py'):
        raise ValueError('probe worker is not the attested source entry')
    archive=state/'.merge-probe-runs'
    if archive.is_symlink():raise ValueError('probe archive symlink')
    archive.mkdir(mode=0o700,exist_ok=True)
    if archive.stat().st_uid!=os.getuid() or archive.stat().st_mode & 0o077:raise ValueError('probe archive custody differs')
    directory=archive/descriptor['nonce'];directory.mkdir(mode=0o700)
    publish(directory,'task.json',raw);workspace=Path(tempfile.mkdtemp(prefix='merge-bound-probe-'))
    publish(directory,'workspace.json',encoded(dict(path=str(workspace))))
    result=dict(schema=1,purpose='merge-readonly-observation',status='refused',task_sha256=digest(raw),
                before=before,issued=descriptor['issued'],expires=descriptor['expires'],inputs={},artifacts={})
    try:
        generation=sup.parents[1];receipt=json.loads(regular(Path(source['deployment'])/'receipts'/(before['binding']['generation']+'.json')))
        aliases={name:generation/'codex-tasks'/name for name in receipt.get('companion_aliases',{})}
        sources=dict(state=(state,dict(state=True)),tasks=(tasks,dict(aliases=aliases)),tools=(sup,{}))
        for name,(path,options) in sources.items():result['inputs'][name]=inventory(path,workspace/name,**options)
        from plan_owner import CHAIN
        (workspace/'tasks/seed-plan.json').write_bytes(encoded(CHAIN.seed_plan(regular(workspace/'tasks/owner-answers.chain.tsv').decode())))
        for name in ('home','tmp'):(workspace/name).mkdir(mode=0o700)
        from health_parts.merge_probe_repository import prepare
        task.check()
        result['repository']=prepare(source['product_repo'],workspace/'repo',before['binding'],descriptor['expires'])
        tooling=dict(head=before['binding']['tooling_commit'],product_base=before['binding']['trusted_base'],
                     repo='Khalid9814/baloot-pilot-tooling')
        result['tooling_repository']=prepare(source['source_root'],workspace/'tooling',tooling,descriptor['expires'])
        from health_parts.merge_probe_transport import install
        install(workspace,workspace/'tools')
        task.check()
        if threading.active_count()!=1:raise ValueError('probe producer must be single-threaded before delegation')
        pid=os.fork()
        if pid==0:
            try:
                os.setsid()
                def lifetime():
                    while time.time()<descriptor['expires'] and os.getppid()==descriptor['producer']['pid']:time.sleep(.05)
                    os.killpg(os.getpid(),signal.SIGKILL)
                threading.Thread(target=lifetime,daemon=True).start()
                task.check()
                from health_parts.merge_probe_capture import execute
                ok=execute(workspace,workspace/'tools',before['binding'],source);task.check();os._exit(0 if ok else 1)
            except BaseException as error:
                (workspace/'worker-failure.json').write_bytes(encoded(diagnostic(error)));os._exit(1)
        status=None
        try:
            while time.time()<descriptor['expires']:
                done,observed_status=os.waitpid(pid,os.WNOHANG)
                if done:status=observed_status;break
                time.sleep(.05)
            else:raise TimeoutError('probe task deadline exceeded')
        finally:
            try:os.killpg(pid,signal.SIGKILL)
            except ProcessLookupError:pass
            if status is None:os.waitpid(pid,0)
        retain(workspace,directory,result)
        if inventory(workspace/'tools')!=result['inputs']['tools']:raise ValueError('copied qualified tools changed')
        result['after']=task.check()
        if result['after']!=before:raise ValueError('probe context changed')
        for name,(path,options) in sources.items():
            if inventory(path,**options)!=result['inputs'][name]:raise ValueError('probe source inventory changed: '+name)
        if not os.WIFEXITED(status) or os.WEXITSTATUS(status):raise ValueError('probe worker refused/interrupted')
        from health_parts.merge_probe_receipt import validate_execution
        validate_execution(directory,before['binding'])
        result['status']='completed'
    except BaseException as error:
        result['failure']=type(error).__name__
        publish(directory,'failure.json',encoded(diagnostic(error)))
    finally:
        # Never publish copied state/tasks/credentials; retain bounded hashes and
        # code-owned events even when a child times out or its source is revoked.
        try:retain(workspace,directory,result)
        except BaseException as error:
            result.update(status='refused',retention_failure=diagnostic(error))
        try:
            for parent,_,_ in os.walk(workspace,followlinks=False):os.chmod(parent,0o700)
            shutil.rmtree(workspace)
        except BaseException as error:result.update(status='refused',cleanup_failure=diagnostic(error))
        result['finished']=time.time();publish(directory,'receipt.json',encoded(result))
    return directory
