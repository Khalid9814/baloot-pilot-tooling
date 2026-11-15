"""Pin the selected completed agreement, not unrelated retained debate history."""
import hashlib
import os
from pathlib import Path
import stat


def inventory(directory):
    directory=Path(directory)
    if directory.is_symlink():raise ValueError('symlink selected agreement')
    if not directory.exists():raise FileNotFoundError('missing selected agreement: '+str(directory))
    if not directory.is_dir():raise ValueError('non-directory selected agreement')
    result={}
    def failed(error):raise error
    for parent,dirs,files in os.walk(directory,followlinks=False,onerror=failed):
        for name in dirs+files:
            path=Path(parent)/name;relative=path.relative_to(directory).as_posix()
            mode=path.lstat().st_mode
            if stat.S_ISDIR(mode):continue
            if not stat.S_ISREG(mode):raise ValueError('nonregular selected agreement member')
            if relative=='status.json':continue  # advisory root bookkeeping only
            result[relative]=hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def pin(snapshots,sid,directory):
    observed=inventory(directory)
    if sid in snapshots and snapshots[sid]!=observed:
        raise ValueError('selected agreement changed during admission')
    snapshots[sid]=observed
    return observed


def unchanged(snapshots,sid,directory):
    if sid not in snapshots or inventory(directory)!=snapshots[sid]:
        raise ValueError('selected agreement changed during admission')
