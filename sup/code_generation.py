"""Commit/content-bound immutable worker code generations, with retained old roots."""
import hashlib,json,os,re,shutil,sys,tempfile
from pathlib import Path
from pr_lifecycle import save

def materialize(root,contents,commit,modes=None,types=None):
    root=Path(root);base=root/'codex-tasks/.ap3-generations';base.mkdir(parents=True,exist_ok=True)
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('full source commit required')
    identity=generation_identity(contents,commit,modes,types)
    dest=base/identity
    if not dest.exists():
        stage=Path(tempfile.mkdtemp(prefix='.generation-',dir=base))
        try:
            # Absolute code references are installed as generation-local paths;
            # mutable state/runs/log/locks remain explicitly host-owned aliases.
            for name,raw in contents.items():
                path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
                if name.endswith(('.py','.sh')) or name.endswith('/git'):
                    try:
                        text=raw.decode()
                        for old in ('/home/khalid/work/baloot-autopilot3','/home/khalid/work/codex-tasks/devtools','/home/khalid/work/codex-tasks/conductor','/home/khalid/work/codex-tasks/localci'):
                            relative=old.removeprefix('/home/khalid/work/')
                            text=re.sub(re.escape(old)+r'(?!/(?:baloot-state|baloot-runs|baloot-log\.txt)(?:[/\"\' ]|$))',lambda _:str(dest/relative),text)
                        raw=text.encode()
                    except UnicodeError:pass
                if (types or {}).get(name)=='symlink':
                    import posixpath
                    target=os.fsdecode(raw)
                    if target.startswith('/home/khalid/work/'):target=target[len('/home/khalid/work/'):]
                    elif not target.startswith('/'):target=posixpath.normpath(str(Path(name).parent/target))
                    else:raise ValueError('generation symlink points outside source inventory')
                    if target not in contents and not any(n.startswith(target.rstrip('/')+'/') for n in contents):raise ValueError('unmanaged generation symlink target')
                    path.symlink_to(dest/target);continue
                path.write_bytes(raw);path.chmod((modes or {}).get(name,0o755 if name.endswith('.sh') or name.endswith('/git') else 0o644))
            pilot=stage/'baloot-autopilot3';pilot.mkdir(exist_ok=True)
            for name in ('baloot-state','baloot-runs','baloot-log.txt','.gate.lock','.gate.lock.2','.prep-claim.lock','.prep-packet.lock'):
                path=pilot/name
                if not path.exists():path.symlink_to(root/'baloot-autopilot3'/name)
            hashes={str(path.relative_to(stage)):hashlib.sha256(path.read_bytes()).hexdigest() for path in stage.rglob('*') if path.is_file() and not path.is_symlink()}
            save(stage/'generation.json',dict(generation=identity,commit=commit,files=hashes))
            os.rename(stage,dest)
        finally:
            if stage.exists():shutil.rmtree(stage)
    # Verify the installed generation before switching; never rewrite a retained one.
    record=json.loads((dest/'generation.json').read_text())
    if record['commit']!=commit or any(hashlib.sha256((dest/name).read_bytes()).hexdigest()!=digest for name,digest in record['files'].items()):raise ValueError('immutable generation corrupted')
    save(root/'codex-tasks/.ap3-current.json',dict(generation=identity,path=str(dest),commit=commit))
    return dest

def pinned(root):
    root=Path(root);row=json.loads((root/'codex-tasks/.ap3-current.json').read_text());path=Path(row['path'])
    if path.parent!=root/'codex-tasks/.ap3-generations' or path.name!=row['generation']:raise ValueError('invalid generation pointer')
    return path

def source_generation(root, *, commit=None, readonly=False, pilot=None, tasks=None):
    """Same source inventory as the wire packer; no state, locks or runtime files."""
    import stat,subprocess
    root=Path(root);paths=[];pilot=Path(pilot) if pilot is not None else root/'baloot-autopilot3'
    tasks=Path(tasks) if tasks is not None else root/'codex-tasks'
    def member(path):
        try:return Path('baloot-autopilot3')/path.relative_to(pilot)
        except ValueError:return Path('codex-tasks')/path.relative_to(tasks)
    def local(path):
        # lesson 376: writer temp files (add-lesson mkstemp '.lesson-*', '*.tmp', '.*.tmp.*') are transient, never code inventory.
        return (any(x.endswith(('.lock','.rlock','.mutex','.tmp')) or '.lock.' in x or x.startswith(('.gate.lock','.lesson-','.standing-lessons.')) or '.tmp.' in x for x in path.parts) or
            (len(path.parts)>2 and path.parts[:2]==('baloot-autopilot3','autoreview') and
             (path.parts[2] in {'done','logs','fullcheck','attempts','failed'} or (len(path.parts)>3 and path.parts[2]=='cloud' and path.parts[3] not in {'system.md','pool'}))))
    excluded={'baloot-state','baloot-runs','.git','node_modules','__pycache__',
              '.agents','.aws','.codex','.claude','.config'}
    for parent,dirs,files in os.walk(pilot,followlinks=False):
        dirs[:]=[n for n in dirs if n not in excluded and not local(member(Path(parent,n)))]
        paths.extend(Path(parent,n) for n in files if n not in excluded and n!='baloot-log.txt' and not local(member(Path(parent,n))))
        for n in list(dirs):
            path=Path(parent,n)
            if path.is_symlink():paths.append(path);dirs.remove(n)
    for directory,extensions in [('devtools',{'.py','.json','.cjs','.mjs','.sh','.dart'}),('conductor',{'.py'}),('localci',{'.py'})]:
        target=tasks/directory
        if target.exists():paths.extend(p for p in target.iterdir() if p.suffix in extensions and (p.is_file() or p.is_symlink()))
    if (tasks/'heavy.sh').exists():paths.append(tasks/'heavy.sh')
    contents={};entries={};modes={};types={}
    for path in sorted(paths):
        name=member(path).as_posix();st=path.lstat();kind='symlink' if stat.S_ISLNK(st.st_mode) else 'file'
        if not stat.S_ISREG(st.st_mode) and kind!='symlink':raise ValueError('unsupported code inventory member')
        raw=os.readlink(path).encode() if kind=='symlink' else path.read_bytes();contents[name]=raw;modes[name]=stat.S_IMODE(st.st_mode) & (~0o222 if readonly else 0o7777);types[name]=kind
        entries[name]=dict(type=kind,mode=modes[name],sha256=hashlib.sha256(raw).hexdigest())
    if commit is not None and not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('full source tooling commit required')
    if commit is None:
        for args in (['git','-C',str(pilot),'rev-parse','HEAD'],['git','--git-dir='+str(root/'ap3-tooling.git'),'rev-parse','HEAD']):
            result=subprocess.run(args,capture_output=True,text=True,timeout=10)
            if result.returncode==0 and re.fullmatch('[0-9a-f]{40}',result.stdout.strip()):commit=result.stdout.strip();break
    if commit is None:raise ValueError('source tooling commit unavailable')
    identity=generation_identity(contents,commit,modes,types)
    return dict(generation=identity,commit=commit)

def generation_identity(contents,commit,modes=None,types=None):
    return hashlib.sha256(json.dumps(dict(commit=commit,files={n:hashlib.sha256(v).hexdigest() for n,v in contents.items()},modes=modes or {},types=types or {}),sort_keys=True).encode()).hexdigest()
if __name__=='__main__':
    if sys.argv[1]=='--source':
        print(json.dumps(source_generation(sys.argv[2])));sys.exit(0)
    root=Path(sys.argv[1]);entry=sys.argv[2]
    candidate=pinned(root)/'baloot-autopilot3'/entry
    os.execv('/bin/bash',['bash',str(candidate),*sys.argv[3:]])
