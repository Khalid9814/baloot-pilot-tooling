"""Copy local immutable objects, never execute source Git configuration/hooks."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import stat
import time
from health_parts.merge_probe_process import bounded
from health_parts.merge_probe_get import log


def copy_objects(source,destination,deadline):
    """Descriptor-pinned streaming copy; no alternates, links or lazy transport."""
    source=Path(source);destination=Path(destination);records={};total=0;count=0
    if source.resolve()!=source.absolute():raise ValueError('probe object root is not physical')
    for parent,dirs,files in os.walk(source,followlinks=False,onerror=lambda error:(_ for _ in ()).throw(error)):
        if time.time()>=deadline:raise ValueError('probe object-copy deadline exhausted')
        relative=Path(parent).relative_to(source);target=destination/relative;target.mkdir(parents=True,exist_ok=True)
        for name in dirs:
            if not stat.S_ISDIR((Path(parent)/name).lstat().st_mode):raise ValueError('nonphysical object directory')
        for name in files:
            count+=1
            if count>1000000 or time.time()>=deadline:raise ValueError('probe object inventory bound exhausted')
            path=Path(parent)/name;rel=path.relative_to(source)
            if name in ('alternates','http-alternates') or name.endswith('.promisor'):
                raise ValueError('probe refuses alternate/promisor object stores')
            with ExitStack() as stack:
                directory=os.open(path.anchor,os.O_RDONLY|os.O_DIRECTORY);stack.callback(os.close,directory)
                for part in path.parts[1:-1]:
                    directory=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory);stack.callback(os.close,directory)
                fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
                with os.fdopen(fd,'rb') as stream,(target/name).open('xb') as out:
                    before=os.fstat(stream.fileno());sha=hashlib.sha256();size=0
                    if not stat.S_ISREG(before.st_mode):raise ValueError('nonregular Git object')
                    while raw:=stream.read(1024*1024):
                        size+=len(raw);total+=len(raw)
                        if total>16*1024**3 or time.time()>=deadline:raise ValueError('probe object-copy budget exhausted')
                        sha.update(raw);out.write(raw)
                    after=os.fstat(stream.fileno())
                    fields=lambda row:(row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns)
                    if fields(before)!=fields(after) or size!=before.st_size:raise ValueError('Git object changed during copy')
                records[rel.as_posix()]=dict(sha256=sha.hexdigest(),bytes=size)
    return records


def prepare(source,target,binding,deadline):
    source=Path(source);target=Path(target);gitdir=source/'.git'
    if not gitdir.is_dir() or gitdir.resolve()!=gitdir.absolute() or (gitdir/'commondir').exists() or (gitdir/'shallow').exists():
        raise ValueError('probe requires a physical complete local object store')
    # No source -C, remote helper, clone, checkout or source config operation.
    # The executable receives a newly constructed environment, not caller Git/LD.
    env=dict(PATH='/usr/bin:/bin',HOME=str(target.parent/'home'),LANG='C.UTF-8',
        GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_NO_REPLACE_OBJECTS='1',
        GIT_ALLOW_PROTOCOL='',GIT_TERMINAL_PROMPT='0',GIT_ASKPASS='/usr/bin/false')
    def git(*args):
        remaining=deadline-time.time()
        if remaining<=0:raise ValueError('probe repository deadline exceeded')
        result=bounded(['/usr/bin/git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',
            '-c','protocol.allow=never',*map(str,args)],env=env,cwd=target.parent,timeout=min(60,remaining),record=lambda value:log(target.parent,value))
        if result.returncode:raise ValueError('private immutable-object graph refused')
        return result.stdout.decode().strip()
    git('init','--quiet','--template=',target)
    records=copy_objects(gitdir/'objects',target/'.git/objects',deadline)
    for oid in (binding['head'],binding['product_base']):git('-C',target,'cat-file','-e',oid+'^{commit}')
    git('-C',target,'config','remote.origin.url','https://github.com/'+binding['repo']+'.git')
    # The independently copied tooling repository has its exact source/base
    # commits, but no product PR. Do not invent a product PR namespace for it.
    references=[('refs/remotes/origin/main',binding['product_base']),('HEAD',binding['head'])]
    if 'pr' in binding:
        if type(binding['pr']) is not int or binding['pr']<=0:
            raise ValueError('private product PR reference is not canonical')
        references.append((f"refs/remotes/pr/{binding['pr']}",binding['head']))
    for ref,oid in references:
        git('-C',target,'update-ref',ref,oid)
    git('-C',target,'fsck','--no-reflogs')
    return dict(objects=records,head=git('-C',target,'rev-parse','HEAD'),
                base=git('-C',target,'rev-parse','refs/remotes/origin/main'))
