"""Commit/content-bound immutable worker code generations, with retained old roots."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    import os,sys
    sys.dont_write_bytecode=True
    sys.pycache_prefix=os.environ['PYTHONPYCACHEPREFIX']='/dev/null'
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,json,os,re,shutil,sys,tempfile
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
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


def _layout(root,dest,contents,modes,types):
    """Deterministic installed view, including every runtime alias and directory."""
    import posixpath
    rows={};data={}
    for name,raw in contents.items():
        member=Path(name)
        if (member.is_absolute() or '..' in member.parts or len(member.parts)<2 or
                member.parts[0] not in ('baloot-autopilot3','codex-tasks')):
            raise ValueError('unsafe code member: '+name)
        kind=types.get(name,'file')
        if kind=='symlink':
            target=os.fsdecode(raw)
            if target.startswith('/home/khalid/work/'):target=target[len('/home/khalid/work/'):]
            elif not target.startswith('/'):target=posixpath.normpath(str(member.parent/target))
            else:raise ValueError('generation symlink points outside source inventory')
            if target not in contents and not any(n.startswith(target.rstrip('/')+'/') for n in contents):
                raise ValueError('unmanaged generation symlink target: '+name+' -> '+target)
            rows[name]=dict(type='symlink',target=str(dest/target));continue
        if kind!='file':raise ValueError('unsupported generation member type')
        if name.endswith(('.py','.sh')) or name.endswith('/git'):
            try:
                text=raw.decode()
                # Build canonical inputs from relative names so materializing
                # this verifier cannot rewrite its own verification constants.
                for relative in ('baloot-autopilot3','codex-tasks/devtools','codex-tasks/conductor','codex-tasks/localci'):
                    old='/home/khalid/work'+'/'+relative
                    text=re.sub(re.escape(old)+r"(?!/(?:baloot-state|baloot-runs|baloot-log\.txt)(?:[/\"' ]|$))",lambda _:str(dest/relative),text)
                raw=text.encode()
            except UnicodeError:pass
        rows[name]=dict(type='file',mode=modes.get(name,0o755 if name.endswith('.sh') or name.endswith('/git') else 0o644)&~0o222,
                        sha256=hashlib.sha256(raw).hexdigest());data[name]=raw
    links={ 'baloot-autopilot3/'+n:str(root/'baloot-autopilot3'/n) for n in (*RUNTIME_DIRS,*RUNTIME_FILES)}
    links.update({'baloot-autopilot3/autoreview/'+n:str(root/'baloot-autopilot3/autoreview'/n)
                  for n in ('done','logs','fullcheck','attempts','failed','autoreview.log')})
    links.update({'baloot-autopilot3/autoreview/cloud/'+n:str(root/'baloot-autopilot3/autoreview/cloud'/n)
                  for n in ('busy','deferred','uncertain','results','deployments','dispatch.log','dispatch-outcomes.jsonl')})
    links.update({'codex-tasks/'+n:str(root/'codex-tasks'/n) for n in (*COMPANION_RUNTIME,*COMPANION_OUTPUT_DIRS)})
    for name,target in links.items():
        if name in contents:raise ValueError('runtime member in code generation: '+name)
        rows[name]=dict(type='symlink',target=target)
    for name in list(rows):
        for parent in Path(name).parents:
            if parent==Path('.'):continue
            key=parent.as_posix()
            if key in rows and rows[key]['type']!='directory':raise ValueError('overlapping generation member: '+key)
            rows[key]=dict(type='directory',mode=0o555)
    return rows,data



def _inventory(path):
    import stat
    result={}
    for parent,dirs,files in os.walk(path,followlinks=False):
        for name in dirs+files:
            member=Path(parent)/name;relative=member.relative_to(path).as_posix()
            if relative=='generation.json':continue
            st=member.lstat()
            if stat.S_ISLNK(st.st_mode):row=dict(type='symlink',target=os.readlink(member))
            elif stat.S_ISDIR(st.st_mode):row=dict(type='directory',mode=stat.S_IMODE(st.st_mode))
            elif stat.S_ISREG(st.st_mode):row=dict(type='file',mode=stat.S_IMODE(st.st_mode),sha256=hashlib.sha256(member.read_bytes()).hexdigest())
            else:raise ValueError('unsupported installed generation member: '+relative)
            result[relative]=row
    return result



def verify_generation(root,path,generation,commit,manifest_sha256=None,*,require_v2_binding=False,require_v2_only=False):
    """Re-derive installed bytes from the independently content-bound source."""
    import base64,stat
    root=Path(root);path=Path(path)
    if path.parent!=root/'codex-tasks/.ap3-generations' or path.name!=generation:
        raise ValueError('invalid generation pointer')
    if path.is_symlink() or path.parent.is_symlink() or not path.is_dir():
        raise ValueError('invalid generation pointer')
    metadata=path/'generation.json'
    if metadata.is_symlink():raise ValueError('symlink generation manifest')
    raw=metadata.read_bytes()
    # The pointer's independent binding takes precedence over untrusted schema
    # selection. A substituted legacy record cannot downgrade a bound pointer.
    if manifest_sha256 is not None:
        if (not isinstance(manifest_sha256,str) or not re.fullmatch('[0-9a-f]{64}',manifest_sha256) or
                hashlib.sha256(raw).hexdigest()!=manifest_sha256):
            raise ValueError('immutable generation manifest corrupted')
    record=json.loads(raw)
    if not isinstance(record,dict):raise ValueError('invalid generation manifest')
    if 'version' not in record:raise ValueError('unbound legacy generation; fresh sync required')
    if require_v2_binding and manifest_sha256 is None:
        raise ValueError('unbound generation pointer; resync required')
    if (not re.fullmatch('[0-9a-f]{64}',generation) or not re.fullmatch('[0-9a-f]{40}',commit) or
            path.parent!=root/'codex-tasks/.ap3-generations' or path.name!=generation or path.is_symlink() or
            path.parent.is_symlink() or not path.is_dir()):raise ValueError('invalid generation pointer')
    if metadata.is_symlink() or stat.S_IMODE(metadata.stat().st_mode)!=0o444 or stat.S_IMODE(path.stat().st_mode)!=0o555:
        raise ValueError('immutable generation metadata mode/type differs')
    if (set(record)!={'version','generation','commit','modes','types','source','originals'} or
            record.get('version')!=2 or record.get('commit')!=commit or record.get('generation')!=generation):
        raise ValueError('immutable generation identity differs; resync required')
    if not isinstance(record.get('source'),dict) or not record['source']:
        raise ValueError('empty or missing generation files map (source)')
    actual=_inventory(path)
    contents={}
    # Source hashes are recomputed, including original bytes for rewritten files.
    # Editing both installed bytes and the local manifest cannot preserve identity.
    for name,row in record['source'].items():
        member=Path(name)
        if member.is_absolute() or '..' in member.parts:raise ValueError('unsafe source manifest member')
        target=path/name
        if name in record['originals']:value=base64.b64decode(record['originals'][name],validate=True)
        else:
            if actual.get(name,{}).get('type')!='file':raise ValueError('immutable generation member type differs')
            value=target.read_bytes()
        if hashlib.sha256(value).hexdigest()!=row:raise ValueError('immutable generation corrupted: '+name)
        contents[name]=value
    if generation_identity(contents,commit,record['modes'],record['types'])!=generation:
        raise ValueError('immutable generation source identity differs')
    expected,installed=_layout(root,path,contents,record['modes'],record['types'])
    originals={n:base64.b64encode(value).decode() for n,value in contents.items()
               if record['types'].get(n)=='symlink' or installed.get(n)!=value}
    if record['originals']!=originals:raise ValueError('immutable generation manifest differs')
    if actual!=expected:
        changed=sorted(n for n in actual.keys()|expected.keys() if actual.get(n)!=expected.get(n))
        raise ValueError('immutable generation corrupted: content/type/mode inventory differs: '+', '.join(changed))
    return path



def materialize(root,contents,commit,modes=None,types=None):
    # LIBRARY_ADMISSION: runtime lock target creation and file-type validation |
    # Python@3.12 stdlib | os.open(O_CREAT|O_EXCL|O_NOFOLLOW), Path.mkdir,
    # Path.lstat, stat.S_ISREG | Python 3.12 Library Reference os/pathlib/stat,
    # checked 2026-11-24 | sup/code_generation.py
    import base64
    import stat
    root=Path(root)
    lock=root/'baloot-autopilot3/rules/standing-lessons.md.lock'
    lock.parent.mkdir(parents=True,exist_ok=True)
    try:
        descriptor=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        descriptor=None
    if descriptor is not None:
        os.close(descriptor)
    try:
        target=lock.lstat()
    except FileNotFoundError as error:
        raise ValueError('lesson runtime lock target creation raced') from error
    if stat.S_ISLNK(target.st_mode):
        raise ValueError('symlink lesson runtime lock target')
    if not stat.S_ISREG(target.st_mode):
        raise ValueError('non-regular lesson runtime lock target')
    base = root / 'codex-tasks/.ap3-generations'
    base.mkdir(parents=True, exist_ok=True)
    if base.is_symlink():raise ValueError('symlink generation directory')
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('full source commit required')
    identity=generation_identity(contents,commit,modes,types);dest=base/identity
    modes=dict(modes or {});types=dict(types or {})
    rows,data=_layout(root,dest,contents,modes,types)
    if not dest.exists():
        stage=Path(tempfile.mkdtemp(prefix='.generation-',dir=base))
        try:
            for name,row in rows.items():
                path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
                if row['type']=='directory':path.mkdir(exist_ok=True)
                elif row['type']=='symlink':path.symlink_to(row['target'])
                else:path.write_bytes(data[name]);path.chmod(row['mode'])
            record=dict(version=2,generation=identity,commit=commit,modes=modes,types=types,
                        source={n:hashlib.sha256(raw).hexdigest() for n,raw in contents.items()},
                        originals={n:base64.b64encode(raw).decode() for n,raw in contents.items()
                                   if (types or {}).get(n)=='symlink' or data.get(n)!=raw})
            save(stage/'generation.json',record);(stage/'generation.json').chmod(0o444)
            for name,row in sorted(rows.items(),key=lambda item:len(Path(item[0]).parts),reverse=True):
                if row['type']=='directory':(stage/name).chmod(0o555)
            stage.chmod(0o555);os.rename(stage,dest)
        finally:
            if stage.exists():
                for parent,_,_ in os.walk(stage,followlinks=False):Path(parent).chmod(0o755)
                shutil.rmtree(stage)
    pointer=dict(generation=identity,path=str(dest),commit=commit,
        manifest_sha256=hashlib.sha256((dest/'generation.json').read_bytes()).hexdigest())
    _pinned_row(root,pointer,require_v2_only=True)
    save(root/'codex-tasks/.ap3-current.json',pointer)
    return dest



def pinned(root):
    root=Path(root);pointer=root/'codex-tasks/.ap3-current.json'
    if pointer.is_symlink():raise ValueError('symlink generation pointer')
    row=json.loads(pointer.read_text())
    return _pinned_row(root,row)



def _pinned_row(root,row,*,require_v2_only=False):
    if 'manifest_sha256' in row and row['manifest_sha256'] is None:
        raise ValueError('invalid generation manifest binding')
    return verify_generation(root,Path(row['path']),row['generation'],row['commit'],row.get('manifest_sha256'),require_v2_binding=True,require_v2_only=require_v2_only)


def worker_launch_environment(root):
    """Select code dependencies only after rederiving the complete generation."""
    generation=pinned(root).resolve(strict=True)
    tools=generation/'codex-tasks';devtools=tools/'devtools'
    for path in (tools,devtools):
        if not path.is_dir():raise ValueError('selected worker generation lacks tools directory: '+str(path))
        try:path.resolve(strict=True).relative_to(generation.resolve(strict=True))
        except ValueError:raise ValueError('selected worker tools escape the verified generation') from None
    return generation,dict(PILOT_TEST_TOOLS_ROOT=str(tools),CODEX_TASKS_DEVTOOLS=str(devtools))


@dataclass(frozen=True)
class SourcePayload:
    contents: object
    commit: str
    modes: object
    types: object

    def identity(self):
        return generation_identity(self.contents,self.commit,self.modes,self.types)

    def wire_entries(self):
        return {name:dict(type=self.types[name],mode=self.modes[name],
                          sha256=hashlib.sha256(raw).hexdigest())
                for name,raw in self.contents.items()}


def capture_source_payload(root, *, commit=None, readonly=False, pilot=None, tasks=None, qualified=False):
    """Same source inventory as the wire packer; no state, locks or runtime files."""
    import stat,subprocess
    root=Path(root);paths=[];pilot=Path(pilot) if pilot is not None else root/'baloot-autopilot3'
    tasks=Path(tasks) if tasks is not None else root/'codex-tasks'
    if not pilot.is_dir():raise FileNotFoundError('source inventory root unavailable: '+str(pilot))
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
        return SourcePayload(MappingProxyType(contents),head,MappingProxyType(modes),MappingProxyType(types))
    def member(path):
        try:return Path('baloot-autopilot3')/path.relative_to(pilot)
        except ValueError:return Path('codex-tasks')/path.relative_to(tasks)
    def local(path):
        # lesson 376: writer temp files (add-lesson mkstemp '.lesson-*', '*.tmp', '.*.tmp.*') are transient, never code inventory.
        return (path.as_posix() in {'baloot-autopilot3/'+n for n in RUNTIME_FILES}|{'baloot-autopilot3/autoreview/autoreview.log'} or any(x.endswith(('.lock','.rlock','.mutex','.tmp')) or '.lock.' in x or x.startswith(('.gate.lock','.lesson-','.standing-lessons.')) or '.tmp.' in x for x in path.parts) or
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
    return SourcePayload(MappingProxyType(contents),commit,MappingProxyType(modes),MappingProxyType(types))

def source_payload(root, *, commit=None, readonly=False, pilot=None, tasks=None, qualified=False):
    """Compatibility tuple for existing inventory consumers."""
    payload=capture_source_payload(root,commit=commit,readonly=readonly,pilot=pilot,tasks=tasks,qualified=qualified)
    return payload.contents,payload.commit,payload.modes,payload.types

def source_generation(root, **kwargs):
    payload=capture_source_payload(root,**kwargs)
    return dict(generation=payload.identity(),commit=payload.commit)

def generation_identity(contents,commit,modes=None,types=None):
    return hashlib.sha256(json.dumps(dict(version=2,commit=commit,files={n:hashlib.sha256(v).hexdigest() for n,v in contents.items()},modes=dict(modes or {}),types=dict(types or {})),sort_keys=True).encode()).hexdigest()
if __name__=='__main__':
    if sys.argv[1]=='--source':
        print(json.dumps(source_generation(sys.argv[2])));sys.exit(0)
    root=Path(sys.argv[1]);entry=sys.argv[2]
    generation,code_environment=worker_launch_environment(root)
    candidate=generation/'baloot-autopilot3'/entry
    record=json.loads((generation/'generation.json').read_bytes())
    sources=record.get('source',record.get('files',{}))
    # Derived artifacts and runtime links are never launchable source entries.
    if (entry.startswith('/') or '..' in Path(entry).parts or not candidate.is_file() or
            'baloot-autopilot3/'+entry not in sources):raise ValueError('invalid worker generation entry')
    interpreter=sys.executable if entry.endswith('.py') else '/bin/bash'
    os.environ.update(code_environment)
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    os.environ['PYTHONPYCACHEPREFIX']='/dev/null'
    options=['-B','-X','pycache_prefix=/dev/null'] if entry.endswith('.py') else []
    os.execv(interpreter,[interpreter,*options,str(candidate),*sys.argv[3:]])
