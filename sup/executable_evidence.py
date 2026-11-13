"""Read-only executable object snapshots, never resolved against auditor cwd."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,os
from pathlib import Path

def objects(cwd):
    rows={}
    for parent,dirs,files in os.walk(cwd,followlinks=False):
        dirs[:]=[d for d in dirs if d not in ('.git','.dart_tool')]
        for name in ['.',*dirs]:
            path=Path(parent) if name=='.' else Path(parent)/name
            try:rows[str(path)]=dict(path=str(path.resolve(strict=True)),directory=True)
            except OSError:pass
        for name in files:
            path=Path(parent)/name
            try:
                if not path.is_file() or not os.access(path,os.X_OK):continue
                resolved=path.resolve(strict=True);st=resolved.stat()
                rows[str(path)]=dict(path=str(resolved),device=st.st_dev,inode=st.st_ino,ctime_ns=st.st_ctime_ns,mtime_ns=st.st_mtime_ns,link_identity=(path.lstat().st_dev,path.lstat().st_ino,path.lstat().st_ctime_ns),sha256=hashlib.sha256(resolved.read_bytes()).hexdigest())
            except OSError:continue
    return rows

def cwd_evidence(paths,initial,config=None):
    """Chronological cwd inheritance; failed or undecoded cwd changes are unknown."""
    import codecs,re,posixpath
    logs=sorted((float(line.split()[0]),p.suffix[1:],line) for p in paths for line in p.read_text().splitlines() if re.match(r'^\d+\.\d+ ',line))
    cwd={};out={};config=config or {}
    for _,pid,line in logs:
        cwd.setdefault(pid,[initial])
        clone=re.match(r'^\d+\.\d+ (?:clone3?|fork|vfork)\(.*\) = ([1-9][0-9]*)(.*)$',line)
        if clone:
            translated=re.search(r"([0-9]+) in strace's PID NS",clone[2]);cwd[translated[1] if translated else clone[1]]=cwd[pid] if 'CLONE_FS' in clone[0] else list(cwd[pid])
        change=re.match(r'^\d+\.\d+ (chdir|fchdir)\((.*)\) = 0$',line)
        if change:
            path=None
            if change[1]=='fchdir':
                match=re.fullmatch(r'[0-9]+<(/[^>]+)>',change[2]);path=match[1] if match else None
            else:
                match=re.fullmatch(r'"((?:[^"\\]|\\.)*)"',change[2]);path=os.fsdecode(codecs.escape_decode(match[1].encode())[0]) if match else None
            resolved=posixpath.normpath(path if path.startswith('/') else cwd[pid][0]+'/'+path) if path and cwd[pid][0] else None
            proof=config.get('executable_objects',{}).get(resolved,{})
            if proof.get('directory') and config.get('executable_objects_unchanged'):resolved=proof['path']
            cwd[pid][0]=resolved
        out[(pid,line)]=cwd[pid][0]
    return out
