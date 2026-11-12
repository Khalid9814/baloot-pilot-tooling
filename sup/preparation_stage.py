"""Bounded process-group stages retain an infrastructure recovery receipt."""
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
