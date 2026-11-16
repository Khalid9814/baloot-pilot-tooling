"""Dedicated trusted worker transport; never installed in agents or supervisor."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

if __name__=='__main__':sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from health_parts.merge_rollout_contract import digest,encoded
from health_parts.merge_probe_process import bounded
from health_parts.merge_probe_get import arguments as gh_arguments,log,broker,client,REPOSITORY

def read_git(args):
    """Exact object-read grammar from Provider/Completion/merge candidate calls."""
    if not isinstance(args,(list,tuple)) or any(not isinstance(x,str) for x in args):return False
    ref=lambda x:re.fullmatch(r'(?:[0-9a-f]{40}|origin/main|HEAD|(?:refs/remotes/)?pr/[1-9][0-9]*)',x) is not None
    span=lambda x:len(x.split('..'))==2 and all(ref(y) for y in x.split('..'))
    triple=lambda x:len(x.split('...'))==2 and all(ref(y) for y in x.split('...'))
    if args==['remote','get-url','origin']:return True
    if len(args)==2 and args[0]=='rev-parse':return ref(args[1])
    if len(args)==4 and args[:2]==['merge-base','--is-ancestor']:return all(ref(x) for x in args[2:])
    if len(args)==2 and args[0]=='rev-list':return span(args[1])
    if len(args)==3 and args[:2]==['rev-list','--first-parent']:return ref(args[2])
    if len(args)==5 and args[:4]==['rev-list','--parents','-n','1']:return ref(args[4])
    if len(args)==2 and args[0]=='show':
        commit,sep,path=args[1].partition(':')
        return bool(sep and re.fullmatch('[0-9a-f]{40}',commit) and path and not path.startswith('/')
                    and all(part not in ('','.','..') for part in path.split('/')) and '\0' not in path)
    if len(args)==4 and args[:3]==['ls-tree','-rz','--full-tree']:return bool(re.fullmatch('[0-9a-f]{40}',args[3]))
    if args[:3]==['diff','--no-ext-diff','--no-textconv']:
        tail=args[3:]
        if len(tail)==2 and tail[0]=='--name-only':return triple(tail[1])
        if len(tail)==3 and tail[0]=='--name-only':return all(ref(x) for x in tail[1:])
        if len(tail)==4 and tail[0]=='--full-index' and tail[2:]==['--','.github']:return triple(tail[1])
    return False


def environment(directory,supplied):
    directory=Path(directory);private_path=str(directory/'bin')+':/usr/bin:/bin'
    env={key:supplied[key] for key in ('GH_TOKEN','GITHUB_TOKEN') if key in supplied}
    routes={'LEDGER':'tasks/claude-ledger.md','BALOOT_OWNER_LEDGER':'tasks/claude-ledger.md',
        'OWNER_CHAIN':'tasks/owner-answers.chain.tsv','OWNER_CHAIN_CHECKPOINT':'tasks/owner-answers.chain.tsv.checkpoint.json',
        'OWNER_CHAIN_PLAN':'tasks/seed-plan.json','OWNER_APPROVAL_STATE':'state','PILOT_PLAN':'tasks/master-plan.json',
        'PILOT_EVIDENCE_TASKS':'tasks','BALOOT_STATE':'state'}
    env.update({key:str(directory/value) for key,value in routes.items()})
    env.update(PATH=private_path,HOME=str(directory/'home'),TMPDIR=str(directory/'tmp'),
        BALOOT_CHECKS_CACHE=str(directory/'checks-cache'),R=REPOSITORY,GH_HOST='github.com',
        GH_CONFIG_DIR=str(directory/'home/.config/gh'),GH_PROMPT_DISABLED='1',LANG='C.UTF-8',
        PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1',BALOOT2_SHADOW='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1',
        GIT_NO_REPLACE_OBJECTS='1',GIT_TERMINAL_PROMPT='0',GIT_ASKPASS='/usr/bin/false')
    return env


def install(directory,source):
    """Source is already copied and bound to the attested generation inventory."""
    directory=Path(directory);binary=directory/'bin';binary.mkdir(mode=0o700)
    shim=binary/'gh';entry=Path(source)/'health_parts/merge_probe_client.py'
    import shlex
    shim.write_text('#!/bin/sh\nexec '+shlex.join([sys.executable,'-B',str(entry),str(directory)])+' "$@"\n');shim.chmod(0o700)
    return binary


@contextmanager
def guarded(directory,source,repo,binding):
    directory=Path(directory);source=Path(source);repo=Path(repo)
    original=subprocess.Popen
    from scope_production import git_reads as scope_git
    def scope_process(argv,*args,**kwargs):
        # Keep the real Scope reader's selectors, separate stdout/stderr byte
        # caps, EOF/deadline checks and dedicated process-group kill/reap.
        # Only its fixed private pilot_git read may bypass the global direct-
        # Popen refusal; no general subprocess capability is exposed.
        expected=dict(stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                      start_new_session=True,close_fds=True)
        valid=(not args and isinstance(argv,(list,tuple)) and len(argv)>=5 and
               all(isinstance(value,str) for value in argv) and argv[0]==sys.executable and
               Path(argv[1]) in (Path(__file__).resolve().parents[1]/'pilot_git.py',source/'pilot_git.py') and
               list(argv[2:4])==['-C',str(repo)] and scope_git.allowed(tuple(argv[4:])) and
               kwargs==expected)
        if not valid:
            log(directory,dict(kind='refused-process'));raise ValueError('unsupported bounded Scope Git transport')
        private=[argv[0],str(source/'health_parts/merge_probe_scope_process.py'),
                 str(os.getpid()),str(source/'pilot_git.py'),*argv[2:]]
        log(directory,dict(kind='scope-git-read',argv_sha256=digest(encoded(list(argv)))))
        return original(private,**expected,env=environment(directory,os.environ),cwd=directory)
    scope_transport=SimpleNamespace(Popen=scope_process,PIPE=subprocess.PIPE,DEVNULL=subprocess.DEVNULL,
                                    CompletedProcess=subprocess.CompletedProcess)
    def launch(argv,*args,**kwargs):
        if (not isinstance(argv,(list,tuple)) or kwargs.get('shell') or kwargs.get('executable') or kwargs.get('pass_fds') or kwargs.get('start_new_session') or kwargs.get('process_group') is not None):
            log(directory,dict(kind='refused-process'));raise ValueError('probe rejects shell/descriptor override')
        argv=list(map(str,argv));original_argv=list(argv)
        # Provider's exact reviewed wrapper otherwise logs into host state.
        wrapper=['bash','-c','source "$1" || exit; export GH_NOCACHE=1; _gh_call "${@:2}"','plan-evidence']
        if argv[:4]==wrapper and len(argv)==8 and Path(argv[4])==Path(__file__).resolve().parents[1]/'ghwrap.sh' and argv[5]=='api' and argv[7]=='--include':
            argv=['gh','api',argv[6],'--include']
        allowed=False;fresh_main=False
        if argv and argv[0]=='gh':
            try:
                from health_parts.merge_probe_reads import classify
                if classify(argv[1:]) is None:gh_arguments(argv[1:])
            except ValueError:
                log(directory,dict(kind='refused-api'));raise
            argv[0]=str(directory/'bin/gh');allowed=True
        elif len(argv)>=3 and argv[0]=='bash' and Path(argv[1]).name in ('checks-judge.sh','ledger-approval-check.sh'):
            expected=Path(__file__).resolve().parents[1]/Path(argv[1]).name
            valid=bool(expected.name=='checks-judge.sh' and len(argv)==3 and re.fullmatch('[0-9a-f]{40}',argv[2]))
            valid|=(expected.name=='ledger-approval-check.sh' and len(argv)==6 and re.fullmatch('[1-9][0-9]*',argv[2]) is not None
                    and re.fullmatch('[0-9a-f]{40}',argv[3]) is not None and re.fullmatch('[0-9a-f]{64}',argv[4]) is not None
                    and re.fullmatch('[0-9TZ:-]+',argv[5]) is not None)
            if Path(argv[1])==expected and valid:
                argv[1]=str(source/expected.name);allowed=True
        elif (len(argv)>=5 and argv[0]==sys.executable and Path(argv[1]) in
              (Path(__file__).resolve().parents[1]/'pilot_git.py',source/'pilot_git.py')):
            if argv[2:4]==['-C',str(repo)] and argv[4:]==['ls-remote','origin','refs/heads/main']:
                # Preserve the live-main observation via the closed REST broker;
                # never return the previously installed local ref as a fresh fact.
                # The admitted private client runs outside the parent I/O
                # refusal layer, exactly like every other broker GET. Direct
                # socket access from the verifier remains forbidden.
                argv=[str(directory/'bin/gh'),'api','repos/'+REPOSITORY+'/branches/main']
                allowed=True;fresh_main=True
            elif argv[2:4]==['-C',str(repo)] and read_git(argv[4:]):
                argv[1]=str(source/'pilot_git.py');allowed=True
        elif (len(argv)==5 and argv[:4]==['git','--git-dir=/home/khalid/work/ap3-tooling.git','cat-file','-e']
              and re.fullmatch(r'[0-9a-f]{40}\^{commit}',argv[4])):
            # Qualification commit membership uses only copied immutable tooling
            # objects; never read the live bare repository or fetch a missing SHA.
            argv=['/usr/bin/git','--git-dir='+str(directory/'tooling/.git'),'cat-file','-e',argv[4]]
            allowed=True
        elif argv and argv[0] in ('git','/usr/bin/git'):
            i=1;location=None
            while i<len(argv) and argv[i] in ('-c','-C'):
                if i+1>=len(argv):break
                if argv[i]=='-C':location=argv[i+1]
                elif argv[i+1] not in ('core.hooksPath=/dev/null','diff.external='):break
                i+=2
            tail=argv[i:]
            if location==str(repo) and tail:
                if tail==['fetch','-q','origin','main',f"pull/{binding['pr']}/head:refs/remotes/pr/{binding['pr']}"]:
                    # No remote request: refs were installed from local objects
                    # pinned to the API head/main before starting the verifier.
                    argv=['/usr/bin/git','-C',str(repo),'rev-parse','--verify',f"refs/remotes/pr/{binding['pr']}"]
                    log(directory,dict(kind='local-object-fetch',head=binding['head'],base=binding['product_base']));allowed=True
                elif read_git(tail):allowed=True
        if not allowed:
            log(directory,dict(kind='refused-process',program=(Path(original_argv[0]).name if original_argv and Path(original_argv[0]).name in ('codex','claude','bash','git','gh','python','python3') else 'other'),argv_sha256=digest(encoded(original_argv))));raise ValueError('probe forbids unsupported process/model/agent')
        allowed_keys={'capture_output','stdout','stderr','text','universal_newlines','timeout','check','env','cwd'}
        captured=kwargs.get('capture_output') or (kwargs.get('stdout')==subprocess.PIPE and kwargs.get('stderr')==subprocess.PIPE)
        if args or set(kwargs)-allowed_keys or not captured or (kwargs.get('capture_output') and any(k in kwargs for k in ('stdout','stderr'))):
            log(directory,dict(kind='refused-process'));raise ValueError('unsupported probe run stream contract')
        env=environment(directory,kwargs.get('env') or os.environ)
        log(directory,dict(kind='process',argv_sha256=digest(encoded(original_argv))))
        text_mode=bool(kwargs.get('text') or kwargs.get('universal_newlines'))
        result=bounded(argv,env=env,cwd=directory,timeout=kwargs.get('timeout',120),
            text=text_mode,check=kwargs.get('check',False) and not fresh_main,
            popen=original,record=lambda value:log(directory,value))
        if not fresh_main:return result
        if result.returncode:raise ValueError('live main observation failed')
        import json
        try:
            row=json.loads(result.stdout)
            commit=row.get('commit') if isinstance(row,dict) else None
            sha=commit.get('sha') if isinstance(commit,dict) else None
            if row.get('name')!='main' or not re.fullmatch('[0-9a-f]{40}',str(sha)):
                raise ValueError('invalid main identity')
        except (ValueError,AttributeError) as error:
            raise ValueError('live main observation identity differs') from error
        value=sha+'\trefs/heads/main\n'
        log(directory,dict(kind='REST-main-read',sha=sha))
        return subprocess.CompletedProcess(original_argv,0,value if text_mode else value.encode(),'' if text_mode else b'')
    def direct(*args,**kwargs):
        log(directory,dict(kind='refused-process'));raise ValueError('probe requires bounded run, never direct Popen')
    with (broker(directory,environment(directory,os.environ)),patch.object(subprocess,'Popen',direct),
          patch.object(subprocess,'run',launch),patch.object(scope_git,'subprocess',scope_transport)):yield


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    rc,out,err=client(sys.argv[1],sys.argv[2:])
    sys.stdout.buffer.write(out);sys.stderr.buffer.write(err);raise SystemExit(rc)
