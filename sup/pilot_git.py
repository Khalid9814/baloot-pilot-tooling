"""Host-side Git boundary. Never execute repository-supplied configuration.

All callers share fixed settings and a conservative local-config allowlist.
Unknown keys (including include, aliases, filters and custom drivers) refuse.
The credential transport is the operator's fixed gh helper, never a repo value.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from git_worktree_guard import run_metadata, read_metadata, REF_BYTES

GUARDS = Path(__file__).resolve().parent.parent / 'baloot-state/git-config-guards'

SAFE = ['-c', 'core.hooksPath=' + str(Path(__file__).resolve().parent.parent / 'hooks'), '-c', 'core.fsmonitor=false',
        '-c', 'core.sshCommand=/usr/bin/false', '-c', 'core.gitProxy=',
        '-c', 'core.pager=cat', '-c', 'core.editor=/usr/bin/false',
        '-c', 'sequence.editor=/usr/bin/false', '-c', 'credential.helper=',
        '-c', 'credential.helper=!/usr/bin/gh auth git-credential',
        '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always',
        '-c', 'protocol.file.allow=always',
        '-c', 'diff.ignoreSubmodules=all', '-c', 'submodule.recurse=false',
        '-c', 'fetch.recurseSubmodules=false', '-c', 'status.submoduleSummary=false',
        '-c', 'core.attributesFile=/dev/null', '-c', 'commit.gpgSign=false',
        '-c', 'tag.gpgSign=false', '-c', 'core.askPass=/usr/bin/false']
ALLOWED = re.compile(r'(?:core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|hookspath|fsmonitor|sshcommand)|user\.(?:name|email)|remote\.[^.]+\.(?:url|pushurl|fetch|tagopt)|branch\..+\.(?:remote|merge|rebase)|extensions\.worktreeconfig)')


def environment():
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='/usr/bin/false',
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
    probe = run_metadata(['/usr/bin/git', *SAFE, *prefix, 'rev-parse', '--absolute-git-dir'], output_limit=REF_BYTES,
                           env=environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if probe.returncode: return # init/clone and non-repository stdin utilities
    gitdir = Path(probe.stdout.decode().strip())
    target = GUARDS / hashlib.sha256(str(gitdir).encode()).hexdigest()
    if not target.exists(): return
    data = json.loads(read_metadata(target));identity = gitdir.stat()
    if (identity.st_dev,identity.st_ino) != (data['device'],data['inode']):
        return # a new clone at a reused pilot path, before its first launch
    from isolation_policy import git_config_snapshot
    if git_config_snapshot(data['cwd']) != data['snapshot']:
        raise ValueError('Git config changed during agent run; pilot repository is refused')


def operator_options():
    # Read only inert operator preferences; never import global exec vectors.
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    if 'GIT_CONFIG_GLOBAL' in os.environ:
        env['GIT_CONFIG_GLOBAL'] = os.environ['GIT_CONFIG_GLOBAL']
    p = run_metadata(['/usr/bin/git', 'config', '--global', '--no-includes', '--null',
                        '--get-regexp', r'^(user\.(name|email)|init\.defaultbranch)$'],
                       env=env, capture_output=True)
    if p.returncode not in (0, 1): raise ValueError('cannot read operator Git identity')
    result = []
    for record in p.stdout.decode().split('\0'):
        if record:
            key, _, value = record.partition('\n')
            result += ['-c', key + '=' + value]
    return result


def command(args):
    from git_worktree_guard import worktree, refuse_nested, refuse_gitlinks
    args = list(args)
    prefix=[]; i=0; cwd=Path.cwd(); explicit=None; gitdir=False
    while i < len(args) and args[i].startswith('-'):
        a=args[i]
        if a in ('-C','-c','--git-dir','--work-tree'):
            if i+1 >= len(args): raise ValueError('missing Git option value')
            if a == '-C': cwd=(cwd / args[i+1]).resolve(strict=True)
            if a == '--work-tree': explicit=args[i+1]
            if a == '--git-dir': gitdir=True
            # Caller argv is trusted. Configuration inspection sees only location
            # options; caller -c settings are never confused with repository keys.
            if a != '-c': prefix += args[i:i+2]
            i+=2
        elif a.startswith(('--git-dir=','--work-tree=')):
            prefix.append(a)
            if a.startswith('--git-dir='): gitdir=True
            if a.startswith('--work-tree='): explicit=a.split('=',1)[1]
            i+=1
        elif a in ('--no-pager','--paginate','--no-optional-locks','--literal-pathspecs'):
            i+=1
        elif a == '--version':
            break
        else: raise ValueError('unsupported pilot Git option')
    if i == len(args) and args[-1:] != ['--version']: raise ValueError('missing Git subcommand')
    if i < len(args) and args[i] != '--version' and args[i] not in {
        'add','apply','branch','cat-file','checkout','cherry-pick','clean','clone','commit','config','diff',
        'fetch','for-each-ref','grep','init','log','ls-files','ls-remote','ls-tree','describe','diff-index',
        'diff-files','name-rev','check-ref-format','count-objects','hash-object','write-tree','archive',
        'shortlog','merge','merge-base','patch-id','push','rebase','reset','restore','rev-list','rev-parse',
        'show','show-ref','stash','status','symbolic-ref','tag','update-ref','worktree','remote','rm',
        'check-ignore','switch','update-index','interpret-trailers'}:
        raise ValueError('unsupported pilot Git subcommand')
    root=worktree(cwd, (cwd / explicit) if explicit else None)
    if gitdir:
        # Discover the repository selected by argv, not the ambient cwd. This
        # inert query cannot invoke hooks/filters; inspect config before work.
        probe=run_metadata(['/usr/bin/git',*SAFE,*prefix,'rev-parse','--show-toplevel'], output_limit=REF_BYTES,
                             env=environment(),capture_output=True)
        if probe.returncode:
            raise ValueError('unsupported explicit Git directory without a worktree')
        root=Path(os.fsdecode(probe.stdout).strip()).resolve(strict=True)
    # Immutable object/ref queries never enter nested worktrees. Retain config,
    # index/gitlink and registered metadata checks on every read; mutations and
    # worktree-reading commands still perform the filesystem boundary scan.
    objects={'--version','cat-file','merge-base','rev-list','rev-parse','ls-tree',
             'show-ref','for-each-ref','describe','name-rev','count-objects',
             'symbolic-ref','check-ref-format'}
    if args[i] not in objects:refuse_nested(root)
    identity=operator_options()
    if root is not None:
        inspection=run_metadata(['/usr/bin/git',*prefix,'config','--local','--no-includes','--null','--list'],
                                  env=environment(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if inspection.returncode: raise ValueError('cannot inspect Git configuration')
        # --worktree resolves config.worktree only when the extension is enabled.
        wt=run_metadata(['/usr/bin/git',*prefix,'config','--worktree','--no-includes','--null','--list'],
                          env=environment(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        # Lesson 329: with several worktrees and extensions.worktreeConfig unset, git refuses --worktree (rc 128) and
        # never reads config.worktree, so there is no worktree-scoped config to inspect: treat it as empty, fail closed otherwise.
        if wt.returncode:
            ext=run_metadata(['/usr/bin/git',*prefix,'config','--local','--no-includes','--get','extensions.worktreeConfig'], output_limit=REF_BYTES,
                               env=environment(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if ext.returncode==1 and b'worktreeConfig is enabled' in wt.stderr.replace(b'\n',b' '):
                wt=subprocess.CompletedProcess(wt.args,0,b'',b'')
            elif ext.returncode == 0 and ext.stdout.strip().lower() == b'true' and b'No such file or directory' in wt.stderr:
                config_path = run_metadata(['/usr/bin/git', *prefix, 'rev-parse', '--git-path', 'config.worktree'], output_limit=REF_BYTES,
                                             env=environment(), capture_output=True, text=True)
                location = Path(config_path.stdout.strip())
                if not location.is_absolute(): location = cwd / location
                try:
                    location.lstat()
                except FileNotFoundError:
                    if config_path.returncode: raise ValueError('cannot locate worktree Git configuration')
                    wt = subprocess.CompletedProcess(wt.args, 0, b'', b'')
                else:
                    raise ValueError('cannot inspect worktree Git configuration')
            else:
                raise ValueError('cannot inspect worktree Git configuration')
        for record in (inspection.stdout + wt.stdout).decode().split('\0'):
            if not record: continue
            key,_,value=record.partition('\n')
            if not ALLOWED.fullmatch(key.lower()):
                raise ValueError('repository Git setting outside pilot allowlist: '+key)
            if key.lower().endswith(('.url','.pushurl')) and not (value.startswith('https://') or value.startswith('/') or value.startswith('./')):
                raise ValueError('repository Git transport refused')
        # Shallow boundaries and grafts rewrite ancestry independently of refs.
        # Complete-history policy cannot give authoritative answers with either.
        for metadata in ('shallow', 'info/grafts'):
            probe = run_metadata(['/usr/bin/git', *prefix, 'rev-parse', '--git-path', metadata], output_limit=REF_BYTES,
                                   env=environment(), capture_output=True, text=True)
            if probe.returncode:
                raise ValueError('cannot inspect Git history metadata')
            location = Path(probe.stdout.strip())
            if not location.is_absolute(): location = cwd / location
            if location.exists() or location.is_symlink():
                raise ValueError('unsupported Git history metadata: ' + metadata)
        refuse_gitlinks(prefix, SAFE, environment(), root)
        check_guard(prefix)
    # Trusted argv precedes fixed exec-vector overrides. Subcommand options stay
    # after the subcommand, including -c identity on commit and gh credentials.
    return ['/usr/bin/git',*identity,*args[:i],*SAFE,*args[i:]]


def gh_command(args):
    # gh's internal git processes get fixed config, never a function/PATH shim.
    command(['rev-parse','--git-dir'])
    env=environment()
    options=operator_options()+SAFE
    pairs=[options[i+1].split('=',1) for i in range(0,len(options),2)]
    env['GIT_CONFIG_COUNT']=str(len(pairs))
    for i,(key,value) in enumerate(pairs):
        env['GIT_CONFIG_KEY_'+str(i)]=key; env['GIT_CONFIG_VALUE_'+str(i)]=value
    os.execve('/usr/bin/gh',['/usr/bin/gh',*args],env)


def main():
    try:
        if sys.argv[1:2] == ['--gh']:
            return gh_command(sys.argv[2:])
        argv=command(sys.argv[1:])
        os.execve(argv[0],argv,environment())
    except (OSError,ValueError) as error:
        print('PILOT GIT REFUSED: '+str(error),file=sys.stderr)
        return 125

if __name__=='__main__': sys.exit(main())
