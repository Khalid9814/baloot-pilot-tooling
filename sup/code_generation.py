"""Commit/content-bound immutable worker code generations, with retained old roots."""
# Direct landed CLI invocations re-attest before executing a writer.
import os,sys
if __name__ == '__main__':
    # Suppress cache reads before importing even the launcher's local helpers.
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


BUNDLE_SCHEMA=1
# Non-Python helpers/data and late imports are explicit: an installed package
# with the same name must never substitute for a missing captured dependency.
BUNDLE_REQUIRED=tuple('codex-tasks/devtools/'+name for name in (
    'gate_dart_inputs.py','mainsync.py','workflow_composites.py','workflow_classification.py',
    'flutter_machine.py','wt.py','gate_import_refs.cjs','gate_workflow_refs.cjs',
    'gate_dart_refs.dart','trailer-grandfathered.json'))+('codex-tasks/localci/lane_workflow.py',)


def check_bundle(stage):
    from landing import check_companions
    for name in BUNDLE_REQUIRED:
        path=Path(stage)/name
        if path.is_symlink() or not path.is_file():raise ValueError('missing tooling bundle dependency: '+name)
    if not isinstance(json.loads((Path(stage)/'codex-tasks/devtools/trailer-grandfathered.json').read_bytes()),dict):
        raise ValueError('invalid tooling bundle data: trailer-grandfathered.json')
    check_companions(Path(stage))


def validate_bundle(contents, modes=None, types=None):
    """Use the landing dependency/API gate on precisely the captured wire bytes."""
    with tempfile.TemporaryDirectory(prefix='ap3-bundle-check-') as temporary:
        stage=Path(temporary)
        for name,raw in contents.items():
            member=Path(name)
            if member.is_absolute() or '..' in member.parts or not member.parts:
                raise ValueError('unsafe code member: '+name)
            if (types or {}).get(name,'file')!='file':
                # Executable dependency closure must not escape this private view.
                if name.startswith('codex-tasks/devtools/'):
                    raise ValueError('symlinked tooling dependency: '+name)
                continue
            path=stage/member;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw);path.chmod((modes or {}).get(name,0o644))
        check_bundle(stage)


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


# Historical worker v1 identities derived from sealed landed receipts. Runtime
# pointers/manifests cannot add entries. Values pin commit and the canonical
# source-file hash inventory (before generation-local path substitution).
# Receipt IDs identify the independent landing provenance, not worker pointers.
HISTORICAL_V1 = {
    # landed 1e33ba84896f85310773dd321487b2419e5dfa27bbcf23e67f46701c1f2325ce
    'a1f7d00cd97cc55477707e24a9877a0552b808dfb19ac7910ffdcdd3b222c02c': ('189ce43b00b453454eb54e42a540b228391e4c90',
        'c06e1edb87c6cf81947fa62e38c1e27841bb2c9139a58ce1f71c11c2d4195501'),
    # landed 2f6253774fd75263b90e420d55cc5c17272816b8a154476ea9b7bef876dd3d11
    'f505ac1dc42601604fed8d856182dfc6e9aa0784b525bd9b5dd6e495ea81369d': ('573ef81946e3c3f23af0a01ea8f4889a499a8cf5',
        '77bb39f4a5a44748b7b28e7c5b2d48e8155d8a6bc2d6ce00ba30552f33a8cd19'),
    # landed 4ed4872683a9021eb5c11a234bdbd3dd92bff5261660e84f7990997d524e73cc
    '95f76a385708458cfd0dad72835424f10d2b8c753c0f338f69a8ce4ef9ce55cb': ('736eb44c74b00fa81176d76aa203b3777dee69a8',
        '81615d7ee7f12766b5f909ca09ad9e0a268d03857ea79bbef38abbd52adbcf87'),
    # landed 5098c03ae0993a18cc430f38629e86eeef4c3d8d7bc09f8a9e856a52e0028b6e
    '89ec9854eb3656bdac8ca88ca1ca963b4554bf2df183242ee33dc9885e84c947': ('aa43e71325792b3ed3b02afbfa3b1ef373449102',
        '0cb056a7c21aa80a6c152ce3dc30ca6320f81ec66ea65c0d39c214b37421ff55'),
    # landed 57cbd72fe1c5c44d1045be0ab73c25a6bb6aa1eb6a005bdfc414444b9267851b
    'db666a8d63fe5e3328d8ac706c0b336ff59c85267e5d047b18e00dcc74ab63df': ('eb71a294c9bc062fa576b524991178a81e9f84fa',
        '321079345caba78c4133dcd46db7d13e2d7811f65ca4d5976512ed611d7d55b4'),
    # landed 63d0c16daca37d673163e073ef5f89a35193e8cf7b9a776b46132c4114506a53
    'e601c301cbdd2d8c0c77e863a83e073c2667f3d06352801e9d1e278f4a3de208': ('64171c76247ce843d3b965a1c27e16f9958b8fae',
        'baf67264c63592f69bf42e04c981bbdc18ab78990ce46c64e67126f664a6111f'),
    # landed 9e8c1a4d3d71a3dabb3071277ab8c8b8b99ec30d8ce081e72fc10fd1852e0b16
    '2bdaea0d13388945cae60abbaf4164ef1dae8d5f0c2de746eafd770514278817': ('42563356326b50907dee6d05d4112430666d5923',
        '25e8070001518ec0de2b004fc0cd26c8aecf1a501124815d78842d7aa353dcff'),
    # landed a00ede590f58e7096cdfda715be8e7eac3ec1ad825a170d9201e4a8d328cf740
    '9ba56163475ca05955370d449c7c11b999c6b1fc6c1a851b868e0efd9a726b45': ('87de81643ce05e896dfd4410b98bfdb9549a6d45',
        '1acccdb8a9de12238d4ef882b25e643f4a448003a3b343f8c5c8b9f04eb4a7cc'),
    # landed abc983ab187f87bdf92cff5cbdc83744724507948e0ca83a435070c5df9f7f35
    '3eb48753313c1c06f795b42fbb0da4630d493b435377b7bd541f027a99974bc5': ('3fa2f03f38b2c9df1fc3c8493d0ae3a81ee23e6c',
        'a67a3b6802e43156c92cbbd629054471668804898e4408d4bb2dbc62d2ca8651'),
    # landed b433b9c19cd273dcbf6462bb574db44921690c0341bebbcbf9ba253334db8dbd
    'b34b21bd5ec231292144ea789619b7f02a04e224f570ae7c20411d61d4d6022e': ('10555f33a6cac84e764bf614d76d00a7e12b6dca',
        'ad7431bdbba45706c8fa6ab1f5ea4ef594c34e359d10c76e768a52e85b6c1da5'),
    # landed dc6d55c22d12dd14560b55589cc41bc96558f2a7361b594d39f892822733fafd
    'b9ca540bd330a126ebc5b37024ca7a6a79f834fcc71ca4e65d1e3d82245d2dab': ('03af87b553b6edf0f679b6d58e171079d22580cf',
        '2a25ef40661718c334ccd4ce35d930e21a4c7bc227553d1b01e1891495c64921'),
    # landed f97ac46071c7594ae6dff3fd798f28160a16c77e9787fbe2501f875f475841a2
    '96bb402d7cb6dc2e27b3319efadb03842320608cae990c123878f7ad6bb8667f': ('184e59af479f06f15f1e0e5ca2bc7916c2d9da71',
        'c1514b8b1afcf2084b85e22a1a451b0bd8d424b927d78377302b97b26e7174f1'),
}


def _verify_historical_v1(root,path,generation,commit,record):
    pin=HISTORICAL_V1.get(generation)
    if pin is None or pin[0]!=commit:
        raise ValueError('legacy generation is not a pinned historical v1 identity')
    if set(record)!={'commit','generation','files','links'}:
        raise ValueError('invalid historical generation manifest')
    if not isinstance(record['files'],dict) or not record['files']:
        raise ValueError('empty or missing generation files map')
    actual=_inventory(path);contents={};hashes={}
    for name,value in record['files'].items():
        if actual.get(name,{}).get('type')!='file' or actual[name]['sha256']!=value:
            raise ValueError('immutable historical generation corrupted')
        raw=(path/name).read_bytes()
        if name.endswith(('.py','.sh')) or name.endswith('/git'):
            # Reverse only the old installer's exact code-root substitution.
            # The pinned digest then authenticates the recovered source bytes.
            for relative in ('baloot-autopilot3','codex-tasks/devtools','codex-tasks/conductor','codex-tasks/localci'):
                raw=raw.replace(os.fsencode(path/relative),('/home/khalid/work'+'/'+relative).encode())
        contents[name]=raw;hashes[name]=hashlib.sha256(raw).hexdigest()
    if hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()!=pin[1]:
        raise ValueError('historical generation differs from sealed source inventory')
    expected,_=_layout(root,path,contents,{},{})
    links={n:r['target'] for n,r in expected.items() if r['type']=='symlink'}
    # Only untracked, direct __pycache__/*.pyc in authenticated Python source
    # directories may be derived artifacts. No links, executable files, nested
    # directories or other extras are hidden. Tracked members always compare.
    source_dirs={Path(n).parent for n in contents if n.endswith('.py')}
    ignored=set()
    for directory in source_dirs:
        cache=directory/'__pycache__';name=cache.as_posix()
        if name in expected or actual.get(name,{}).get('type')!='directory':continue
        children={n:r for n,r in actual.items() if n.startswith(name+'/')}
        if children and all(Path(n).parent==cache and n.endswith('.pyc') and
               r['type']=='file' and not r['mode'] & 0o111 and n not in expected
               for n,r in children.items()):
            ignored.update(children);ignored.add(name)
    actual={n:r for n,r in actual.items() if n not in ignored}
    if (record['commit']!=commit or record['generation']!=generation or record['links']!=links or
            {n for n,r in actual.items() if r['type']=='file'}!=set(contents) or
            any(actual.get(n,{}).get('sha256')!=expected[n]['sha256'] for n in contents) or
            {n:r['target'] for n,r in actual.items() if r['type']=='symlink'}!=links or
            set(actual)!=set(expected)):
        raise ValueError('immutable historical generation inventory differs')
    # -B alone still READS .pyc. A non-directory prefix makes normal import cache
    # paths unreadable. __pycache__ is not a sourceless module search directory.
    # Apply to this interpreter and descendants before admitting a legacy root.
    # Source bytes remain pinned; caches are never an alternative code authority.
    sys.dont_write_bytecode=True
    sys.pycache_prefix=os.environ['PYTHONPYCACHEPREFIX']='/dev/null'
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    return path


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
    if 'version' not in record:
        if require_v2_only:raise ValueError('materialize requires a v2 generation')
        if manifest_sha256 is not None:raise ValueError('bound generation cannot use legacy manifest')
        return _verify_historical_v1(root,path,generation,commit,record)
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
    import base64
    root=Path(root);base=root/'codex-tasks/.ap3-generations';base.mkdir(parents=True,exist_ok=True)
    if base.is_symlink():raise ValueError('symlink generation directory')
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('full source commit required')
    validate_bundle(contents,modes,types)
    identity=generation_identity(contents,commit,modes,types);dest=base/identity
    rows,data=_layout(root,dest,contents,modes or {},types or {})
    if not dest.exists():
        stage=Path(tempfile.mkdtemp(prefix='.generation-',dir=base))
        try:
            for name,row in rows.items():
                path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
                if row['type']=='directory':path.mkdir(exist_ok=True)
                elif row['type']=='symlink':path.symlink_to(row['target'])
                else:path.write_bytes(data[name]);path.chmod(row['mode'])
            record=dict(version=2,generation=identity,commit=commit,modes=modes or {},types=types or {},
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
    return hashlib.sha256(json.dumps(dict(version=2,commit=commit,files={n:hashlib.sha256(v).hexdigest() for n,v in contents.items()},modes=modes or {},types=types or {}),sort_keys=True).encode()).hexdigest()
if __name__=='__main__':
    if sys.argv[1]=='--source':
        print(json.dumps(source_generation(sys.argv[2])));sys.exit(0)
    root=Path(sys.argv[1]);entry=sys.argv[2]
    generation=pinned(root)
    candidate=generation/'baloot-autopilot3'/entry
    record=json.loads((generation/'generation.json').read_bytes())
    sources=record.get('source',record.get('files',{}))
    # Derived artifacts and runtime links are never launchable source entries.
    if (entry.startswith('/') or '..' in Path(entry).parts or not candidate.is_file() or
            'baloot-autopilot3/'+entry not in sources):raise ValueError('invalid worker generation entry')
    interpreter=sys.executable if entry.endswith('.py') else '/bin/bash'
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    os.environ['PYTHONPYCACHEPREFIX']='/dev/null'
    options=['-B','-X','pycache_prefix=/dev/null'] if entry.endswith('.py') else []
    os.execv(interpreter,[interpreter,*options,str(candidate),*sys.argv[3:]])
