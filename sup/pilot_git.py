"""Host-side Git boundary. Never execute repository-supplied configuration.

All callers share fixed settings and a conservative local-config allowlist.
Unknown keys (including include, aliases, filters and custom drivers) refuse.
The credential transport is the operator's fixed gh helper, never a repo value.
"""
import os
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

GUARDS = Path(__file__).resolve().parent.parent / 'baloot-state/git-config-guards'

SAFE = ['-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
        '-c', 'core.sshCommand=/usr/bin/false', '-c', 'core.gitProxy=',
        '-c', 'core.pager=cat', '-c', 'core.editor=/usr/bin/false',
        '-c', 'sequence.editor=/usr/bin/false', '-c', 'credential.helper=',
        '-c', 'credential.helper=!/usr/bin/gh auth git-credential',
        '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always',
        '-c', 'protocol.file.allow=always', '-c', 'diff.external=',
        '-c', 'core.attributesFile=/dev/null', '-c', 'commit.gpgSign=false',
        '-c', 'tag.gpgSign=false', '-c', 'core.askPass=/usr/bin/false']
ALLOWED = re.compile(r'(?:core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|hookspath|fsmonitor|sshcommand)|user\.(?:name|email)|remote\.[^.]+\.(?:url|pushurl|fetch|tagopt)|branch\..+\.(?:remote|merge|rebase)|extensions\.worktreeconfig)')


def environment():
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='/usr/bin/false',
               GIT_EDITOR='/usr/bin/false', GIT_SEQUENCE_EDITOR='/usr/bin/false')
    return env


def register_guard(config, directory):
    snapshot = config.get('git_config_snapshot')
    if not snapshot: return
    gitdir = Path(next(iter(snapshot))).parent
    if not gitdir.is_dir(): return
    identity = gitdir.stat()
    data = dict(cwd=config['cwd'], snapshot=snapshot, device=identity.st_dev, inode=identity.st_ino)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / hashlib.sha256(str(gitdir).encode()).hexdigest()
    # The registry is outside every agent mount, including the read-only parent.
    import tempfile
    fd,tmp = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f)
        os.replace(tmp,target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def check_guard(prefix):
    probe = subprocess.run(['/usr/bin/git', *SAFE, *prefix, 'rev-parse', '--absolute-git-dir'],
                           env=environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if probe.returncode: return # init/clone and non-repository stdin utilities
    gitdir = Path(probe.stdout.decode().strip())
    target = GUARDS / hashlib.sha256(str(gitdir).encode()).hexdigest()
    if not target.exists(): return
    data = json.loads(target.read_text());identity = gitdir.stat()
    if (identity.st_dev,identity.st_ino) != (data['device'],data['inode']):
        return # a new clone at a reused pilot path, before its first launch
    from isolation_policy import git_config_snapshot
    if git_config_snapshot(data['cwd']) != data['snapshot']:
        raise ValueError('Git config changed during agent run; pilot repository is refused')


def command(args):
    args = list(args)
    # Preserve only Git's leading location/config switches for the inspection.
    prefix=[];i=0
    while i < len(args) and args[i].startswith('-'):
        a=args[i]
        if a in ('-C','-c','--git-dir','--work-tree'):
            if i+1 >= len(args): raise ValueError('missing Git option value')
            if a == '-c' and not re.fullmatch(r'user\.(name|email)=.*', args[i+1]):
                raise ValueError('pilot Git configuration override refused')
            prefix += args[i:i+2];i+=2
        elif a.startswith(('--git-dir=','--work-tree=')):
            prefix.append(a);i+=1
        else: raise ValueError('unsupported pilot Git option')
    if i == len(args): raise ValueError('missing Git subcommand')
    if args[i] not in {'add','apply','branch','cat-file','checkout','cherry-pick','clean','clone','commit','config','diff','fetch','for-each-ref','grep','init','log','ls-files','ls-remote','ls-tree','describe','diff-index','diff-files','name-rev','check-ref-format','count-objects','hash-object','write-tree','archive','shortlog','merge','merge-base','patch-id','push','rebase','reset','restore','rev-list','rev-parse','show','show-ref','stash','status','symbolic-ref','tag','update-ref','worktree'}:
        raise ValueError('unsupported pilot Git subcommand')
    inspection=subprocess.run(['/usr/bin/git',*SAFE[:6],*prefix,'config','--no-includes','--null','--list'],env=environment(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if inspection.returncode: raise ValueError('cannot inspect Git configuration')
    for record in inspection.stdout.decode().split('\0'):
        if not record: continue
        key,_,value=record.partition('\n')
        if not ALLOWED.fullmatch(key.lower()):
            raise ValueError('repository Git setting outside pilot allowlist: '+key)
        if key.lower().endswith(('.url','.pushurl')) and not (value.startswith('https://') or value.startswith('/') or value.startswith('./')):
            raise ValueError('repository Git transport refused')
    check_guard(prefix)
    return ['/usr/bin/git',*SAFE,*args]


def main():
    try:
        argv=command(sys.argv[1:])
        os.execve(argv[0],argv,environment())
    except (OSError,ValueError) as error:
        print('PILOT GIT REFUSED: '+str(error),file=sys.stderr)
        return 125

if __name__=='__main__': sys.exit(main())
