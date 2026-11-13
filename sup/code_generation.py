"""Commit/content-bound immutable worker code generations, with retained old roots."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,json,os,re,shutil,sys,tempfile
from pathlib import Path
from pr_lifecycle import save

RUNTIME_FILES = ('sup/.ci-feedback-seen','baloot-log.txt','tracker.log','sup/p2defer.log',
                 '.baloot.lock','.gate.lock','.gate.lock.2','.prep-claim.lock',
                 '.prep-packet.lock','.prep-roadmap.lock','.watchdog.lock',
                 '.watchdog-selftest.lock','.main-baseline.lock',
                 '.baseline-capacity.lock','.tracker.lock','rules/standing-lessons.md.lock')
RUNTIME_DIRS = ('baloot-state','baloot-runs')
COMPANION_RUNTIME = {'localci/.locks':'directory','sknana-tools/.cmdlink.sh.safe-edit.lock':'file'}
COMPANION_OUTPUT_DIRS = ('localci-reports','autoreview','packet-records')


def pilot_runtime_member(path):
    """Host-local writes, including the sync packer's mixed autoreview tree."""
    path=Path(path);parts=path.parts;name=path.as_posix()
    return (name in RUNTIME_FILES or any(name==d or name.startswith(d+'/') for d in RUNTIME_DIRS)
            or any(p.endswith(('.lock','.rlock','.mutex','.tmp')) or '.lock.' in p or
                   p.startswith(('.gate.lock','.lesson-','.standing-lessons.')) or '.tmp.' in p for p in parts)
            or (len(parts)>1 and parts[0]=='autoreview' and
                (parts[1] in {'done','logs','fullcheck','attempts','failed','autoreview.log'} or
                 (len(parts)>2 and parts[1]=='cloud' and parts[2] not in {'system.md','pool'}))))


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
                    if target not in contents and not any(n.startswith(target.rstrip('/')+'/') for n in contents):raise ValueError('unmanaged generation symlink target: '+name+' -> '+target)
                    path.symlink_to(dest/target);continue
                path.write_bytes(raw);path.chmod((modes or {}).get(name,0o755 if name.endswith('.sh') or name.endswith('/git') else 0o644))
            pilot=stage/'baloot-autopilot3';pilot.mkdir(exist_ok=True)
            for name in (*RUNTIME_DIRS,*RUNTIME_FILES):
                path=pilot/name
                path.parent.mkdir(parents=True,exist_ok=True)
                if path.exists() or path.is_symlink():path.unlink()
                path.symlink_to(root/'baloot-autopilot3'/name)
            for name in ('done','logs','fullcheck','attempts','failed','autoreview.log'):
                path=pilot/'autoreview'/name;path.parent.mkdir(parents=True,exist_ok=True)
                if not path.exists():path.symlink_to(root/'baloot-autopilot3/autoreview'/name)
            cloud=pilot/'autoreview/cloud';cloud.mkdir(parents=True,exist_ok=True)
            for name in ('busy','deferred','uncertain','results','deployments','dispatch.log','dispatch-outcomes.jsonl'):
                path=cloud/name
                if not path.exists():path.symlink_to(root/'baloot-autopilot3/autoreview/cloud'/name)
            for name in (*COMPANION_RUNTIME,*COMPANION_OUTPUT_DIRS):
                path=stage/'codex-tasks'/name;path.parent.mkdir(parents=True,exist_ok=True)
                if not path.exists():path.symlink_to(root/'codex-tasks'/name)
            links={str(path.relative_to(stage)):os.readlink(path) for path in stage.rglob('*') if path.is_symlink()}
            hashes={str(path.relative_to(stage)):hashlib.sha256(path.read_bytes()).hexdigest() for path in stage.rglob('*') if path.is_file() and not path.is_symlink()}
            save(stage/'generation.json',dict(generation=identity,commit=commit,files=hashes,links=links))
            os.rename(stage,dest)
        finally:
            if stage.exists():shutil.rmtree(stage)
    # Verify the installed generation before switching; never rewrite a retained one.
    record=json.loads((dest/'generation.json').read_text())
    if record['commit']!=commit or any((dest/name).is_symlink() or hashlib.sha256((dest/name).read_bytes()).hexdigest()!=digest for name,digest in record['files'].items()) or any(not (dest/name).is_symlink() or os.readlink(dest/name)!=target for name,target in record.get('links',{}).items()):raise ValueError('immutable generation corrupted')
    save(root/'codex-tasks/.ap3-current.json',dict(generation=identity,path=str(dest),commit=commit))
    return dest

def pinned(root):
    root=Path(root);row=json.loads((root/'codex-tasks/.ap3-current.json').read_text());path=Path(row['path'])
    if path.parent!=root/'codex-tasks/.ap3-generations' or path.name!=row['generation']:raise ValueError('invalid generation pointer')
    record=json.loads((path/'generation.json').read_text())
    if record['commit']!=row['commit'] or record['generation']!=row['generation'] or any((path/name).is_symlink() or hashlib.sha256((path/name).read_bytes()).hexdigest()!=value for name,value in record['files'].items()) or any(not (path/name).is_symlink() or os.readlink(path/name)!=target for name,target in record.get('links',{}).items()):raise ValueError('immutable generation corrupted')
    return path

def source_payload(root, *, commit=None, readonly=False, pilot=None, tasks=None, qualified=False):
    """Same source inventory as the wire packer; no state, locks or runtime files."""
    import stat,subprocess
    root=Path(root);paths=[];pilot=Path(pilot) if pilot is not None else root/'baloot-autopilot3'
    tasks=Path(tasks) if tasks is not None else root/'codex-tasks'
    # A landed source is a receipt-bound artifact, never a filesystem alias
    # inventory. Runtime overlays and absolute alias targets cannot enter wire code.
    deployment = None
    resolved = pilot.resolve()
    if resolved.parent.parent.name == 'generations':
        deployment = resolved.parents[2]
    if os.environ.get('AP3_DEPLOYMENT') and os.environ.get('AP3_LANDED_GENERATION'):
        deployment = Path(os.environ['AP3_DEPLOYMENT'])
    if deployment is not None or qualified:
        from landing import verify_active, pilot_runtime_member, COMPANION_RUNTIME
        if deployment is not None:
            # Callers such as owner release pass their resolved generation root,
            # not the host work directory. The launcher supplies tooling custody.
            tooling = Path(os.environ.get('AP3_TOOLING',str(deployment.parent/'ap3-tooling.git')))
            head = subprocess.check_output(['git','--git-dir='+str(tooling),'rev-parse','refs/heads/tooling'],text=True).strip()
            generation = verify_active(deployment,head,check_aliases=False,allow_sync=True)
        else:
            generation=root;head=commit
        contents={};modes={};types={}
        for path in sorted(generation.rglob('*')):
            if not path.is_file():continue
            rel=path.relative_to(generation);name=rel.as_posix()
            if rel.parts[0]=='baloot-autopilot3':
                if pilot_runtime_member(Path(*rel.parts[1:])):continue
            elif rel.parts[0]=='codex-tasks':
                companion='/'.join(rel.parts[1:])
                if any(companion==n or companion.startswith(n+'/') for n in COMPANION_RUNTIME):continue
            else:continue
            contents[name]=path.read_bytes();modes[name]=stat.S_IMODE(path.stat().st_mode)&~0o222;types[name]='file'
        return contents, head, modes, types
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
    return contents,commit,modes,types

def source_generation(root, **kwargs):
    contents,commit,modes,types=source_payload(root,**kwargs)
    return dict(generation=generation_identity(contents,commit,modes,types),commit=commit)

def generation_identity(contents,commit,modes=None,types=None):
    return hashlib.sha256(json.dumps(dict(commit=commit,files={n:hashlib.sha256(v).hexdigest() for n,v in contents.items()},modes=modes or {},types=types or {}),sort_keys=True).encode()).hexdigest()
if __name__=='__main__':
    if sys.argv[1]=='--source':
        print(json.dumps(source_generation(sys.argv[2])));sys.exit(0)
    root=Path(sys.argv[1]);entry=sys.argv[2]
    candidate=pinned(root)/'baloot-autopilot3'/entry
    if entry.startswith('/') or '..' in Path(entry).parts or not candidate.is_file():raise ValueError('invalid worker generation entry')
    interpreter=sys.executable if entry.endswith('.py') else '/bin/bash'
    os.execv(interpreter,[interpreter,str(candidate),*sys.argv[3:]])
