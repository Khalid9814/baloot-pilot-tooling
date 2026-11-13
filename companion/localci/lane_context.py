"""Resolve an actual Git ref, binding explicit inputs to the selected commit."""
import subprocess
from pathlib import Path
from lane_workflow import LaneError

def git(root, *args):
    result=subprocess.run(['git','-C',str(root),*args],capture_output=True,text=True)
    return result.stdout.strip() if result.returncode==0 else ''

def event_ref(root: Path, head: str, requested=None):
    if requested:
        if not requested.startswith('refs/'):
            raise LaneError('event ref must be a full refs/ name')
        resolved=git(root,'rev-parse','--verify',requested+'^{commit}')
        if requested=='refs/heads/main' and not git(root,'symbolic-ref','-q','HEAD'):
            resolved=git(root,'rev-parse','--verify','refs/remotes/origin/main^{commit}')
            if git(root,'status','--porcelain','--untracked-files=no'):
                raise LaneError('main dispatch requires a clean checkout')
        if resolved!=head:
            raise LaneError('event ref does not identify selected HEAD')
        return requested
    symbolic=git(root,'symbolic-ref','-q','HEAD')
    if symbolic:
        return symbolic
    refs=git(root,'for-each-ref','--points-at',head,'--format=%(refname)','refs/claude/').splitlines()
    if len(refs)==1:
        return refs[0]
    raise LaneError('could not determine github.ref for detached candidate; supply --event-ref')
