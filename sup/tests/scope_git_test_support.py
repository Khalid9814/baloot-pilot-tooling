"""Scoped in-memory transport for synthetic Scope fixtures, never production flags."""
import hashlib
import json
import subprocess
from unittest.mock import patch
from types import SimpleNamespace
from scope_production import git_reads


def _record(provider,args,raw):
    value=dict(returncode=0,stdout=raw.decode('utf-8'),stderr='')
    provider.inputs[git_reads.key(args)]=json.dumps(value).encode()
    return raw


def _body(provider,ref):
    from sup.tests.scope_contract_fixture import Provider,BASE
    if isinstance(provider,Provider):
        base,path=ref.split(':',1)
        url='https://github.com/Khalid9814/baloot-platform/blob/'+base+'/'+path
        if url in provider.remote:raw=provider.remote[url]
        elif base==BASE and path in provider.files:raw=provider.files[path]
        else:return None
        return _record(provider,('show',ref),raw)
    result=provider.git('show',ref)
    return result.stdout.encode() if result.returncode==0 else None


def synthetic(provider,args,limit):
    """The fixture is already in memory; production uses streaming _live instead."""
    result=None;out=None
    if isinstance(provider,SimpleNamespace):
        value=provider.git(*args)
        return subprocess.CompletedProcess(args,value.returncode,value.stdout.encode(),value.stderr.encode())
    if args[:2]==('rev-parse','--verify'):
        raw=_body(provider,args[2])
        if raw is not None:out=(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()+'\n').encode()
    elif args[:2] in (('cat-file','-t'),('cat-file','-s')):
        # Stored responses permit the fixture's explicit captured-reader seam.
        old=provider.inputs.get(git_reads.key(args))
        if old is not None:
            value=json.loads(old)
            return subprocess.CompletedProcess(args,value['returncode'],value['stdout'].encode(),value['stderr'].encode())
        else:
            refs=set()
            for name,raw in list(provider.inputs.items()):
                if not name.startswith('git:'):continue
                recorded=tuple(json.loads(name[4:]));value=json.loads(raw)
                if recorded[:1]==('show',):refs.add(recorded[1])
                elif recorded[:3]==('ls-tree','-rz','--full-tree'):
                    for line in value['stdout'].split('\0'):
                        if line:
                            meta,path=line.split('\t',1)
                            if meta.split()[2]==args[2]:refs.add(recorded[3]+':'+path)
            for ref in refs:
                raw=_body(provider,ref)
                if raw is not None and hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==args[2]:
                    out=b'blob\n' if args[1]=='-t' else (str(len(raw))+'\n').encode();break
    elif args[:1]==('show',):out=_body(provider,args[1])
    else:
        result=provider.git(*args)
        out=result.stdout.encode() if isinstance(result.stdout,str) else result.stdout
    if out is None:return subprocess.CompletedProcess(args,1,b'',b'fixture object missing')
    error=result.stderr if result else b''
    if isinstance(error,str):error=error.encode()
    return subprocess.CompletedProcess(args,result.returncode if result else 0,out,error)


def install(testcase):
    # Every caller is a unittest fixture with deterministic cleanup; no patch
    # starts in a provider constructor or survives into unrelated real-Git tests.
    testcase.enterContext(patch.object(git_reads,'_live',synthetic))
