#!/usr/bin/env python3
"""Service entry: attest then pin all code roots for this process and children."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
# Resolve the launcher before importing any candidate module. Re-exec through
# this immutable path so Python's import directory cannot follow current again.
launcher=Path(__file__).resolve(strict=True)
if Path(os.path.abspath(__file__))!=launcher:
    os.execv(sys.executable,[sys.executable,'-B',str(launcher),*sys.argv[1:]])
sys.path[0]=str(launcher.parent)
from landing import ENTRIES, RUNTIME_FILES, verify_active


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--deployment',type=Path,default=Path('/home/khalid/work/ap3-landed'))
    p.add_argument('--tooling',type=Path,default=Path('/home/khalid/work/ap3-tooling.git'))
    p.add_argument('--live',type=Path,default=Path('/home/khalid/work/baloot-autopilot3'))
    p.add_argument('entry',choices=ENTRIES)
    p.add_argument('arguments',nargs=argparse.REMAINDER)
    a=p.parse_args()
    try:
        head=subprocess.check_output(['git','--git-dir='+str(a.tooling),'rev-parse','refs/heads/tooling'],text=True).strip()
        gen=verify_active(a.deployment,head,a.live)
        if launcher.parents[2].parent==a.deployment/'generations' and gen!=launcher.parents[2]:
            raise ValueError('generation switched during launcher start; retry service')
        runtime=a.deployment/'runtime';runtime.mkdir(exist_ok=True)
        # Mask the pointer's parent in this mount namespace. Binding onto a
        # symlink alone follows its target and would still let a later current
        # switch redirect absolute helper paths. Here current is a fixed mount.
        mount=tempfile.TemporaryDirectory(prefix='ap3-landed-pin-')
        host=mount.name
        args=['bwrap','--die-with-parent','--bind','/','/','--bind',str(a.deployment),host,
              '--tmpfs',str(a.deployment),
              '--ro-bind',str(gen),str(a.deployment/'current'),
              '--bind',str(runtime),str(runtime)]
        pilot=str(a.live)
        mountpilot=str(a.deployment/'current/baloot-autopilot3')
        for name in ('baloot-state','baloot-runs'):
            target=runtime/name;target.mkdir(exist_ok=True)
            args+=['--bind',str(target),mountpilot+'/'+name]
        for name in RUNTIME_FILES:
            target=runtime/name;target.parent.mkdir(parents=True,exist_ok=True);target.touch(exist_ok=True)
            args+=['--bind',str(target),mountpilot+'/'+name]
        # Review runtime shares a directory with qualified prompt/config files.
        # Bind writable custody first, then pin each source member read-only.
        review=runtime/'autoreview'
        if not review.exists():
            import shutil
            shutil.copytree(gen/'baloot-autopilot3/autoreview',review)
        args+=['--bind',str(review),mountpilot+'/autoreview']
        for source in (gen/'baloot-autopilot3/autoreview').rglob('*'):
            if source.is_file():
                rel=source.relative_to(gen/'baloot-autopilot3/autoreview')
                target=review/rel;target.parent.mkdir(parents=True,exist_ok=True);target.touch(exist_ok=True)
                args+=['--ro-bind',str(source),mountpilot+'/autoreview/'+str(rel)]
        args+=['--setenv','AP3_DEPLOYMENT',host,'--setenv','AP3_LANDED_GENERATION',gen.name,
               '--setenv','BALOOT_STATE',str(runtime/'baloot-state'),
               '--setenv','BALOOT_LOG',str(runtime/'baloot-log.txt'),
               '--setenv','BALOOT_LOCK_ROOT',str(runtime),
               '--setenv','PILOT_TEST_TOOLS_ROOT',str(a.deployment/'current/codex-tasks'),
               '--setenv','CODEX_TASKS_DEVTOOLS',str(a.deployment/'current/codex-tasks/devtools'),'--',
               'python3' if a.entry.endswith('.py') else 'bash',pilot+'/'+a.entry,*a.arguments]
        try:return subprocess.call(args)
        finally:mount.cleanup()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        print('REFUSE unlanded execution: '+str(error),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
