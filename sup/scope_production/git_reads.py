"""Bounded Scope-only Git reads; sealed Replay never falls back to live Git."""
import hashlib
import json
import os
import re
import selectors
import signal
import subprocess
import sys
import time
from urllib.parse import urlparse

TREE_BYTES=8*1024*1024
STDERR_BYTES=64*1024
DEADLINE=120
HEX=re.compile('[0-9a-f]{40}')


def key(args):return 'git:'+json.dumps(tuple(args))


def replay(provider):
    from plan_audit import Replay
    return isinstance(provider,Replay)


def allowed(args):
    if len(args)==4 and args[:3]==('ls-tree','-rz','--full-tree'):return bool(HEX.fullmatch(args[3]))
    if len(args)==3 and args[:2] in (('cat-file','-t'),('cat-file','-s')):return bool(HEX.fullmatch(args[2]))
    ref=args[-1] if args else ''
    valid=(isinstance(ref,str) and len(ref)>41 and HEX.fullmatch(ref[:40]) and ref[40]==':' and
           '\0' not in ref and '..' not in ref[41:].split('/'))
    if valid:
        from agreement_sources import tasks_path
        try:tasks_path('tasks:'+ref[41:])
        except ValueError:return False
    return bool(valid and ((len(args)==2 and args[0]=='show') or (len(args)==3 and args[:2]==('rev-parse','--verify'))))


def _live(provider,args,limit):
    from plan_evidence import Provider,SUP
    if type(provider) is not Provider:raise ValueError('Scope Git requires the real provider or sealed Replay')
    argv=[sys.executable,str(SUP/'pilot_git.py'),'-C',str(provider.repo),*args]
    output=[bytearray(),bytearray()];process=None;complete=False;deadline=time.monotonic()+DEADLINE
    try:
        process=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                 start_new_session=True,close_fds=True)
        with selectors.DefaultSelector() as selector:
            for index,stream in enumerate((process.stdout,process.stderr)):
                os.set_blocking(stream.fileno(),False);selector.register(stream,selectors.EVENT_READ,index)
            while selector.get_map() or process.poll() is None:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise ValueError('bounded Scope Git deadline exceeded')
                for event,_ in selector.select(min(.05,remaining)):
                    index=event.data;maximum=limit if index==0 else STDERR_BYTES
                    raw=os.read(event.fileobj.fileno(),min(65536,maximum-len(output[index])+1))
                    if not raw:selector.unregister(event.fileobj);continue
                    output[index].extend(raw)
                    if len(output[index])>maximum:raise ValueError('bounded Scope Git output exceeds limit')
        # EOF is required even for an exact-limit output; a limit is not truncation.
        code=process.wait(timeout=max(.001,deadline-time.monotonic()));complete=True
        return subprocess.CompletedProcess(args,code,bytes(output[0]),bytes(output[1]))
    finally:
        if process is not None:
            # The only child is the existing trusted pilot_git read boundary.
            # Its transitive processes remain in this dedicated process group.
            if not complete or process.returncode is None:
                try:os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            process.wait()
            process.stdout.close();process.stderr.close()


def query(provider,args,limit):
    args=tuple(args)
    if type(limit) is not int or limit<=0 or limit>TREE_BYTES or not all(isinstance(a,str) for a in args) or not allowed(args):
        raise ValueError('invalid bounded Scope Git read')
    if replay(provider):
        raw=provider.snapshots.read(key(args))
        if len(raw)>6*(limit+STDERR_BYTES)+1024:raise ValueError('bounded Scope Git snapshot exceeds limit')
        value=json.loads(raw)
        if (not isinstance(value,dict) or set(value)!={'returncode','stdout','stderr'} or
            type(value['returncode']) is not int or not all(isinstance(value[k],str) for k in ('stdout','stderr'))):
            raise ValueError('invalid Scope Git snapshot')
        result=subprocess.CompletedProcess(args,value['returncode'],value['stdout'].encode(),value['stderr'].encode())
    else:result=_live(provider,args,limit)
    if len(result.stdout)>limit or len(result.stderr)>STDERR_BYTES:raise ValueError('bounded Scope Git output exceeds limit')
    # Preserve Provider.git's text contract and exact historical snapshot keys.
    text=lambda raw:raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n')
    completed=subprocess.CompletedProcess(args,result.returncode,text(result.stdout),text(result.stderr))
    provider.inputs[key(args)]=json.dumps(dict(returncode=completed.returncode,stdout=completed.stdout,stderr=completed.stderr)).encode()
    return completed


def _blob_text(provider,base,path,limit,oid=None):
    if not isinstance(base,str) or not HEX.fullmatch(base) or not isinstance(path,str):raise ValueError('invalid Scope blob reference')
    if type(limit) is not int or not 0<limit<=TREE_BYTES:raise ValueError('scope source exceeds bounded remaining budget')
    args=('show',base+':'+path)
    if not allowed(args):raise ValueError('invalid Scope blob path')
    captured=replay(provider)
    if oid is None and (not captured or key(('rev-parse','--verify',args[1])) in provider.snapshots.items):
        result=query(provider,('rev-parse','--verify',args[1]),128)
        oid=result.stdout.strip()
        if result.returncode or not HEX.fullmatch(oid):raise ValueError('scope citation lacks exact Git blob OID')
    if oid is not None and (not isinstance(oid,str) or not HEX.fullmatch(oid)):raise ValueError('invalid exact Git blob OID')
    metadata=[('cat-file',flag,oid) for flag in ('-t','-s')] if oid is not None else []
    present=[key(a) in provider.snapshots.items for a in metadata] if captured else []
    if not captured or any(present):
        if captured and not all(present):raise ValueError('partial exact Git blob metadata in Replay')
        kind=query(provider,metadata[0],64);size=query(provider,metadata[1],64)
        if kind.returncode or size.returncode or kind.stdout!='blob\n' or not re.fullmatch('[0-9]+\n',size.stdout):
            raise ValueError('scope citation lacks exact Git blob metadata')
        if not 0<int(size.stdout)<=limit:raise ValueError('scope citation exceeds bounded source budget')
    result=query(provider,args,limit)
    if result.returncode:raise ValueError('scope citation missing at measured base')
    raw=result.stdout.encode('utf-8')
    if not raw or b'\0' in raw:raise ValueError('scope citation must be bounded nonempty UTF-8 text')
    return raw,oid


def blob(provider,base,path,limit,oid=None):
    # Repository citations historically require original Git bytes. URL context
    # historically follows Provider.read text semantics and declared text pins.
    raw,oid=_blob_text(provider,base,path,limit,oid)
    if oid is not None and hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=oid:
        raise ValueError('scope citation text differs from exact Git blob bytes')
    return raw


def github_blob(provider,url,limit):
    """None means an existing non-blob Provider.read route, never a live fallback."""
    from plan_evidence import REPO
    parsed=urlparse(url)
    if '/blob/' not in parsed.path:return None
    match=re.fullmatch('/'+re.escape(REPO)+r'/blob/([0-9a-f]{40})/(.+)',parsed.path)
    if parsed.scheme!='https' or parsed.netloc!='github.com' or parsed.username or parsed.query or parsed.fragment or not match:
        raise ValueError('scope blob URL must retain the exact GitHub repository/commit/path contract')
    return _blob_text(provider,match[1],match[2],limit)[0]
