"""Landing bootstrap; explicit call-time context preserves public dependency seams."""


def prepare_bootstrap(_module_context, /, tools, apply):
    """No writes by default. Same-filesystem rename with durable resumable intent.

    Runtime members are excluded, even when held. No unlink/copy/delete fallback.
    """
    tools=tools.resolve(strict=True)
    store=tools/'ap3-landed/bootstrap-relocated'
    for parent in (store,store.parent):
        if parent.is_symlink():raise ValueError('archive parent must not be a symlink: '+str(parent))
    rows=_module_context['companion_prerequisites'](tools)
    blockers=[r for r in rows if r['class_']!='archive-relocation']
    items=[]
    for row in rows:
        if row['class_']=='archive-relocation':
            source=_module_context['Path'](row['path']);members=_module_context['archive_inventory'](source)
            items.append(dict(path=source.relative_to(tools).as_posix(),members=members))
    # Resume an interrupted manifest before considering newly arrived backups.
    pending=[]
    if store.exists():
        for manifest in sorted(store.glob('*/manifest.json')):
            if manifest.is_symlink() or manifest.parent.is_symlink():raise ValueError('symlink relocation manifest')
            data=_module_context['json'].loads(manifest.read_text())
            if data.get('state')!='complete':pending.append((manifest,data))
    if len(pending)>1:raise ValueError('multiple pending relocation manifests; supervisor reconciliation required')
    manifest=None
    if pending:
        manifest,data=pending[0]
        if data.get('tools')!=str(tools):raise ValueError('relocation manifest tools mismatch')
        items=data['items']
    else:data=dict(schema=1,tools=str(tools),state='planned',items=items)
    ancestor=store
    while not ancestor.exists():ancestor=ancestor.parent
    for item in items:
        relative=_module_context['Path'](item['path'])
        if relative.is_absolute() or '..' in relative.parts or relative.parts[0] not in _module_context['ALIAS_DIRS'] or _module_context['companion_class'](relative)!='archive':
            raise ValueError('unsafe relocation manifest path: '+str(relative))
        source=tools/relative;target=manifest.parent/'members'/relative if manifest else None
        for candidate in (source,target):
            if candidate:
                for ancestor_path in (candidate,*candidate.parents):
                    if ancestor_path.is_symlink():raise ValueError('symlink relocation path: '+str(ancestor_path))
        current=target if target and target.exists() else source
        if _module_context['archive_inventory'](current)!=item['members']:raise ValueError('relocation member changed: '+str(current))
        if current.stat().st_dev!=ancestor.stat().st_dev or _module_context['os'].path.ismount(current):
            raise ValueError('relocation requires same filesystem and no mount: '+str(current))
        if target and target.exists() and source.exists():raise ValueError('relocation source/destination collision: '+str(source))
    files=[r for item in items for r in item['members'].values() if r['type']=='file']
    summary=dict(data,apply=apply,relocations=len(items),files=len(files),bytes=sum(r['bytes'] for r in files),
                 runtime=[dict(path=p,type=t,action='retain inode; writable launcher bind from bootstrap-companions') for p,t in _module_context['COMPANION_RUNTIME'].items()],
                 blockers=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in blockers],archive=str(manifest.parent) if manifest else str(store/'<timestamp>'))
    if apply and blockers:raise _module_context['Prerequisites'](blockers)
    if apply and items:
        fd=_module_context['os'].open(tools,_module_context['os'].O_RDONLY)
        try:
            _module_context['fcntl'].flock(fd,_module_context['fcntl'].LOCK_EX|_module_context['fcntl'].LOCK_NB)
            if manifest is None:
                store.mkdir(parents=True,exist_ok=True)
                folder=_module_context['Path'](_module_context['tempfile'].mkdtemp(prefix=_module_context['time'].strftime('%Y%m%dT%H%M%SZ-',_module_context['time'].gmtime()),dir=store))
                manifest=folder/'manifest.json';_module_context['save'](manifest,data)
            for item in items:
                source=tools/item['path'];target=manifest.parent/'members'/item['path']
                if target.exists():
                    if source.exists() or _module_context['archive_inventory'](target)!=item['members']:raise ValueError('relocation collision or changed archive: '+str(target))
                    continue
                if _module_context['archive_inventory'](source)!=item['members']:raise ValueError('relocation source changed: '+str(source))
                target.parent.mkdir(parents=True,exist_ok=True)
                _module_context['relocate'](source,target)
                # Persist both directory entries before marking complete.
                for parent in (source.parent,target.parent):
                    dfd=_module_context['os'].open(parent,_module_context['os'].O_RDONLY)
                    try:_module_context['os'].fsync(dfd)
                    finally:_module_context['os'].close(dfd)
                if _module_context['archive_inventory'](target)!=item['members']:raise ValueError('relocated bytes changed: '+str(target))
            data['state']='complete';_module_context['save'](manifest,data)
            summary.update(state='complete',archive=str(manifest.parent))
        finally:_module_context['os'].close(fd)
    return summary


def runtime_names(_module_context, /, previous):
    return tuple(dict.fromkeys((*_module_context['RUNTIME_DIRS'],'autoreview',*_module_context['RUNTIME_FILES'],
                               *(p.name for p in previous.glob('.prep-[0-9]*.lock')))))


def verify_runtime_device(_module_context, /, previous, deployment):
    ancestor=deployment
    while not ancestor.exists():ancestor=ancestor.parent
    device=ancestor.stat().st_dev
    if previous.stat().st_dev!=device or _module_context['os'].path.ismount(previous):
        raise ValueError('bootstrap live directory must share the deployment filesystem and not be a mount')
    for name in _module_context['runtime_names'](previous):
        source=previous/name
        if source.is_symlink():
            raise ValueError('bootstrap runtime symlink requires explicit migration: '+str(source))
        if source.exists() and (source.stat().st_dev!=device or _module_context['os'].path.ismount(source)):
            raise ValueError('bootstrap runtime crosses filesystem or is mounted: '+str(source))
        target=deployment/'runtime'/name
        if source.exists() and (target.exists() or target.is_symlink()):
            raise ValueError('bootstrap runtime destination already exists: '+name)
