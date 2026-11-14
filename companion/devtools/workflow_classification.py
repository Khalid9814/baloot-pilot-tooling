"""Execution classification at discovery, for exact supported simple commands.

No shell evaluation or substring authorization; compound/unknown blocks retain
all lanes. The consumer also verifies the argv still executes this command.
"""
import hashlib,re,shlex,os

def startup_unsafe():
    return any(k in os.environ for k in ('BASH_ENV','ENV','NODE_OPTIONS','NODE_PATH','SHELLOPTS','BASHOPTS')) or any(k.startswith('BASH_FUNC_') and k not in {'BASH_FUNC_gh%%','BASH_FUNC__gh_call%%','BASH_FUNC__gh_state_from_snapshot%%'} for k in os.environ)

def classify(command,cwd,repo,env,heavy_script):
    if any(ch in command for ch in '\n;&|<>`$()') or env or startup_unsafe():return None
    try:argv=shlex.split(command)
    except ValueError:return None
    if not argv or not (argv[:2]==['node','--test'] or argv==['npm','--prefix','apps/api','run','typecheck:specs']):return None
    if cwd.resolve()!=repo.resolve():return None
    return dict(version=1,command=command,argv=argv,cwd=str(cwd.resolve()),repo=str(repo.resolve()),sha256=hashlib.sha256(command.encode()).hexdigest(),heavy_script=str(heavy_script))

def verified(spec):
    proof=getattr(spec,'executable_classification',None)
    if startup_unsafe() or getattr(spec,'env',{}):return None
    if not isinstance(proof,dict) or proof.get('version')!=1:return None
    command=proof['command']
    if shlex.split(command)!=proof.get('argv'):return None
    if getattr(spec,'cwd',None) is not None and str(spec.cwd.resolve())!=proof.get('cwd'):return None
    if getattr(spec,'repository',None) is not None and str(spec.repository.resolve())!=proof.get('repo'):return None
    if proof.get('sha256')!=hashlib.sha256(command.encode()).hexdigest():return None
    argv=list(spec.argv)
    if argv[:1]==[proof['heavy_script']]:argv=argv[1:]
    if len(argv)<3 or argv[-1]!=command or argv[0] not in ('/bin/bash','/bin/sh') or argv[-2]!='-c':return None
    return proof['argv']
