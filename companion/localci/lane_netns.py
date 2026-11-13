"""Lane-owned network namespaces with explicit lifecycle evidence."""
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys
import tempfile


def namespace_command(command, uid=None, gid=None):
    uid=os.getuid() if uid is None else uid
    gid=os.getgid() if gid is None else gid
    return ['unshare','-rn','bash','-c',
            f'ip link set lo up && exec unshare -U --map-user={uid} --map-group={gid} "$@"',
            'localci-netns',*command]


def probe():
    code='import socket,os; assert os.getuid()!=0; s=socket.socket(); s.bind(("127.0.0.1",5432)); s.close()'
    try:
        result=subprocess.run(namespace_command([sys.executable,'-c',code]),capture_output=True,text=True,timeout=20)
        return None if result.returncode==0 else (result.stderr or result.stdout).strip()
    except (OSError,subprocess.SubprocessError) as exc:
        return str(exc)


def listeners():
    return subprocess.run(['ss','-ltnp','sport = :5432'],capture_output=True,text=True).stdout


def run(lane, worktree, head, heavy, forced, owner):
    from lane_workflow import LaneError
    error=probe()
    if error:
        return dict(status='NOT_RUN',exit_code=None,reason=f'host 5432 owned by {owner}; private netns unavailable: {error}',
                    classification='RUNNER',port_owner=owner,steps=[])
    with tempfile.TemporaryDirectory(prefix='localci-netns-') as directory:
        root=Path(directory)
        args=root/'input.pickle'; output=root/'result.json'
        args.write_bytes(pickle.dumps((lane,worktree,head,heavy,forced)))
        before=listeners()
        host_before=subprocess.run(["ps","-p","283","-o","pid,lstart,args"],capture_output=True,text=True).stdout
        env=os.environ.copy()
        env.update(npm_config_offline='true', LOCALCI_IN_NETNS='1')
        install_receipt=json.loads((worktree.parent/'install.json').read_text())
        env.update(install_receipt.get('runtime_env', {}))
        result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'_enter',str(args),str(output)],env=env)
        # Remove the namespace worker's reference after it exits, including
        # when unshare failed before the worker could start.
        marker=root/'lease.json'
        if marker.exists():
            from lane_admission import LOCK_PREFIX
            from heavy_slots import SlotLease
            record=json.loads(marker.read_text())
            lease=SlotLease(LOCK_PREFIX, Path(env['BALOOT_HEAVY_RECEIPT']).parent)
            ref=lease.reference_path(record['slot'],record['holder_pid'])
            try:
                current=json.loads(ref.read_text())
                if current.get('holder_start_ticks')==record['holder_start_ticks']:
                    ref.unlink()
            except FileNotFoundError:
                pass
        if not output.exists():
            return dict(status='FAIL', exit_code=result.returncode or 76, classification='RUNNER',
                        reason=f'private namespace runner returned {result.returncode} without receipt', steps=[])
        receipt=json.loads(output.read_text())
        receipt['namespace_proof'].update(host_listeners_before=before,host_listeners_after=listeners(),
                                         host_pg16_before=host_before,
                                         host_pg16_after=subprocess.run(["ps","-p","283","-o","pid,lstart,args"],capture_output=True,text=True).stdout,
                                         host_pg16_pid_283_present=Path('/proc/283').exists())
        namespace=receipt['namespace_proof'].get('namespace')
        remaining=[]
        for entry in Path('/proc').glob('[0-9]*'):
            try:
                if os.readlink(entry/'ns/net')==namespace:
                    remaining.append(int(entry.name))
            except OSError:
                pass
        receipt['namespace_proof']['namespace_processes_after']=remaining
        if remaining:
            print(f'[localci] residual owned namespace PIDs: {remaining}', flush=True)
            for pid in remaining:
                try:
                    os.kill(pid,15)
                except ProcessLookupError:
                    pass
            receipt.update(status='FAIL',exit_code=2,classification='RUNNER',
                           reason='namespace processes survived lane teardown')
        return receipt


def main():
    from lane_admission import LOCK_PREFIX, require_admission
    from heavy_slots import SlotLease
    if len(sys.argv)!=4 or sys.argv[1] not in ('_enter','_inside'):
        raise SystemExit('localci namespace runner requires heavy.sh admission')
    admission=require_admission()
    if sys.argv[1]=='_enter':
        lease=SlotLease(LOCK_PREFIX,Path(os.environ['BALOOT_HEAVY_RECEIPT']).parent)
        try:
            if not lease.inherit(os.environ['HEAVY_SLOT_TOKEN']):
                raise RuntimeError('namespace runner could not inherit heavy.sh admission')
            os.set_inheritable(lease.fd,True)
            os.environ['HEAVY_SLOT_TOKEN']=lease.token
            os.environ['LOCALCI_NAMESPACE_SLOT_FD']=str(lease.fd)
            Path(sys.argv[2]).parent.joinpath('lease.json').write_text(json.dumps({
                key:lease.record[key] for key in ('slot','holder_pid','holder_start_ticks')}))
            command=namespace_command([sys.executable,str(Path(__file__).resolve()),'_inside',*sys.argv[2:]])
            os.execvp(command[0],command)
        finally:
            lease.close()
    # The namespace worker must own the descriptor inherited across exec;
    # merely inheriting a token from a host-side ancestor is not sufficient.
    from lane_workflow import LaneError
    try:
        descriptor=int(os.environ['LOCALCI_NAMESPACE_SLOT_FD'])
        lease=SlotLease(LOCK_PREFIX,Path(os.environ['BALOOT_HEAVY_RECEIPT']).parent)
        own=lease.read_reference(admission['slot'],os.getpid())
        if own.get('holder_fd')!=descriptor or own.get('token')!=os.environ['HEAVY_SLOT_TOKEN']:
            raise ValueError('namespace descriptor does not match its own slot reference')
    except (KeyError,ValueError,OSError) as exc:
        raise LaneError(f'namespace runner requires its own heavy.sh admission reference: {exc}') from exc
    from lane_execute import _run_prepared_lane
    try:
        lane,worktree,head,heavy,forced=pickle.loads(Path(sys.argv[2]).read_bytes())
        proof=dict(ip_addr=subprocess.run(['ip','addr'],capture_output=True,text=True).stdout,
                   listeners_before=listeners(),namespace=os.readlink('/proc/self/ns/net'),namespace_runner_pid=os.getpid())
        receipt=_run_prepared_lane(lane,worktree,head,heavy,forced,worktree.parent)
        proof['listeners_after']=listeners()
        receipt['namespace_proof']={**receipt.get('namespace_proof',{}),**proof}
        Path(sys.argv[3]).write_text(json.dumps(receipt,indent=2)+'\n')
    finally:
        os.close(descriptor)

if __name__=='__main__':
    main()
