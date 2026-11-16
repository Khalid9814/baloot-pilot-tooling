"""Landing inventory; explicit call-time context preserves public dependency seams."""


def digest(_module_context, /, raw):
    return _module_context['hashlib'].sha256(raw).hexdigest()


def encoded(_module_context, /, row):
    return _module_context['json'].dumps(row, sort_keys=True, separators=(',', ':')).encode()


def run(_module_context, /, args, **kwargs):
    env = dict(_module_context['os'].environ)
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME'):
        env.pop(key, None)
    result = _module_context['subprocess'].run(list(map(str,args)), env=env, capture_output=True, **kwargs)
    if result.returncode:
        raise ValueError(f'command failed rc={result.returncode}: {args!r}: '+result.stderr.decode(errors='replace')[-2000:])
    return result.stdout


def git(_module_context, /, tree, *args):
    return _module_context['run'](['git','-C',tree,*args]).decode().strip()


def inventory(_module_context, /, root):
    """Every regular generation member, with modes; runtime is never packaged."""
    result = {}
    for path in sorted(_module_context['Path'](root).rglob('*')):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError('symlink in generation: '+name)
        if path.is_dir():
            continue
        mode = path.stat().st_mode
        if not _module_context['stat'].S_ISREG(mode):
            raise ValueError('nonregular generation member: '+name)
        result[name] = dict(sha256=_module_context['digest'](path.read_bytes()), executable=bool(mode & 0o111))
    return result


def companion_members(_module_context, /, tools):
    """The copy contract, pruning archives before even listing their contents."""
    tools=_module_context['Path'](tools)
    members={}
    def failed(error):raise error
    for directory in _module_context['COMPANION_DIRS']:
        src=tools/directory
        if src.is_symlink() or not src.is_dir():
            raise ValueError('missing physical companion directory: '+str(src))
        for parent,dirs,files in _module_context['os'].walk(src,onerror=failed,followlinks=False):
            for name in sorted(dirs+files):
                path=_module_context['Path'](parent)/name;rel=path.relative_to(tools)
                if _module_context['companion_class'](rel) in ('archive','runtime'):
                    if name in dirs:dirs.remove(name)
                    continue
                if path.is_symlink():raise ValueError('companion symlink: '+str(rel))
                if name in files and not _module_context['mutable_member'](_module_context['Path'](*rel.parts[1:])):
                    if not _module_context['stat'].S_ISREG(path.stat().st_mode):raise ValueError('nonregular companion: '+str(rel))
                    members[rel.as_posix()]=path
    heavy=tools/'heavy.sh'
    if heavy.is_symlink():raise ValueError('companion symlink: heavy.sh')
    if heavy.exists():
        if not heavy.is_file():raise ValueError('nonregular companion: heavy.sh')
        members['heavy.sh']=heavy
    return dict(sorted(members.items()))


def companion_inventory(_module_context, /, tools):
    return {name:dict(sha256=_module_context['digest'](path.read_bytes()),executable=bool(path.stat().st_mode & 0o111))
            for name,path in _module_context['companion_members'](tools).items()}


def import_companions(_module_context, /, tools, target, adjudication, candidates):
    """Reproducible byte-only export; screen the export before repository import.

    Removed archive hashes come from the sealed receipt, never archive contents.
    """
    tools=_module_context['Path'](tools).resolve(strict=True);target=_module_context['Path'](target)
    generation=tools.parent
    receipt=_module_context['json'].loads((generation.parent.parent/'receipts'/(generation.name+'.json')).read_text())
    if (receipt['generation']!=generation.name or
        receipt['manifest_sha256']!=_module_context['digest'](_module_context['encoded'](receipt['manifest'])) or
        _module_context['digest'](_module_context['encoded'](dict(commit=receipt['commit'],manifest=receipt['manifest_sha256'])))!=generation.name):
        raise ValueError('invalid import generation receipt')
    files=_module_context['companion_inventory'](tools)
    baseline={n.removeprefix('codex-tasks/'):r for n,r in receipt['manifest'].items()
              if n.startswith('codex-tasks/') and _module_context['companion_class'](_module_context['Path'](n.removeprefix('codex-tasks/')))!='runtime'}
    removed={n:r for n,r in baseline.items() if n.startswith('conductor/evidence/')}
    if baseline!={**files,**removed}:raise ValueError('import differs beyond reviewed archive removal')
    rows=_module_context['json'].loads(_module_context['Path'](candidates).read_text())
    if len(rows)!=29:raise ValueError('expected exactly 29 adjudicated screening rows')
    manifest=dict(schema=1,source_generation=generation.name,
                  source_identity=_module_context['json'].loads((generation/'generation.json').read_text()),files=files,
                  screening=dict(reference=_module_context['Path'](adjudication).name,sha256=_module_context['digest'](_module_context['Path'](adjudication).read_bytes()),
                                 candidates=rows,gitleaks=[dict(path='localci/pg_provenance.py',line=16,rule='generic-api-key')]),
                  transition=dict(reference='prompt-ci0r2.md: supervisor archive decision; prompt-ci0r3.md: retain fix',
                                  removed=removed,added={},changed={}))
    target.mkdir(parents=True,exist_ok=False)
    try:
        for directory in _module_context['COMPANION_DIRS']:(target/directory).mkdir()
        for name,path in _module_context['companion_members'](tools).items():
            out=target/name;out.parent.mkdir(parents=True,exist_ok=True);_module_context['shutil'].copy2(path,out)
        if _module_context['companion_inventory'](target)!=files or _module_context['companion_inventory'](tools)!=files:
            raise ValueError('companion changed during import')
        _module_context['save'](target/'manifest.json',manifest)
        return manifest
    except BaseException:
        _module_context['shutil'].rmtree(target)
        raise


def checked_companion(_module_context, /, tree):
    """Validate the entire candidate tree, including unclassified extra members."""
    root=_module_context['Path'](tree)/'companion'
    if root.is_symlink():raise ValueError('candidate companion must be physical')
    record=root/'manifest.json'
    if record.is_symlink():raise ValueError('companion manifest symlink')
    manifest=_module_context['json'].loads(record.read_text())
    actual=_module_context['inventory'](root);actual.pop('manifest.json',None)
    if manifest.get('schema')!=1 or actual!=manifest['files']:
        raise ValueError('candidate companion manifest mismatch')
    if _module_context['companion_inventory'](root)!=actual:raise ValueError('candidate companion contains excluded members')
    return manifest


def check_companion_transition(_module_context, /, tree, active):
    """First landing preserves vendored inputs and verifies candidate overrides."""
    manifest=_module_context['checked_companion'](tree)
    observed=dict(observed_live_generation=active.name,source_generation=manifest['source_generation'])
    if (active/'baloot-autopilot3/companion/manifest.json').is_file():
        return dict(observed,mode='candidate-owned')
    # source_generation is import provenance, not a freshness gate. Other units
    # may land pilot-only changes while preserving these exact companion bytes.
    # Archive hashes remain receipt-only: never open removed evidence contents.
    receipt=_module_context['json'].loads((active.parent.parent/'receipts'/(active.name+'.json')).read_text())
    baseline={n.removeprefix('codex-tasks/'):r for n,r in receipt['manifest'].items()
              if n.startswith('codex-tasks/') and _module_context['companion_class'](_module_context['Path'](n.removeprefix('codex-tasks/')))!='runtime'}
    transition=manifest['transition'];removed=transition['removed']
    # Override targets are candidate pilot code, not vendored import bytes: a
    # reviewed pilot change (for example #44 to cmdlink-worker.sh) may differ
    # from the bytes pinned at import. Every vendored member stays exact.
    overrides=set(_module_context['COMPANION_OVERRIDES'].values())
    expected={**manifest['files'],**removed}
    live=_module_context['companion_inventory'](active/'codex-tasks')
    if (not removed or any(not n.startswith('conductor/evidence/') for n in removed) or
        transition['added'] or transition['changed'] or baseline.keys()!=expected.keys() or
        live.keys()!=manifest['files'].keys() or
        any(row!=expected[name] for name,row in baseline.items() if name not in overrides) or
        any(row!=manifest['files'][name] for name,row in live.items() if name not in overrides)):
        raise ValueError('first companion landing differs beyond reviewed archive removal')
    # The assembled override target must be exactly this candidate's source
    # (same bytes as companion_override_bytes, same mode): no hidden change.
    stat=_module_context['stat']
    for source,target in _module_context['COMPANION_OVERRIDES'].items():
        path=tree/source
        if target not in manifest['files'] and not path.exists():continue
        assembled=tree.parent/'codex-tasks'/target
        if (target not in manifest['files'] or path.is_symlink() or not path.is_file() or
            assembled.is_symlink() or not assembled.is_file() or
            assembled.read_bytes()!=_module_context['companion_override_bytes'](path) or
            stat.S_IMODE(assembled.stat().st_mode)!=stat.S_IMODE(path.stat().st_mode)):
            raise ValueError('first companion landing override differs from candidate source: '+target)
    return dict(observed,mode='reviewed-archive-removal',
                companion_inventory_sha256=_module_context['digest'](_module_context['encoded'](manifest['files'])),removed_members=len(removed))
