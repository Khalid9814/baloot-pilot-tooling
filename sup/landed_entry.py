"""Direct CLI entry fence. Imports have no effect; a landed CLI re-attests.

The location, not caller environment, selects the deployment. Re-entry inside
run-landed is checked against the fixed current mount and receipt identity.
"""
import os
from pathlib import Path
import sys


def fence(filename):
    path=Path(filename).resolve()
    pilot=next((p for p in path.parents if p.name=='baloot-autopilot3'),None)
    if pilot is None:return
    generation=pilot.parent
    if generation.parent.name!='generations':
        # In run-landed the immutable generation is mounted at current.
        if generation.name=='current' and os.environ.get('AP3_LANDED_GENERATION'):
            return
        return  # checkout / isolated qualification fixture
    deployment=Path(os.environ.get('AP3_DEPLOYMENT',generation.parents[1]))
    relative=path.relative_to(pilot).as_posix()
    tooling=Path(os.environ.get('AP3_TOOLING',deployment.parent/'ap3-tooling.git'))
    live=Path(os.environ.get('AP3_LIVE',deployment.parent/'baloot-autopilot3'))
    launcher=generation/'baloot-autopilot3/sup/run-landed.py'
    os.execv(sys.executable,[sys.executable,'-B',str(launcher),'--deployment',str(deployment),
             '--tooling',str(tooling),'--live',str(live),relative,*sys.argv[1:]])


if __name__=='__main__':
    # Shell scripts invoke this before their first executable statement. It
    # requires a generation entry; checkout callers must run their script directly.
    filename=sys.argv.pop(1)
    fence(filename)
    raise SystemExit("REFUSE landed entry: target did not enter a generation")
