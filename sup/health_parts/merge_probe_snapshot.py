"""Private probe inputs: complete inventory, no keys/source bytes in receipts."""
import os
from pathlib import Path
import stat
from scope_production.storage import read_regular
from health_parts.merge_rollout_contract import digest

BOOKKEEPING=('.merge-probe-task.lock','.merge-probe-consumed-','.merge-probe-runs',
             '.merge-rollout','enforce-merge-record','merge-record-activated')
# The probe always requires full completion. Independent rollout decisions are
# not completion evidence and cannot weaken that explicit verifier invocation.


def inventory(root, destination=None, *, state=False, aliases=None):
    root=Path(root);rows={};aliases=aliases or {};total=0
    if root.resolve()!=root.absolute():raise ValueError('probe input root is not physical')
    def walk(source,relative):
        nonlocal total
        if len(rows)>=32768:raise ValueError('probe input inventory exceeds 32768 members')
        before=source.lstat()
        if source.is_symlink():
            target=aliases.get(relative.as_posix())
            if target is None or not os.path.samefile(source,target):raise ValueError('unapproved probe input alias')
            source=Path(target);before=source.lstat()
        if before.st_uid!=os.getuid():raise ValueError('probe input owner differs')
        mode=stat.S_IMODE(before.st_mode)
        if stat.S_ISDIR(before.st_mode):
            rows[relative.as_posix()]=dict(kind='directory',mode=mode,uid=before.st_uid)
            target=Path(destination)/relative if destination is not None else None
            if target is not None:target.mkdir(mode=0o700,parents=True,exist_ok=True)
            for child in sorted(source.iterdir()):
                if state and relative==Path('.') and any(child.name==p or (p.endswith('-') and child.name.startswith(p)) for p in BOOKKEEPING):continue
                walk(child,relative/child.name)
            if target is not None:target.chmod(mode)
        elif stat.S_ISREG(before.st_mode):
            raw=read_regular(source,32*1024*1024);after=source.lstat()
            total+=len(raw)
            if total>2*1024**3:raise ValueError('probe input snapshot exceeds 2 GiB')
            if (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('probe source changed while copying')
            rows[relative.as_posix()]=dict(kind='file',mode=mode,uid=before.st_uid,mtime_ns=before.st_mtime_ns,sha256=digest(raw),bytes=len(raw))
            if destination is not None:
                target=Path(destination)/relative
                with target.open('xb') as out:out.write(raw)
                target.chmod(mode);os.utime(target,ns=(before.st_atime_ns,before.st_mtime_ns))
        else:raise ValueError('probe input is nonregular')
    walk(root,Path('.'))
    return rows


def publish(directory,name,raw):
    """Complete bytes before exclusive publication; failed writes never poison a hash."""
    import tempfile
    fd,path=tempfile.mkstemp(prefix='.publishing-',dir=directory)
    try:
        with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
        os.link(path,Path(directory)/name)
        parent=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally:Path(path).unlink(missing_ok=True)


def diagnostic(error):
    """Retain failure locations, never exception messages containing source bytes."""
    import traceback
    return dict(type=type(error).__name__,frames=[dict(file=f.filename,function=f.name,line=f.lineno)
        for f in traceback.extract_tb(error.__traceback__)])
