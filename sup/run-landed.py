#!/usr/bin/env python3
"""Service entry: attest then pin all code roots for this process and children."""
import argparse
import json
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
from landing import ENTRIES, RUNTIME_FILES, RUNTIME_DIRS, COMPANION_OUTPUT_DIRS, COMPANION_RUNTIME, pilot_runtime_member, verify_active


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--deployment',type=Path,default=Path('/home/khalid/work/ap3-landed'))
    p.add_argument('--tooling',type=Path,default=Path('/home/khalid/work/ap3-tooling.git'))
    p.add_argument('--live',type=Path,default=Path('/home/khalid/work/baloot-autopilot3'))
    p.add_argument('entry')
    p.add_argument('arguments',nargs=argparse.REMAINDER)
    a=p.parse_args()
    try:
        head=subprocess.check_output(['git','--git-dir='+str(a.tooling),'rev-parse','refs/heads/tooling'],text=True).strip()
        gen=verify_active(a.deployment,head,a.live,allow_sync=a.entry=='sup/sync_dispatch.py')
        if launcher.parents[2].parent==a.deployment/'generations' and gen!=launcher.parents[2]:
            raise ValueError('generation switched during launcher start; retry service')
        entry=Path(a.entry)
        if entry.is_absolute() or '..' in entry.parts or entry.suffix not in ('.sh','.py'):
            raise ValueError('invalid landed entry')
        if not (gen/'baloot-autopilot3'/entry).is_file():raise ValueError('entry absent from qualified generation')
        runtime=a.deployment/'runtime';runtime.mkdir(exist_ok=True)
        # A user systemd manager must create a user namespace for filesystem
        # sandbox directives. On Ubuntu that can enter unprivileged_userns
        # AppArmor confinement before bwrap can acquire its own profile.
        # Own the owner's filesystem sandbox here, in the SAME namespace as
        # generation pinning, rather than asking for a second user namespace.
        hardened=a.entry=='sup/owner_telegram.py'
        # Mask the pointer's parent in this mount namespace. Binding onto a
        # symlink alone follows its target and would still let a later current
        # switch redirect absolute helper paths. Here current is a fixed mount.
        mount=tempfile.TemporaryDirectory(prefix='ap3-landed-pin-')
        host=mount.name
        args=['bwrap','--die-with-parent']
        if hardened:
            args+=['--ro-bind','/','/','--dev-bind','/dev','/dev',
                   '--bind','/proc','/proc','--bind','/sys','/sys',
                   '--perms','1777','--tmpfs','/tmp','--perms','1777','--tmpfs','/var/tmp']
        else:args+=['--bind','/','/','--dev','/dev','--proc','/proc']
        args+=['--ro-bind' if hardened else '--bind',str(a.deployment),host,
              '--tmpfs',str(a.deployment),
              '--ro-bind',str(gen),str(a.deployment/'current'),
              # Metadata-only source anchor: selected by the actual verifier
              # above and never by publisher environment or a caller profile.
              '--ro-bind',str(a.deployment/'receipts'/(gen.name+'.json')),
              str(a.deployment/'.task-source-receipt.json'),
              '--bind',str(runtime),str(runtime)]
        pilot=str(a.live)
        mountpilot=str(a.deployment/'current/baloot-autopilot3')
        if hardened:
            # Recreate the verified alias if a private /tmp masks a disposable
            # deployment. The same absolute alias is already present on hosts.
            args+=['--symlink',mountpilot,pilot,'--setenv','TMPDIR','/tmp',
                   '--setenv','AP3_OWNER_SANDBOX','1']
        for name in RUNTIME_DIRS:
            target=runtime/name;target.mkdir(exist_ok=True)
            args+=['--bind',str(target),mountpilot+'/'+name]
        # Modules resolve __file__ inside current/codex-tasks. Bind only their
        # sibling output directories from the physical host tools root. Never
        # bind that whole parent: its code aliases point back into current.
        aliases=json.loads((a.deployment/'receipts'/(gen.name+'.json')).read_text()).get('companion_aliases',{})
        parents={str(Path(path).parent) for path in aliases.values()}
        if len(parents)>1:raise ValueError('companion aliases must share one host tools root')
        tools=Path(next(iter(parents))) if parents else runtime/'codex-tasks'
        tools.mkdir(exist_ok=True)
        if hardened:
            # Equivalent to the reviewed physical-tools ReadWritePaths grant.
            # Aliased code still resolves into the pinned read-only current.
            args+=['--bind',str(tools),str(tools)]
        for name in COMPANION_OUTPUT_DIRS:
            target=tools/name;target.mkdir(exist_ok=True)
            args+=['--bind',str(target),str(a.deployment/'current/codex-tasks'/name)]
        for name in RUNTIME_FILES:
            target=runtime/name;target.parent.mkdir(parents=True,exist_ok=True);target.touch(exist_ok=True)
            args+=['--bind',str(target),mountpilot+'/'+name]
        # Retain companion lock inodes in the original directories. Their
        # parent exchange never unlinks a lock, including one held by a tool.
        # Bind writable custody over empty generation placeholders.
        for name,kind in COMPANION_RUNTIME.items():
            source=a.deployment/'bootstrap-companions'/name
            if not source.exists():
                source=runtime/'companions'/name
                source.parent.mkdir(parents=True,exist_ok=True)
                if kind=='directory':source.mkdir(exist_ok=True)
                else:source.touch(exist_ok=True)
            if source.is_symlink() or (kind=='directory')!=source.is_dir():
                raise ValueError('invalid companion runtime custody: '+str(source))
            args+=['--bind',str(source),str(a.deployment/'current/codex-tasks'/name)]
        # Review runtime shares a directory with qualified prompt/config files.
        # Bind writable custody first, then pin each source member read-only.
        review=runtime/'autoreview';review.mkdir(exist_ok=True)
        # Never copy sealed directory modes (0555) or snapshot job state into
        # runtime. Existing bootstrap custody keeps every inode and job byte.
        for directory in (review,*[p for p in review.rglob('*') if p.is_dir()]):
            if directory.is_symlink():raise ValueError('runtime review directory symlink')
            directory.chmod(directory.stat().st_mode | 0o700)
        for target in review.rglob('*'):
            if pilot_runtime_member(Path('autoreview')/target.relative_to(review)):
                if target.is_symlink():raise ValueError('runtime review member symlink')
                if target.is_file():target.chmod(target.stat().st_mode | 0o600)
        args+=['--bind',str(review),mountpilot+'/autoreview']
        for source in (gen/'baloot-autopilot3/autoreview').rglob('*'):
            if source.is_file():
                rel=source.relative_to(gen/'baloot-autopilot3/autoreview')
                if pilot_runtime_member(Path('autoreview')/rel):continue
                target=review/rel;target.parent.mkdir(parents=True,exist_ok=True);target.touch(exist_ok=True)
                args+=['--ro-bind',str(source),mountpilot+'/autoreview/'+str(rel)]
        args+=['--setenv','AP3_DEPLOYMENT',host,'--setenv','AP3_LANDED_GENERATION',gen.name,
               '--setenv','AP3_TOOLING',str(a.tooling),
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
