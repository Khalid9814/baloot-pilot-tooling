"""Bounded process-group stages retain an infrastructure recovery receipt."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os,signal,subprocess,time,sys,uuid
from pathlib import Path
from pr_lifecycle import save

def run(state,stage,command,budget=600):
    child=subprocess.Popen(command,start_new_session=True)
    try:return child.wait(timeout=budget)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid,signal.SIGTERM)
        try:child.wait(timeout=2)
        except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
        save(Path(state)/('infra-stage-'+uuid.uuid4().hex+'.json'),dict(stage=stage,command=command,reason='deadline',time=time.time()))
        return 75
if __name__=='__main__':
    state,stage,budget,*command=sys.argv[1:];sys.exit(run(state,stage,command,float(budget)))
