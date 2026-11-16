"""Descriptor-aware refusal layer for the trusted worker, never an OS sandbox."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
import sys
import threading
from unittest.mock import patch
from health_parts.merge_probe_transport import log


@contextmanager
def confined(workspace,source):
    workspace=Path(workspace).resolve();source=Path(source).resolve();active=True
    roots=(workspace,source,*(Path(p).resolve() for p in ('/usr','/lib','/lib64',sys.base_prefix)))
    descriptors={};local=threading.local();opening=os.open;closing=os.close
    def inside(path,root):return path==root or root in path.parents
    def target(fd):
        try:row=os.fstat(fd);link=os.readlink('/proc/self/fd/'+str(fd))
        except OSError as error:raise ValueError('probe refuses invalid descriptor') from error
        identity=(row.st_dev,row.st_ino)
        # Anonymous subprocess pipes carry data, not a host-file capability.
        if stat.S_ISFIFO(row.st_mode) and re.fullmatch(r'pipe:\[[0-9]+\]',link):return None
        item=descriptors.get(fd)
        if item is None or item[0]!=identity or item[1]!=link:raise ValueError('probe refuses unknown/reused file descriptor')
        return item[2]
    def check(path,write=False,traverse=False,null=False):
        value=target(path) if isinstance(path,int) else Path(os.fsdecode(path)).absolute().resolve()
        if value is None:return  # Actual anonymous pipe, never an arbitrary integer FD.
        null_device=(null and value==Path('/dev/null') and stat.S_ISCHR(value.stat().st_mode) and value.stat().st_rdev==os.makedev(1,3))
        allowed=null_device or inside(value,workspace) or (not write and (any(inside(value,p) for p in roots[1:]) or
            value in (Path('/dev/null'),Path('/proc/sys/kernel/random/boot_id'))))
        if not allowed and not write and traverse:allowed=any(value in p.parents for p in roots)
        if not allowed:raise ValueError('probe refused nonprivate I/O')
    def open_file(path,flags,mode=0o777,*,dir_fd=None):
        try:
            raw=os.fsdecode(path)
            if dir_fd is not None:
                parent=target(dir_fd)
                if parent is None or not stat.S_ISDIR(os.fstat(dir_fd).st_mode):raise ValueError('probe needs a tracked directory descriptor')
                value=(parent/raw).resolve()
            else:value=Path(raw).absolute().resolve()
            write=bool(flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
            traversal=bool(flags & os.O_DIRECTORY) and not write
            check(value,write=write,traverse=traversal,null=True)
        except ValueError:
            log(workspace,dict(kind='refused-io',event='os.open'));raise
        prior=getattr(local,'opening',None);local.opening=(raw,flags,value,traversal)
        try:fd=opening(path,flags,mode,dir_fd=dir_fd)
        finally:local.opening=prior
        row=os.fstat(fd)
        descriptors[fd]=((row.st_dev,row.st_ino),os.readlink('/proc/self/fd/'+str(fd)),value)
        return fd
    def close_file(fd):
        descriptors.pop(fd,None);return closing(fd)
    def mutation_path(path,fd):
        if fd in (-1,None):return path
        parent=target(fd)
        try:
            row=os.fstat(fd)
            if (parent is None or not stat.S_ISDIR(row.st_mode) or not inside(parent,workspace) or
                    os.readlink('/proc/self/fd/'+str(fd))!=str(parent) or parent.resolve(strict=True)!=parent):
                raise ValueError('probe refuses nonprivate mutation descriptor')
            expected=parent.stat()
            if (row.st_dev,row.st_ino)!=(expected.st_dev,expected.st_ino):
                raise ValueError('probe refuses moved/reused mutation descriptor')
        except OSError as error:raise ValueError('probe refuses unavailable mutation descriptor') from error
        return parent/os.fsdecode(path)
    def audit(event,args):
        if not active:return
        try:
            if event=='open':
                path,mode,flags=args;pending=getattr(local,'opening',None)
                write=bool(flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
                if pending is not None and not isinstance(path,int) and os.fsdecode(path)==pending[0] and (flags & ~os.O_CLOEXEC)==(pending[1] & ~os.O_CLOEXEC):
                    check(pending[2],write=write,traverse=pending[3],null=True)
                else:check(path,write=write,null=True)
            elif event in ('os.listdir','os.scandir'):check(args[0] if args[0] is not None else '.')
            elif event in ('os.remove','os.rmdir','os.mkdir','os.chmod','os.utime'):
                check(mutation_path(args[0],args[-1]),write=True)
            elif event in ('os.rename','os.link','os.symlink'):
                fds=args[-1:] if event=='os.symlink' else args[-2:]
                if any(fd not in (-1,None) for fd in fds):raise ValueError('probe refuses relative descriptor mutation')
                check(args[0],write=True);check(args[1],write=True)
            elif event in ('os.system','os.exec','os.posix_spawn','socket.connect','socket.bind'):
                raise ValueError('probe refused direct process/network effect')
        except ValueError:
            log(workspace,dict(kind='refused-io',event=event));raise
    sys.addaudithook(audit)
    try:
        with patch.object(os,'open',open_file),patch.object(os,'close',close_file):yield
    finally:active=False
